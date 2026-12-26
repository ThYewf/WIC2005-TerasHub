"""Bounded real foreground-monitor demonstration; always restore primary."""
import json
import signal
import subprocess
import time
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from terashub.system import ROOT, RUN, save
from terashub.__main__ import request, start_api
from terashub.intent import load
from terashub import network, controller, monitor

start_api()
c = load()
request('POST', '/apply', {'intent': c})
request('POST', '/remediate', {'action': 'restore-primary'})
last = controller.read(monitor.MON, {}).get('last_attempt')
if last is not None:
    remaining = max(0, c['monitoring']['cooldown'] - (time.time() - last))
    if remaining:
        print(f'Waiting {remaining:.1f}s for the actual remediation cooldown', flush=True)
        time.sleep(remaining + .05)

log_path = ROOT / 'evidence/baseline/foreground-monitor.jsonl'
process = None
started = None
try:
    with log_path.open('w') as log:
        process = subprocess.Popen([sys.executable, '-m', 'terashub', 'monitor'], cwd=ROOT,
                                   stdin=subprocess.DEVNULL, stdout=log, stderr=log)
    time.sleep(2.4)
    assert process.poll() is None, 'Foreground monitor did not start'
    started = time.time()
    request('POST', '/fault', {'router': 'core1', 'link': 'l1', 'up': False})
    deadline = time.monotonic() + 25
    while time.monotonic() < deadline:
        if controller.read(controller.OVERRIDE, {}).get('path') == 'backup':
            break
        assert process.poll() is None, 'Monitor exited during incident'
        time.sleep(.2)
    else:
        raise RuntimeError('Automatic monitor recovery did not finish within 25 seconds')
    recovered = time.time()
    checks = network.connectivity(c)
    assert all(checks.values())
    sync = request('POST', '/apply', {'intent': c})
    assert not sync['changes'] and sync['effective_path'] == 'backup'
    events = [json.loads(line) for line in log_path.read_text().splitlines() if line.startswith('{')]
    event = next(e for e in events if e['action'] == 'switch_backup')
    result = {'driver': 'actual python -m terashub monitor subprocess; driver never calls tick',
              'fault_started_at': started, 'recovered_at': recovered,
              'fault_to_detection_s': event['decision_at'] - started,
              'fault_to_observed_verified_recovery_s': recovered - started,
              'post_recovery': checks, 'override_survives_sync': sync}
    save(ROOT / 'evidence/baseline/foreground-recovery.json', result)
    print(json.dumps(result, indent=2), flush=True)
finally:
    if process is not None and process.poll() is None:
        process.send_signal(signal.SIGINT)
        try:
            process.wait(timeout=4)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=2)
    request('POST', '/fault', {'router': 'core1', 'link': 'l1', 'up': True})
    request('POST', '/remediate', {'action': 'restore-primary'})
