# 08 · Recover interrupted path changes using fresh observations

**Accepted, 26 December 2026.** The lecturer asked how to decide whether to finish, reverse or wait after the controller stops during failover. [Official brief, Step 3](https://firdaussahran.github.io/wic2005/mini-project/#step-3--handle-the-curveball)

## Evidence

On baseline `a68f8ed`, Core1's end of `l1` was disabled and the foreground monitor reached its third failed primary sample. An instrumented API process stopped immediately before Edge2's first backup route write. It was then killed with SIGKILL. Edge1 selected Core2 (`l3`) for both remote loopbacks while Edge2 still selected Core1 (`l2`). Pinned primary probes failed and pinned backup probes passed. All 12 tenant ping checks and all attempted HTTP connections failed during the split. The accepted path was still primary, with no backup override. After restart, monitoring reported `attempt_limit`. Ordinary apply rewrote Edge1 to the failed primary and then reported failed verification. [Baseline interruption data](../../evidence/curveball/original-interruption.json)

The route writes were sequential. The lock serialized them with other requests, and process death released it. The monitor had already persisted its one attempt, while accepted configuration and override were written only after verification. There was no record for the next writer to distinguish an interrupted change from ordinary drift.

## Alternatives

| Option | Advantage | Failure mode and implementation cost |
|---|---|---|
| A. Always complete backup | Would have restored service in the recorded incident. The override could then survive synchronization. | Backup health can change while management is offline. Completing regardless can move both edges onto a failed path. Requires a durable indication that backup was intended. |
| B. Always restore accepted primary | Low implementation cost because ordinary apply already knows the accepted configuration. | The baseline experiment did this and still had no tenant connectivity. A successful write can reinforce the failed selection. |
| C. Journal the path change and reconcile using current evidence | Recovers the original decision when the target is still healthy, allows safe restoration when only the previous path is healthy, and can hold when evidence is insufficient. | Requires a persistent lifecycle, fresh route and health reads, broader verification, and a retry budget. Readers can observe a transient split during the writes. |

## Decision

Choose C. Persist the validated previous and target configuration, overrides, paths, identity and reason before modifying routes. Track completed changes and verification separately from acceptance. A final journal replacement marks commit after both acceptance files have been replaced. An unfinished record takes precedence over either acceptance file, including after a kill between the two writes.

Recovery reads both edge tables through source-qualified route lookups and runs fresh independently pinned path probes. It prefers the recorded target if healthy, otherwise restores the previous path only if that path is healthy. If both probes fail, record a wait and alert. Verify route destinations, next hops and interfaces, pinned health, all tenant pings from both floors, and allowed TCP connections before committing. Existing live tests continue to verify policy enforcement and isolation.

One automatic continuation is available per interrupted operation. Its use is persisted before writes. A reported verification failure or exhausted continuation requires explicit authenticated recovery, with a cooldown between operator recovery attempts. The original automatic incident remains consumed and a committed backup stays selected until operator failback. Project link repair can restore probe prerequisites without choosing edge routes while an operation is pending.

## Limits

The lab uses one controller and runtime directory. Each file replacement is atomic for process interruption, and the journal coordinates interpretation of the separate files. Kernel route updates are still sequential. Recovery requires an available API and a writable runtime directory. Health samples are bounded point-in-time observations. A failed verification preserves the record for diagnosis and can leave changed live routes. There is no claim of zero downtime, distributed atomicity or power-loss durability.
