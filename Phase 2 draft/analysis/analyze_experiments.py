#!/usr/bin/env python3
"""
P2P-CASP Phase 2 experiment analysis.

Reads existing client output logs and generates:
- client_metrics.csv: per-client metrics for valid and diagnostic runs
- run_metrics.csv: run-level medians for selected valid runs
- summary_statistics.csv: min, median, max, range and sample variance
- plots/: comparison plots across the four scenarios

Original experiment evidence is never modified.
"""

import csv
import re
import statistics
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUTPUT_DIR = Path(__file__).resolve().parent
PLOT_DIR = OUTPUT_DIR / "plots"

SCENARIOS = {
    "scenario1_baseline": {
        "label": "Baseline",
        "included": [1, 2, 3, 4, 5, 6, 7],
        "expected_completed_clients": 4,
    },
    "scenario2_packet_loss": {
        "label": "Moderate Loss (5%)",
        "included": [1, 2, 3, 6, 7],
        "expected_completed_clients": 4,
    },
    "scenario3_asymmetric_delay": {
        "label": "Asymmetric Delay",
        "included": [3, 4, 5, 6, 7],
        "expected_completed_clients": 4,
    },
    "scenario4_peer_churn": {
        "label": "Peer Churn",
        "included": [2, 3, 4, 5, 6],
        "expected_completed_clients": 3,
    },
}

RUNS = range(1, 8)

PATTERNS = {
    "completion": re.compile(r"completion_time_ms\s*:\s*([0-9.]+)"),
    "p2p": re.compile(r"p2p_transfer_ratio\s*:\s*([0-9.]+)"),
    "duplicates": re.compile(r"duplicate_chunk_count\s*:\s*(\d+)"),
    "signaling": re.compile(
        r"signaling_overhead\s*:\s*([0-9.]+)\s*B\s*/\s*"
        r"([0-9.]+)\s*B\s*\(([0-9.]+)\)"
    ),
    "rtt": re.compile(
        r"mean_rtt_per_peer\[(\d+)\]\s*:\s*" r"([0-9.]+)\s*ms\s*\(loss=([0-9.]+)%\)"
    ),
    "chunks_by_sender": re.compile(r"chunks_by_sender\s*:\s*\{([^}]*)\}"),
    "server_summary": {
        "completed": re.compile(r"Peers completed\s*:\s*(\d+)/(\d+)"),
        "chunks": re.compile(r"Chunks served\s*:\s*(\d+)"),
        "choked": re.compile(r"Choked requests\s*:\s*(\d+)"),
        "tx_window": re.compile(r"Active TX window\s*:\s*([0-9.]+)\s*s"),
        "app_bandwidth": re.compile(r"Avg Outbound \(App\)\s*:\s*([0-9.]+)\s*kbps"),
        "ip_bandwidth": re.compile(r"Avg Outbound \(IP\)\s*:\s*([0-9.]+)\s*kbps"),
    },
}


def parse_client_log(path):
    """Extract metrics from one client output log."""

    text = path.read_text(encoding="utf-8", errors="replace")

    result = {
        "completion_time_ms": None,
        "p2p_transfer_ratio": None,
        "duplicate_chunk_count": None,
        "signaling_tx_bytes": None,
        "signaling_rx_bytes": None,
        "signaling_overhead_ratio": None,
        "mean_rtt_per_peer_ms": None,
        "mean_peer_loss_pct": None,
        "rtt_peer_count": 0,
        "chunks_by_sender": {},
    }

    match = PATTERNS["completion"].search(text)
    if match:
        result["completion_time_ms"] = float(match.group(1))

    match = PATTERNS["p2p"].search(text)
    if match:
        result["p2p_transfer_ratio"] = float(match.group(1))

    match = PATTERNS["duplicates"].search(text)
    if match:
        result["duplicate_chunk_count"] = int(match.group(1))

    match = PATTERNS["signaling"].search(text)
    if match:
        result["signaling_tx_bytes"] = float(match.group(1))
        result["signaling_rx_bytes"] = float(match.group(2))
        result["signaling_overhead_ratio"] = float(match.group(3))

    rtt_values = []
    loss_values = []

    for match in PATTERNS["rtt"].finditer(text):
        rtt_values.append(float(match.group(2)))
        loss_values.append(float(match.group(3)))

    if rtt_values:
        result["mean_rtt_per_peer_ms"] = statistics.mean(rtt_values)
        result["mean_peer_loss_pct"] = statistics.mean(loss_values)
        result["rtt_peer_count"] = len(rtt_values)
        result["chunks_by_sender"] = parse_chunks_by_sender(text)

    return result


