# Experiment Run Status

This document records the runs selected for statistical analysis and those retained for diagnostic purposes.

Diagnostic runs are preserved in the repository as experimental evidence. They must not be included in the primary statistical summaries or comparison plots.

## Scenario 1 — Baseline

| Run | Status | Notes |
|---|---|---|
| 1–7 | Included | Seven selected baseline measurement runs |

## Scenario 2 — Moderate Packet Loss (5%)

| Run | Status | Notes |
|---|---|---|
| 1–3 | Included | Selected measurement runs |
| 4–5 | Diagnostic only | Retained for supporting logs and PCAP evidence; excluded from the primary five-run statistical set |
| 6–7 | Included | Selected measurement runs |

## Scenario 3 — Asymmetric Delay

| Run | Status | Notes |
|---|---|---|
| 1 | Diagnostic only | Incorrect peer mapping |
| 2 | Diagnostic only | Only one client completed |
| 3–7 | Included | Five selected measurement runs |

## Scenario 4 — Peer Churn

| Run | Status | Notes |
|---|---|---|
| 1 | Diagnostic only | Client-kill automation did not execute as intended |
| 2–6 | Included | Five selected measurement runs |

## Analysis Policy

1. Only runs marked **Included** contribute to primary statistical results.
2. Diagnostic-only runs remain available for debugging and packet-trace inspection.
3. A successful PCAP capture does not automatically qualify a run for statistical analysis.
4. Diagnostic runs must be clearly identified in generated datasets and reports.
5. Any changes to run selection must be reflected in this document and the analysis scripts.

## Expected Completion Counts

| Scenario | Expected Completed Clients |
|---|---:|
| Scenario 1 — Baseline | 4 |
| Scenario 2 — Moderate Packet Loss | 4 |
| Scenario 3 — Asymmetric Delay | 4 |
| Scenario 4 — Peer Churn | 3 |

In the Peer Churn scenario, Client 2 is intentionally terminated. The remaining three clients are expected to complete successfully.

## Statistical Analysis

The analysis script is located at `analysis/analyze_experiments.py`.

Primary statistical summaries are calculated using included runs only and report:

- Number of observations (n)
- Minimum
- Median
- Maximum
- Range
- Sample variance

## Evidence Locations

Original experiment logs, packet CSV files, and PCAP captures are retained in their respective scenario and run directories under `experiments/`.