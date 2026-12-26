# Lecturer demonstration

Run `make curveball-demo` in a terminal on the dedicated Compose lab. Keep a second terminal open in the same checkout. Run the demo by itself so another monitor, benchmark, or test cannot change the shared lab. The command may wait for the existing failover cooldown before Stage 1.

| Stage | What to show |
|---|---|
| 1. Healthy baseline | Compare the YAML preference, effective path, four live route lookups, pinned path probes and connectivity from each floor. |
| 2. Fault and intent | Show two failed polls from the foreground monitor and the third from its persisted sample. The writer is paused just before its first Edge2 update. Show its validated plan, candidate backup override and on-disk journal progress. The override awaits verification. |
| 3. Interruption | The driver kills the paused writer. Compare the two edges, the floor checks, the last accepted path and the unfinished target. Inspect kernel routes in terminal 2 if desired. |
| 4. Automatic check | The API has restarted. Show its unfinished and inconsistent flags. |
| 5. Recovery decision | Both pinned probes fail and the controller waits. The next step restores backup and shows a read-only decision and plan based on fresh observations. The apply rechecks health. |
| 6. Apply and verify | Compare the plan with the applied changes, four live routes, floor checks and allowed TCP verification. Leave the prompt open while inspecting the recovered backup from terminal 2. |
| 7. Cleanup | Press Enter to restore primary. Review the final health and tenant checks. |

Each prompt expires after 60 seconds. A timeout, Ctrl+C, or an experiment exception exits through cleanup. The console shows apply-to-verified timing, total fault-to-verified time, and the presenter input time within that interval. Setup cooldown and the post-verification inspection pause are outside both recovery measurements. Full per-run JSON is written to `runtime/curveball-runs/*/experiment.json`.

## Terminal 2

The commands below inspect live state and use the canonical addresses in the checkout. During Stages 2 and 3 the API writer is stopped or unavailable. Use the kernel commands then. After Stage 4, API status is available again. Avoid running management writers until the demo ends.

```sh
make shell
# Inside the lab shell:
ip netns exec th-edge1 ip -4 route get 10.40.0.12 from 10.40.0.11
ip netns exec th-edge2 ip -4 route get 10.40.0.11 from 10.40.0.12
ip netns exec th-edge1 ip -6 route get fd00:3540::12 from fd00:3540::11
ip netns exec th-edge2 ip -6 route get fd00:3540::11 from fd00:3540::12

ip netns exec th-st1 ping -n -c 1 -W 2 10.40.100.12
ip netns exec th-st2 ping -6 -n -c 1 -W 2 fd00:3540:100::11
ip netns exec th-st1 curl --noproxy '*' -fsS --max-time 2 http://10.40.100.12/
python -m terashub status | jq '.plan | {effective_path, override,
  transition: (.transition | {unfinished, inconsistent, observed_path, observed_routes})}'
```

Use `make curveball` for automatic execution with the same concise stage summaries. Use `make curveball-verbose > curveball.json` for the full machine-readable output.