def parse_chunks_by_sender(text):
    """Parse chunks_by_sender dictionary from a client log."""

    match = PATTERNS["chunks_by_sender"].search(text)

    if not match:
        return {}

    result = {}

    for item in match.group(1).split(","):
        if ":" not in item:
            continue

        sender, count = item.split(":", 1)
        result[int(sender.strip())] = int(count.strip())

    return result


def parse_server_log(path):
    """Extract server session metrics."""

    result = {
        "server_completed_peers": None,
        "server_expected_peers": None,
        "server_chunks_served": None,
        "server_choked_requests": None,
        "server_active_tx_window_s": None,
        "server_avg_outbound_app_kbps": None,
        "server_avg_outbound_ip_kbps": None,
    }

    if not path.exists():
        return result

    text = path.read_text(encoding="utf-8", errors="replace")

    fields = {
        "completed": (
            "server_completed_peers",
            "server_expected_peers",
        ),
        "chunks": ("server_chunks_served",),
        "choked": ("server_choked_requests",),
        "tx_window": ("server_active_tx_window_s",),
        "app_bandwidth": ("server_avg_outbound_app_kbps",),
        "ip_bandwidth": ("server_avg_outbound_ip_kbps",),
    }

    for key, names in fields.items():
        match = PATTERNS["server_summary"][key].search(text)

        if not match:
            continue

        if key == "completed":
            result[names[0]] = int(match.group(1))
            result[names[1]] = int(match.group(2))
        elif key in ("chunks", "choked"):
            result[names[0]] = int(match.group(1))
        else:
            result[names[0]] = float(match.group(1))

    return result


def write_csv(path, rows, fieldnames):
    path.parent.mkdir(parents=True, exist_ok=True)

    with path.open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(
            file,
            fieldnames=fieldnames,
            extrasaction="ignore",
        )
        writer.writeheader()
        writer.writerows(rows)


def median(values):
    values = [value for value in values if value is not None]
    return statistics.median(values) if values else None


