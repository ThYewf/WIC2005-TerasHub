"""Present the results of the two existing isolated tunnel-guard regressions."""
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from terashub import controller, network, policy
from terashub.intent import load
from terashub.system import ROOT, RUN, cmd, save

CASES = {
    'test_live_tunnel_guard': ('Unapproved core VXLAN datagram', 'unapproved-tunnel.json'),
    'test_live_forged_vtep_from_tenant_denied': ('Forged VTEP from tenant', 'forged-vtep.json'),
}
DROP = re.compile(r'counter packets (\d+) bytes (\d+) drop')


def drop_counters(rules):
    hits = list(DROP.finditer(rules))
    return {'packets': sum(int(hit[1]) for hit in hits),
            'bytes': sum(int(hit[2]) for hit in hits)}


def capture_processes():
    pids = cmd('ip', 'netns', 'pids', 'th-st1').stdout.split()
    captures = []
    for pid in pids:
        try:
            if Path(f'/proc/{pid}/comm').read_text().strip() == 'tcpdump':
                captures.append(pid)
        except FileNotFoundError:
            continue
    return sorted(captures)


def main():
    import json

    start = time.monotonic()
    root = RUN / 'security-demo'
    root.mkdir(parents=True, exist_ok=True)
    folder = Path(tempfile.mkdtemp(prefix='run-', dir=root))
    print('TERAS HUB  |  Tunnel guard demonstration', flush=True)
    print(f'Artifacts: {folder.relative_to(ROOT)}', flush=True)
    c = load()
    if not network.probe('primary')['available']:
        raise RuntimeError('The selected tests require the primary transit link to be healthy.')
    before = network.connectivity(c, bidirectional=True)
    guard = cmd('nft', 'list', 'table', 'inet', 'th_tunnel', ns='edge1').stdout
    fingerprints = (controller.guard_fingerprint(), policy.fingerprint())
    print(f'Edge1 guard: inet th_tunnel. Access policy backend: {policy.backend()}.')
    for line in guard.splitlines():
        if 'udp dport' in line or 'iifname !=' in line:
            rule = re.sub(r'counter packets \d+ bytes \d+', 'counter', line.strip())
            print('  ' + rule)
    print('Running the two existing isolated regressions…', flush=True)

    prior_captures = capture_processes()
    args = [sys.executable, '-m', 'pytest', '-q', '--junitxml', str(folder / 'tests.xml'),
            *(f'tests/test_live.py::{name}' for name in CASES)]
    with (folder / 'pytest.txt').open('w') as log:
        with subprocess.Popen(args, cwd=ROOT, env=dict(os.environ, TERASHUB_TEST_EVIDENCE=str(folder)),
                              stdout=log, stderr=subprocess.STDOUT, start_new_session=True) as runner:
            try:
                exit_code = runner.wait(timeout=40)
            except (KeyboardInterrupt, subprocess.TimeoutExpired):
                os.killpg(runner.pid, signal.SIGINT)
                try:
                    runner.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    os.killpg(runner.pid, signal.SIGKILL)
                    runner.wait(timeout=3)
                raise

    after = network.connectivity(c, bidirectional=True)
    current_captures = capture_processes()
    cleaned = set(current_captures) <= set(prior_captures)
    policy_same = fingerprints == (controller.guard_fingerprint(), policy.fingerprint())
    results = {}
    for key, (label, artifact) in CASES.items():
        path = folder / artifact
        if not path.exists():
            print(f'{label}: no verified result. See pytest.txt.')
            continue
        evidence = json.loads(path.read_text())
        pre, post = (drop_counters(evidence[when]) for when in ('before', 'after'))
        results[key] = {'drop_before': pre, 'drop_after': post,
                        'protected_capture_empty': evidence.get('wrong_tenant_capture_empty')}
        print(f"{label}: drop packets {pre['packets']} → {post['packets']}, "
              f"bytes {pre['bytes']} → {post['bytes']}")
        if key == 'test_live_tunnel_guard':
            print('  Edge1 input guard recorded the drop. This case measures ingress counters.')
        else:
            print('  Protected startup capture: ' +
                  ('no matching frame' if evidence['wrong_tenant_capture_empty'] else 'matching frame observed'))

    passed = exit_code == 0 and len(results) == len(CASES) and all(before.values()) and all(after.values()) and cleaned and policy_same
    elapsed = time.monotonic() - start
    print(f'Legitimate tenant pings before {sum(before.values())}/{len(before)}, '
          f'after {sum(after.values())}/{len(after)}')
    print(f"Guard and access rules {'unchanged' if policy_same else 'changed'}; "
          f"test captures {'cleaned up' if cleaned else 'still present'}")
    print(f"{'PASS' if passed else 'FAIL'}  ({elapsed:.2f}s)")
    save(folder / 'summary.json', {'success': passed, 'elapsed_s': elapsed, 'pytest_exit': exit_code,
         'cases': results, 'tenant_before': before, 'tenant_after': after, 'edge1_guard': guard,
         'policy_unchanged': policy_same, 'capture_pids_before': prior_captures,
         'capture_pids_after': current_captures, 'captures_cleaned_up': cleaned})
    return 0 if passed else 1


if __name__ == '__main__':
    raise SystemExit(main())
