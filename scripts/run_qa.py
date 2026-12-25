"""Launch in a NEW Linux network namespace with unshare -n."""
import argparse
import socket
import signal
import subprocess as sp
import sys
import time
from pathlib import Path
from contextlib import ExitStack

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
sys.path.insert(0, str(ROOT))

from analysis import analyze_experiments as analysis


def run(*args):
    sp.run(args, check=True)


def stop(p):
    if p.poll() is None:
        p.send_signal(signal.SIGINT)
        try:
            p.wait(5)
        except sp.TimeoutExpired:
            p.kill()
            p.wait()


def trial(folder, scenario, number):
    folder.mkdir(parents=True)
    with ExitStack() as stack:
        def start(name, *args):
            log = stack.enter_context((folder / (name + "_output.txt")).open("w"))
            p = sp.Popen(args, cwd=ROOT, stdout=log, stderr=sp.STDOUT)
            stack.callback(stop, p)
            return p

        def wait_for(name, marker, proc):
            path = folder / (name + "_output.txt")
            deadline = time.monotonic() + 12
            while marker not in path.read_text(errors="replace"):
                if proc.poll() is not None or time.monotonic() > deadline:
                    raise RuntimeError(f"{folder}: missing {marker}")
                time.sleep(.002)

        if scenario in (2, 3):
            def tc(cmd):
                run("tc", *cmd.split())
            if scenario == 2:
                tc("qdisc add dev lo root netem loss 5%")
            else:
                tc("qdisc add dev lo root handle 1: prio bands 3")
            stack.callback(tc, "qdisc del dev lo root")
            if scenario == 3:
                tc("qdisc add dev lo parent 1:1 handle 10: netem delay 100ms 20ms")
                for port in (15001, 15002):
                    for field in ("sport", "dport"):
                        tc("filter add dev lo protocol ip parent 1: prio 1 u32 "
                           f"match ip protocol 17 0xff match ip {field} {port} 0xffff flowid 1:1")
        cap = start("capture", "tcpdump", "-Z", "root", "-i", "lo", "-U", "-w",
                    str(folder / "traffic.pcap"), "udp")
        wait_for("capture", "listening on", cap)
        server = start("server", sys.executable, "-u", str(SRC / "server.py"), "--log-file",
                       str(folder / "server.csv"))
        wait_for("server", "listening on", server)
        peers = {}
        for i in range(1, 5):
            name = f"client{i}"
            peers[i] = start(name, sys.executable, "-u", str(SRC / "client.py"), "--bind-port",
                             str(15000+i), "--seed", str(1501+i+10*(number-1)),
                             "--log-file", str(folder / (name+".csv")))
            wait_for(name, f"[CLIENT {i}] Registered", peers[i])
        if scenario == 4:
            wait_for("client2", "Progress 128/256", peers[2])
            victim = peers.pop(2)
            victim.kill()
            if victim.wait() != -signal.SIGKILL:
                raise RuntimeError("Churn kill failed")
            (folder / "kill_event.txt").write_text(f"{time.time()} client2 killed after 128 marker")
        for i, p in peers.items():
            if p.wait(timeout=60) or "Server VALIDATED" not in (folder / f"client{i}_output.txt").read_text():
                raise RuntimeError(f"{folder} client {i} failed")
        if cap.poll() is not None or server.poll() is not None:
            raise RuntimeError("Capture or server stopped early")
    if (folder / "traffic.pcap").stat().st_size <= 24:
        raise RuntimeError("Empty capture")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    if {name for _, name in socket.if_nameindex()} != {"lo"}:
        raise RuntimeError("Use an isolated network namespace with only lo")
    dest = args.destination.resolve()
    dest.mkdir(parents=True)
    run("ip", "link", "set", "lo", "up")
    for index, (name, config) in enumerate(analysis.SCENARIOS.items(), 1):
        config["included"] = list(range(1, 6))
        for n in config["included"]:
            trial(dest / "experiments" / name / f"run{n}", index, n)
    analysis.ROOT = dest
    analysis.OUTPUT_DIR = dest / "analysis"
    analysis.OUTPUT_DIR.mkdir()
    analysis.PLOT_DIR = analysis.OUTPUT_DIR / "plots"
    rows, _ = analysis.analyze()
    analysis.generate_plots(rows)
    for row in rows:
        print(row["scenario"], row["run"], row["completed_clients"])


if __name__ == "__main__":
    main()
