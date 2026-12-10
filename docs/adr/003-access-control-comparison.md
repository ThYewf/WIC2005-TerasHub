# ADR-003: C3 — Static ACL versus OpenFlow access control

**Status:** Proposed for design review; implementation evidence pending.  
**Recorded:** 2026-12-11 (confirm at team review)  
**Owner:** C3

## 1. Context — what and why?
Startup employees on floor 1 need access to a normal service on floor 2, but not its admin service. We must implement the same job twice, measure both and recommend one.

## 2. Options considered
1. Linux bridge with static nftables bridge-family rules.
2. Open vSwitch with OpenFlow 1.3 match-action rules.
3. P4/BMv2 for a custom programmable packet-processing pipeline.

## 3. Decision and evidence
Choose options 1 and 2 for the comparison, not OpenFlow versus P4. Use the same two-port policy attachment between st1 and edge1; only one backend is active at a time. Permit ARP, required IPv6 ND/control traffic, echo and TCP 80/5201 with corresponding reverse traffic; deny TCP 8080 and unlisted traffic. Both policies are stateless. Python installs OpenFlow via ovs-ofctl; no separate controller framework is needed for this initial design.

Evidence available: preflight checks 9 and 10 installed an OpenFlow drop rule and an nftables bridge rule. The OVS and nftables documentation supports these mechanisms. This establishes feasibility only, not comparative correctness or performance.

Pending: verify listeners, test allowed/denied IPv4/IPv6 traffic and counters; measure RTT, TCP throughput and verified policy update time over five repeated runs per backend under equivalent conditions. Report median and range. Recommend a backend after results; no winner claimed yet.

## 4. Costs and reconsideration
Two backends require maintenance and equivalent return/control-traffic rules. Results compare complete software enforcement paths, not protocol speed in isolation. P4 adds a compiler/target and is unnecessary for standard header matches. Revisit P4 for custom parsing or a backend choice if evidence favours another option.

**Sources:**
- https://docs.openvswitch.org/en/stable/faq/openflow/
- https://www.openvswitch.org/support/dist-docs/ovs-ofctl.8.html
- https://wiki.nftables.org/wiki-nftables/index.php?title=Bridge_filtering

**Existing evidence:** `evidence/environment/reference-preflight.txt` (`env-v0.1`).
