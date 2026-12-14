# Baseline completion report

Completed and verified on the reference VM on 14 December 2026. The C1–C6 baseline is implemented and live-tested. The actual lecturer curveball and human academic submissions are still pending. No push or merge was performed.

## Current deployed state

One dedicated `wic2005-terashub-lab-1` container, existing `terashub-lab:0.1` image (01f82da84caa). Four routers and six endpoints are running. Primary core1 path selected, nft ACL active, all six tenant IPv4/IPv6 checks pass, and both independently pinned paths are healthy. The authenticated API runs at 127.0.0.1:8040 inside the container, with no published port. The final plan has zero changes and no rebuild requirement. See `evidence/baseline/final-state.json`.

The foreground monitor was stopped after the automatic-recovery demonstration. Start `make monitor` to keep automatic remediation active while operating the lab. The monitor's state/attempt history remains persisted; do not edit it to skip cooldown.

Dockerfile, Compose files, locked dependencies and the original preflight script are unchanged from 614ae36. No weekly assignment, unrelated container, host physical interface, host route, firewall, SSH setting, kernel or OS configuration was changed. Cleanup and failure injection were confined to project resources.

## Components and exact files

The complete created/changed file list is [implementation-files.txt](implementation-files.txt); it distinguishes source/docs from evidence. Main components:

- C1: `intent/teras.yaml`, `models/teras.yang`, `terashub/intent.py`.
- C2: `terashub/network.py`, bounded operations in `terashub/system.py`.
- C3: `terashub/policy.py`, `terashub/benchmark.py`, disposable test identity services in `terashub/service.py`.
- C4: `terashub/api.py`, `terashub/controller.py`, `terashub/__main__.py`.
- C5: `terashub/monitor.py`, actual monitor-process demo in `scripts/monitor-demo.py`.
- Tests: `tests/test_intent.py`, `test_discovery.py`, `test_monitor.py`, `test_live.py`, shared fixtures and `pytest.ini`.
- Operation/security/handover: Makefile, README, seven ADRs, architecture, evidence map, technical handover, report draft and `security/threats.md`.

## Coverage and actual acceptance

| Component | Status | Verified result |
|---|---|---|
| C1 | Implemented, verified | Actual pyang/yanglint, required fields, ranges, references, uniqueness, addressing/MTU/policy semantics, intentional overlap; invalid intent leaves production state unchanged |
| C2 | Implemented, live verified | Four-router dual-stack underlay, six endpoints, three VNIs; correct identities at overlapping addresses and negative captures; both paths; actual VXLAN/MTU capture |
| C3 | Implemented, live verified | Equivalent nft/OpenFlow 1.3 allow/deny behavior for both families; only one backend active; repeated RTT/throughput/update measurements and counters |
| C4 | Implemented, live verified | Auth, read-only plan, zero-change repeated apply, route/address/MTU/rule/attachment drift repair, concurrent serialization, explicit structural rebuild rejection, honest verification failure |
| C5 | Implemented, live verified | Independent primary/backup probes, unavailable-backup refusal, transient safety, bounded verified failover, persistent override, no auto failback, consumed failed attempt; actual CLI monitor-process recovery |
| C6 | Implemented, live verified | Local authenticated management, secret permissions, tenant separation, IPv6 parity, unapproved and tenant-forged VTEP rejection; limits documented |

`make test` from an untouched recreated container: **80 passed, zero errors/failures**, 153.40 seconds. Breakdown: 57 real schema/semantic software tests, 2 parser regressions, 5 deterministic monitoring tests, 16 live acceptance cases. One installed-library OpenTelemetry deprecation warning remains; it does not fail the suite. The original 12-check preflight also passed after a separate clean recreation (`recreated-preflight.txt`).

These live cases cover actual IPv4/IPv6 pings, TCP80/5201 allow, TCP8080/unlisted9090 deny, unlisted UDP destination captures, tenant identity/isolation, underlay reachability, VNIs 40100/40200/40300, DF size boundaries, real HTTP401/200, idempotence, deliberate drift and remediation faults. Captures prove an outer IPv4 length 1500 at tenant MTU 1450; IPv4 echo data 1422 and IPv6 data 1402 fit, one more byte fails.

