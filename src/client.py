"""
P2P-CASP UDP Client:
  - PeerSelector: tracks RTT (EWMA), timeout rate, bitmaps, and choke state.
  - ChunkManager: stores out-of-order chunks, checks digests, drops duplicates, expires TTLs.
  - CASPClient:   UDP event loop, bootstrapping, P2P-first pull scheduler, seeding, and CSV logs.
"""

from __future__ import annotations

import argparse
import csv
import random
import socket
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

from protocol import (
    CHUNK_TTL_MS,
    SERVER_PEER_ID,
    TOTAL_CHUNKS,
    MsgType,
    Packet,
    PacketFlags,
    ProtocolError,
    chunk_digest,
    compute_full_map_digest,
    decode_bitmap,
    decode_chunk_data,
    decode_chunk_req,
    decode_heartbeat,
    decode_peer_list,
    encode_bitmap,
    encode_chunk_data,
    encode_chunk_req,
    encode_heartbeat,
    now_us,
    pack_packet,
    unpack_packet,
)
from server import PacketCSVLogger

Addr = Tuple[str, int]


# ---------------------------------------------------------------------------
# Dynamic Peer Selection (RTT, Loss Rate, Bitmaps, and Choke State)
# ---------------------------------------------------------------------------
@dataclass
class PeerStats:
    peer_id: int
    addr: Addr
    chunks: Set[int] = field(default_factory=set)
    rtt_samples_ms: List[float] = field(default_factory=list)
    ewma_rtt_ms: float = 50.0  # Conservative default until first heartbeat returns
    requests_sent: int = 0
    timeouts: int = 0
    choked_until: float = 0.0
    last_seen: float = field(default_factory=time.monotonic)

    @property
    def loss_rate(self) -> float:
        if self.requests_sent == 0:
            return 0.0
        return self.timeouts / self.requests_sent

    @property
    def mean_rtt_ms(self) -> float:
        if not self.rtt_samples_ms:
            return self.ewma_rtt_ms
        return sum(self.rtt_samples_ms) / len(self.rtt_samples_ms)


class PeerSelector:
    """Tracks peer health (RTT, loss, bitmaps, choke state) and routes P2P-first."""

    def __init__(
        self, server_addr: Addr, alpha: float = 0.25, peer_stale_s: float = 1.5
    ) -> None:
        self.alpha = alpha
        self.peer_stale_s = peer_stale_s
        self.peers: Dict[int, PeerStats] = {
            SERVER_PEER_ID: PeerStats(
                peer_id=SERVER_PEER_ID,
                addr=server_addr,
                chunks=set(range(TOTAL_CHUNKS)),
            )
        }

    def upsert_peer(self, peer_id: int, addr: Addr) -> bool:
        """Register or update a peer. Returns True if this peer is newly discovered."""
        if peer_id not in self.peers:
            self.peers[peer_id] = PeerStats(peer_id=peer_id, addr=addr)
            return True
        self.peers[peer_id].addr = addr
        self.peers[peer_id].last_seen = time.monotonic()
        return False

    def update_bitmap(
        self, peer_id: int, addr: Addr, chunks: Set[int], choked: bool
    ) -> None:
        self.upsert_peer(peer_id, addr)
        st = self.peers[peer_id]
        st.chunks = chunks
        st.last_seen = time.monotonic()
        if choked:
            st.choked_until = time.monotonic() + 0.3  # Pause requests to this source for 300 ms

    def record_rtt(self, peer_id: int, rtt_ms: float) -> None:
        st = self.peers.get(peer_id)
        if not st:
            return
        st.last_seen = time.monotonic()
        st.rtt_samples_ms.append(rtt_ms)
        if len(st.rtt_samples_ms) == 1:
            st.ewma_rtt_ms = rtt_ms
        else:
            st.ewma_rtt_ms = (1 - self.alpha) * st.ewma_rtt_ms + self.alpha * rtt_ms

    def record_request(self, peer_id: int) -> None:
        if peer_id in self.peers:
            self.peers[peer_id].requests_sent += 1

    def record_timeout(self, peer_id: int) -> None:
        if peer_id in self.peers:
            self.peers[peer_id].timeouts += 1

    def can_request_server(self) -> bool:
        srv = self.peers[SERVER_PEER_ID]
        return time.monotonic() >= srv.choked_until

    def active_p2p_peer_count(self) -> int:
        now = time.monotonic()
        return sum(
            1
            for pid, st in self.peers.items()
            if pid != SERVER_PEER_ID and (now - st.last_seen) <= self.peer_stale_s
        )

    def select_p2p_peer(
        self, chunk_id: int, exclude_peer_id: Optional[int] = None
    ) -> Optional[PeerStats]:
        """Return the best live P2P peer holding chunk_id (lowest RTT & loss)."""
        now = time.monotonic()
        candidates: List[PeerStats] = []
        for pid, st in self.peers.items():
            if pid == SERVER_PEER_ID or pid == exclude_peer_id:
                continue
            if chunk_id not in st.chunks or now < st.choked_until:
                continue
            if (now - st.last_seen) <= self.peer_stale_s:
                candidates.append(st)

        if not candidates:
            return None
        # Lower score wins: RTT scaled up sharply as timeouts/requests grows
        return min(
            candidates,
            key=lambda s: s.ewma_rtt_ms * (1.0 + 5.0 * s.loss_rate),
        )


