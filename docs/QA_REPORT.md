# P2P-CASP QA · 22 December 2026

**All 20 Linux trials passed the automated checks.** Six regression tests also passed on Ubuntu 24.04. Each trial used real UDP sockets on isolated loopback with tcpdump capture.

[Run summary](https://github.com/youssefayman1052-dev/P2P-CASP-Computer-Networks-/actions/runs/51097267008) · [Evidence bundle, retained for 30 days](https://github.com/youssefayman1052-dev/P2P-CASP-Computer-Networks-/actions/runs/51097267008/artifacts/17562588327)

| Five trials each | Validated clients | Slowest completion | Peak server IP kbps |
|---|---:|---:|---:|
| Baseline | 20/20 | 4.672 s | 46.896 |
| 5% loss | 20/20 | 5.727 s | 46.064 |
| Delay 100 ± 20 ms | 20/20 | 7.210 s | 48.880 |
| Churn | 15/15 survivors | 4.761 s | 46.896 |

Every baseline client finished under five seconds. Peers 3 and 4 supplied 85.95–92.59% of peer transfers under delay, exceeding 75% in every trial. Client 2 was terminated after the 128-chunk marker in each churn run. Survivor completion demonstrates recovery, though the exact timeout sequence was not manually traced.

The first run measured 54.064 kbps under delay. The server now reserves 10% of its configured ceiling, pacing at 45 kbps by default. Scapy checked all 20 captures for peer and server traffic, a 1,200-byte datagram payload limit and at most 6,250 server IPv4 bytes per rolling second. These measurements apply to the tested windows. Run 2 passed those checks but could not write its report. Run 3 fixed the export and repeated every trial.

Use fresh/analysis in the bundle for final results and historical/ for corrected earlier plots. Keep these datasets separate. Archive the bundle before it expires. The earlier loss-run exclusions still need an explanation from the original experimenter. No trials were excluded from run 3.

## Original review · 18 December 2026

## What the team had completed

Reviewed Phase 2 at upstream 17b5bf3 against the CSE361 Project Description. The team implemented UDP tracking, peer advertisements, RTT and loss selection, parallel requests, chunk integrity and final map validation. The repository includes a Phase 2 Mini-RFC, netem commands, logs and capture notes. The local Git base is a partial snapshot for review, without upstream history, binaries or captures.

| Historical scenario | Runs | Median completion in ms | Range of run medians in ms | Evidence |
|---|---:|---:|---:|---|
| Baseline | 7 | 3997.69 | 3974.90–4006.05 | 28/28 completed, maximum individual 4087.02 ms |
| 5% loss | 5 | 4711.01 | 4532.73–5036.96 | 20/20 completed, zero reported duplicates |
| Asymmetric delay | 5 | 6300.15 | 5916.86–6330.96 | Client 3 and 4 share 87.09–93.59%, above 75% |
| Churn | 5 | 4122.73 | 4014.35–4130.90 | 15/15 survivors completed |

Each run contributes its median across completed clients. The baseline deadline applies per client. The loss scenario has no five-second deadline. Loss has the widest spread, consistent with variable retries. These observations do not isolate the cause of each delay.

## Missing or incorrect work and changes

- The parser stored combined signaling and received chunk payload as TX and RX signaling. Renamed the fields to signaling_bytes and chunk_data_bytes. The ratio already used the right denominator.
- The parser included server ID 0 in peer RTT and loss. Both averages now exclude it. Baseline run 1 client 1 has three peer samples averaging 1.523 ms, previously 1.45 ms across four endpoints. Sender accounting now works independently of RTT availability.
- Rebuilt all three analysis CSVs from 105 client records including diagnostics. All 22 selected runs passed completion counts. The script now fails with a nonzero exit on validation problems. The updated median peer RTTs are 1.53, 2.00, 168.51 and 1.10 ms in scenario order. Refresh the original RTT PNG before using it.
- Control traffic could spend beyond available tokens. Registration, heartbeat and validation responses now wait for budget. Data still uses the paced queue. The 50,000 bit/s bucket includes IPv4 and UDP overhead by default and permits 250 bytes of burst. Waiting in the server loop could delay other packets during bursts.
- Added run_qa.py for an isolated Linux rerun and test_qa.py for offline regression tests. The existing README did not establish a complete Phase 2 runner.

## Validation and remaining evidence

Six regression tests passed under Python 3.12 covering metrics, pacing, bitmap round trips, MTU, chunk integrity and the 500 ms expiry boundary. A separate in-memory four-client smoke test validated all maps in 4094–4219 ms. This used simulated datagram queues. Windows UDP loopback timed out even in a separate self-test. WSL was unavailable. The runner passed its CLI check only.

Keep diagnostic runs visible. Loss runs 4 and 5 both show 4/4 server validations. Their client completion medians were 4917.35 and 4978.20 ms. Confirm why they were excluded with the experiment owner before claiming a methodological reason. Delay run 1 had a mapping issue and run 2 shows 1/4 validated. Churn run 1 had a failed kill trigger. The selected delay logs show IDs matching client numbers. Selection remains unchanged.

## Reproduce and close out

From the repository root, run the following on a disposable Linux VM with Python 3.10+, iproute2, tcpdump, util-linux and Matplotlib 3.9+ installed. Review the code before running the privileged namespace command.

```bash
python3 -m unittest -v tests/test_qa.py
python3 analysis/analyze_experiments.py
sudo unshare --net -- "$(command -v python3)" scripts/run_qa.py /tmp/casp-qa-01
```

Use a fresh destination each time. The runner creates five new runs per scenario, sequentially verifies IDs, captures UDP, triggers SIGKILL after client 2 logs 128 chunks and cleans up on exit. Client seeds are 1501 + client number + 10 × (run number − 1). Kernel impairments and scheduling can vary. Sequential registration may affect timing. Check actual kill timing in the trace.

1. Verify every baseline client under 5 s, every loss map validated, delay share above 75% in each run and all three churn survivors validated. Inspect timeout and rerouting after the kill. Completion counts alone cannot verify these conditions.
2. Review at least two captures per scenario. Filter udp.srcport == 5000 and sum IPv4 total lengths over sliding windows. Check against 6250 bytes per rolling second, allowing for capture timing. Confirm the permitted burst interpretation with the TA. Historical average rates alone cannot prove a hard cap.
3. Regenerate plots using the updated script. The local environment lacked Matplotlib. Keep historical and new outputs separate. Confirm the Phase 2 RFC covers procedures, reliability, experimental plan and two original mechanisms. Check the final RFC, report, slides and demo separately before Phase 3.
