# Teras Hub technical report draft

The team reviews this technical draft before converting it to a PDF of at most eight pages, with raw evidence in appendices. Students supply individual reflections and accounts of their contributions.

## Client problem and design

Teras Hub must separate a startup, a university research group using the startup's addresses, and the building's systems. The next engineer must be able to change the lab safely through code and detect a broken path. The design uses four persistent dual-stack router namespaces in a diamond, six endpoints, and separate tenant bridges/VXLAN VNIs. The edge loopbacks provide stable IPv4 VTEP identities. See architecture.md for the diagram and allocation.

The existing Ubuntu/Docker image is retained. Named namespaces with explicit static routes are chosen over a dynamic routing stack to keep the baseline inspectable. All network source and accepted-state files survive container recreation through the repository bind mount. Scope is a small shared-kernel lab; it does not claim physical redundancy.

## C1 and C4: safe changes

A canonical YAML instance is validated by a written YANG 1.1 model, pyang, yanglint and Python semantics. YANG rejects missing fields, unknown nodes, bad references, duplicate keys/VNIs and ranges. Python checks allocated blocks, subnet and endpoint consistency, topology invariants, policy conflicts, MTU overhead and conflicts within each tenant while allowing inter-tenant address overlap.

The local authenticated API validates, discovers, computes a read-only plan, applies differences under a writer lock, verifies actual state/traffic and audits results. Identical intent is a no-op. Manual route, address, MTU and policy changes are detected and repaired. A valid structural change is rejected without explicit rebuild authorization. Concurrent requests are serialized. Failures preserve the previous accepted intent and expose partial kernel changes; there is no atomic rollback claim.

## C2: infrastructure and isolation

Primary traffic traverses core1; backup traverses core2. IPv4 and IPv6 are routed in the underlay; IPv4 VXLAN carries both tenant address families. Startup and research deliberately use identical endpoint addresses. Separate service identities and simultaneous positive/negative captures establish correct destination identity and absence of research delivery during startup requests. Forced on-link access to building prefixes fails for both families.

Packet captures show VNIs 40100/40200/40300. The MTU tests show an inner IP ceiling 1450 and outer IPv4 length 1500, consistent with 50 bytes of encapsulation overhead. Oversized DF probes are rejected. Live results and actual endpoint state are under evidence/baseline.

## C3: comparison

Both Linux bridge/nftables and OVS/OpenFlow 1.3 implement the same scoped stateless ACL. ARP, IPv6 control and diagnostics are permitted. TCP 80 and 5201 are allowed; TCP 8080 and unlisted services are denied. Direction-specific ACK/RST rules carry returns. Only one backend is active at a time.

Five paired trials alternate backend order on the same VM and endpoints, with warmed RTT samples, single-stream two-second TCP iperf and full-pipeline policy update timing. See evidence/benchmarks/recommendation.md for the generated values, variability, rule counts and recommendation. OVS measured higher throughput in this run; RTT ranges overlap and API update timing is close. We retain nft as the small lab default for compact operation, with OVS available when its match/action visibility or measured throughput is preferable. This recommendation requires team review and explanation using the raw evidence.

## C5: monitoring and bounded remedy

Pinned source/destination loopback pairs measure primary and backup independently. The foreground monitor displays reachability, RTT and transit counters. Three consecutive failures, a healthy backup, a 60-second cooldown and one attempt per incident gate automatic switching. The attempt is persisted before application; a verified switch installs a validated backup override. Ordinary synchronization respects it. There is no automatic failback; operator restore checks primary and resets the incident while retaining cooldown history.

Actual failure detection and recovery times are in evidence/baseline/recovery.json and docs/completion.md. Both tenant address families are verified after recovery. Live tests cover unavailable backup, transient failure, repeat prevention, override persistence and failed verification. Deterministic tests cover exact cooldown/threshold boundaries separately.

## C6: security and limits

The API listens only on container loopback with bearer authentication, a locally generated 0600 token and no published Docker port. Configuration is strict and subprocess execution uses bounded argument vectors. Tenant L3 routing is blocked. Tunnel input requires approved VTEP addresses and transit ingress; unapproved packets and an approved-source spoof from a tenant are rejected in actual tests. Both ACL backends deny the same IPv4/IPv6 services.

The complete risk/control matrix is in security/threats.md. VXLAN is unencrypted; ACLs are stateless; root inside the privileged container is trusted. A foreground monitor can be stopped. Foreign firewall changes are diagnosed through failed live verification rather than indiscriminately deleted.

## Curveball · Interrupted failover

After a scoped Core1 fault and three failed primary polls, the actual API writer was killed before Edge2's first backup write. Both IPv4 and IPv6 route lookups showed Edge1 using Core2 and Edge2 using Core1. Primary failed its pinned probe and backup passed. All 12 tenant ping attempts failed. Accepted state still indicated primary and the monitor had already consumed its attempt. Restart without recovery handling left the monitor at its attempt limit, and ordinary apply rewrote Edge1 to the unhealthy primary before verification failed. [Original lab evidence](../evidence/curveball/original-interruption.json)

Always completing the switch ignores a possible backup failure during controller downtime. Always restoring primary reproduced the outage. The selected journal records previous and intended configuration before writes, then reconciles using fresh route observations and path probes. The pipeline switched to backup after restart, held during an induced both-path outage, and verified both edges, both families and allowed TCP before marking the move committed. The automated live regression recreates the actual kill and asserts that the split is detected. The design lesson is that serialization and acceptance-after-verification need a durable record of unfinished work to guide the next writer. [ADR](adr/08-interrupted-controller-recovery.md) · [Technical report and reproduction](curveball.md) · [Live recovery evidence](../evidence/curveball/recovered-interruption.json)

## Submission and authorship

Team must identify the allocated block owner and agreed collaboration arrangements. Each member reviews and presents the component they will own. The baseline and curveball implementation, tests, lab experiments and technical draft were AI-assisted. Complete the README AI-use declaration as work evolves. Submit the reviewed repository, PDF and working presentation link by 1 January 2027; each student separately supplies their own reflection and peer ratings.