def analyze():
    client_rows = []
    run_rows = []
    problems = []

    for scenario, config in SCENARIOS.items():

        for run_number in RUNS:
            run_dir = ROOT / "experiments" / scenario / f"run{run_number}"

            included = run_number in config["included"]
            status = "included" if included else "diagnostic_only"

            completed_clients = []

            for client_number in range(1, 5):

                log_path = run_dir / f"client{client_number}_output.txt"

                if not log_path.exists():
                    if included:
                        problems.append(
                            f"Missing selected log: {log_path.relative_to(ROOT)}"
                        )
                    continue

                metrics = parse_client_log(log_path)

                completed = metrics["completion_time_ms"] is not None

                row = {
                    "scenario": scenario,
                    "scenario_label": config["label"],
                    "run": run_number,
                    "run_status": status,
                    "client": client_number,
                    "completed": completed,
                    **metrics,
                }

                # Preserve both valid and diagnostic client records.
                client_rows.append(row)

                if included and completed:
                    completed_clients.append(row)

            if not included:
                continue

            expected = config["expected_completed_clients"]

            if len(completed_clients) != expected:
                problems.append(
                    f"{scenario} run{run_number}: expected "
                    f"{expected} completed clients, found "
                    f"{len(completed_clients)}"
                )

            run_dir_server_log = run_dir / "server_output.txt"

            run_row = {
                "scenario": scenario,
                "scenario_label": config["label"],
                "run": run_number,
                "run_status": status,
                "completed_clients": len(completed_clients),
            }

            metrics_to_aggregate = [
                "completion_time_ms",
                "p2p_transfer_ratio",
                "duplicate_chunk_count",
                "signaling_overhead_ratio",
                "mean_rtt_per_peer_ms",
                "mean_peer_loss_pct",
            ]

            for metric in metrics_to_aggregate:
                run_row[metric] = median(
                    [client[metric] for client in completed_clients]
                )

            # Server-side metrics
            run_row.update(parse_server_log(run_dir_server_log))

            # Scenario 3: percentage of P2P chunks received from
            # unimpaired Clients 3 and 4.
            if scenario == "scenario3_asymmetric_delay":
                unimpaired_chunks = 0
                total_peer_chunks = 0
                sender_data_found = False

                for client in completed_clients:
                    sender_counts = client["chunks_by_sender"]

                    if sender_counts:
                        sender_data_found = True

                    unimpaired_chunks += sender_counts.get(3, 0) + sender_counts.get(
                        4, 0
                    )

                    total_peer_chunks += sum(
                        count
                        for sender, count in sender_counts.items()
                        if sender in (1, 2, 3, 4)
                    )

                if sender_data_found and total_peer_chunks > 0:
                    run_row["unimpaired_peer_share_pct"] = (
                        100.0 * unimpaired_chunks / total_peer_chunks
                    )
                else:
                    run_row["unimpaired_peer_share_pct"] = None
            else:
                run_row["unimpaired_peer_share_pct"] = None

            run_rows.append(run_row)

    client_fields = [
        "scenario",
        "scenario_label",
        "run",
        "run_status",
        "client",
        "completed",
        "completion_time_ms",
        "p2p_transfer_ratio",
        "duplicate_chunk_count",
        "signaling_tx_bytes",
        "signaling_rx_bytes",
        "signaling_overhead_ratio",
        "mean_rtt_per_peer_ms",
        "mean_peer_loss_pct",
        "rtt_peer_count",
    ]

    run_fields = [
        "scenario",
        "scenario_label",
        "run",
        "run_status",
        "completed_clients",
        "completion_time_ms",
        "p2p_transfer_ratio",
        "duplicate_chunk_count",
        "signaling_overhead_ratio",
        "mean_rtt_per_peer_ms",
        "mean_peer_loss_pct",
        "server_completed_peers",
        "server_expected_peers",
        "server_chunks_served",
        "server_choked_requests",
        "server_active_tx_window_s",
        "server_avg_outbound_app_kbps",
        "server_avg_outbound_ip_kbps",
        "unimpaired_peer_share_pct",
    ]

    write_csv(
        OUTPUT_DIR / "client_metrics.csv",
        client_rows,
        client_fields,
    )

    write_csv(
        OUTPUT_DIR / "run_metrics.csv",
        run_rows,
        run_fields,
    )

    # Calculate statistics across valid run-level measurements.
    summary_rows = []

    for scenario, config in SCENARIOS.items():

        scenario_runs = [row for row in run_rows if row["scenario"] == scenario]

        for metric in [
            "completion_time_ms",
            "p2p_transfer_ratio",
            "duplicate_chunk_count",
            "signaling_overhead_ratio",
            "mean_rtt_per_peer_ms",
            "mean_peer_loss_pct",
            "server_chunks_served",
            "server_choked_requests",
            "server_active_tx_window_s",
            "server_avg_outbound_app_kbps",
            "server_avg_outbound_ip_kbps",
            "unimpaired_peer_share_pct",
        ]:

            values = [row[metric] for row in scenario_runs if row[metric] is not None]

            summary = {
                "scenario": scenario,
                "scenario_label": config["label"],
                "metric": metric,
                "n": len(values),
                "min": None,
                "median": None,
                "max": None,
                "range": None,
                "sample_variance": None,
            }

            if values:
                summary.update(
                    {
                        "min": min(values),
                        "median": statistics.median(values),
                        "max": max(values),
                        "range": max(values) - min(values),
                        "sample_variance": (
                            statistics.variance(values) if len(values) >= 2 else None
                        ),
                    }
                )

            summary_rows.append(summary)

    summary_fields = [
        "scenario",
        "scenario_label",
        "metric",
        "n",
        "min",
        "median",
        "max",
        "range",
        "sample_variance",
    ]

    write_csv(
        OUTPUT_DIR / "summary_statistics.csv",
        summary_rows,
        summary_fields,
    )

    print("\n========== ANALYSIS RESULTS ==========")
    print(f"Client records: {len(client_rows)}")
    print(f"Included runs: {len(run_rows)}")

    if problems:
        print("\nVALIDATION WARNINGS:")
        for problem in problems:
            print(f"  WARNING: {problem}")
    else:
        print("\nAll selected runs passed the completion-count check.")

    print("\n========== RUN METRICS ==========")

    for row in run_rows:
        print(
            f"{row['scenario']} run{row['run']}: "
            f"clients={row['completed_clients']}, "
            f"completion={row['completion_time_ms']}, "
            f"P2P={row['p2p_transfer_ratio']}, "
            f"duplicates={row['duplicate_chunk_count']}"
        )

    print("\n========== SUMMARY STATISTICS ==========")

    for row in summary_rows:
        if row["n"]:
            print(
                f"{row['scenario_label']} | {row['metric']} | "
                f"n={row['n']} | median={row['median']}"
            )

    print("\nGenerated:")
    print("  analysis/client_metrics.csv")
    print("  analysis/run_metrics.csv")
    print("  analysis/summary_statistics.csv")

    return run_rows, summary_rows


