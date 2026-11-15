import argparse
import csv
import os
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent

#have to match the prototype
SERVER_PORT = 500  #hard-coded in server.py / client.py
NUM_CLIENTS = 4
TOTAL_CHUNKS = 256
HEADER_SIZE = 12      #protocol.HEADER_SIZE
UDP_IP_OVERHEAD = 28       #20 B IPv4 + 8 B UDP, used for the on-wire estimate

#baseline acceptance criteria
TARGET_TIME_MS = 5000
TARGET_SERVER_KBPS = 50

_open_files = []
_report = []


def out(line=""):
    print(line)
    _report.append(line)


#process handling
def spawn(run_dir, name, script, args):
    #Start a Python script with cwd=run_dir so its logs/ folder lands in the run dir
    fh = open(run_dir / f"{name}.out", "w")
    _open_files.append(fh)
    return subprocess.Popen(
        [sys.executable, "-u", str(PROJECT_DIR / script), *args],
        cwd=run_dir, stdout=fh, stderr=subprocess.STDOUT,
    )


def stop(proc):
    if proc is None or proc.poll() is not None:
        return
    proc.terminate()
    try:
        proc.wait(timeout=3)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait()


def start_pcap(path):
    cmd = ["tcpdump", "-i", "lo", "-U", "-w", str(path), f"udp port {SERVER_PORT}"]
    if hasattr(os, "geteuid") and os.geteuid() != 0:
        cmd = ["sudo", "-n"] + cmd
    try:
        proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except FileNotFoundError:
        print("[warn] tcpdump not found, skipping pcap")
        return None
    time.sleep(0.8)
    if proc.poll() is not None:
        print("[warn] tcpdump failed to start (need root? try: sudo python3 run_baseline.py --pcap)")
        return None
    return proc



