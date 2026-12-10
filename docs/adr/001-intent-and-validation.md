# ADR-001: C1 — Declarative intent and validation

**Status:** Proposed for design review; implementation evidence pending.  
**Recorded:** 2026-12-11 (confirm at team review)  
**Owner:** C1 / C4

## 1. Context — what and why?
Teras Hub needs one readable desired configuration for tenant names, VNIs, address ranges, selected path and ACLs. An invalid change must not reach the running network. Startup and research intentionally share addresses, so global IP uniqueness would be incorrect.

## 2. Options considered
1. YAML with Python-only validation: simple, but constraints become application-specific.
2. YAML with YANG 1.1 and supplementary Python checks: explicit network schema and reusable validation.
3. Manual device commands: fast initially, but difficult to reproduce and audit.

## 3. Decision and evidence
Choose YAML + YANG 1.1. Convert YAML to RFC 7951-compatible JSON for yanglint; use pyang to check the schema. Enforce required fields, valid VNIs, unique tenant names/VNIs and references in YANG; use Python for address containment and other cross-field checks that are awkward in YANG. Permit overlap across isolated tenants, not duplicate endpoints within one tenant. Reject invalid input before any network mutation, including at the API boundary.

Evidence available: reference preflight check 11 accepted a valid VNI and rejected VNI 0. This is a toy schema test, not the Teras Hub model. RFC 7950 defines YANG constraints; RFC 7951 specifies JSON encoding.

Pending: test the real valid intent, duplicate VNI, out-of-range address, invalid reference and intentional overlap; show zero mutations on rejection.

## 4. Costs and reconsideration
Maintaining schema and conversion code adds effort; Python checks must stay consistent with the model. Revisit if the curveball requires incompatible model changes; prefer a compatible revision. Do not replace schema validation with ad hoc checks unless the course requirement changes.

**Sources:**
- https://www.rfc-editor.org/rfc/rfc7950
- https://www.rfc-editor.org/rfc/rfc7951

**Existing evidence:** `evidence/environment/reference-preflight.txt` (`env-v0.1`).
