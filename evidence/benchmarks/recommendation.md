# Measured C3 comparison and recommendation

5 paired repetitions; alternating backend order; 20 warmed pings per family; TCP iperf3 2 seconds per family; API update time includes validation, discovery, application and traffic verification; default single stream; no concurrent benchmark tasks.

| Mean ± sample standard deviation | nftables bridge | OVS OpenFlow 1.3 |
|---|---:|---:|
| IPv4 RTT (ms) | 0.1506 ± 0.0123 | 0.1526 ± 0.0143 |
| IPv4 received throughput (Gbit/s) | 28.4317 ± 1.3602 | 30.5593 ± 0.0963 |
| IPv6 RTT (ms) | 0.1806 ± 0.0192 | 0.1828 ± 0.0224 |
| IPv6 received throughput (Gbit/s) | 28.5481 ± 0.4104 | 29.9903 ± 0.4474 |
| Add policy via API (ms) | 1129.6 | 1129.8 |
| Remove policy via API (ms) | 1117.3 | 1109.4 |
| ACL entries including drop | 12 | 45 |

## Reading the recorded results

Relative to nftables, mean OVS receiver throughput changed by +7.5% for IPv4 and +5.1% for IPv6 in this run. Observed RTT ranges in milliseconds (nftables vs. OVS) were IPv4 0.135–0.165 vs. 0.137–0.175 and IPv6 0.151–0.200 vs. 0.153–0.214. Mean OVS API times differed by +0.2 ms for adding policy and -7.9 ms for removing it.

Compare the [summary](summary.json) with the [per-trial data](raw.json) or the original iperf3 output for trial 0 ([nftables IPv4](nft-0-ipv4-iperf.json) and [OVS IPv4](ovs-0-ipv4-iperf.json)). In each iperf3 file, `end.sum_received.bits_per_second` is the receiver’s measurement.

## Backend recommendation

Both backends pass the same live IPv4/IPv6 HTTP80/iperf5201 allow and HTTP8080/unlisted9090 deny checks. Unlisted UDP is also checked negatively by destination capture in the acceptance suite. Per-trial rule dumps retain actual hit/drop counters.

Recommend nftables as the small lab default for its compact scoped rules and set expressions. OVS remains available when explicit per-port match/action visibility is the priority.

Manageability: both use the same intent/API, atomic rule-set replacement and no controller daemon. nft uses two scoped chains and fewer entries. OVS uses fixed ofports, secure fail mode and OpenFlow 1.3 bundle replacement; separate direction, protocol, ICMP type and ACK/RST matches produce more entries. Backend replacement briefly disconnects st1. Both repair a detached access port through reconciliation.

Limits: throughput is memory/CPU forwarding inside one VM, not physical link capacity. Five two-second single-stream trials are a small project comparison, not a general performance result. RTT variability and host scheduling can dominate differences. API times include validation, discovery, install and live all-tenant verification, not only raw rule insertion. No other live experiment runs concurrently. Raw ping and iperf outputs, alternating order and sample variability are retained.
