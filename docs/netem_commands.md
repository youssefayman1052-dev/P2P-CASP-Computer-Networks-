# Network Impairment Configuration

All experiments use the WSL2 loopback interface (`lo`).

## 1. Baseline

No network impairment.

```bash
sudo tc qdisc del dev lo root 2>/dev/null
sudo tc qdisc show dev lo
```

## 2. Moderate Packet Loss (5%)

```bash
sudo tc qdisc del dev lo root 2>/dev/null
sudo tc qdisc add dev lo root netem loss 5%
sudo tc qdisc show dev lo
```

Cleanup:

```bash
sudo tc qdisc del dev lo root
```

## 3. Asymmetric Delay

Clients 1 and 2 use UDP ports 15001 and 15002.

Apply 100 ms delay with 20 ms variation:

```bash
sudo tc qdisc del dev lo root 2>/dev/null
sudo tc qdisc add dev lo root handle 1: prio bands 3
sudo tc qdisc add dev lo parent 1:1 handle 10: netem delay 100ms 20ms

for port in 15001 15002; do
    sudo tc filter add dev lo protocol ip parent 1: prio 1 u32 \
        match ip protocol 17 0xff \
        match ip sport "$port" 0xffff flowid 1:1

    sudo tc filter add dev lo protocol ip parent 1: prio 1 u32 \
        match ip protocol 17 0xff \
        match ip dport "$port" 0xffff flowid 1:1
done
```

Verify:

```bash
sudo tc qdisc show dev lo
sudo tc filter show dev lo parent 1:
```

Cleanup:

```bash
sudo tc qdisc del dev lo root
```

## 4. Peer Churn

No netem impairment is applied.

Client 2 is terminated at 128/256 chunks (50%).

Kill events are recorded in:

`data/experiments/scenario4_peer_churn/runN/kill_event.txt`

## 5. Final Cleanup

```bash
sudo tc qdisc del dev lo root 2>/dev/null
sudo tc qdisc show dev lo
sudo tc filter show dev lo
```

Expected clean state: default `noqueue` root qdisc, with no custom filters.

## Notes

- Interface: `lo`
- UDP protocol number: 17
- Packet loss: 5%
- Asymmetric delay: 100 ms ± 20 ms
- Delayed client ports: 15001 and 15002
