# Wireshark and PCAP Evidence

Captures were recorded on the WSL loopback interface (`lo`).

The additional evidence-validation captures for Scenario 1 (runs 8 and 9) and Scenario 2 (runs 8 and 9) use the full UDP capture filter to include server and peer traffic. Some older experiment PCAPs were captured with a server-port-only filter and are retained as historical experiment artifacts.

## Scenario 1 – Baseline

Location: scenario1_baseline/

- run8.pcap: Full UDP capture.
- p2p_overview.png: Overview of peer-to-peer traffic.
- chunk_data_packet.png: Example KMAP CHUNK_DATA packet.
- capture_notes.md: Capture details and validation notes.

- run9.pcap: Additional full-UDP baseline evidence capture.
- All four clients completed successfully; duplicate chunk count was zero.
- 2,989 UDP packets captured, including 2,301 packets not involving server port 5000.

## Scenario 2 – Moderate Packet Loss (5%)

Location: scenario2_packet_loss/

- run8.pcap and run9.pcap: Additional validation captures.
- chunk_data_packet_run8.png: Direct peer-to-peer packet evidence.
- chunk_data_packet_run9.png: Direct peer-to-peer packet evidence.
- All four clients completed in both runs.
- Duplicate chunk count was zero in both runs.

## Scenario 3 – Asymmetric Delay

Location: scenario3_asymmetric_delay/

- Original captures: data/experiments/scenario3_asymmetric_delay/run3 and run4.
- chunk_data_packet_run3.png
- chunk_data_packet_run4.png
- Both captures contain direct peer-to-peer UDP traffic.

## Scenario 4 – Peer Churn

Location: scenario4_peer_churn/

- Original captures: data/experiments/scenario4_peer_churn/run2 and run3.
- chunk_data_packet_run2.png
- chunk_data_packet_run3.png
- Server logs confirm Peer 2 was pruned as inactive.
- Three surviving peers completed successfully in both runs.

## Notes

The additional Scenario 1 runs 8–9 and Scenario 2 runs 8–9 are evidence-validation runs. They are excluded from primary statistical analysis.

The original selected statistical runs remain unchanged.
