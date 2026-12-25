"""
Core protocol framing, message serialization, bitmap RLE compression,
and deterministic content-addressed chunk helpers for P2P-CASP.
"""

from __future__ import annotations

import hashlib
import struct
import time
import zlib
from dataclasses import dataclass
from enum import IntEnum, IntFlag
from typing import Iterable, List, Set, Tuple

# Protocol Constants
PROTOCOL_ID: bytes = b"KMAP"   # 4-byte ASCII tag used to ignore unrelated UDP traffic
PROTOCOL_VERSION: int = 1

# Network byte order (!): 4B ID, 1B ver, 1B type, 4B seq, 2B peer, 2B len, 1B flags, 1B check
HEADER_FORMAT: str = "!4sBBIHHBB"
HEADER_BODY_FORMAT: str = "!4sBBIHHB"  # First 15 bytes covered by Header_CRC8
HEADER_SIZE: int = struct.calcsize(HEADER_FORMAT)  # 16 bytes

MAX_PACKET_SIZE: int = 1200  # Kept below Ethernet MTU to avoid IP fragmentation
MAX_PAYLOAD_SIZE: int = MAX_PACKET_SIZE - HEADER_SIZE  # 1184 bytes

TOTAL_CHUNKS: int = 256        # 64x64 grid divided into 256 chunks (IDs 0..255)
BITMAP_BYTES: int = TOTAL_CHUNKS // 8  # 256 bits = 32 bytes uncompressed
CHUNK_SIZE: int = 32           # 32 B data -> 58 B CASP / 86 B IPv4 per packet (~3.5 s for 1 copy @ 50 kbps)
CHUNK_HASH_SIZE: int = 8       # 64-bit truncated SHA-256 sent with each chunk

SERVER_PEER_ID: int = 0        # Reserved for the server and unregistered clients
CHUNK_TTL_MS: int = 500        # Wait time before retrying a missing chunk from another peer
SERVER_THROTTLE_BPS: int = 50_000  # 50 kbps ceiling (server paces at 90% for burst headroom)


class MsgType(IntEnum):
    # Bootstrap / Tracker
    PEER_REGISTER = 1      # Client to Server: join session
    PEER_LIST = 2          # Server to Client: assigned peer_id + active peers

    # Mandatory Core Messages (Project 1 spec)
    PEER_HEARTBEAT = 3     # Peer to Peer/Server: RTT probe (timestamp_us)
    HEARTBEAT_ACK = 4      # Peer to Peer/Server: echoes timestamp_us
    CHUNK_BITMAP = 5       # Peer to Peer/Server: advertises available chunks
    CHUNK_REQ = 6          # Peer to Peer/Server: requests specific chunk_id
    CHUNK_DATA = 7         # Peer/Server to Peer: delivers chunk_id + hash + data

    # State Authority
    MAP_COMPLETE = 8       # Client to Server: declares 100% completion + map digest
    MAP_COMPLETE_ACK = 9   # Server to Client: validates final state


class PacketFlags(IntFlag):
    """Bitmask flags in header byte 14 (can be combined with |)."""
    NONE = 0x00
    RLE_BITMAP = 0x01      # Payload is RLE-compressed (count, value) byte pairs
    CHOKED = 0x02          # Server queue is full; sender backs off for 300 ms
    RETRANSMIT = 0x04      # Request is a retry after a 500 ms TTL timeout


@dataclass(frozen=True)
class Packet:
    msg_type: MsgType
    seq_num: int
    peer_id: int
    payload: bytes = b""
    flags: PacketFlags = PacketFlags.NONE
    version: int = PROTOCOL_VERSION
    protocol_id: bytes = PROTOCOL_ID


class ProtocolError(ValueError):
    """Raised when an incoming UDP datagram fails framing or integrity checks."""

# Header Packing & Unpacking
def _compute_header_crc8(header_15_bytes: bytes) -> int:
    """Low 8 bits of CRC-32 over header bytes 0..14 (basic corruption check)."""
    return zlib.crc32(header_15_bytes) & 0xFF


def pack_packet(
    msg_type: MsgType,
    seq_num: int,
    peer_id: int,
    payload: bytes = b"",
    flags: PacketFlags = PacketFlags.NONE,
) -> bytes:
    """Serialize a Packet into a wire-ready UDP datagram (<= 1200 bytes)."""
    payload_len = len(payload)
    if payload_len > MAX_PAYLOAD_SIZE:
        raise ProtocolError(
            f"Payload size {payload_len} exceeds MTU payload cap ({MAX_PAYLOAD_SIZE} B)."
        )

    header_body = struct.pack(
        HEADER_BODY_FORMAT,
        PROTOCOL_ID,
        PROTOCOL_VERSION,
        int(msg_type),
        seq_num & 0xFFFFFFFF,
        peer_id & 0xFFFF,
        payload_len,
        int(flags),
    )
    crc8 = _compute_header_crc8(header_body)
    return header_body + struct.pack("!B", crc8) + payload


