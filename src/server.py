"""
P2P-CASP Central Server:
  1. Bootstrap tracker (peer registry + push PEER_LIST updates on join)
  2. Rate-limited seeder (token bucket pacing both data and control packets)
  3. State authority (validates MAP_COMPLETE SHA-256 digests)
  4. Reproducible CSV packet logger (sent/received timestamps + metadata)
"""

from __future__ import annotations

import argparse
import csv
import socket
import time
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from typing import Deque, Dict, Set, Tuple

from protocol import (
    CHUNK_SIZE,
    SERVER_PEER_ID,
    SERVER_THROTTLE_BPS,
    TOTAL_CHUNKS,
    MsgType,
    Packet,
    PacketFlags,
    ProtocolError,
    compute_full_map_digest,
    decode_chunk_req,
    decode_heartbeat,
    encode_bitmap,
    encode_chunk_data,
    encode_heartbeat,
    encode_peer_list,
    generate_synthetic_chunk,
    pack_packet,
    unpack_packet,
)

Addr = Tuple[str, int]
IP_UDP_OVERHEAD_BYTES = 28  # 20 B IPv4 + 8 B UDP


@dataclass
class PeerEntry:
    peer_id: int
    ip: str
    port: int
    last_seen: float
    last_choke_sent: float = 0.0
    completed: bool = False


class TokenBucket:
    """Rate limiter that drips bytes at rate_bps up to a small burst capacity."""

    def __init__(self, rate_bps: int, max_burst_bytes: int = 250) -> None:
        self.rate_bytes_per_sec = rate_bps / 8.0
        self.capacity = float(max_burst_bytes)
        self.tokens = float(max_burst_bytes) * 0.5  # Start half-full to avoid an initial burst spike
        self.last_refill = time.monotonic()

    def _refill(self) -> None:
        now = time.monotonic()
        elapsed = now - self.last_refill
        if elapsed > 0:
            self.tokens = min(
                self.capacity, self.tokens + elapsed * self.rate_bytes_per_sec
            )
            self.last_refill = now

    def try_consume(self, num_bytes: int) -> bool:
        self._refill()
        if self.tokens >= num_bytes:
            self.tokens -= num_bytes
            return True
        return False

    def wait_consume(self, num_bytes: int) -> None:
        """Pace control packets too, without dropping registration or validation."""
        if num_bytes > self.capacity or self.rate_bytes_per_sec <= 0:
            raise ValueError("Packet or rate outside token bucket limits")
        while not self.try_consume(num_bytes):
            time.sleep((num_bytes - self.tokens) / self.rate_bytes_per_sec)


class PacketCSVLogger:
    """Logs every sent/received UDP packet for metrics & reproducibility."""

    FIELDS = [
        "timestamp_s",
        "direction",
        "local_id",
        "remote_ip",
        "remote_port",
        "msg_type",
        "seq_num",
        "packet_peer_id",
        "flags",
        "wire_bytes",
        "note",
    ]

    def __init__(self, filepath: str, local_id: int) -> None:
        path = Path(filepath)
        path.parent.mkdir(parents=True, exist_ok=True)
        self._file = path.open("w", newline="", encoding="utf-8", buffering=1)  # Flush each row so kills keep logs
        self._writer = csv.writer(self._file)
        self._writer.writerow(self.FIELDS)
        self._local_id = local_id
        self._t0 = time.monotonic()

    def log(
        self,
        direction: str,
        addr: Addr,
        msg_type: str,
        seq_num: int,
        packet_peer_id: int,
        flags: int,
        wire_bytes: int,
        note: str = "",
    ) -> None:
        ts = round(time.monotonic() - self._t0, 6)
        self._writer.writerow(
            [
                ts,
                direction,
                self._local_id,
                addr[0],
                addr[1],
                msg_type,
                seq_num,
                packet_peer_id,
                flags,
                wire_bytes,
                note,
            ]
        )

    def close(self) -> None:
        self._file.flush()
        self._file.close()


