# ADR-004: C4 — API-driven idempotent reconciliation

**Status:** Proposed for design review; implementation evidence pending.  
**Recorded:** 2026-12-11 (confirm at team review)  
**Owner:** C1 / C4

## 1. Context — what and why?
Manual changes can diverge from intent, repeat unnecessary commands or leave partially configured network state. Teras Hub needs a predictable management interface.

## 2. Options considered
1. Direct imperative shell/Python commands on every apply.
2. FastAPI REST interface with discover–plan–apply–verify reconciliation.
3. NETCONF/RESTCONF server and standard management stack: more protocol fidelity but additional integration effort.

## 3. Decision and evidence
Choose option 2. Validate the complete intent before mutation; discover real routes, interfaces and policy state; calculate changes; apply only differences through a single authorized writer; verify live results and audit outcomes. The plan is read-only. A repeated identical reconciliation should perform zero network mutations. Keep desired and effective path separate when a validated recovery override is active. Serialize writes and report partial failures rather than falsely claiming success.

Evidence available: FastAPI imports passed reference preflight; YANG smoke validation passed. RFC 8342 distinguishes intended and operational state, and RFC 9110 explains idempotent effects. Our custom REST API is not claimed to implement RESTCONF or NMDA.

Pending: invalid input causes no mutations; second apply yields zero changes; inject route or ACL drift and verify correction; test failed apply and audit.

## 4. Costs and reconsideration
Live discovery and error handling are harder than replaying commands. A lock limits concurrent writes and the management service is a local dependency. Revisit a standard management protocol if external device interoperability is required.

**Sources:**
- https://www.rfc-editor.org/rfc/rfc8342
- https://www.rfc-editor.org/rfc/rfc9110

**Existing evidence:** `evidence/environment/reference-preflight.txt` (`env-v0.1`).
