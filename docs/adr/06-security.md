# C6: Local management and bounded trust

Decision recorded during implementation, 14 December 2026.

Options: unauthenticated container-wide HTTP, or loopback-only authenticated HTTP. Choose loopback binding plus a random local bearer token (mode 0600 inside ignored mode-0700 runtime). No port publishing. Shell-free command vectors, strict schema/semantic checks and request-size limits constrain malicious intent. Separate tenant namespaces/bridges/VNIs prevent address overlap from becoming reachability. Both ACL backends enforce IPv4 and IPv6. VTEPs accept VXLAN only from the configured peer loopback.

Evidence will include unauthenticated API rejection, allowed/denied dual-stack service tests, wrong-tenant identity rejection and tunnel-filter counters. The threat assessment documents remaining risks.

Cost: root inside a privileged educational container remains trusted; the bearer token does not protect against a hostile host administrator. VXLAN is not encrypted. Source-address ACLs do not authenticate a VTEP cryptographically. Use TLS and privilege separation if management leaves the local container.

Implementation evidence update: peer source filtering alone could admit a tenant forging the peer address. Input now requires a transit interface as well, and the edge forwarding chain permits only transit-to-transit routing. A crafted approved-source VXLAN packet from research toward the startup VNI is a dedicated live negative test. This finding predates the lecturer scenario documented in [ADR 08](08-interrupted-controller-recovery.md).