# ---------------------------------------------------------------------------
# Chunk Assembly, Hash Verification, Duplicate Suppression & 500 ms TTL
# ---------------------------------------------------------------------------
@dataclass
class InFlightRequest:
    chunk_id: int
    target_peer_id: int
    sent_at: float


class ChunkManager:
    """Manages out-of-order chunk assembly, integrity verification, dupes, and TTL."""

    def __init__(self, seed: int) -> None:
        self.received: Dict[int, bytes] = {}
        self.in_flight: Dict[int, InFlightRequest] = {}
        self.missing_order: List[int] = list(range(TOTAL_CHUNKS))
        random.Random(seed).shuffle(self.missing_order)

        self.duplicate_chunk_count: int = 0
        self.corrupt_chunk_count: int = 0
        self.chunks_from_server: int = 0
        self.chunks_from_peers: int = 0
        self.chunks_by_sender: Dict[int, int] = {}
        self.last_failed_peer: Dict[int, int] = {}

    def is_complete(self) -> bool:
        return len(self.received) == TOTAL_CHUNKS

    def pending_missing_chunks(self) -> List[int]:
        return [
            cid
            for cid in self.missing_order
            if cid not in self.received and cid not in self.in_flight
        ]

    def mark_in_flight(self, chunk_id: int, peer_id: int) -> None:
        self.in_flight[chunk_id] = InFlightRequest(
            chunk_id=chunk_id, target_peer_id=peer_id, sent_at=time.monotonic()
        )

    def expire_timed_out(self, ttl_ms: int = CHUNK_TTL_MS) -> List[InFlightRequest]:
        now = time.monotonic()
        ttl_s = ttl_ms / 1000.0
        expired: List[InFlightRequest] = []
        for cid, req in list(self.in_flight.items()):
            if (now - req.sent_at) >= ttl_s:
                expired.append(self.in_flight.pop(cid))
                self.last_failed_peer[cid] = req.target_peer_id
        return expired

    def on_chunk_received(
        self, chunk_id: int, digest: bytes, data: bytes, sender_id: int
    ) -> bool:
        """Returns True if chunk is valid and newly stored; False if duplicate/corrupt."""
        if chunk_digest(data) != digest:
            self.corrupt_chunk_count += 1
            return False

        self.in_flight.pop(chunk_id, None)
        self.last_failed_peer.pop(chunk_id, None)

        if chunk_id in self.received:
            self.duplicate_chunk_count += 1
            return False

        self.received[chunk_id] = data
        self.chunks_by_sender[sender_id] = self.chunks_by_sender.get(sender_id, 0) + 1
        if sender_id == SERVER_PEER_ID:
            self.chunks_from_server += 1
        else:
            self.chunks_from_peers += 1
        return True

    def map_digest(self) -> bytes:
        return compute_full_map_digest(self.received)


