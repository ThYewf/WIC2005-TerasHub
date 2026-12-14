# C2: Routed namespaces and separate VXLAN bridges

Decision recorded during baseline implementation, 14 December 2026.

Teras Hub needs overlapping startup/research addresses and a real backup path.
Options: Mininet's transient hosts and a controller; persistent named Linux namespaces with static routing. Choose the latter for directly inspectable dual-stack state in the existing single container. Four routers and six endpoints keep the assessment understandable. IPv4 loopbacks anchor three VNIs; separate bridges carry dual-stack payloads. No tenant bridge has a routed address.

Initial evidence: existing image passes all 12 preflight checks on the reference VM. Live topology tests will be recorded under evidence/baseline before this choice is considered verified.

Cost: static route generation and resource lifecycle belong to our code. We do not model dynamic routing convergence or physical failure domains. Reconsider with more routers or a curveball requiring routing protocols. MTU is 1500 underlay and 1450 tenant because IPv4/UDP/VXLAN and inner Ethernet consume 50 bytes.

Implementation evidence update: tests exposed missing return routes for transit-sourced pings; route generation now includes every remote transit subnet. Linux admin-down deletes interface routes; the reconciler observes offline transit links, leaves them unavailable during failover, and repairs their configuration through the API when restored. IPv6 keep_addr_on_down is set for project resources. Live tests cover these exact transitions.
