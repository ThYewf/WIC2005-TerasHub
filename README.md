# WIC2005 · Teras Hub

Teras Hub is a programmable network for a co-working building. Startup and university research use the same IP addresses in separate overlays. Building systems have a third, isolated overlay. Four router namespaces form a diamond between two floors, with Core1 as primary and Core2 as backup. Six tenant endpoints use both IP families over three IPv4 VXLAN tunnels. The allocated blocks are IPv4 `10.40.0.0/16` and IPv6 `fd00:3540::/32`. The [architecture](docs/architecture.md) gives the addressing and topology.

[Official WIC2005 brief](https://firdaussahran.github.io/wic2005/mini-project/) · [Requirements and evidence audit](docs/evidence-map.md)

## Install and start

Use the reference Ubuntu VM with Docker Engine, the Docker Compose plugin and Make. The dedicated, privileged Linux Compose service uses `terashub-lab:0.1`, built from the course image `firdaussahran/netlab-mininet:1.0` with the repository's locked dependencies. The Linux Compose overlay is selected by default.

```sh
git clone https://github.com/ThYewf/WIC2005-TerasHub.git
cd WIC2005-TerasHub
make setup   # Skip if the validated terashub-lab:0.1 image is installed
make start
make doctor  # Run preflight only in an empty lab
make up
make validate
make plan
make status
```

To reproduce from scratch in an **existing, running** project checkout, use the following commands. This recreates the dedicated lab container and project topology.

```sh
make down
docker compose -f compose.yaml -f compose.linux.yaml up -d --no-build --force-recreate lab
make doctor
make up
make test
```

`make down` removes project network resources. `make stop` stops the lab container. Docker Desktop remains unverified.

## C1–C6 implementation

| Part | What the lab shows |
|---|---|
| C1 · Intent | [Canonical YAML](intent/teras.yaml) and a [YANG 1.1 model](models/teras.yang). Schema and semantic checks reject invalid intent before any network write. |
| C2 · Underlay and overlays | Dual-stack static routes, a backup path, three VNIs, and verified separation of tenants with overlapping addresses. |
| C3 · Two implementations | Equivalent dual-stack Startup access policy using Linux bridge/nftables or OVS/OpenFlow 1.3. Both permit TCP 80/5201 and deny TCP 8080. |
| C4 · Safe pipeline | Validate, discover and plan, apply through the authenticated API, verify the live network and audit the result. Repeat apply is idempotent and the plan detects hand changes. |
| C5 · Monitoring and remedy | Independent pinned probes, RTT, interface counters, a read-only dashboard, and bounded failover after three failed primary polls when the backup is healthy. |
| C6 · Security | Tenant isolation, a loopback-only authenticated API, and a tunnel guard that checks VTEP addresses and transit ingress. Live tests exercise unauthorized VXLAN and tenant-forged VTEP traffic. |

### Change and verify

Edit `intent/teras.yaml`, then run:

```sh
make validate
make plan
make apply
make status
make plan    # Expect zero changes after a verified apply
```

Path, policy and monitoring changes can be applied live. Topology, address, VNI and MTU changes require the explicit `make rebuild` target. Use `make routes`, `make policy`, `make telemetry` and `make audit` to inspect the result. The API listens on `127.0.0.1:8040` inside the lab. The CLI uses the locally generated bearer token under ignored `runtime/`. [Technical handover](docs/handover.md) · [Threat assessment](security/threats.md)

### Compare the two policy backends

Five paired trials measured RTT, received TCP throughput and end-to-end API update time. OVS measured higher same-VM throughput in both families. RTT ranges overlapped and update times were close. nftables is the lab default for its smaller ruleset, with OVS available for OpenFlow visibility. The [benchmark recommendation](evidence/benchmarks/recommendation.md) includes the measured values, variability and trade-offs. Use `make benchmark` in a disposable checkout if you need to repeat it, because it refreshes files under `evidence/benchmarks/`.

### Monitor, recover and demonstrate

- Run `make monitor` and `make dashboard` in separate terminals after `make up`. The monitor requests remediation. The dashboard displays live observations and journal state. Failover allows one automatic attempt per incident with a 60-second cooldown. After repairing the primary path, use `make restore-primary` for operator-controlled failback.
- Run `make curveball-demo` for the guided lecturer exercise, `make curveball` for an automatic concise run, or `make curveball-verbose > curveball.json` for full JSON. Stop any standalone monitor before the curveball because it starts its own. The read-only dashboard can stay open. [Demo guide and second-terminal checks](docs/curveball-demo.md)
- Run `make security-demo` on its own to see guard rules, drop counters, the protected tenant capture and legitimate connectivity. [Recorded security demo](evidence/final/security-demo.txt)
- Run `make test-software` for software validation or `make test` for full acceptance. Both default to evidence under `runtime/acceptance/`. Set `TEST_EVIDENCE` to a different folder for a separate run. The legacy `make demo` also runs the foreground failover demonstration and refreshes its files under `evidence/baseline/`. Use a disposable checkout to preserve the historical files when repeating it.

The lecturer scenario stops the controller after Edge1 changes path but before Edge2 updates. The pipeline records a persistent journal, detects the split, and uses fresh path evidence to complete, reverse or hold the operation. It verifies both edges, both floors and allowed TCP before commit. If unattended continuation is exhausted or verification fails, inspect the state and use authenticated `make recover` after diagnosis. [Curveball report](docs/curveball.md) · [Decision records](docs/adr/) · [Final acceptance run](evidence/final/acceptance-rerun.txt)

## Limitations

The single-VM lab shares a kernel and failure domain. VXLAN is unencrypted, ACLs are stateless and the comparison ACL applies to Startup's floor-1 attachment. The privileged container is trusted. Route writes are sequential, and recovery requires the API to be running. The journal covers process interruption. Power-loss durability and zero downtime are outside the verified scope.

Earlier live runs intermittently failed IPv6 verification for Building and Startup during curveball recovery. Nine subsequent targeted live runs passed without reproducing it. The cause remains unconfirmed and verification is unchanged. The [failed acceptance run](evidence/final/acceptance-first.txt) and [successful rerun](evidence/final/acceptance-rerun.txt) are retained.

## Team information and submission

The team leader must confirm the named owner of the address blocks under the lowest-student-ID rule, the meeting schedule, the disagreement procedure, and each member's actual ownership and contributions. The technical draft is available for team review. The final report PDF, recorded presentation link, individual reflections and peer ratings remain team deliverables. [Submission checklist](docs/evidence-map.md#submission-items) · [Technical report draft](docs/report.md)

## AI use

OpenAI Codex assisted with design options, implementation, testing, lab experiments, evidence collection, drafting and the repository audit. The operator independently executed the live curveball demonstration and manually accepted the completed lab, dashboard and security demonstration. The evidence records actual executions. Each member must be able to explain the submitted work, confirm the decisions against the evidence and document their own contributions and reflection.
