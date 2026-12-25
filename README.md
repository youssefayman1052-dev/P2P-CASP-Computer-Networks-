# P2P-CASP — Computer Networks Project

A UDP-based peer-to-peer content distribution protocol developed for the CSE361 Computer Networks course project (Fall 2026, Team 45).

Phase 2 is the active codebase at the repository root. The earlier Phase 1 prototype is archived under `phase1/`.

## Repository Structure

| Path | Contents |
|---|---|
| `src/` | Core Phase 2 UDP implementation (`protocol.py`, `server.py`, `client.py`) |
| `scripts/` | Automated Linux network-namespace experiment runner (`run_qa.py`) |
| `tests/` | Offline regression unit tests (`test_qa.py`) |
| `analysis/` | Experiment parser, historical CSV summaries, and generated plots |
| `data/` | Raw `experiments/`, Wireshark `evidence/`, `manual_logs/`, and `RUN_STATUS.md` |
| `docs/` | Final Phase 3 deliverables (Mini-RFC, technical report, slides, QA reports), `netem_commands.md`, doc builders, and `archive/` |
| `phase1/` | Original Phase 1 prototype and Phase 1 Mini-RFC |
| `.github/workflows/` | Automated QA, cross-platform checks, and document build workflows |

See [README.txt](README.txt) for the Phase 3 submission manifest and demo video link status.

## Setup

Requirements:
- Python 3.10+ (tested on CPython 3.12)
- Ubuntu/Linux or WSL2 for `tc`/`netem` and `tcpdump`
- Matplotlib 3.9+ (for plots) and Scapy (for PCAP verification)
- Wireshark (optional, for inspecting `.pcap` captures)

```bash
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install matplotlib==3.10.3 scapy==2.6.1
```

## Running Tests

```bash
python3 -m unittest -v tests/test_qa.py
python3 src/protocol.py
```

## Running Locally (1 Server + 4 Clients)

Start the server in terminal 1:

```bash
python3 src/server.py --log-file logs/server.csv
```

Start four clients in separate terminals:

```bash
python3 src/client.py --bind-port 15001 --seed 1502 --log-file logs/client1.csv
python3 src/client.py --bind-port 15002 --seed 1503 --log-file logs/client2.csv
python3 src/client.py --bind-port 15003 --seed 1504 --log-file logs/client3.csv
python3 src/client.py --bind-port 15004 --seed 1505 --log-file logs/client4.csv
```

## Automated Linux Experiments & Analysis

Run the isolated 20-trial suite (5 runs × 4 scenarios) on Linux:

```bash
sudo unshare --net -- "$(command -v python3)" scripts/run_qa.py /tmp/casp-qa-01
```

Regenerate historical CSV summaries and plots from `data/experiments/`:

```bash
python3 analysis/analyze_experiments.py
```

Generated CSVs:
- `analysis/client_metrics.csv`
- `analysis/run_metrics.csv`
- `analysis/summary_statistics.csv`

Plots are saved in `analysis/plots/`.

## Documentation & Evidence

- Final Mini-RFC: `docs/P2P-CASP-Mini-RFC.pdf`
- Technical report: `docs/P2P-CASP-Technical-Report.pdf`
- Presentation: `docs/P2P-CASP-Presentation.pptx` / `.pdf`
- Network emulation commands: `docs/netem_commands.md`
- QA summary: `docs/QA_REPORT.md`
- Run selection and validation policy: `data/RUN_STATUS.md`
- Wireshark PCAPs, screenshots, and notes: `data/evidence/wireshark/`
- Superseded Phase 2 Mini-RFC draft: `docs/archive/P2P-CASP-Mini-RFC-2-draft.pdf`

## Notes

- `phase1/` is kept solely for historical reference (`phase1/run_baseline.py` is Phase 1 only and contains a known `SERVER_PORT = 500` typo).
- Consult `data/RUN_STATUS.md` when interpreting historical statistical results, and keep fresh Linux QA results separate from the historical dataset.