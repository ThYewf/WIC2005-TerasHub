# ADR-002: C2 — Redundant routed underlay and tenant overlays

**Status:** Proposed for design review; implementation evidence pending.  
**Recorded:** 2026-12-11 (confirm at team review)  
**Owner:** C2

## 1. Context — what and why?
Two floors need cross-floor connectivity, redundant transport and isolation for three tenants, two of which use identical IPv4 and IPv6 addresses.

## 2. Options considered
1. End-to-end VLANs over a switched topology: simpler Layer 2 extension but less aligned with a routed underlay.
2. Linux VXLAN over a routed diamond: independent L2 overlays on shared L3 transport.
3. Dynamic routing (e.g. OSPF) versus explicit static primary/backup routes for the underlay.

## 3. Decision and evidence
Choose four Linux router namespaces (edge1, edge2, core1, core2), explicit static paths and three Linux VXLAN overlays (VNIs 40100, 40200, 40300). Startup/research use 10.40.100.0/24 and fd00:3540:100::/64; building uses 10.40.200.0/24 and fd00:3540:200::/64. Separate bridges per tenant at each edge; no inter-tenant routing. Use IPv4 VTEP transport with dual-stack tenant traffic. Start with underlay MTU 1500 and tenant MTU 1450, verify experimentally.

Evidence available: reference preflight checks 3–7 and 12 verified namespaces, veth IPv4/IPv6, bridge/VXLAN creation and basic Mininet forwarding. RFC 7348 explains VXLAN L2-over-L3 encapsulation.

Pending: capture UDP 4789, verify each tenant over both paths, prove overlapping tenant identity and isolation using service responses/captures, and test MTU.

## 4. Costs and reconsideration
VXLAN adds encapsulation overhead and troubleshooting complexity. Static routing requires coordinated updates in both directions. Edge routers remain single points of failure; VXLAN does not encrypt traffic. Revisit dynamic routing if the topology grows or autonomous convergence becomes required.

**Sources:**
- https://www.rfc-editor.org/rfc/rfc7348
- https://docs.kernel.org/networking/vxlan.html

**Existing evidence:** `evidence/environment/reference-preflight.txt` (`env-v0.1`).
