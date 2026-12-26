# WIC2005 — Teras Hub

A working dual-stack, multi-tenant VXLAN lab with YANG-validated intent, interchangeable nftables/OpenFlow ACLs, an authenticated local management API and bounded automatic failover. Runs in the existing `terashub-lab:0.1` image, inside one dedicated Docker Compose service. No host network changes or additional dependencies are required.

Official requirements: [mini-project](https://firdaussahran.github.io/wic2005/mini-project/), [course](https://firdaussahran.github.io/wic2005/). Design review: 11 December 2026; curveball: 18 December 2026; final submission: 1 January 2027.

## Start and demonstrate

Run from the repository checkout on the reference Ubuntu VM:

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
make curveball          # automatic experiment with a concise summary
make curveball-demo     # presenter-controlled stages and a pause before cleanup
make curveball-verbose  # full JSON for troubleshooting
make benchmark          # five paired repetitions; allow a few minutes
make monitor            # foreground automatic monitoring; Ctrl-C to stop
make dashboard          # read-only live terminal view in a separate terminal
make security-demo      # run the two focused tunnel-guard tests with a concise result
make recover            # explicitly retry an unfinished transition after investigation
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

The API revalidates and discovers inside a writer lock, verifies resulting state plus all tenant IP-family checks, and records partial failures honestly. Rule generators use accepted live fingerprints for drift detection; rebuild after modifying generator source. Planning is read-only. Plan, status and telemetry expose pending path changes and current route selections. Ordinary startup and apply resolve an unfinished transition using fresh path health before accepting more changes. A successful failover creates a validated persistent backup override; ordinary apply preserves it. Restore the failed link, then use `make restore-primary` for operator-controlled failback. Do not edit runtime files to bypass remediation limits.

## Reproduce from a clean container

The image and bind-mounted source survive recreation. This sequence removes only project resources, recreates only the dedicated lab container and runs acceptance again:

```sh
make down
docker compose -f compose.yaml -f compose.linux.yaml up -d --no-build --force-recreate lab
make doctor
make up
make test
```

`make test-software` runs actual pyang/yanglint validation and deterministic monitoring cases without live network experiments. `make test` also tests the real network, services, captures, drift, failover and security controls. `make benchmark` stores actual repeated measurements under `evidence/benchmarks/`. `make demo` performs the live C1–C6 acceptance demonstration through this same pipeline, including deliberate scoped faults and a real foreground monitor process that automatically recovers from a primary-link failure. All command subprocesses have bounded timeouts; cleanup never uses global Docker pruning or `mn -c`.

Run `make curveball-demo` in an interactive terminal. Each stage has a 60-second prompt, including the pause for independent inspection before cleanup. Run `make curveball` for the same experiment without prompts, or `make curveball-verbose > curveball.json` for the full JSON. Each run saves a separate JSON file under `runtime/curveball-runs/`. See the [lecturer demonstration guide](docs/curveball-demo.md) for second-terminal commands and timing boundaries.

For live monitoring, run `make up`, then run `make monitor` and `make dashboard` in separate terminals. For the controlled interruption demonstration, stop the standalone monitor first and run `make curveball-demo` alongside the dashboard. The curveball already starts its own foreground monitor. Ctrl+C in the dashboard closes the display. See the [technical handover](docs/handover.md) for status meanings and evidence commands.

Run `make security-demo` by itself on the dedicated lab. It runs the existing unauthorized VXLAN and forged VTEP tests and shows the live Edge1 guard, drop counters, protected tenant capture result and legitimate connectivity before and after. Each run writes a fresh directory under `runtime/security-demo/`.

The curveball exercise and measurements are in the [technical report](docs/curveball.md). A fresh `make test` writes evidence under `runtime/acceptance/`. Set `TEST_EVIDENCE` to another directory to keep separate runs.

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

The reviewed submission also needs a report PDF of at most eight pages, a presentation of at most ten minutes with all members and a curveball demonstration, individual one-page reflections and peer ratings. The baseline and this curveball implementation, tests, lab experiments and technical draft were AI-assisted. Team members supply their own contributions and reflections.

## Limitations

This is a privileged single-VM educational lab, with stateless ACLs on one comparison path, unencrypted VXLAN, a local bearer token and a foreground monitor. It has no atomic kernel rollback, dynamic routing protocol, TLS, production identity service or per-host anti-spoofing. All tenants are isolated; only startup's st1 attachment has the comparison application policy. See the threat assessment for precise scope and verification limits.