def unpack_packet(datagram: bytes) -> Packet:
    """Validate and deserialize a received UDP datagram into a Packet."""
    if len(datagram) > MAX_PACKET_SIZE:
        raise ProtocolError("Datagram exceeds the application MTU.")
    if len(datagram) < HEADER_SIZE:
        raise ProtocolError(f"Truncated datagram: {len(datagram)} bytes.")

    proto_id, version, raw_type, seq_num, peer_id, payload_len, raw_flags, crc8 = (
        struct.unpack(HEADER_FORMAT, datagram[:HEADER_SIZE])
    )

    if proto_id != PROTOCOL_ID:
        raise ProtocolError(f"Unknown Protocol_ID: {proto_id!r}")

    if version != PROTOCOL_VERSION:
        raise ProtocolError(f"Unsupported version: {version}")

    expected_crc = _compute_header_crc8(datagram[: HEADER_SIZE - 1])
    if crc8 != expected_crc:
        raise ProtocolError(f"Header CRC mismatch: got {crc8:#x}, expected {expected_crc:#x}")

    payload = datagram[HEADER_SIZE:]
    if len(payload) != payload_len:
        raise ProtocolError(
            f"Payload length mismatch: header={payload_len}, actual={len(payload)}"
        )

    try:
        msg_type = MsgType(raw_type)
    except ValueError as exc:
        raise ProtocolError(f"Unknown Message_Type: {raw_type}") from exc

    return Packet(
        msg_type=msg_type,
        seq_num=seq_num,
        peer_id=peer_id,
        payload=payload,
        flags=PacketFlags(raw_flags),
        version=version,
        protocol_id=proto_id,
    )

# Payload Helpers: Bitmaps (with Adaptive RLE Compression)
def _rle_compress(raw: bytes) -> bytes:
    """Simple byte-level Run-Length Encoding: (run_count, byte_value) pairs."""
    out = bytearray()
    i = 0
    n = len(raw)
    while i < n:
        val = raw[i]
        count = 1
        while i + count < n and raw[i + count] == val and count < 255:
            count += 1
        out.append(count)
        out.append(val)
        i += count
    return bytes(out)


def _rle_decompress(compressed: bytes) -> bytes:
    if len(compressed) % 2 != 0:
        raise ProtocolError("Corrupt RLE bitmap length.")
    out = bytearray()
    for i in range(0, len(compressed), 2):
        count = compressed[i]
        val = compressed[i + 1]
        out.extend([val] * count)
    if len(out) != BITMAP_BYTES:
        raise ProtocolError(f"Decompressed bitmap size {len(out)} != {BITMAP_BYTES}")
    return bytes(out)


def encode_bitmap(owned_chunks: Iterable[int]) -> Tuple[bytes, PacketFlags]:
    """
    Encode owned chunk IDs (0..255) into a 32-byte bitfield.
    Automatically applies RLE compression when smaller than 32 bytes.
    """
    raw = bytearray(BITMAP_BYTES)
    for cid in owned_chunks:
        if 0 <= cid < TOTAL_CHUNKS:
            # Byte index = cid // 8, bit index inside byte = cid % 8 (LSB first)
            raw[cid >> 3] |= 1 << (cid & 7)

    raw_bytes = bytes(raw)
    compressed = _rle_compress(raw_bytes)
    # Only use RLE when it actually saves bytes; mixed bitmaps stay raw (32 B max)
    if len(compressed) < len(raw_bytes):
        return compressed, PacketFlags.RLE_BITMAP
    return raw_bytes, PacketFlags.NONE


def decode_bitmap(payload: bytes, flags: PacketFlags) -> Set[int]:
    """Decode a raw or RLE-compressed bitmap payload back into a set of chunk IDs."""
    if flags & PacketFlags.RLE_BITMAP:
        raw = _rle_decompress(payload)
    else:
        if len(payload) != BITMAP_BYTES:
            raise ProtocolError(f"Invalid raw bitmap size: {len(payload)}")
        raw = payload

    chunks: Set[int] = set()
    for byte_idx, byte_val in enumerate(raw):
        if byte_val:
            base = byte_idx << 3
            for bit in range(8):
                if byte_val & (1 << bit):
                    chunks.add(base + bit)
    return chunks

# Payload Helpers: Heartbeat, Chunk Request, Chunk Data, Peer List, Map Complete
def now_us() -> int:
    """Local monotonic timestamp in microseconds (no clock sync needed across peers)."""
    return time.perf_counter_ns() // 1_000


def encode_heartbeat(timestamp_us: int | None = None) -> bytes:
    ts = now_us() if timestamp_us is None else timestamp_us
    return struct.pack("!Q", ts)


def decode_heartbeat(payload: bytes) -> int:
    if len(payload) != 8:
        raise ProtocolError("Invalid heartbeat payload length.")
    return struct.unpack("!Q", payload)[0]


def encode_chunk_req(chunk_id: int) -> bytes:
    return struct.pack("!H", chunk_id)


