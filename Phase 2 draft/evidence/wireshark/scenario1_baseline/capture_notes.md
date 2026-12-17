# Wireshark Capture Evidence

## Scenario 1 — Baseline

**Validation run:** Run 8 (additional capture-validation run)

**Capture interface:** WSL loopback (`lo`)

**Capture filter:** `udp`

**File:** `scenario1_baseline/run8.pcap`

### Verified observations
- Direct UDP communication between client endpoints was captured.
- Peer-to-peer packets were observed without using server port 5000.
- A 58-byte UDP payload was inspected.
- The packet contained the `KMAP` protocol signature.
- The message-type field was `0x07`, confirmed in `protocol.py` as `CHUNK_DATA`.
- The capture reported 2,979 packets captured and zero packets dropped by the kernel.

### Statistical treatment
Run 8 is an additional evidence-validation run. It is not included in the existing statistical analysis, which uses the previously selected runs.

## Additional Baseline Evidence — Run 9

A second full-UDP packet capture was recorded as an evidence-only baseline run.

- **Capture file:** `run9.pcap`
- **Capture interface:** `lo` (WSL loopback)
- **Capture filter:** `udp`
- **Total UDP packets:** 2,989
- **Packets involving server port 5000:** 688
- **Packets not involving server port 5000:** 2,301
- **Clients completed:** 4 out of 4
- **Duplicate chunks:** 0
- **Kernel packet drops:** 0

All four clients completed successfully. Their P2P transfer ratios ranged from 73.0% to 74.2%.

The capture includes UDP traffic beyond the server port, providing additional evidence of peer-to-peer communication.

**Note:** Run9 is an evidence-validation capture. It is not part of the selected statistical runs and is excluded from the analysis.