class CASPServer:
    def __init__(
        self,
        host: str = "127.0.0.1",
        port: int = 5000,
        seed: int = 42,
        throttle_bps: int = SERVER_THROTTLE_BPS,
        expected_clients: int = 4,
        peer_timeout_s: float = 5.0,
        include_ip_overhead: bool = True,
        max_queue_size: int = 12,
        log_file: str = "logs/server_packets.csv",
    ) -> None:
        self.host = host
        self.port = port
        self.seed = seed
        self.throttle_bps = throttle_bps
        self.expected_clients = expected_clients
        self.peer_timeout_s = peer_timeout_s
        self.include_ip_overhead = include_ip_overhead
        self.max_queue_size = max_queue_size

        # Pre-generate all 256 deterministic chunks and authoritative map digest
        self.chunks: Dict[int, bytes] = {
            cid: generate_synthetic_chunk(cid, seed=seed)
            for cid in range(TOTAL_CHUNKS)
        }
        self.expected_digest: bytes = compute_full_map_digest(self.chunks)
        self.full_bitmap_payload, self.full_bitmap_flags = encode_bitmap(
            range(TOTAL_CHUNKS)
        )

        # Peer registry & paced chunk send queue
        self.peers_by_id: Dict[int, PeerEntry] = {}
        self.peer_id_by_addr: Dict[Addr, int] = {}
        self.next_peer_id: int = 1
        self.completed_peers: Set[int] = set()
        self.send_queue: Deque[Tuple[Addr, int]] = deque()
        self.queued_keys: Set[Tuple[Addr, int]] = set()

        # Networking, rate limiter, metrics
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.bind((self.host, self.port))
        self.sock.settimeout(0.01)  # 10 ms tick to drain paced send_queue smoothly

        # Reserve 10% for token bursts and delivery jitter in one-second captures.
        self.bucket = TokenBucket(rate_bps=max(1, throttle_bps * 9 // 10))
        self.logger = PacketCSVLogger(log_file, local_id=SERVER_PEER_ID)
        self.seq_num: int = 0

        self.first_send_time: float | None = None
        self.last_send_time: float | None = None
        self.total_wire_bytes_sent: int = 0
        self.total_packets_sent: int = 0
        self.chunks_served: int = 0
        self.choked_requests: int = 0

    def _next_seq(self) -> int:
        self.seq_num += 1
        return self.seq_num

    def _send_packet(
        self,
        addr: Addr,
        msg_type: MsgType,
        payload: bytes = b"",
        flags: PacketFlags = PacketFlags.NONE,
        note: str = "",
        enforce_throttle: bool = False,
    ) -> bool:
        seq = self._next_seq()
        wire = pack_packet(
            msg_type=msg_type,
            seq_num=seq,
            peer_id=SERVER_PEER_ID,
            payload=payload,
            flags=flags,
        )
        # Bill IPv4+UDP headers alongside KMAP bytes so rolling wire rate stays <= 50 kbps
        billed_bytes = len(wire) + (
            IP_UDP_OVERHEAD_BYTES if self.include_ip_overhead else 0
        )

        # Data packets wait in the FIFO queue; control packets sleep for tokens instead of dropping
        if enforce_throttle:
            if not self.bucket.try_consume(billed_bytes):
                return False
        else:
            self.bucket.wait_consume(billed_bytes)

        self.sock.sendto(wire, addr)
        now = time.monotonic()
        if self.first_send_time is None:
            self.first_send_time = now
        self.last_send_time = now
        self.total_wire_bytes_sent += len(wire)
        self.total_packets_sent += 1

        self.logger.log(
            direction="TX",
            addr=addr,
            msg_type=msg_type.name,
            seq_num=seq,
            packet_peer_id=SERVER_PEER_ID,
            flags=int(flags),
            wire_bytes=len(wire),
            note=note,
        )
        return True

    def _drain_send_queue(self) -> None:
        """Transmit queued CHUNK_DATA packets strictly within the 50 kbps budget."""
        while self.send_queue:
            addr, chunk_id = self.send_queue[0]
            payload = encode_chunk_data(chunk_id, self.chunks[chunk_id])
            if self._send_packet(
                addr,
                MsgType.CHUNK_DATA,
                payload=payload,
                note=f"chunk={chunk_id}",
                enforce_throttle=True,
            ):
                self.send_queue.popleft()
                self.queued_keys.discard((addr, chunk_id))
                self.chunks_served += 1
            else:
                break

    def _active_peer_tuples(self) -> list[Tuple[int, str, int]]:
        return [(p.peer_id, p.ip, p.port) for p in self.peers_by_id.values()]

    def _broadcast_peer_list(self) -> None:
        peers = self._active_peer_tuples()
        for entry in self.peers_by_id.values():
            payload = encode_peer_list(entry.peer_id, peers)
            self._send_packet(
                (entry.ip, entry.port),
                MsgType.PEER_LIST,
                payload=payload,
                note=f"peers={len(peers)}",
            )

    def _prune_stale_peers(self) -> None:
        """Drop incomplete peers silent longer than peer_timeout_s (completed peers stay)."""
        now = time.monotonic()
        stale_ids = [
            pid
            for pid, p in self.peers_by_id.items()
            if not p.completed and (now - p.last_seen) > self.peer_timeout_s
        ]
        for pid in stale_ids:
            entry = self.peers_by_id.pop(pid)
            self.peer_id_by_addr.pop((entry.ip, entry.port), None)
            print(f"[SERVER] Pruned inactive peer {pid} ({entry.ip}:{entry.port})")

    def _handle_register(self, addr: Addr) -> None:
        now = time.monotonic()
        if addr in self.peer_id_by_addr:
            pid = self.peer_id_by_addr[addr]
            self.peers_by_id[pid].last_seen = now
            is_new = False
        else:
            pid = self.next_peer_id
            self.next_peer_id += 1
            self.peers_by_id[pid] = PeerEntry(
                peer_id=pid, ip=addr[0], port=addr[1], last_seen=now
            )
            self.peer_id_by_addr[addr] = pid
            is_new = True
            print(f"[SERVER] Registered Peer {pid} at {addr[0]}:{addr[1]}")

        if is_new:
            self._broadcast_peer_list()
        else:
            payload = encode_peer_list(pid, self._active_peer_tuples())
            self._send_packet(
                addr, MsgType.PEER_LIST, payload=payload, note="re-register"
            )

        self._send_packet(
            addr,
            MsgType.CHUNK_BITMAP,
            payload=self.full_bitmap_payload,
            flags=self.full_bitmap_flags,
            note="server_full_bitmap",
        )

    def _handle_heartbeat(self, pkt: Packet, addr: Addr) -> None:
        ts_us = decode_heartbeat(pkt.payload)
        self._send_packet(
            addr,
            MsgType.HEARTBEAT_ACK,
            payload=encode_heartbeat(ts_us),
            note=f"echo_ts={ts_us}",
        )

    def _handle_chunk_req(self, pkt: Packet, addr: Addr) -> None:
        chunk_id = decode_chunk_req(pkt.payload)
        if chunk_id not in self.chunks:
            return

        # Skip duplicate requests already waiting in the FIFO queue
        key = (addr, chunk_id)
        if key in self.queued_keys:
            return

        if len(self.send_queue) < self.max_queue_size:
            self.send_queue.append(key)
            self.queued_keys.add(key)
            self._drain_send_queue()
        else:
            # Queue full: drop request and rate-limit CHOKED notices to once per 0.4 s per peer
            self.choked_requests += 1
            entry = self.peers_by_id.get(pkt.peer_id)
            now = time.monotonic()
            if entry and (now - entry.last_choke_sent) >= 0.4:
                entry.last_choke_sent = now
                self._send_packet(
                    addr,
                    MsgType.CHUNK_BITMAP,
                    payload=self.full_bitmap_payload,
                    flags=self.full_bitmap_flags | PacketFlags.CHOKED,
                    note=f"choked_on_chunk={chunk_id}",
                )

    def _handle_map_complete(self, pkt: Packet, addr: Addr) -> None:
        valid = pkt.payload == self.expected_digest
        ack_payload = b"\x01" if valid else b"\x00"
        self._send_packet(
            addr,
            MsgType.MAP_COMPLETE_ACK,
            payload=ack_payload,
            note=f"valid={valid}",
        )
        if valid:
            self.completed_peers.add(pkt.peer_id)
            if pkt.peer_id in self.peers_by_id:
                self.peers_by_id[pkt.peer_id].completed = True
            print(
                f"[SERVER] Peer {pkt.peer_id} VALIDATED MAP_COMPLETE "
                f"({len(self.completed_peers)}/{self.expected_clients})"
            )
        else:
            print(f"[SERVER] Peer {pkt.peer_id} FAILED digest validation!")

    def _dispatch(self, pkt: Packet, addr: Addr) -> None:
        if pkt.peer_id in self.peers_by_id:
            self.peers_by_id[pkt.peer_id].last_seen = time.monotonic()

        if pkt.msg_type == MsgType.PEER_REGISTER:
            self._handle_register(addr)
        elif pkt.msg_type == MsgType.PEER_HEARTBEAT:
            self._handle_heartbeat(pkt, addr)
        elif pkt.msg_type == MsgType.CHUNK_REQ:
            self._handle_chunk_req(pkt, addr)
        elif pkt.msg_type == MsgType.MAP_COMPLETE:
            self._handle_map_complete(pkt, addr)
        elif pkt.msg_type == MsgType.CHUNK_BITMAP:
            pass

    def print_summary(self) -> None:
        duration = 0.0
        if self.first_send_time is not None and self.last_send_time is not None:
            duration = max(self.last_send_time - self.first_send_time, 1e-6)
        app_kbps = (
            (self.total_wire_bytes_sent * 8.0 / 1000.0) / duration if duration else 0.0
        )
        ip_bytes = (
            self.total_wire_bytes_sent + self.total_packets_sent * IP_UDP_OVERHEAD_BYTES
        )
        ip_kbps = (ip_bytes * 8.0 / 1000.0) / duration if duration else 0.0

        print("\n--- Server Session Summary ---")
        print(f"Peers completed   : {len(self.completed_peers)}/{self.expected_clients}")
        print(f"Chunks served     : {self.chunks_served}")
        print(f"Choked requests   : {self.choked_requests}")
        print(f"Active TX window  : {duration:.3f} s")
        print(
            f"Avg Outbound (App): {app_kbps:.2f} kbps "
            f"(limit: {self.throttle_bps/1000:.1f} kbps)"
        )
        print(f"Avg Outbound (IP) : {ip_kbps:.2f} kbps")

    def serve_forever(self) -> None:
        print(
            f"[SERVER] P2P-CASP listening on {self.host}:{self.port} "
            f"| seed={self.seed} | chunks={TOTAL_CHUNKS}x{CHUNK_SIZE}B "
            f"| throttle={self.throttle_bps/1000:.1f} kbps"
        )
        last_prune = time.monotonic()
        try:
            while True:
                self._drain_send_queue()
                try:
                    data, addr = self.sock.recvfrom(4096)
                except socket.timeout:
                    if time.monotonic() - last_prune >= 1.0:
                        self._prune_stale_peers()
                        last_prune = time.monotonic()
                    continue
                except ConnectionResetError:
                    # Windows raises this on UDP when a peer's port is closed (ICMP Port Unreachable)
                    continue

                try:
                    pkt = unpack_packet(data)
                except ProtocolError as exc:
                    self.logger.log(
                        direction="RX_ERR",
                        addr=addr,
                        msg_type="INVALID",
                        seq_num=0,
                        packet_peer_id=0,
                        flags=0,
                        wire_bytes=len(data),
                        note=str(exc),
                    )
                    continue

                self.logger.log(
                    direction="RX",
                    addr=addr,
                    msg_type=pkt.msg_type.name,
                    seq_num=pkt.seq_num,
                    packet_peer_id=pkt.peer_id,
                    flags=int(pkt.flags),
                    wire_bytes=len(data),
                )
                try:
                    self._dispatch(pkt, addr)
                except ProtocolError as exc:
                    print(f"[SERVER] Invalid payload from {addr}: {exc}")
                self._drain_send_queue()
        except KeyboardInterrupt:
            print("\n[SERVER] Shutting down...")
        finally:
            self.print_summary()
            self.logger.close()
            self.sock.close()


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="P2P-CASP Bootstrap & Seeder Server")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=5000)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--throttle-bps", type=int, default=SERVER_THROTTLE_BPS)
    parser.add_argument("--expected-clients", type=int, default=4)
    parser.add_argument("--log-file", default="logs/server_packets.csv")
    return parser.parse_args()


if __name__ == "__main__":
    args = parse_args()
    server = CASPServer(
        host=args.host,
        port=args.port,
        seed=args.seed,
        throttle_bps=args.throttle_bps,
        expected_clients=args.expected_clients,
        log_file=args.log_file,
    )
    server.serve_forever()