# ---------------------------------------------------------------------------
# UDP Client Engine & Packet Logger
# ---------------------------------------------------------------------------
class CASPClient:
    def __init__(
        self,
        server_host: str = "127.0.0.1",
        server_port: int = 5000,
        bind_host: str = "127.0.0.1",
        bind_port: int = 0,
        seed: int = 42,
        swarm_size: int = 4,
        max_in_flight: int = 8,
        max_server_in_flight: int = 2,
        heartbeat_interval_s: float = 0.40,
        bitmap_interval_s: float = 0.12,
        linger_s: float = 2.0,
        log_file: str = "logs/client_packets.csv",
        metrics_file: Optional[str] = None,
    ) -> None:
        self.server_addr: Addr = (server_host, server_port)
        self.seed = seed
        self.swarm_size = max(1, swarm_size)
        self.max_in_flight = max_in_flight
        self.max_server_in_flight = max_server_in_flight
        self.heartbeat_interval_s = heartbeat_interval_s
        self.bitmap_interval_s = bitmap_interval_s
        self.linger_s = linger_s
        self.metrics_file = metrics_file

        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind((bind_host, bind_port))
        self.sock.settimeout(0.01)  # Wake up every 10 ms so heartbeats, bitmaps, and TTLs run on time
        self.local_addr: Addr = self.sock.getsockname()

        self.peer_id: int = 0
        self.seq_num: int = 0
        self.selector = PeerSelector(server_addr=self.server_addr)
        # Offset the shuffle seed by local port so peers ask for chunks in different orders
        self.chunks = ChunkManager(seed=seed + self.local_addr[1])
        self.logger = PacketCSVLogger(log_file, local_id=self.local_addr[1])

        self.start_time = time.monotonic()
        self.completion_time_ms: Optional[float] = None
        self.validated: bool = False
        self.validated_at: Optional[float] = None
        self.bitmap_dirty: bool = False

        self.signaling_bytes: int = 0
        self.chunk_data_bytes: int = 0

    def _next_seq(self) -> int:
        self.seq_num += 1
        return self.seq_num

    def _send(
        self,
        addr: Addr,
        msg_type: MsgType,
        payload: bytes = b"",
        flags: PacketFlags = PacketFlags.NONE,
        note: str = "",
    ) -> None:
        seq = self._next_seq()
        wire = pack_packet(
            msg_type=msg_type,
            seq_num=seq,
            peer_id=self.peer_id,
            payload=payload,
            flags=flags,
        )
        try:
            self.sock.sendto(wire, addr)
        except OSError:
            return

        if msg_type in (
            MsgType.PEER_HEARTBEAT,
            MsgType.HEARTBEAT_ACK,
            MsgType.CHUNK_BITMAP,
        ):
            # Signaling counts both TX and RX control bytes (compared against 8,192 B map data)
            self.signaling_bytes += len(wire)

        self.logger.log(
            direction="TX",
            addr=addr,
            msg_type=msg_type.name,
            seq_num=seq,
            packet_peer_id=self.peer_id,
            flags=int(flags),
            wire_bytes=len(wire),
            note=note,
        )

    def _broadcast_bitmap(self) -> None:
        if not self.peer_id or not self.chunks.received:
            return
        payload, flags = encode_bitmap(self.chunks.received.keys())
        for pid, st in self.selector.peers.items():
            if pid != SERVER_PEER_ID:
                self._send(
                    st.addr,
                    MsgType.CHUNK_BITMAP,
                    payload=payload,
                    flags=flags,
                    note=f"owned={len(self.chunks.received)}",
                )
        self.bitmap_dirty = False

    def _send_heartbeats(self) -> None:
        if not self.peer_id:
            return
        hb_payload = encode_heartbeat()
        for st in self.selector.peers.values():
            self._send(st.addr, MsgType.PEER_HEARTBEAT, payload=hb_payload)

    def _handle_packet(self, pkt: Packet, addr: Addr) -> None:
        if pkt.msg_type == MsgType.PEER_LIST:
            assigned_id, peer_list = decode_peer_list(pkt.payload)
            if self.peer_id == 0:
                self.peer_id = assigned_id
                print(
                    f"[CLIENT {self.peer_id}] Registered on {self.local_addr} "
                    f"| known peers: {len(peer_list)}",
                    flush=True,
                )
            for pid, ip, port in peer_list:
                if pid != self.peer_id:
                    is_new = self.selector.upsert_peer(pid, (ip, port))
                    # Probe newly discovered peers immediately for fast RTT convergence
                    if is_new and self.peer_id != 0:
                        self._send((ip, port), MsgType.PEER_HEARTBEAT, payload=encode_heartbeat())

        elif pkt.msg_type == MsgType.PEER_HEARTBEAT:
            ts_us = decode_heartbeat(pkt.payload)
            self._send(addr, MsgType.HEARTBEAT_ACK, payload=encode_heartbeat(ts_us))

        elif pkt.msg_type == MsgType.HEARTBEAT_ACK:
            # Sender echoes its own monotonic timestamp, so RTT needs no clock sync
            sent_ts_us = decode_heartbeat(pkt.payload)
            rtt_ms = max((now_us() - sent_ts_us) / 1000.0, 0.01)
            self.selector.record_rtt(pkt.peer_id, rtt_ms)

        elif pkt.msg_type == MsgType.CHUNK_BITMAP:
            peer_chunks = decode_bitmap(pkt.payload, pkt.flags)
            choked = bool(pkt.flags & PacketFlags.CHOKED)
            self.selector.update_bitmap(pkt.peer_id, addr, peer_chunks, choked=choked)

        elif pkt.msg_type == MsgType.CHUNK_REQ:
            cid = decode_chunk_req(pkt.payload)
            if cid in self.chunks.received:
                data_payload = encode_chunk_data(cid, self.chunks.received[cid])
                self._send(
                    addr, MsgType.CHUNK_DATA, payload=data_payload, note=f"seed={cid}"
                )

        elif pkt.msg_type == MsgType.CHUNK_DATA:
            cid, digest, data = decode_chunk_data(pkt.payload)
            self.chunk_data_bytes += len(data)
            is_new = self.chunks.on_chunk_received(cid, digest, data, pkt.peer_id)
            if is_new:
                self.bitmap_dirty = True
                count = len(self.chunks.received)
                if count == 1:
                    self._broadcast_bitmap()  # Advertise right away so peers can start pulling P2P
                elif count in (64, 128, 192):
                    elapsed = (time.monotonic() - self.start_time) * 1000.0
                    print(
                        f"[CLIENT {self.peer_id}] Progress {count}/{TOTAL_CHUNKS} "
                        f"({elapsed:.0f} ms | peers={self.chunks.chunks_from_peers}, "
                        f"srv={self.chunks.chunks_from_server})",
                        flush=True,
                    )
                if self.chunks.is_complete() and self.completion_time_ms is None:
                    self.completion_time_ms = (time.monotonic() - self.start_time) * 1000.0
                    print(
                        f"[CLIENT {self.peer_id}] 100% map assembled in "
                        f"{self.completion_time_ms:.1f} ms! Sending MAP_COMPLETE...",
                        flush=True,
                    )
                    self._broadcast_bitmap()

        elif pkt.msg_type == MsgType.MAP_COMPLETE_ACK:
            if pkt.payload == b"\x01" and not self.validated:
                self.validated = True
                self.validated_at = time.monotonic()
                print(
                    f"[CLIENT {self.peer_id}] Server VALIDATED map! "
                    f"Lingering {self.linger_s:.1f}s to seed peers...",
                    flush=True,
                )

    def _issue_chunk_req(self, cid: int, target: PeerStats) -> None:
        is_retry = cid in self.chunks.last_failed_peer
        flags = PacketFlags.RETRANSMIT if is_retry else PacketFlags.NONE
        self._send(
            target.addr,
            MsgType.CHUNK_REQ,
            payload=encode_chunk_req(cid),
            flags=flags,
            note=f"chunk={cid}->peer={target.peer_id}",
        )
        self.selector.record_request(target.peer_id)
        self.chunks.mark_in_flight(cid, target.peer_id)

    def _request_missing_chunks(self) -> None:
        if not self.peer_id or self.chunks.is_complete():
            return

        for expired in self.chunks.expire_timed_out():
            self.selector.record_timeout(expired.target_peer_id)
            failed = self.selector.peers.get(expired.target_peer_id)
            if failed and failed.peer_id != SERVER_PEER_ID:
                # Invalidate only the missed chunk until a newer advertisement arrives.
                failed.chunks.discard(expired.chunk_id)
                print(f"[CLIENT {self.peer_id}] Timeout chunk={expired.chunk_id} "
                      f"peer={failed.peer_id} bitmap entry cleared", flush=True)

        if len(self.chunks.in_flight) >= self.max_in_flight:
            return

        pending = self.chunks.pending_missing_chunks()
        if not pending:
            return

        # Pass 1: Prioritize chunks already available on fast P2P peers
        server_only: List[int] = []
        for cid in pending:
            if len(self.chunks.in_flight) >= self.max_in_flight:
                return
            exclude = self.chunks.last_failed_peer.get(cid)
            peer = self.selector.select_p2p_peer(cid, exclude_peer_id=exclude)
            if peer is not None:
                self._issue_chunk_req(cid, peer)
            else:
                server_only.append(cid)

        # Pass 2: Pull unseeded chunks from server using swarm-striped priority
        # Each client prefers its own (cid % swarm_size) stripe first so clients
        # avoid overlapping server requests, then seamlessly covers dead peers.
        if not server_only or not self.selector.can_request_server():
            return

        my_stripe = (self.peer_id - 1) % self.swarm_size
        server_only.sort(key=lambda cid: (cid - my_stripe) % self.swarm_size)

        srv_in_flight = sum(
            1
            for req in self.chunks.in_flight.values()
            if req.target_peer_id == SERVER_PEER_ID
        )
        srv_stats = self.selector.peers[SERVER_PEER_ID]
        for cid in server_only:
            if (
                len(self.chunks.in_flight) >= self.max_in_flight
                or srv_in_flight >= self.max_server_in_flight
            ):
                break
            self._issue_chunk_req(cid, srv_stats)
            srv_in_flight += 1

    def _write_metrics_csv(
        self, p2p_ratio: float, overhead_ratio: float, avg_peer_rtt: float
    ) -> None:
        if not self.metrics_file:
            return
        path = Path(self.metrics_file)
        path.parent.mkdir(parents=True, exist_ok=True)
        write_header = not path.exists()
        with path.open("a", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            if write_header:
                writer.writerow(
                    [
                        "seed",
                        "peer_id",
                        "completed",
                        "validated",
                        "completion_time_ms",
                        "p2p_transfer_ratio",
                        "chunks_from_peers",
                        "chunks_from_server",
                        "duplicate_chunk_count",
                        "corrupt_chunk_count",
                        "signaling_bytes",
                        "chunk_data_bytes",
                        "signaling_overhead_ratio",
                        "mean_rtt_ms",
                        "chunks_by_sender",
                    ]
                )
            sender_breakdown = ";".join(
                f"{pid}:{cnt}" for pid, cnt in sorted(self.chunks.chunks_by_sender.items())
            )
            writer.writerow(
                [
                    self.seed,
                    self.peer_id,
                    int(self.chunks.is_complete()),
                    int(self.validated),
                    round(self.completion_time_ms or -1.0, 2),
                    round(p2p_ratio, 4),
                    self.chunks.chunks_from_peers,
                    self.chunks.chunks_from_server,
                    self.chunks.duplicate_chunk_count,
                    self.chunks.corrupt_chunk_count,
                    self.signaling_bytes,
                    self.chunk_data_bytes,
                    round(overhead_ratio, 4),
                    round(avg_peer_rtt, 3),
                    sender_breakdown,
                ]
            )

    def print_metrics(self) -> None:
        total = self.chunks.chunks_from_server + self.chunks.chunks_from_peers
        p2p_ratio = (self.chunks.chunks_from_peers / total) if total else 0.0
        overhead_ratio = (
            self.signaling_bytes / self.chunk_data_bytes
            if self.chunk_data_bytes
            else 0.0
        )
        peer_rtts = [
            st.mean_rtt_ms
            for pid, st in self.selector.peers.items()
            if pid != SERVER_PEER_ID and st.rtt_samples_ms
        ]
        avg_peer_rtt = (sum(peer_rtts) / len(peer_rtts)) if peer_rtts else -1.0

        self._write_metrics_csv(p2p_ratio, overhead_ratio, avg_peer_rtt)

        print(f"\n--- Client {self.peer_id} Metrics ---", flush=True)
        print(f"completion_time_ms   : {self.completion_time_ms or -1:.2f}")
        print(
            f"p2p_transfer_ratio   : {p2p_ratio:.3f} "
            f"(peers={self.chunks.chunks_from_peers}, server={self.chunks.chunks_from_server})"
        )
        print(f"duplicate_chunk_count: {self.chunks.duplicate_chunk_count}")
        print(
            f"signaling_overhead   : {self.signaling_bytes} B / "
            f"{self.chunk_data_bytes} B ({overhead_ratio:.3f})"
        )
        print(f"chunks_by_sender     : {dict(sorted(self.chunks.chunks_by_sender.items()))}")
        for pid, st in sorted(self.selector.peers.items()):
            print(
                f"mean_rtt_per_peer[{pid}] : {st.mean_rtt_ms:.2f} ms "
                f"(loss={st.loss_rate:.2%})"
            )

    def run(self) -> None:
        last_reg = 0.0
        last_hb = 0.0
        last_bmap = 0.0
        last_complete_tx = 0.0

        try:
            while True:
                now = time.monotonic()

                if self.peer_id == 0 and (now - last_reg) >= 0.25:
                    self._send(self.server_addr, MsgType.PEER_REGISTER)
                    last_reg = now

                if self.peer_id != 0:
                    if (now - last_hb) >= self.heartbeat_interval_s:
                        self._send_heartbeats()
                        last_hb = now
                    if self.bitmap_dirty and (now - last_bmap) >= self.bitmap_interval_s:
                        self._broadcast_bitmap()
                        last_bmap = now

                if self.chunks.is_complete():
                    if not self.validated and (now - last_complete_tx) >= 0.25:
                        self._send(
                            self.server_addr,
                            MsgType.MAP_COMPLETE,
                            payload=self.chunks.map_digest(),
                        )
                        last_complete_tx = now
                    elif self.validated and self.validated_at is not None:
                        # Keep running briefly so slower peers can still pull chunks from us
                        if (now - self.validated_at) >= self.linger_s:
                            break
                else:
                    self._request_missing_chunks()

                try:
                    data, addr = self.sock.recvfrom(4096)
                except socket.timeout:
                    continue
                except ConnectionResetError:
                    # Windows raises this on UDP when a peer's port is closed (ICMP Port Unreachable)
                    continue

                try:
                    pkt = unpack_packet(data)
                except ProtocolError as exc:
                    self.logger.log("RX_ERR", addr, "INVALID", 0, 0, 0, len(data), str(exc))
                    continue

                if pkt.msg_type in (
                    MsgType.PEER_HEARTBEAT,
                    MsgType.HEARTBEAT_ACK,
                    MsgType.CHUNK_BITMAP,
                ):
                    self.signaling_bytes += len(data)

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
                    self._handle_packet(pkt, addr)
                except ProtocolError as exc:
                    print(f"[CLIENT {self.peer_id}] Invalid payload from {addr}: {exc}")
        except KeyboardInterrupt:
            pass
        finally:
            self.print_metrics()
            self.logger.close()
            self.sock.close()


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="P2P-CASP UDP Client")
    parser.add_argument("--server-host", default="127.0.0.1")
    parser.add_argument("--server-port", type=int, default=5000)
    parser.add_argument("--bind-host", default="127.0.0.1")
    parser.add_argument("--bind-port", type=int, default=0)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--swarm-size", type=int, default=4)
    parser.add_argument("--max-in-flight", type=int, default=8)
    parser.add_argument("--max-server-in-flight", type=int, default=2)
    parser.add_argument("--linger", type=float, default=2.0)
    parser.add_argument("--log-file", default="logs/client_packets.csv")
    parser.add_argument("--metrics-file", default=None)
    return parser.parse_args()


if __name__ == "__main__":
    args = parse_args()
    client = CASPClient(
        server_host=args.server_host,
        server_port=args.server_port,
        bind_host=args.bind_host,
        bind_port=args.bind_port,
        seed=args.seed,
        swarm_size=args.swarm_size,
        max_in_flight=args.max_in_flight,
        max_server_in_flight=args.max_server_in_flight,
        linger_s=args.linger,
        log_file=args.log_file,
        metrics_file=args.metrics_file,
    )
    client.run()