def decode_chunk_req(payload: bytes) -> int:
    if len(payload) != 2:
        raise ProtocolError("Invalid CHUNK_REQ payload length.")
    cid = struct.unpack("!H", payload)[0]
    if cid >= TOTAL_CHUNKS:
        raise ProtocolError("Chunk ID outside map.")
    return cid


def chunk_digest(data: bytes) -> bytes:
    return hashlib.sha256(data).digest()[:CHUNK_HASH_SIZE]


def generate_synthetic_chunk(chunk_id: int, seed: int = 42) -> bytes:
    """
    Deterministic cross-platform synthetic chunk generator (no shared random state).
    Produces CHUNK_SIZE bytes uniquely tied to (seed, chunk_id).
    """
    out = bytearray()
    counter = 0
    while len(out) < CHUNK_SIZE:
        block = hashlib.sha256(f"{seed}:{chunk_id}:{counter}".encode()).digest()
        out.extend(block)
        counter += 1
    return bytes(out[:CHUNK_SIZE])


def compute_full_map_digest(chunks_by_id: dict[int, bytes]) -> bytes:
    """Compute a 32-byte SHA-256 digest over all 256 ordered chunks for MAP_COMPLETE."""
    hasher = hashlib.sha256()
    for cid in range(TOTAL_CHUNKS):
        hasher.update(chunks_by_id[cid])
    return hasher.digest()


def encode_chunk_data(chunk_id: int, data: bytes) -> bytes:
    return struct.pack("!H", chunk_id) + chunk_digest(data) + data


def decode_chunk_data(payload: bytes) -> Tuple[int, bytes, bytes]:
    min_len = 2 + CHUNK_HASH_SIZE
    if len(payload) != min_len + CHUNK_SIZE:
        raise ProtocolError("Invalid CHUNK_DATA payload length.")
    chunk_id = decode_chunk_req(payload[:2])
    digest = payload[2 : 2 + CHUNK_HASH_SIZE]
    data = payload[2 + CHUNK_HASH_SIZE :]
    return chunk_id, digest, data


def encode_peer_list(assigned_peer_id: int, peers: List[Tuple[int, str, int]]) -> bytes:
    """
    Encode assigned peer_id + list of (peer_id, ipv4_str, udp_port).
    Wire format: !HH followed by N * (!H4sH) = 8 bytes per peer.
    """
    import socket

    parts = [struct.pack("!HH", assigned_peer_id, len(peers))]
    for pid, ip_str, port in peers:
        parts.append(struct.pack("!H4sH", pid, socket.inet_aton(ip_str), port))
    return b"".join(parts)


def decode_peer_list(payload: bytes) -> Tuple[int, List[Tuple[int, str, int]]]:
    import socket

    if len(payload) < 4:
        raise ProtocolError("Truncated PEER_LIST payload.")
    assigned_peer_id, count = struct.unpack("!HH", payload[:4])
    expected_len = 4 + count * 8
    if len(payload) != expected_len:
        raise ProtocolError("Corrupt PEER_LIST payload length.")

    peers: List[Tuple[int, str, int]] = []
    offset = 4
    for _ in range(count):
        pid, raw_ip, port = struct.unpack("!H4sH", payload[offset : offset + 8])
        peers.append((pid, socket.inet_ntoa(raw_ip), port))
        offset += 8
    return assigned_peer_id, peers


# Quick Self-Test (run: python src/protocol.py)
if __name__ == "__main__":
    assert HEADER_SIZE == 16, f"Header must be <= 16 bytes, got {HEADER_SIZE}"

    # 1. Test CHUNK_DATA pack/unpack & content verification
    raw_chunk = generate_synthetic_chunk(chunk_id=17, seed=42)
    chunk_payload = encode_chunk_data(17, raw_chunk)
    wire = pack_packet(MsgType.CHUNK_DATA, seq_num=1, peer_id=0, payload=chunk_payload)
    pkt = unpack_packet(wire)
    cid, digest, recovered = decode_chunk_data(pkt.payload)
    assert cid == 17 and recovered == raw_chunk and digest == chunk_digest(recovered)
    print(f"[OK] CHUNK_DATA packet size: {len(wire)} bytes (header={HEADER_SIZE} B)")

    # 2. Test Adaptive RLE Bitmap (sparse vs dense)
    sparse_payload, sparse_flags = encode_bitmap({0, 1, 2, 3})
    assert sparse_flags & PacketFlags.RLE_BITMAP
    assert decode_bitmap(sparse_payload, sparse_flags) == {0, 1, 2, 3}
    print(f"[OK] Sparse bitmap RLE compressed: 32 B -> {len(sparse_payload)} B")

    # 3. Test Header CRC8 corruption detection
    corrupted = bytearray(wire)
    corrupted[5] ^= 0xFF  # Flip bits in Message_Type
    try:
        unpack_packet(bytes(corrupted))
        raise AssertionError("Corruption was not caught!")
    except ProtocolError:
        print("[OK] Header CRC8 rejected corrupted packet")

    print("All protocol.py self-tests passed.")