Positive and negative networking evidence uses actual kernel state and traffic. Deterministic state-machine and parser tests are software tests, not substituted for live verification. Historical development failures are clearly named `development-*.xml`; only `all-tests.xml` is the final full-suite result.

## C3 repeated measurements

Five paired repetitions per backend, alternating order, same VM/path/endpoints/policy, both IP families. Values below are means; raw samples, standard deviations, min/max, counters and methodology are in `evidence/benchmarks/`.

| Metric | nftables | OVS |
|---|---:|---:|
| IPv4 RTT (ms) | 0.1506 | 0.1526 |
| IPv6 RTT (ms) | 0.1806 | 0.1828 |
| IPv4 received TCP (Gbit/s) | 28.432 | 30.559 |
| IPv6 received TCP (Gbit/s) | 28.548 | 29.990 |
| Add policy through validated API (ms) | 1129.6 | 1129.8 |
| Remove policy through validated API (ms) | 1117.3 | 1109.4 |
| ACL entries including drop |12|45|

OVS measured higher same-VM throughput; RTT ranges overlap and full-pipeline update times are close. These are CPU/memory forwarding results, not physical link capacity. Recommend nft for this small lab's compact rules and sufficient verified functionality; retain OVS when explicit match/action visibility or the observed throughput is the priority. The generated comparison document explains the tradeoff and must be reviewed by the team.

## Recovery measurements

The scheduled live acceptance experiment detected the primary fault after **5.201s** and completed verified recovery after **6.357s** (`recovery.json`).

A separate experiment launched the **actual foreground monitor CLI**, without the driver calling ticks. Detection took **6.889s**, with observed verified recovery after **8.211s** (`foreground-recovery.json`, `foreground-monitor.jsonl`). Sampling phase accounts for the difference. Both experiments checked all three tenants over IPv4 and IPv6 and a zero-change synchronization that preserved the backup override. Both restored primary through the API afterward.

A real blocked-tenant experiment caused verification failure after attempted failover. It consumed the attempt, reported the failure and refused another attempt. It did not claim a successful override. Both-path failure, transient recovery and no automatic failback are separately tested. Exact cooldown boundaries are covered by deterministic tests; live runs respect the actual 60-second wait.

## Remaining limitations and pending deliverables

No baseline acceptance failures remain. Docker Desktop, physical multi-machine performance, dynamic routing and production security are unverified/out of scope. Topology/VNI/address/MTU intent changes require explicit rebuild; adding identities requires coordinated model/compiler tests. VXLAN is unencrypted, ACK/RST ACLs are stateless, the container/root are trusted, and there is no atomic rollback or remote TLS management. Unknown foreign firewall tables are diagnosed rather than indiscriminately removed.

The lecturer curveball has not been released. The final reviewed report PDF, team video/link, individual reflections/peer ratings, block owner's name and team meeting/disagreement details remain human/future deliverables. A report draft, accurate AI-use declaration and curveball adaptation instructions are provided; no human contribution or curveball result is invented.

## Commands and ownership

```sh
export COMPOSE_FILE=compose.yaml:compose.linux.yaml
make up
make validate
make plan
make apply
make demo
make benchmark
make monitor          # foreground; Ctrl-C stops monitoring
make restore-primary  # after repairing the primary link
make down
make stop
```

Clean-container reproduction is documented in README. `make doctor` belongs on an empty dedicated lab, before topology startup.

Member 1: C1/C4/integration; Member 2: C2; Member 3: C3; Member 4: C5/C6. Each should run their component's evidence, explain it, make their own changes and use the regression suite before the curveball. Add a new ADR comparing two substantive fixes, implement through the pipeline and recreate the problem to prove the new check.

Branch: `implementation/c1-c6-baseline`. Local milestones: `97b663a` (initial network/model/API) and `0bcea8c` (verified integrated baseline). The final evidence/handover commit is the branch tip shown by `git log -1 --oneline` and the final response. Main remains at 614ae36; nothing was pushed or merged.
