# ADR-005: C5 — Active monitoring and bounded failover

**Status:** Proposed for design review; implementation evidence pending.  
**Recorded:** 2026-12-11 (confirm at team review)  
**Owner:** C5 / C4

## 1. Context — what and why?
A primary transit failure can interrupt all tenant VXLANs. Interface-up alone does not prove end-to-end reachability, and probing only the active path cannot verify a standby path.

## 2. Options considered
1. Manual ping and operator-initiated route changes.
2. Python periodic active probes with API-driven bounded recovery.
3. OSPF/BFD-style automatic routing convergence or a larger monitoring platform.

## 3. Decision and evidence
Choose option 2. Collect actual link/route state using ip -j and active ICMP measurements using subprocess with timeouts. Pin primary probes 10.40.0.31 ↔ .32 via core1 and backup probes .41 ↔ .42 via core2 in both directions. Start with nominal two-second polling, three consecutive confirmed primary failures, healthy backup required, one attempt per incident and 60-second cooldown. Unknown state or both paths failed means alert only. C4 rechecks eligibility, switches both directions and verifies routes and tenant reachability. Preserve a validated operational override; no automatic failback.

Evidence available: preflight demonstrated basic ping and namespace access. Cisco IP SLA documentation supports active ICMP reachability/response-time monitoring as a technique; no Teras Hub failover has yet been measured.

Pending: shut a primary transit link; measure detection and service recovery time and packet loss; test transient failure, unavailable backup, verification failure, repeated requests and reconciliation after recovery.

## 4. Costs and reconsideration
Polling introduces detection delay and probe traffic; static failover needs careful route coordination. A healthy ICMP path does not guarantee application health, so verify tenant traffic. Revisit thresholds after measurements or use faster/standard routing mechanisms if scale or recovery targets demand them.

**Sources:**
- https://www.cisco.com/c/en/us/td/docs/routers/ios-xe/ip-addressing/ip-addressing/m_sla_icmp_echo.html

**Existing evidence:** `evidence/environment/reference-preflight.txt` (`env-v0.1`).
