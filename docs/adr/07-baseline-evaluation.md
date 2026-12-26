# Baseline evaluation and evidence-led updates

Recorded during implementation and live testing, 14 December 2026. This is not the lecturer's forthcoming curveball ADR.

The six initial component decisions are committed in 97b663a. Implementation experiments exposed three practical issues: transit-sourced diagnostics lacked return routes, Linux admin-down removed static routes/IPv6 addresses, and a peer-only tunnel whitelist could accept a tenant forging the peer address.

For routing, compare pinning all diagnostic sources to loopbacks against adding complete remote transit-subnet routes. Choose complete routing because normal underlay diagnostics should also work. For admin-down, compare indiscriminately rebuilding/re-enabling failed links against observing offline resources and restoring their configuration through the API on recovery. Choose the latter so failover cannot undo the injected failure or claim the failed path is healthy. IPv6 keep_addr_on_down and scoped route restoration handle kernel behavior directly.

For tunnel trust, compare source-address matching alone against source/destination plus ingress-interface constraints and transit-only L3 forwarding. Choose the latter; the live crafted-peer-spoof test checks the exact bypass and confirms no delivery into startup. These controls add small rulesets without changing the topology or image.

The policy switch must repair attachments as well as rules. A detached comparison port is detected by live fingerprints and reattached through the same API pipeline for both backends. The safety tests retain intentional partial-failure evidence instead of treating command exit status as success.

Five paired C3 trials inform the recommendation in evidence/benchmarks/recommendation.md. OVS has higher measured same-VM throughput in the initial run, while RTT ranges overlap and API update times are close. The small lab keeps nft as default for fewer ACL entries and compact operation; choose OVS if its measured forwarding advantage or explicit per-port match/action visibility is more valuable. The final recorded dataset is refreshed after the attachment repair change.

Costs remain a shared VM/kernel failure domain, static topology, stateless return matching, synchronous local management and no transactional rollback. More complexity is warranted only by a demonstrated curveball requirement. The later lecturer curveball has its own [decision record](08-interrupted-controller-recovery.md) and [lab evidence](../curveball.md).

A final clean-container run without preflight exposed an iproute2 startup edge case: `ip -j netns list` emits empty output when /run/netns has never existed. Treat that specific empty result as an empty inventory; do not require a preparatory test to create runtime directories. A deterministic parser test and a direct clean-container start verify the fix. This differs from the previously verified recreate → preflight → startup sequence.
