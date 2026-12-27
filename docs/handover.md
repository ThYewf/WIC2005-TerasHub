# Technical handover

This technical handover describes the Teras Hub implementation, operating procedures, component responsibilities and verification methods. Each team member is responsible for understanding their assigned components and the integrated system.

See the [AI use declaration](../README.md#ai-use--level-3-open).

## Operating the lab

Run commands from the repository on the Ubuntu VM. `make start` starts the existing dedicated container; `make up` validates intent, starts the local API and creates/reconciles the network. `make status` reads live kernel/OVS state and its current plan. `make down` removes project namespaces, links, enforcement switch and policy tables. `make stop` stops the dedicated container. It never prunes Docker or cleans another lab.

`make validate`, `make plan`, `make apply`, `make test`, `make benchmark`, `make monitor`, `make restore-primary` are the main operations. Read the README before `make doctor`: Mininet preflight must run on an empty dedicated lab. Test and benchmark commands own temporary tenant HTTP/iperf services; do not run them concurrently or while another monitor/experiment changes the same network.

## Member 1: C1 and C4, integration

Start with `intent/teras.yaml`, `models/teras.yang`, `terashub/intent.py`, `controller.py`, `api.py`, and `__main__.py`. The YAML has one object, converted to `{"teras:teras": ...}` for RFC7951 validation. `pyang` checks the schema, `yanglint -t config` checks instances. Python adds address allocation, subnet consistency, supported topology and overlap rules. YAML duplicate keys are rejected.

All routine configuration goes through authenticated localhost port 8040. The token is generated locally in ignored `runtime/api.token`; never print, photograph or commit it. The CLI reads it automatically. Use the Python `request` helper for an authenticated API call without placing credentials on a command line.

Endpoints: GET `/health`, `/state`, `/routes`, `/policy`, `/telemetry`, `/audit`; POST `/plan`, `/apply`, `/remediate`, `/fault`, `/down`. A change body contains `intent` and optional `rebuild`. Plan performs no production writes. Apply revalidates and rediscovers under a file lock, computes changes, applies only differences, verifies the kernel and all six tenant IP-family checks, and audits the outcome. Failed verification returns an error and preserves the previous accepted configuration; partial kernel changes may remain visible in the next plan.

Live supported changes: selected path, ACL backend, permitted additional TCP services and monitoring settings. Live drift repair covers endpoint/router addresses, static routes, MTUs, link state on tenant resources, bridge attachment, forwarding sysctls, generated ACLs and tunnel controls. Topology, VNI, addressing or MTU intent changes require `make rebuild`; this is deliberately explicit and disconnects the lab. The baseline fixes router/tenant/endpoint identities; adding tenants requires validation, model, compiler and tests to evolve together. Restart the API after source changes (`python -m terashub api-stop`, then `make up`, inside the container as appropriate). Rebuild after changing rule generators so cached fingerprints are refreshed.

Tests: `make test-software` runs model, semantic and state-machine cases. `make test` also performs real network operations. For a new field, add a valid instance and an independent negative case; demonstrate a supported change and its second no-op application. Never bypass validation to solve the curveball.

## Member 2: C2 infrastructure

Read `terashub/network.py` and the architecture document. Namespaces are `th-edge1`, `th-edge2`, `th-core1`, `th-core2` and `th-<endpoint>`. Transit interfaces `l1` to `l4` have the same name at each end. Each edge has `br-<tenant>`, `vx-<tenant>` and `ac-<tenant>`. Tenant `eth0` and overlay/access links use MTU 1450; transit links use MTU 1500. The root comparison ports are `pol-st1` and `pol-edge1`.

Inspection examples inside the container:

```sh
ip -n th-edge1 route
ip -n th-edge1 -6 route
ip -n th-st1 addr
ip netns exec th-edge1 bridge link
ip netns exec th-edge1 ip -d link show vx-startup
ip netns exec th-core1 tcpdump -nn -i l1 udp port 4789
```

`discover()` reads the kernel rather than stored desired state. Ubuntu's iproute2 fan-map extension emits one invalid JSON token in VXLAN details; the parser removes only that token and leaves the original tool installed. Three VNIs traverse the routed loopback path with Ethernet/IPv4/IPv6 tenant payloads. The captures include all VNIs and a 1500-byte outer IPv4 packet at the 1450-byte tenant MTU boundary.

Isolation proof uses different HTTP identities at identical addresses and simultaneous right/wrong namespace captures. Forced on-link building prefixes still cannot cross the tenant bridge boundary. No tenant-facing bridge has a global routed address; edge inet forwarding is limited to transit-to-transit.

## Member 3: C3 policy and benchmarks

Read `terashub/policy.py`, `benchmark.py` and `tests/test_live.py`. The interchangeable switch `th-policy` sits in the container's main namespace. Linux bridge mode uses only the bridge-family table `th_policy`; OVS mode uses OpenFlow 1.3 secure fail mode and explicit match/action entries with a default drop. One backend is active at a time. Only the comparison path is filtered by this application ACL.

ARP, selected ICMPv4 and ICMPv6 diagnostics/errors/ND are allowed. Forward TCP destination80/5201 is allowed, 8080 and unlisted traffic are dropped. Reverse rules accept source service port and ACK/RST. Both families get the same treatment. This is stateless and accepts forged acknowledgements; explain that limitation.

Change backend by editing `policy.backend`, then `make plan && make apply`. Restore canonical intent after experimenting. `make benchmark` performs five paired repetitions, alternating backend order, both IP families, warmed pings, two-second single-stream iperf and validated API updates. It stores raw data, counters, summaries and environment details. Update timing includes the complete API pipeline, not just kernel insertion. Compare distributions and correctness; virtual CPU scheduling can dominate small differences.

## Member 4: C5 and C6

Read `monitor.py`, `security/threats.md` and live remediation tests. `make monitor` runs a foreground loop through the API. Its structured terminal output includes independent path availability/RTT and transit counters. API audit logs are in ignored runtime; acceptance evidence exports contain no tokens. Ctrl-C stops the monitor, not the network.

Primary probes use `.31` to `.32` through core1; backup probes `.41` to `.42` through core2. Both forward and return paths are pinned separately from active VTEP routes. Failure threshold 3, nominal interval 2 seconds, cooldown 60 seconds, one attempt per incident. A failed backup only raises an alert. Verified failover writes a validated backup override, which subsequent apply respects. A failed verification consumes the attempt without claiming a successful override. No automatic failback.

Use authenticated fault operations for demonstration:

```python
from terashub.__main__ import request
request('POST', '/fault', {'router':'core1', 'link':'l1', 'up':False})
# Monitor detects and switches after three samples if backup is healthy.
request('POST', '/fault', {'router':'core1', 'link':'l1', 'up':True})
request('POST', '/remediate', {'action':'restore-primary'})
```

Offline transit links are observed rather than automatically brought up. Linux removes routes on admin-down; fault restoration invokes the validated pipeline to repair them. Operator restore verifies primary availability and clears the override only after successful reconciliation. Cooldown history survives incident reset; repeated tests may deliberately wait for it. Do not edit runtime files to skip the limits in a demonstration.

The tunnel ingress filter requires peer source/destination and a transit ingress interface. The spoof test constructs an actual forged peer packet from a research tenant, checks a drop counter and confirms no startup delivery. Management is local-only; the dedicated container remains privileged and trusted. There is no encryption, production AAA, rate limiting or stateful firewall claim.

## Curveball workflow

Run `make curveball` in isolation to show the unfinished API write, restart, detection, held state, and verified recovery. See the [technical report](curveball.md) and [decision record](adr/08-interrupted-controller-recovery.md).

`make status`, `make plan` and `make telemetry` show the journal phase and fresh edge selections. While the API is available, `make up`, `make apply` and monitoring ticks check for an unfinished record before normal writes. If both paths are unconfirmed, resolve the physical fault. If the controller reports an exhausted continuation or verification failure, diagnose the route and service results and use `make recover`. The authenticated API operation is `POST /remediate` with `{"action":"recover"}`. A held response has `success: false` and the CLI exits nonzero. After verified backup recovery, use `make restore-primary` only when ready for failback.

`runtime/transition.json` retains the latest operation. A verified transition requires a committed journal phase after the state and override replacements. Avoid editing or removing these files. To review a split while the controller is unavailable, read the two namespace route tables and the existing journal, then restart the API through the lab pipeline.

## Live terminal monitoring and security checks

Start the canonical lab with `make up`. In one terminal run `make monitor`, the authoritative foreground poller. In another run `make dashboard`. Only the monitor requests remediation. The dashboard reads the same telemetry, kernel route lookups, runtime state and recent audit records. Its live path probes send diagnostic pings and can increment counters. It does not issue management writes.

For the controlled interruption, stop the standalone monitor and use `make curveball-demo` with the dashboard open. The experiment owns its foreground monitor and test faults. During the interrupted stage, the dashboard can inspect local routes and the journal even while the API is unavailable. After the API restarts, compare the inconsistency and pending operation with the terminal demo. A stale authoritative poll is labeled separately from fresh dashboard observations. The interface counters cover Edge1's two transit links.

- **Healthy** means both probes pass and the observed route selection is consistent.
- **Degraded** means the selected path or the alternate probe failed.
- **Interrupted** means an unfinished journal or inconsistent route selection was observed.
- **Recovered** means the selected verified transition path passes its current probe.
- **Unavailable** means the API or the route or probe observations needed to classify the state are unavailable.

For a single machine-readable observation from the checkout, run

```sh
docker compose -f compose.yaml -f compose.linux.yaml exec -T lab \
  python -m terashub.dashboard --once --json
```

Run `make security-demo` without a concurrent experiment or monitor. The first check demonstrates the input drop for the unapproved datagram using guard counters. The second checks forged VTEP traffic against those counters and a protected Startup capture. The runner verifies that the capture process exited, that the guard and access rules are unchanged, and that dual-stack tenant connectivity still passes. It keeps pytest output, capture data and a summary under `runtime/security-demo/`.

New verification artifacts are under `evidence/final/`. To repeat the full suite without replacing those artifacts or historical evidence, use `make test TEST_EVIDENCE=runtime/final-acceptance`.
