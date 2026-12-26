# WIC2005 — Teras Hub

A working dual-stack, multi-tenant VXLAN lab with YANG-validated intent, interchangeable nftables/OpenFlow ACLs, an authenticated local management API and bounded automatic failover. Runs in the existing `terashub-lab:0.1` image, inside one dedicated Docker Compose service. No host network changes or additional dependencies are required.

Official requirements: [mini-project](https://firdaussahran.github.io/wic2005/mini-project/), [course](https://firdaussahran.github.io/wic2005/). Design review: 11 December 2026; curveball: 18 December 2026; final submission: 1 January 2027.

## Start and demonstrate

Run from `/root/projects/WIC2005-TerasHub` on the reference Ubuntu VM:

```sh
export COMPOSE_FILE=compose.yaml:compose.linux.yaml
make start
# Only on an EMPTY lab, before make up:
make doctor
make up
make validate
make plan
make apply              # identical intent: zero changes
make status
make demo               # acceptance tests, automatic monitor recovery, telemetry
make benchmark          # five paired repetitions; allow a few minutes
make monitor            # foreground automatic monitoring; Ctrl-C to stop
make down               # scoped topology cleanup; API remains local
make stop               # stop this dedicated container
```

`make setup` builds the existing image if it is missing; the verified reference image is already installed. `make up` starts the container and API itself, so it is also the normal daily startup command. The full Linux Compose overlay is the Makefile default. For Docker Desktop, use `make COMPOSE='docker compose -f compose.yaml' ...`; that platform remains unverified.

Do not run `make doctor` against a populated network: its original Mininet test belongs before topology startup. Do not run benchmark, live tests or a monitor simultaneously; each intentionally changes the same emulated resources. Live tests may wait for the real 60-second cooldown. They clean their temporary services and restore primary/nft operation.

## Change the desired state

Edit `intent/teras.yaml`, then run `make validate`, `make plan`, `make apply`. To compare policy backends, set `policy.backend` to `nft` or `ovs`; permit80/5201 and deny8080 remain baseline invariants. Additional permitted TCP ports are supported. `make routes`, `make policy`, `make telemetry` and `make audit` inspect the actual running lab.

Path, policy and monitoring changes are live. Intent changes to topology, VNI, addresses or MTU require explicit `make rebuild`, which disconnects and reconstructs the project lab. Drift in supported existing resources is repaired without a rebuild. The implementation deliberately supports the specified four routers, three tenants and six endpoint identities. Extending that inventory requires changes to model, validation and compiler together.

Management uses authenticated HTTP on **127.0.0.1:8040 inside the container**. No Docker port is published. The CLI handles a locally generated bearer token in ignored `runtime/api.token` (0600, parent 0700). Never copy it into screenshots, arguments, logs or Git. API routes and component instructions are in [the handover](docs/handover.md). To restart after editing Python source:

```sh
docker compose -f compose.yaml -f compose.linux.yaml exec -T lab python -m terashub api-stop
make up
```

The API revalidates and discovers inside a writer lock, verifies resulting state plus all tenant IP-family checks, and records partial failures honestly. Rule generators use accepted live fingerprints for drift detection; rebuild after modifying generator source. Planning is read-only. A successful failover creates a validated persistent backup override; ordinary apply preserves it. Restore the failed link, then use `make restore-primary` for operator-controlled failback. Do not edit runtime files to bypass remediation limits.

## Reproduce from a clean container

The image and bind-mounted source survive recreation. This sequence removes only project resources, recreates only the dedicated lab container and runs the baseline again:

```sh
make down
docker compose -f compose.yaml -f compose.linux.yaml up -d --no-build --force-recreate lab
make doctor
make up
make test
```

`make test-software` runs actual pyang/yanglint validation and deterministic monitoring cases without live network experiments. `make test` also tests the real network, services, captures, drift, failover and security controls. `make benchmark` stores actual repeated measurements under `evidence/benchmarks/`. `make demo` performs the live C1–C6 acceptance demonstration through this same pipeline, including deliberate scoped faults and a real foreground monitor process that automatically recovers from a primary-link failure. All command subprocesses have bounded timeouts; cleanup never uses global Docker pruning or `mn -c`.

## Design, evidence and team ownership

- [Architecture, addressing and diagram](docs/architecture.md)
- [Technical handover and per-member instructions](docs/handover.md)
- [Requirement-to-evidence map](docs/evidence-map.md)
- [Threat assessment and limitations](security/threats.md)
- [Decision records](docs/adr/)
- [Baseline report draft](docs/report.md)
- [Completion results](docs/completion.md)

Member1 owns C1/C4 and integration; Member2 C2; Member3 C3; Member4 C5/C6. These are future ownership assignments, not claims that those members authored this baseline.

Allocated blocks: `10.40.0.0/16` and `fd00:3540::/32`. **Team action required:** name the member whose lowest-student-ID allocation this is. The operator supplied these blocks; personal identity was not supplied. **Team action required:** enter the agreed meeting schedule and disagreement-resolution method. Do not invent these details.

The final submission also needs the actual lecturer curveball fix and regression evidence, a report PDF of at most 8 pages (raw-output appendices allowed), a presentation of at most 10 minutes with every member and a curveball pipeline demo, individual one-page reflections, and peer ratings. Those human/future deliverables are not supplied by a baseline implementation. The report draft contains clearly marked sections to complete after the curveball.

## AI use

OpenAI Codex assisted with baseline implementation, validation rules, tests, troubleshooting, live experiments and handover documentation. Actual test and benchmark outputs were collected from this VM; no measurements or human contributions were invented. The team must review the implementation, make its own evidence-based decisions, understand all submitted code and accurately declare subsequent AI use. Each member must author their own reflection and explain their component. Local commits record AI-assisted baseline work under the repository's configured operator identity, not impersonated teammate identities.

## Limitations

This is a privileged single-VM educational lab, with stateless ACLs on one comparison path, unencrypted VXLAN, a local bearer token and a foreground monitor. It has no atomic kernel rollback, dynamic routing protocol, TLS, production identity service or per-host anti-spoofing. All tenants are isolated; only startup's st1 attachment has the comparison application policy. See the threat assessment for precise scope and verification limits.
