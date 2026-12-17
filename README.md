# P2P-CASP — Computer Networks Project

A UDP-based peer-to-peer content distribution system developed for the Computer Networks course project.

## Repository Structure

- `Phase 2 draft/` — Phase 2 implementation, experiments, analysis, and evidence.
- Root-level Python files — Original Phase 1 implementation.

## Phase 2 Setup

Requirements:
- Python 3
- Ubuntu/Linux or WSL2
- Matplotlib
- tcpdump
- iproute2 (`tc`)
- Wireshark

```bash
cd "Phase 2 draft"
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install matplotlib
```

## Running the Server

```bash
python3 server.py
```

## Running Four Clients

Run each command in a separate terminal:

```bash
python3 client.py --bind-port 15001 --seed 1502 --log-file logs/client1_packets.csv
python3 client.py --bind-port 15002 --seed 1503 --log-file logs/client2_packets.csv
python3 client.py --bind-port 15003 --seed 1504 --log-file logs/client3_packets.csv
python3 client.py --bind-port 15004 --seed 1505 --log-file logs/client4_packets.csv
```

## Network Experiments

- Experiment data: `experiments/`
- Run selection and validation: `RUN_STATUS.md`
- Network emulation commands: `docs/netem_commands.md`

## Analysis

Run from the Phase 2 directory:

```bash
python3 analysis/analyze_experiments.py
```

Generated CSVs:
- `analysis/client_metrics.csv`
- `analysis/run_metrics.csv`
- `analysis/summary_statistics.csv`

Plots are generated in `analysis/plots/`.

## Wireshark Evidence

PCAP files, screenshots, and capture notes are organized in `evidence/wireshark/`. Additional captures are stored in the corresponding experiment directories.

## Notes

- Phase 1 and Phase 2 use separate implementations.
- `run_baseline.py` belongs to Phase 1 and is not the Phase 2 experiment runner.
- Consult `RUN_STATUS.md` when interpreting statistical results.