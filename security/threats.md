# Teras Hub threat assessment

The trusted operator controls a dedicated privileged container. Tenants are separate emulated namespaces. The experiment tests isolation and network policy; it does not make privileged Docker a production security boundary.

| Threat | Impact | Implemented control | Demonstration |
|---|---|---|---|
| Overlapping startup/research addresses leak between tenants | Wrong organisation receives private traffic | Separate bridges, namespaces and VNIs; no tenant L3 forwarding | Distinct HTTP identities at identical addresses; simultaneous positive/negative packet captures |
| Tenant reaches building systems | CCTV/access-control compromise | No tenant gateway, separate building overlay; edge forward chain accepts transit-to-transit only | Force building routes on-link; IPv4 and IPv6 still fail |
| Unapproved application port / IPv6 bypass | Unwanted service access | Equivalent scoped default-drop nft and OpenFlow ACLs; explicit IPv6 matches | HTTP80/iperf allowed; 8080 and unlisted9090 denied for both families and backends |
| Management token absent or wrong | Unauthorised network changes | Bearer authentication, loopback binding, no Docker published ports | Real HTTP401/200 and listening socket evidence |
| Leaked credential | Management takeover | Random token generated locally, mode0600, ignored runtime directory mode0700, no access logging | Check permissions locally without printing the token; test evidence contains no token |
| Malformed or malicious intent | Misconfiguration, command injection | Real YANG validation, strict semantic checks, duplicate YAML rejection, bounded HTTP bodies, shell-free argv | Positive/negative validation tests; invalid API request changes neither kernel, accepted state nor audit |
| Backup unavailable / repeated remediation | Worse outage, oscillation | Independently pinned probes, three failures, cooldown, persisted attempt limit, no auto failback | Live both-path failure, transient, successful recovery, failure-to-verify and attempt-limit tests; deterministic boundary tests |
| Forged or unapproved VXLAN traffic | Tenant crossing through injected tunnel | Peer IPv4 source/destination AND transit ingress whitelist; other VXLAN input dropped | Unapproved core source drop counter; approved-source spoof from research tenant fails and startup capture stays empty |
| Manual drift | Unexpected forwarding or policy | Kernel discovery, rule fingerprints, API reconciliation and traffic verification | Deliberately change route, endpoint IP, MTU and ACL; detect and repair |

## Scope and limitations

VXLAN provides no encryption. The tunnel source whitelist is not cryptographic peer authentication. ACLs are stateless; ACK/RST return rules do not validate a connection, and source MAC/IP anti-spoofing inside each tenant is not provided. The comparison switch protects the st1 path; the remaining endpoints deliberately have no per-application ACL. ICMP and necessary IPv6 ND/control messages remain permitted.

The bearer token trusts any process that can read it, particularly root in the container or on the VM. This is acceptable for a local single-operator university lab. Do not publish port8040; an approved remote management design would require TLS, access scoping and privilege separation.

The pipeline audits partial failures instead of claiming atomic rollback. Unknown structural interfaces require explicit rebuild. Supported address, route, MTU, attachment, forwarding and policy drift is repaired; arbitrary foreign nftables tables are not deleted automatically. A foreign drop table is deliberately used to prove that live verification fails honestly. Unexpected firewall rules need operator diagnosis.

ICMP probes do not measure physical resilience; all components share the VM/kernel. Epoch-based persisted cooldown assumes a trustworthy host clock. Monitoring is one foreground process; stopping it stops automatic reaction. A process supervisor is a possible later improvement, not an assessment dependency.