def generate_plots(run_rows):
    """Generate comparison plots. CSV generation does not depend on matplotlib."""

    try:
        import matplotlib.pyplot as plt
    except ImportError:
        print(
            "\nMatplotlib not installed. Install with:\n"
            "python3 -m pip install matplotlib"
        )
        return

    PLOT_DIR.mkdir(parents=True, exist_ok=True)

    metrics = [
        ("completion_time_ms", "Completion Time (ms)"),
        ("p2p_transfer_ratio", "P2P Transfer Ratio"),
        ("duplicate_chunk_count", "Duplicate Chunk Count"),
        ("signaling_overhead_ratio", "Signaling Overhead Ratio"),
        ("mean_rtt_per_peer_ms", "Mean RTT per Peer (ms)"),
        ("server_avg_outbound_app_kbps", "Server Application Outbound (kbps)"),
        ("unimpaired_peer_share_pct", "Unimpaired Peer Transfer Share (%)"),
    ]

    for metric, title in metrics:
        labels = []
        data = []

        for scenario, config in SCENARIOS.items():
            values = [
                row[metric]
                for row in run_rows
                if row["scenario"] == scenario and row[metric] is not None
            ]

            if values:
                labels.append(config["label"])
                data.append(values)

        if not data:
            continue

        fig, ax = plt.subplots(figsize=(10, 5))
        ax.boxplot(data, tick_labels=labels)
        ax.set_title(title)
        ax.set_ylabel(title)
        ax.tick_params(axis="x", rotation=15)
        ax.grid(axis="y", alpha=0.3)
        fig.tight_layout()

        filename = metric + ".png"
        fig.savefig(PLOT_DIR / filename, dpi=160)
        plt.close(fig)

        print(f"  analysis/plots/{filename}")

    print("\nPlots generated.")


if __name__ == "__main__":
    runs, summaries = analyze()
    generate_plots(runs)