#Log analysis
def read_log(path):
    rows = []
    if not Path(path).exists():
        return rows
    with open(path, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            r["timestamp_ms"] = float(r["timestamp_ms"])
            r["seq_num"] = int(r["seq_num"])
            r["payload_len"] = int(r["payload_len"])
            r["remote_port"] = int(r["remote_port"])
            rows.append(r)
    return rows


def select(rows, direction, msg_type):
    return [r for r in rows if r["direction"] == direction and r["msg_type"] == msg_type]


def analyse_client(cid, run_dir, exit_code):
    rows = read_log(run_dir / "logs" / f"Client_{cid}_packets.csv")
    init = select(rows, "SEND", "INIT")
    done = select(rows, "SEND", "MAP_COMPLETE")
    data = select(rows, "RECV", "CHUNK_DATA")
    unique = {r["seq_num"] for r in data}
    from_server = sum(1 for r in data if r["remote_port"] == SERVER_PORT)

    sig_bytes = sum(HEADER_SIZE + r["payload_len"] for r in rows
                    if r["msg_type"] in ("PEER_HEARTBEAT", "CHUNK_BITMAP"))
    data_bytes = sum(r["payload_len"] for r in data)

    completion_ms = None
    if init and done:
        completion_ms = done[0]["timestamp_ms"] - init[0]["timestamp_ms"]

    return {
        "client_id": cid,
        "exit_code": exit_code,
        "sent_init": bool(init),
        "got_peer_list": bool(select(rows, "RECV", "PEER_LIST")),
        "unique_chunks": len(unique),
        "sent_map_complete": bool(done),
        "completion_time_ms": completion_ms,
        "duplicate_chunk_count": len(data) - len(unique),
        "p2p_transfer_ratio": ((len(data) - from_server) / len(data)) if data else 0.0,
        "signaling_bytes": sig_bytes,
        "data_bytes": data_bytes,
        "signaling_overhead": (sig_bytes / data_bytes) if data_bytes else 0.0,
    }


def analyse_server(run_dir):
    rows = read_log(run_dir / "logs" / "Server_packets.csv")
    sends = [r for r in rows if r["direction"] == "SEND"]
    info = {"completed_clients": len({r["peer_id"] for r in select(rows, "RECV", "MAP_COMPLETE")}),
            "avg_kbps": 0.0, "wire_kbps": 0.0, "peak_kbps": 0.0, "window_s": 0.0, "chunks_sent": 0}
    info["chunks_sent"] = len([r for r in sends if r["msg_type"] == "CHUNK_DATA"])
    if len(sends) < 2:
        return info

    t0 = sends[0]["timestamp_ms"]
    window_s = (sends[-1]["timestamp_ms"] - t0) / 1000.0
    app_bytes = sum(HEADER_SIZE + r["payload_len"] for r in sends)
    wire_bytes = app_bytes + UDP_IP_OVERHEAD * len(sends)
    buckets = {}
    for r in sends:
        b = int((r["timestamp_ms"] - t0) / 1000.0)
        buckets[b] = buckets.get(b, 0) + HEADER_SIZE + r["payload_len"]

    if window_s > 0:
        info["window_s"] = window_s
        info["avg_kbps"] = app_bytes * 8 / window_s / 1000
        info["wire_kbps"] = wire_bytes * 8 / window_s / 1000
    info["peak_kbps"] = max(buckets.values()) * 8 / 1000  # busiest 1-second bucket
    return info



#main
def main():
    ap = argparse.ArgumentParser(description="P2P-CASP baseline (local, no netem) test")
    ap.add_argument("--timeout", type=float, default=60.0, help="max seconds to wait for clients (default 60)")
    ap.add_argument("--out-dir", default=str(PROJECT_DIR / "results"), help="where run folders are created")
    ap.add_argument("--pcap", action="store_true", help="capture loopback traffic with tcpdump")
    ap.add_argument("--strict", action="store_true",
                    help="also fail (exit 1) when baseline targets (<5 s, <=50 kbps) are missed")
    args = ap.parse_args()

    run_dir = Path(args.out_dir) / f"baseline_{datetime.now():%Y%m%d_%H%M%S}"
    run_dir.mkdir(parents=True)
    print(f"[run] results -> {run_dir}")

    server = pcap = None
    clients = {}
    exit_codes = {}
    timed_out = False
    server_died = False
    t_start = time.time()

    try:
        if args.pcap:
            pcap = start_pcap(run_dir / "baseline.pcap")

        server = spawn(run_dir, "server", "server.py", [])
        time.sleep(0.5)  # let the server bind before INITs arrive (a lost INIT costs a 3 s wait)
        if server.poll() is not None:
            print("[error] server exited immediately; see server.out (port 5000 already in use?)")
            server_died = True
        else:
            for cid in range(1, NUM_CLIENTS + 1):
                clients[cid] = spawn(run_dir, f"client_{cid}", "client.py", [str(cid)])
            t_start = time.time()
            print(f"[run] server + {NUM_CLIENTS} clients started, waiting up to {args.timeout:.0f}s ...")

            deadline = t_start + args.timeout
            while True:
                if all(p.poll() is not None for p in clients.values()):
                    break
                if server.poll() is not None:
                    server_died = True
                    break
                if time.time() > deadline:
                    timed_out = True
                    break
                time.sleep(0.1)

        exit_codes = {cid: p.poll() for cid, p in clients.items()}  # None = still running
        time.sleep(0.5)  # let the last MAP_COMPLETE reach the server log
    except KeyboardInterrupt:
        print("\n[run] interrupted, cleaning up")
        timed_out = True
    finally:
        for p in clients.values():
            stop(p)
        stop(server)
        if pcap:
            stop(pcap)
        for fh in _open_files:
            fh.close()

    wall = time.time() - t_start

    #analysis
    metrics = [analyse_client(cid, run_dir, exit_codes.get(cid)) for cid in range(1, NUM_CLIENTS + 1)]
    srv = analyse_server(run_dir)

    out()
    out("=" * 72)
    out("P2P-CASP  BASELINE (LOCAL)  -  results")
    out("=" * 72)
    out(f"{'client':<7}{'time_ms':>10}{'chunks':>8}{'dups':>6}{'p2p_ratio':>11}{'sig_ovh':>9}{'exit':>6}")
    for m in metrics:
        t = f"{m['completion_time_ms']:.0f}" if m["completion_time_ms"] is not None else "-"
        out(f"{m['client_id']:<7}{t:>10}{m['unique_chunks']:>8}{m['duplicate_chunk_count']:>6}"
            f"{m['p2p_transfer_ratio']:>11.2f}{m['signaling_overhead']:>9.2f}{str(m['exit_code']):>6}")
    out()
    out(f"Server: {srv['chunks_sent']} CHUNK_DATA sent over {srv['window_s']:.2f}s | "
        f"avg {srv['avg_kbps']:.1f} kbps (app layer), {srv['wire_kbps']:.1f} kbps (with UDP/IP headers), "
        f"peak 1s bucket {srv['peak_kbps']:.1f} kbps")
    out(f"Wall-clock for the whole run: {wall:.2f}s")
    out()

    #checks
    functional, targets = [], []

    def check(bucket, label, ok, detail=""):
        bucket.append(ok)
        out(f"  [{'PASS' if ok else 'FAIL'}] {label}" + (f"  ({detail})" if detail else ""))

    out("Phase 1 functional checks:")
    check(functional, "server stayed up", not server_died)
    check(functional, "all clients finished before timeout", not timed_out)
    check(functional, "all clients sent INIT and received PEER_LIST",
          all(m["sent_init"] and m["got_peer_list"] for m in metrics))
    check(functional, f"all clients received all {TOTAL_CHUNKS} unique chunks",
          all(m["unique_chunks"] == TOTAL_CHUNKS for m in metrics),
          ", ".join(f"c{m['client_id']}={m['unique_chunks']}" for m in metrics))
    check(functional, "all clients sent MAP_COMPLETE and exited with code 0",
          all(m["sent_map_complete"] and m["exit_code"] == 0 for m in metrics))
    check(functional, f"server received MAP_COMPLETE from {NUM_CLIENTS} clients",
          srv["completed_clients"] == NUM_CLIENTS, f"got {srv['completed_clients']}")

    out()
    out("Baseline acceptance targets:")
    times = [m["completion_time_ms"] for m in metrics]
    slowest = max((t for t in times if t is not None), default=None)
    check(targets, f"all 4 clients complete in < {TARGET_TIME_MS} ms",
          all(t is not None and t < TARGET_TIME_MS for t in times),
          f"slowest = {slowest:.0f} ms" if slowest is not None else "no completion")
    check(targets, f"server bandwidth <= {TARGET_SERVER_KBPS} kbps",
          0 < srv["avg_kbps"] <= TARGET_SERVER_KBPS, f"{srv['avg_kbps']:.1f} kbps avg")

    out()
    out("Informational (checked in later phases):")
    out(f"  total duplicate chunks: {sum(m['duplicate_chunk_count'] for m in metrics)}"
        f" | mean p2p ratio: {sum(m['p2p_transfer_ratio'] for m in metrics) / NUM_CLIENTS:.2f}")

    func_ok, target_ok = all(functional), all(targets)
    out()
    out(f"PHASE 1 FUNCTIONAL : {'PASS' if func_ok else 'FAIL'}")
    out(f"BASELINE TARGETS   : {'PASS' if target_ok else 'FAIL'}"
        + ("" if target_ok else "  (expected until P2P exchange is implemented)"))

    #artefacts
    fields = ["client_id", "completion_time_ms", "unique_chunks", "duplicate_chunk_count",
              "p2p_transfer_ratio", "signaling_bytes", "data_bytes", "signaling_overhead", "exit_code"]
    with open(run_dir / "metrics.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        w.writerows(metrics)
    (run_dir / "report.txt").write_text("\n".join(_report) + "\n")
    print(f"\n[run] saved metrics.csv, report.txt, logs/ in {run_dir}")

    ok = func_ok and (target_ok or not args.strict)
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()