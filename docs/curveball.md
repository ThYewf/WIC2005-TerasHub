# Curveball · The controller stopped halfway

Group 3 was asked to investigate an interrupted move to Core2 and decide whether to finish, reverse or wait. This report follows the official mini-project procedure. [Step 3 of the brief](https://firdaussahran.github.io/wic2005/mini-project/#step-3--handle-the-curveball)

## Reproduction on the baseline

The dedicated privileged Compose lab used the existing `terashub-lab:0.1` image. Tag `baseline-v1.0` resolves to commit `a68f8ed`. Preflight passed 12/12 and baseline acceptance passed 80 tests in 155.33 s. [Preflight](../evidence/curveball/baseline-preflight.txt) · [Baseline tests](../evidence/curveball/baseline-tests.txt)

1. Restore primary and observe both pinned probes healthy. Start dual-stack HTTP identities in all six tenant namespaces and start the normal foreground monitor.
2. Disable `core1/l1` through the scoped authenticated lab API. After two transient decisions, the persisted third failed sample requests backup.
3. The demonstration-only Uvicorn wrapper calls the ordinary controller. Immediately before its first Edge2 backup write (IPv4 to `10.40.0.11/32` via `10.40.20.13`), the wrapper records the command and sends itself SIGSTOP. The driver records process state `T`, sends SIGKILL and reaps the writer with exit code `-9`. The monitor loses the HTTP connection. The container, namespaces and routes stay alive.
4. Before restarting management, run source-qualified IPv4/IPv6 route lookups independently at each edge, run both pinned path probes, and initiate ping and HTTP from both floors. The IPv4 lookup shows the forwarding choice for the remote VTEP. The IPv6 lookup shows the parallel underlay route. VXLAN still uses outer IPv4 for both inner families.

| Lookup after baseline kill | Edge1 toward Edge2 | Edge2 toward Edge1 |
|---|---|---|
| IPv4 VTEP | `10.40.0.12` via `10.40.20.10`, `l3`, Core2 | `10.40.0.11` via `10.40.20.5`, `l2`, Core1 |
| IPv6 router loopback | `fd00:3540::12` via `fd00:3540:20:3::2`, `l3` | `fd00:3540::11` via `fd00:3540:20:2::1`, `l2` |

Primary failed and backup passed (0.034 ms RTT in the interrupted snapshot). Pings were 0/12 and the ten permitted HTTP identity checks were 0/10 during the split. Before the fault they were 12/12 and 10/10. The two reverse Startup HTTP connections were denied by design. The lecturer's report suggested partial service might remain. Here a complete round trip in either direction still needed Edge2's failed primary egress.

Accepted primary and an empty override conflicted with Edge1's observed backup route. The monitor had persisted one consumed attempt. No completion audit event was present before restart. The restarted monitor tick reported `attempt_limit`. Ordinary apply put Edge1 back on Core1 while that path was still unhealthy, then returned a verification error. Both edges now selected primary and traffic still failed. Link restoration and operator restore returned the lab to canonical primary/nft. [Original measurements and audit](../evidence/curveball/original-interruption.json)

## Fix and automatic check

The lock prevents competing writers but cannot make multiple namespace writes transactional. A process can stop before the first write, between routers, after programming both routers, or during file persistence. The operation journal records candidate intent and progress. Every recovery decision starts with new kernel lookups and pinned probes. Three options were compared, and the journal was chosen because the correct action can change while the controller is offline. [Decision record](adr/08-interrupted-controller-recovery.md)

- Finish the recorded target when its pinned probe is healthy, including when both paths pass.
- Restore the previous accepted path when only its pinned probe is healthy.
- Hold and alert when neither probe passes. No recovery route writes occur during a hold.
- Verify four route selections, fresh health, all 12 direction/family tenant pings and six allowed TCP connects before a transition commits. Check policy and tenant isolation with the live acceptance cases. A failed verification stays pending for operator diagnosis.

`make plan`, `make status` and `make telemetry` show the unfinished record and independently observed selections. Startup through `make up`, normal apply and monitoring ticks intercept pending operations. Rebuild and unrelated configuration requests are blocked while recovery is unfinished. `make recover` requests explicit authenticated recovery when action is required. After verified failover the override persists through repeated apply. Operator restore remains the way to return to primary.

## Demonstrate

Run `make curveball` on the dedicated Compose lab without a concurrent monitor, benchmark or acceptance run. It may wait for the real cooldown. The driver starts the monitor, reproduces the split and restarts a normal API, checks automatic detection, briefly disables the backup to show a safe hold, repairs backup and recovers via ordinary apply. It checks identity services and verifies that a second apply has no changes. Its cleanup restores the scoped links and canonical primary operation. The wrapper exists only in the demonstration script. There is no management fault-injection route for killing or pausing the writer.

For baseline comparison, use the same script with `--baseline` from a dedicated checkout of `baseline-v1.0` with the script copied into its `scripts/` directory. Run that checkout's Compose lab in isolation. The flag shows the baseline's attempt limit and unhealthy rewrite before restoring primary.

## Evidence and reflection

The automated live regression runs the same driver, asserts the new check catches the split and requires verified completion after restart. In the recorded run, the detection reported Edge1 on backup and Edge2 on primary while the journal was still applying. A monitor tick held with both probes failing. Once the backup link returned, the next apply chose `complete_target` with primary still failing and the backup probe at 0.033 ms. Edge1 verified on `l3` and Edge2 on `l4` for both families. All 12 ping checks, six pipeline TCP checks and ten permitted HTTP identity checks passed. The second apply was a no-op, and cleanup restored primary/nft.

The measured recovery apply took **3.31 s** from immediately before the API apply request to its verified response. The deliberately interrupted experiment took **21.21 s** from immediately before primary fault injection to the same response. The latter includes polling, SIGKILL, diagnosis, API restart and the induced both-path hold, so it describes this demonstration rather than an unattended failover interval. API restart took **0.43 s** from the restart request to an authenticated health response. [Updated interruption and timings](../evidence/curveball/recovered-interruption.json)

Decision branches including previous-path restoration and a real subprocess SIGKILL between acceptance file replacements are covered with simulated kernel state in software tests. Path lookups in the live run are kernel forwarding evidence. HTTP identity checks and existing VXLAN captures provide complementary traffic evidence.

The first combined run exposed seven new software fixture errors and one missing evidence directory in the existing authentication case. The fixtures and directory initialization were corrected, and the original failed run is preserved. The isolated software suite then passed **74** cases. The final combined run passed **91** cases (74 software, 17 live) in **221.89 s**, with zero failures and one installed-library OpenTelemetry deprecation warning. [First combined run](../evidence/curveball/development-tests.txt) · [Software suite](../evidence/curveball/software-tests.txt) · [Final combined suite](../evidence/curveball/acceptance-tests.txt) · [Final primary/nft verification](../evidence/curveball/final-verification.json)

When preparing individual reflections, explain how the write order, monitor attempt and accepted-state persistence interacted. Use your own interpretation of the measured route and service results. Explain why a healthy pinned probe can justify trying a path and why it still cannot replace bilateral route and service verification. Individual participation and personal reflections are supplied by each student.

Recovery requires the API to be running and a transition recorded by the updated controller. If the automatic continuation itself is interrupted or verification fails, the alert remains and an operator can investigate and run authenticated recovery. Continued packet delivery during a transition and recovery from a VM or storage power loss were outside the tests.
