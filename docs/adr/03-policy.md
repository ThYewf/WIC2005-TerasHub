# C3: Equivalent stateless ACLs

Decision recorded during baseline implementation, 14 December 2026.

Compare access control on exactly one two-port path, using Linux bridge/nftables versus OVS/OpenFlow 1.3. Alternatives include comparing routed failover or introducing a P4 toolchain. ACLs allow a small, dual-stack, repeatable comparison using the installed image.

Choose explicit protocol/port match-action rules, default drop within the comparison scope, and direction-specific ACK/RST return rules. No controller daemon or conntrack is needed. Backend changes briefly disconnect the access path. ND and ICMP errors remain allowed. Measurements, including repeated RTT, throughput, update duration, counters and correctness, must determine the final recommendation; none is assumed here.

Cost: a stateless return rule can accept forged ACKs. This is an educational ACL, not a stateful firewall. Non-startup tenants are isolated but do not traverse this comparison switch. Reconsider stateful controls if the threat model requires tracking sessions.
