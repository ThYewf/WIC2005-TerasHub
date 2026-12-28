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

OVS received about 7.5% more IPv4 throughput and 5.1% more IPv6 throughput than nftables in this run. Those percentages compare the means in [summary.json](summary.json), using nftables as the baseline. The observed RTT ranges overlap for both address families. Mean policy add time differs by less than 1 ms, and mean removal time differs by about 8 ms.

To check a measurement against the source, open the [recorded trial data](raw.json) or compare the matching output files, such as [nftables IPv4 throughput, trial 0](nft-0-ipv4-iperf.json) and [OVS IPv4 throughput, trial 0](ovs-0-ipv4-iperf.json). In each iperf3 file, `end.sum_received.bits_per_second` is the receiver's measurement.

## Backend recommendation

Both backends pass the same live IPv4/IPv6 HTTP80/iperf5201 allow and HTTP8080/unlisted9090 deny checks. Unlisted UDP is also checked negatively by destination capture in the acceptance suite. Per-trial rule dumps retain actual hit/drop counters.

Recommend nftables as the small lab default for its compact scoped rules and set expressions. OVS remains available when explicit per-port match/action visibility or the measured forwarding performance is the priority. This recommendation trades implementation simplicity against the measured results; it does not assume nftables is faster. The team should review the table and raw distributions before adopting the recommendation.

Manageability: both use the same intent/API, atomic rule-set replacement and no controller daemon. nft uses two scoped chains and fewer entries. OVS uses fixed ofports, secure fail mode and OpenFlow 1.3 bundle replacement; separate direction, protocol, ICMP type and ACK/RST matches produce more entries. Backend replacement briefly disconnects st1. Both repair a detached access port through reconciliation.

Limits: throughput is memory/CPU forwarding inside one VM, not physical link capacity. Five two-second single-stream trials are a small project comparison, not a general performance result. RTT variability and host scheduling can dominate differences. API times include validation, discovery, install and live all-tenant verification, not only raw rule insertion. No other live experiment runs concurrently. Raw ping and iperf outputs, alternating order and sample variability are retained.
