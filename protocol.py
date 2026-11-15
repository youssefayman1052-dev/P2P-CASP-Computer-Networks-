import struct
import random
import hashlib
import csv
import time
import os

# Header Format: !2sBBIHH (12 bytes total, Big-Endian / Network Byte Order)
# 2s: Protocol_ID (2B) | B: Ver(4b)+Flags(4b) (1B) | B: Msg_Type (1B)
# I: Sequence_Num (4B) | H: Peer_ID (2B)           | H: Payload_Length (2B)
HEADER_FORMAT = "!2sBBIHH"
HEADER_SIZE = struct.calcsize(HEADER_FORMAT)  # 12 bytes
PROTOCOL_ID = b"CP"
VERSION = 1

# Operational Constants
TOTAL_CHUNKS = 256
CHUNK_SIZE = 64        # 64 bytes per chunk (16 KB total map)
CHUNK_TTL_SEC = 0.5    # 500 ms Time-to-Live for requests

# Message Types
MSG_INIT           = 0
MSG_PEER_LIST      = 1
MSG_PEER_HEARTBEAT = 2
MSG_CHUNK_BITMAP   = 3
MSG_CHUNK_REQ      = 4
MSG_CHUNK_DATA     = 5
MSG_MAP_COMPLETE   = 6

MSG_NAMES = {
    0: "INIT",
    1: "PEER_LIST",
    2: "PEER_HEARTBEAT",
    3: "CHUNK_BITMAP",
    4: "CHUNK_REQ",
    5: "CHUNK_DATA",
    6: "MAP_COMPLETE",
}

def pack_packet(msg_type: int, seq_num: int, peer_id: int, payload: bytes = b"", flags: int = 0) -> bytes:
    """Packs the 12-byte binary header and appends the payload."""
    ver_flags = ((VERSION & 0x0F) << 4) | (flags & 0x0F)
    header = struct.pack(
        HEADER_FORMAT,
        PROTOCOL_ID,
        ver_flags,
        msg_type,
        seq_num,
        peer_id,
        len(payload)
    )
    return header + payload

def unpack_packet(data: bytes) -> dict:
    """Unpacks a raw UDP datagram into header fields and payload."""
    if len(data) < HEADER_SIZE:
        raise ValueError(f"Packet too short: {len(data)} bytes")
    proto_id, ver_flags, msg_type, seq_num, peer_id, payload_len = struct.unpack(
        HEADER_FORMAT, data[:HEADER_SIZE]
    )
    if proto_id != PROTOCOL_ID:
        raise ValueError(f"Invalid Protocol_ID: {proto_id}")
    
    version = (ver_flags >> 4) & 0x0F
    flags = ver_flags & 0x0F
    payload = data[HEADER_SIZE:HEADER_SIZE + payload_len]
    
    return {
        "msg_type": msg_type,
        "msg_name": MSG_NAMES.get(msg_type, "UNKNOWN"),
        "seq_num": seq_num,
        "peer_id": peer_id,
        "payload_len": payload_len,
        "payload": payload,
    }

def generate_synthetic_map(seed: int = 42) -> dict:
    """Generates 256 deterministic pseudo-random chunks and their SHA-256 hashes."""
    rng = random.Random(seed)
    chunks = {}
    hashes = {}
    for chunk_id in range(TOTAL_CHUNKS):
        data = bytes(rng.getrandbits(8) for _ in range(CHUNK_SIZE))
        chunks[chunk_id] = data
        hashes[chunk_id] = hashlib.sha256(data).hexdigest()
    return {"chunks": chunks, "hashes": hashes}

class PacketLogger:
    """Logs all sent/received packets with timestamps and metadata to a CSV file."""
    def __init__(self, node_name: str, log_dir: str = "logs"):
        os.makedirs(log_dir, exist_ok=True)
        self.filepath = os.path.join(log_dir, f"{node_name}_packets.csv")
        self.file = open(self.filepath, mode="w", newline="", encoding="utf-8")
        self.writer = csv.writer(self.file)
        self.writer.writerow([
            "timestamp_ms", "direction", "msg_type", "seq_num",
            "peer_id", "payload_len", "remote_ip", "remote_port"
        ])

    def log(self, direction: str, msg_type: int, seq_num: int, peer_id: int, payload_len: int, addr: tuple):
        ts_ms = f"{time.time() * 1000:.3f}"
        msg_name = MSG_NAMES.get(msg_type, str(msg_type))
        self.writer.writerow([ts_ms, direction, msg_name, seq_num, peer_id, payload_len, addr[0], addr[1]])
        self.file.flush()

    def close(self):
        self.file.close()