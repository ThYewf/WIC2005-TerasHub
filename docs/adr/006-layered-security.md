# ADR-006: C6 — Scoped tenant and management security

**Status:** Proposed for design review; implementation evidence pending.  
**Recorded:** 2026-12-11 (confirm at team review)  
**Owner:** C6 / C1 / C4

## 1. Context — what and why?
Overlapping tenants share infrastructure. Risks include cross-tenant leakage, unauthorized service access, IPv6 policy bypass, unauthorized management changes and unsafe automated actions.

## 2. Options considered
1. Rely on VNI isolation alone.
2. Layered isolation, scoped default-deny ACL, validated and authenticated management, and bounded remediation.
3. Add encrypted tunnels, strong identity infrastructure and dedicated security appliances.

## 3. Decision and evidence
Choose option 2 for the lab. Use separate tenant namespaces/bridges/VNIs and no inter-tenant routing. Apply equivalent IPv4/IPv6 ACLs on the startup policy path. Restrict VTEP peers/UDP 4789 on the underlay where appropriate; bind API to container loopback, require a secret token for protected operations, validate changes and audit them without logging secrets. Use narrowly scoped subprocess commands and no untrusted shell interpolation. Keep recovery bounded.

Evidence available: preflight showed IPv4/IPv6 reachability, rule installation and invalid sample YANG rejection. OWASP API Security identifies broken authentication as a risk. These results establish prerequisites, not security effectiveness.

Pending: prove tenant identity/isolation, blocked services over both IP families, unauthorized API rejection with zero changes, and rejected unexpected tunnel traffic; test unsafe recovery requests.

## 4. Costs and reconsideration
ACLs cover the selected path, not every endpoint. VXLAN is not encryption; privileged Docker/root and a compromised trusted host are outside the isolation guarantee. Loopback tokens are a lab control, not production-grade identity or TLS. Revisit encryption, stronger authentication and additional policy placement if the threat model expands.

**Sources:**
- https://www.rfc-editor.org/rfc/rfc7348
- https://api-security.owasp.org/editions/2023/en/0xa2-broken-authentication/

**Existing evidence:** `evidence/environment/reference-preflight.txt` (`env-v0.1`).
