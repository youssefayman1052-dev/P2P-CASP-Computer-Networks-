P2P-CASP v1   /   The Decentralized Cartographer
Ain Shams University, Faculty of Engineering
CSE361 Computer Networking, Fall 2026, Team 45

FINAL DEMO VIDEO
[Pending public viewing link for the Phase 3 recording]

TEAM
Moustafa Ahmed Khalifa      24P0353
Youssef Ayman Maher         24P0237
Kirolos Samy William        24P0280
Ahmed Mohamed Abdullah      24P0129
Mohammed Shaaban Mahmoud    25P0400

1. FINAL SUBMISSION

Four UDP clients reconstruct a 64 x 64 map from 256 chunks of 32 bytes.
A tracker supplies endpoints, seeds chunks and checks the completed map.
Peers exchange verified chunks directly. The server budget is 50 kbit/s.

Use the Phase 2 implementation at the repository root (code in src/).
Files under phase1/ belong to the original Phase 1 prototype. All paths
below start at the repository root.

  src/protocol.py                     Wire framing, CRC, RLE bitmap, hashes
  src/server.py                       Tracker, rate-limited seeder, authority
  src/client.py                       P2P client, peer selector, chunk manager
  docs/P2P-CASP-Mini-RFC.pdf          Protocol specification
  docs/P2P-CASP-Technical-Report.pdf  Methods, results and limitations
  docs/P2P-CASP-Presentation.pptx     Presentation with speaker notes
  docs/P2P-CASP-Presentation.pdf      Slides for viewing or printing
  docs/trial-data.csv                 Twenty fresh Linux trials
  docs/retry.json                     Loss trial 1, selected packet frames
  docs/QA_REPORT.md                   QA changes and historical caveats
  scripts/run_qa.py                   Four scenarios, five trials each
  tests/test_qa.py                    Regression tests
  data/                               Historical experiments, PCAPs, RUN_STATUS.md

2. LOCAL DEMO WITHOUT NETWORK EMULATION

Use Python 3.12 on one host. The tracker and clients use standard library
sockets. No administrator access or WSL is needed for a basic local run.
The verified results in section 5 come from Linux. Windows timing may vary.

Open five terminals in the repository root.

On Windows, use py -3 in place of python3. Create the logs directory once
if it does not exist. In terminal 1 start the server and wait until it is
listening on 127.0.0.1 port 5000.

  python3 src/server.py --log-file logs/server.csv

Start one client per remaining terminal. Start them promptly in order.
For controlled timing and repeatable startup use section 3 instead.

  python3 src/client.py --bind-port 15001 --seed 1502 --log-file logs/client1.csv
  python3 src/client.py --bind-port 15002 --seed 1503 --log-file logs/client2.csv
  python3 src/client.py --bind-port 15003 --seed 1504 --log-file logs/client3.csv
  python3 src/client.py --bind-port 15004 --seed 1505 --log-file logs/client4.csv

Each client should reach 256/256 and print "Server VALIDATED". Clients
continue serving for two seconds after validation. Stop the server with
Ctrl+C if still running. Restart the server between independent trials.
Use fresh log paths to preserve earlier results.

3. REPRODUCE THE LINUX EXPERIMENTS

The reference environment was Ubuntu 24.04 with CPython 3.12. Use a Linux
runner or VM with permission to create an isolated network namespace.
Start in the repository root in a fresh Bash shell.

  sudo apt-get update
  sudo apt-get install -y python3-venv iproute2 tcpdump util-linux
  python3 -m venv .venv
  source .venv/bin/activate
  python -m pip install matplotlib==3.10.3 scapy==2.6.1
  python -m unittest -v tests/test_qa.py
  OUT=$(mktemp -d /tmp/casp.XXXXXXXX)
  echo "$OUT"
  sudo unshare --net -- "$(command -v python)" scripts/run_qa.py "$OUT"

Expect six passing tests and 20 trials. The runner brings up loopback,
starts tcpdump and the processes, checks registration and validation,
and removes the traffic controls after each trial. It refuses to run
when interfaces other than lo are present. Results may be root-owned.

  $OUT/experiments/<scenario>/run<N>/traffic.pcap
  $OUT/experiments/<scenario>/run<N>/client1_output.txt
  $OUT/analysis/client_metrics.csv
  $OUT/analysis/run_metrics.csv
  $OUT/analysis/summary_statistics.csv
  $OUT/analysis/plots/

The standalone analysis/analyze_experiments.py uses the older experiment
folders and run selection. Keep those results separate from the fresh series.

4. NETWORK CONDITIONS

These are the equivalent commands inside the isolated namespace. The
runner applies them automatically. Do not apply them to the host network.
Baseline uses no impairment. For random loss the runner uses

  tc qdisc add dev lo root netem loss 5%
  # Run the loss trial, then remove the rule.
  tc qdisc del dev lo root

For asymmetric delay the runner uses

  tc qdisc add dev lo root handle 1: prio bands 3
  tc qdisc add dev lo parent 1:1 handle 10: netem delay 100ms 20ms
  for port in 15001 15002; do
    for field in sport dport; do
      tc filter add dev lo protocol ip parent 1: prio 1 u32 match ip protocol 17 0xff match ip $field $port 0xffff flowid 1:1
    done
  done
  # Run the delay trial, then remove the rule.
  tc qdisc del dev lo root

For churn the runner sends SIGKILL to client 2 after its 128/256 progress
marker and records the event in kill_event.txt. It expects three survivors.

5. REFERENCE RESULTS AND PACKET EVIDENCE

Linux QA run 51097267008, tested revision 47ed42e, 22 December 2026
https://github.com/youssefayman1052-dev/P2P-CASP-Computer-Networks-/actions/runs/51097267008

Condition       Validations     Slowest assembly    Peak server IPv4 rate
Baseline          20/20              4.672 s             46.896 kbit/s
5% loss           20/20              5.727 s             46.064 kbit/s
Delay             20/20              7.210 s             48.880 kbit/s
Churn             15/15 survivors    4.761 s             46.896 kbit/s

Assembly ends at the last unique chunk, before the validation ACK.
The five-second criterion applies to baseline only. Peak rates use rolling
one-second windows. In delay trials, clients 3 and 4 supplied 85.95% to
92.59% of peer deliveries. Loss trials had 555 retry requests and zero
recorded duplicate chunks. All churn survivors completed, but no churn
capture showed a retry. These trials do not prove timeout-based rerouting.

For the presentation example, open the casp-linux-evidence artifact from
the run above while retained. In Wireshark open the file under
fresh/experiments/scenario2_packet_loss/run1/traffic.pcap. Use the three
frame numbers in docs/retry.json with the frame.number display filter.
Check byte 14 of the UDP payload for flag 0x04 and bytes 16 and 17 for
the chunk ID. New runs will have different frame numbers and timings.
Filter udp.srcport == 5000 for server output. Use IPv4 total lengths.

6. REBUILD THE REPORT FIGURES

From the repository root with the Python environment active, run

  python -m pip install reportlab pymupdf
  python docs/technical_report.py

Without evidence/fresh this reads docs/trial-data.csv and produces the
technical report in the working directory. To recompute from captures,
extract the original bundle so evidence/fresh contains analysis/ and
experiments/. Raw workflow artifacts expire. Keep a copy of the bundle
for independent verification. The slide data and retry excerpt remain
in docs/ even after the workflow artifact expires.
