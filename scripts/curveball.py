"""Dedicated lab experiment. The test-only writer stops just before Edge2's update."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
import select
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from terashub import controller as ctl, monitor, network as net
from terashub.__main__ import request, start_api
from terashub.intent import load
from terashub.system import ROOT, RUN, cmd, save

MARKER = RUN / 'curveball-stop.json'
EVIDENCE = RUN / 'curveball-runs'


def fault(up):
    return request('POST', '/fault', {'router': 'core1', 'link': 'l1', 'up': up})


def route_lookups(c):
    result = {}
    routers = {r['name']: r for r in c['underlay']['routers']}
    for edge, peer in (('edge1', 'edge2'), ('edge2', 'edge1')):
        result[edge] = {}
        for family in ('ipv4', 'ipv6'):
            args = ('-6',) if family == 'ipv6' else ()
            p = cmd('ip', *args, '-j', 'route', 'get', net.addr(routers[peer][family]),
                    'from', net.addr(routers[edge][family]), ns=edge, check=False)
            result[edge][family] = json.loads(p.stdout) if p.returncode == 0 else p.stderr.strip()
    return result


def traffic(c):
    def exercise(a, b, family):
        dest = net.addr(b[family])
        ping = cmd('ping', '-n', '-c', 1, '-W', 1, dest, ns=a['name'], check=False, timeout=3)
        url = f'http://[{dest}]/' if family == 'ipv6' else f'http://{dest}/'
        http = cmd('curl', '--noproxy', '*', '-fsS', '--max-time', 2, url,
                   ns=a['name'], check=False, timeout=3)
        return (f"{a['name']}->{b['name']} {family}",
                {'ping': ping.returncode == 0, 'http_identity': http.stdout.strip(),
                 'http_ok': http.returncode == 0 and http.stdout.strip() == b['name']})
    with ThreadPoolExecutor(max_workers=12) as pool:
        jobs = [pool.submit(exercise, a, b, f)
                for t in c['tenants'] for a, b in (t['endpoints'], t['endpoints'][::-1])
                for f in ('ipv4', 'ipv6')]
        return dict(job.result() for job in jobs)


def traffic_matches_policy(rows):
    return all(p["ping"] and p["http_ok"] == (not key.startswith("st2->st1"))
               for key, p in rows.items())


def snapshot(c):
    return {'time': time.time(), 'routes': route_lookups(c),
            'health': {p: net.probe(p) for p in net.PROBES},
            'traffic': traffic(c), 'override': ctl.read(ctl.OVERRIDE, {}),
            'accepted_path': ctl.effective(ctl.read(ctl.STATE)['intent'])['underlay']['active_path'],
            'monitor': ctl.read(monitor.MON, {}), 'plan': ctl.plan(c)}


def writer():
    import uvicorn
    original = ctl.ip
    original_plan = ctl.plan
    latest_plan = None

    def observe_plan(*args, **kwargs):
        nonlocal latest_plan
        latest_plan = original_plan(*args, **kwargs)
        return latest_plan

    def stop_before_edge2(ns, *args, **kwargs):
        if ns == 'edge2' and args[:2] == ('route', 'replace') and args[-1] == 'l4':
            save(MARKER, {'time': time.time(), 'pid': os.getpid(), 'next_write': [ns, *args],
                          'apply_plan': latest_plan})
            os.kill(os.getpid(), signal.SIGSTOP)
        return original(ns, *args, **kwargs)

    ctl.plan = observe_plan
    ctl.ip = stop_before_edge2
    uvicorn.run('terashub.api:app', host='127.0.0.1', port=8040, access_log=False)


def await_condition(condition, timeout, description):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if condition():
            return
        time.sleep(.05)
    raise RuntimeError(f'Timed out waiting for {description}')


def stop(process):
    if process.poll() is None:
        process.kill()
    return process.wait(timeout=5)


def run(baseline=False, presenter=None):
    c = load()
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    evidence = Path(tempfile.mkdtemp(prefix='baseline-' if baseline else 'run-', dir=EVIDENCE)) / 'experiment.json'
    events = {'evidence_path': str(evidence.relative_to(ROOT)), 'yaml_preferred_path': c['underlay']['active_path'],
              'validated_intent_hash': ctl.digest(c), 'presenter_wait_s': {}}
    processes = []
    server = None
    fault_requested = False
    shutdown_requested = False

    def show(stage):
        if presenter:
            presenter(stage, events)

    def api_down():
        import requests
        try:
            request('GET', '/health', timeout=.25)
        except requests.ConnectionError:
            return True
        return False

    try:
        start_api()
        startup = request('POST', '/apply', {'intent': c})
        if not startup['success']:
            raise RuntimeError('Startup did not finish reconciliation. Inspect make status.')
        restored = request('POST', '/remediate', {'action': 'restore-primary'})
        if not restored['success']:
            raise RuntimeError('Could not establish the primary baseline. Inspect make status.')
        last = ctl.read(monitor.MON, {}).get('last_attempt')
        if last is not None:
            remaining = max(0, c['monitoring']['cooldown'] - (time.time() - last))
            if remaining and presenter:
                print(f'Waiting {remaining:.1f}s for the existing remediation cooldown.', flush=True)
            time.sleep(remaining)
        for tenant in c['tenants']:
            for endpoint in tenant['endpoints']:
                name = endpoint['name']
                processes.append(subprocess.Popen(
                    ['ip', 'netns', 'exec', 'th-' + name, sys.executable,
                     '-m', 'terashub.service', name], start_new_session=True))
        time.sleep(.35)
        assert all(p.poll() is None for p in processes)
        events['normal'] = snapshot(c)
        assert all(p['available'] for p in events['normal']['health'].values())
        assert traffic_matches_policy(events['normal']['traffic'])
        show('baseline')
        shutdown_requested = True
        subprocess.run([sys.executable, '-m', 'terashub', 'api-stop'], check=True, timeout=10,
                       stdout=subprocess.DEVNULL)

        await_condition(api_down, 10, 'ordinary API shutdown')
        MARKER.unlink(missing_ok=True)
        with (RUN / 'curveball-writer.log').open('w') as log:
            server = subprocess.Popen([sys.executable, __file__, '--writer'], stdout=log, stderr=log,
                                      start_new_session=True)
        await_condition(lambda: not api_down(), 10, 'instrumented API startup')
        poll_log = RUN / 'curveball-monitor.log'
        with poll_log.open('w') as log:
            processes.append(subprocess.Popen([sys.executable, '-m', 'terashub', 'monitor'],
                                              stdout=log, stderr=log, start_new_session=True))
        await_condition(lambda: '"action": "healthy"' in poll_log.read_text(), 10, 'healthy monitor sample')
        fault_start = time.monotonic()
        events['fault_started_at'] = time.time()
        fault_requested = True
        fault(False)
        await_condition(MARKER.exists, 25, 'writer at first Edge2 backup route')
        status = Path(f'/proc/{server.pid}/status')
        await_condition(lambda: '\nState:\tT' in status.read_text(), 5, 'SIGSTOP')
        events['interruption'] = ctl.read(MARKER)
        events['writer_stopped'] = next(line for line in status.read_text().splitlines()
                                       if line.startswith('State:'))
        events['polls'] = [json.loads(line) for line in poll_log.read_text().splitlines()
                           if line.startswith('{')]
        events['threshold_sample'] = ctl.read(monitor.MON, {})
        if not baseline:
            events['journal_at_stop'] = ctl.pending()
            show('intent')
        events['writer_exit_code'] = stop(server)
        events['writer_killed_at'] = time.time()
        await_condition(lambda: processes[-1].poll() is not None, 10, 'monitor disconnect')
        events['interrupted'] = snapshot(c)
        audit = [json.loads(line) for line in (RUN / 'audit.jsonl').read_text().splitlines()]
        events['audit_before_restart'] = [row for row in audit
                                          if row['time'] >= events['fault_started_at']]
        routes = events['interrupted']['routes']
        assert all(routes['edge1'][f][0]['dev'] == 'l3' and routes['edge2'][f][0]['dev'] == 'l2'
                   for f in ('ipv4', 'ipv6'))
        assert events['interrupted']['monitor']['failures'] == 3
        assert events['interrupted']['monitor']['action'] == 'switch_backup'
        show('interruption')
        events['restart_requested_at'] = time.time()
        events['restart'] = start_api()
        events['restart_ready_at'] = time.time()
        if baseline:
            events['first_tick_after_restart'] = request('POST', '/remediate', {'action': 'tick'})
            try:
                events['ordinary_apply'] = request('POST', '/apply', {'intent': c})
            except RuntimeError as exc:
                events['ordinary_apply_error'] = str(exc)
            events['after_apply'] = snapshot(c)
        else:
            events['automatic_check'] = request('GET', '/state')['plan']['transition']
            assert events['automatic_check']['inconsistent']
            show('check')
            # Exercise the safe hold with both pinned paths unavailable.
            try:
                request('POST', '/fault', {'router': 'core2', 'link': 'l3', 'up': False})
                events['wait'] = request('POST', '/remediate', {'action': 'tick'})
                assert events['wait']['action'] == 'wait_no_healthy_path'
                assert route_lookups(c) == routes
                show('wait')
            finally:
                request('POST', '/fault', {'router': 'core2', 'link': 'l3', 'up': True})
            operation = ctl.pending()
            health = net.path_health()
            choice, selected = ctl.recovery_choice(operation, health)
            events['recovery_preview'] = {
                'action': choice, 'health': health,
                'plan': ctl.plan(selected['intent'], selected['override']) if selected else None,
            }
            show('preview')
            apply_start = time.monotonic()
            events['recovery_started_at'] = time.time()
            events['recovery'] = request('POST', '/apply', {'intent': c})
            events['verified_at'] = time.time()
            verified = time.monotonic()
            events['fault_to_verified_s'] = verified - fault_start
            events['apply_to_verified_s'] = verified - apply_start
            events['presenter_wait_before_verification_s'] = sum(
                duration for stage, duration in events['presenter_wait_s'].items() if stage != 'baseline')
            events['fault_to_verified_excluding_input_s'] = (
                events['fault_to_verified_s'] - events['presenter_wait_before_verification_s'])
            if not events['recovery']['success']:
                detail = events['recovery'].get('error', events['recovery']['action'])
                raise RuntimeError(f'Recovery did not verify: {detail}')
            assert events['recovery']['effective_path'] == 'backup'
            events['after_apply'] = snapshot(c)
            assert traffic_matches_policy(events['after_apply']['traffic'])
            events['repeat_apply'] = request('POST', '/apply', {'intent': c})
            assert events['repeat_apply']['changes'] == []
            show('verified')
    finally:
        try:
            if server is not None:
                stop(server)
            if processes and len(processes) == 7:
                stop(processes[-1])
            if shutdown_requested and server is None:
                if not api_down():
                    subprocess.run([sys.executable, '-m', 'terashub', 'api-stop'],
                                   check=True, timeout=10, stdout=subprocess.DEVNULL)
                await_condition(api_down, 10, 'ordinary API shutdown during cleanup')
            if shutdown_requested:
                start_api()
            if fault_requested:
                fault(True)
            if 'normal' in events:
                cleanup = request('POST', '/remediate', {'action': 'restore-primary'})
                assert cleanup['success']
                final = events['cleanup'] = snapshot(c)
                assert traffic_matches_policy(final['traffic'])
                assert final['accepted_path'] == 'primary' and not final['plan']['changes']
                assert all(p['available'] for p in final['health'].values())
                if not baseline:
                    check = final['plan']['transition']
                    assert not check['unfinished'] and check['observed_path'] == 'primary'
                show('cleanup')
        finally:
            for process in processes:
                stop(process)
            save(evidence, events)
            if presenter:
                print(f'Full JSON evidence: {evidence.relative_to(ROOT)}', flush=True)
    return events


def report_health(health):
    print('  Path probes: ' + ', '.join(
        f"{name} up ({probe['rtt_ms']} ms RTT)" if probe['available'] else f'{name} unavailable'
        for name, probe in health.items()))


def report_snapshot(snap):
    for edge, families in snap['routes'].items():
        for family, lookup in families.items():
            if isinstance(lookup, list) and lookup:
                route = lookup[0]
                detail = f"{route['dst']} via {route.get('gateway')} dev {route.get('dev')}"
            else:
                detail = str(lookup)
            print(f'  {edge} {family}: {detail}')
    report_health(snap['health'])
    for floor in (1, 2):
        checks = [p for key, p in snap['traffic'].items() if key.split('->')[0].endswith(str(floor))]
        print(f"  Floor {floor}: ping {sum(p['ping'] for p in checks)}/{len(checks)}, "
              f"HTTP peer identity {sum(p['http_ok'] for p in checks)}/{len(checks)} "
              '(reverse Startup HTTP is denied by policy)')


def report_changes(label, changes):
    detail = ', '.join(' '.join(str(change[k]) for k in ('kind', 'namespace', 'device') if k in change)
                       for change in changes)
    print(f'  {label}: {detail or "none"}')


def present(stage, events, interactive=False, timeout=60):
    if stage == 'baseline':
        snap = events['normal']
        print('\n1. Healthy baseline')
        print(f"  YAML preferred path: {events['yaml_preferred_path']}; "
              f"effective path: {snap['plan']['effective_path']}")
        report_snapshot(snap)
    elif stage == 'intent':
        print('\n2. Primary fault and validated backup intent')
        fault_time = events['fault_started_at']
        polls = [p for p in events['polls'] if p['sample_started_at'] >= fault_time]
        for number, poll in enumerate(polls, 1):
            print(f"  Failed poll {number}: {poll['action']}")
            report_health(poll['paths'])
        sample = events['threshold_sample']
        print(f"  Failed poll {sample['failures']}: {sample['action']} (persisted monitor sample)")
        report_health(sample['paths'])
        journal = events['journal_at_stop']
        override = journal['target']['override']
        print(f"  Candidate override: {override['path']} ({override['reason']}); "
              "awaiting acceptance")
        print(f"  Validated intent: {events['validated_intent_hash'][:12]}; "
              f"journal {journal['id']} created at {journal['created_at']:.3f} UNIX time, "
              f"phase {journal['phase']}")
        report_changes('Initial controller plan', events['interruption']['apply_plan']['changes'])
        report_changes('Journal progress', journal['completed_changes'])
    elif stage == 'interruption':
        snap = events['interrupted']
        print('\n3. Controller interrupted')
        print(f"  Writer PID {events['interruption']['pid']} exit {events['writer_exit_code']}; "
              f"next write was {' '.join(events['interruption']['next_write'])}")
        report_snapshot(snap)
        journal = events.get('journal_at_stop')
        print(f"  Last accepted path: {snap['accepted_path']}; "
              f"unfinished target: {journal['target']['path'] if journal else 'unrecorded'}")
    elif stage == 'check':
        check = events['automatic_check']
        print('\n4. Automatic check after API restart')
        print(f"  API PID {events['restart'].get('pid')}; "
              f"unfinished={check['unfinished']}; inconsistent={check['inconsistent']}")
    elif stage == 'wait':
        wait = events['wait']
        print('\n5. Recovery decision')
        report_health(wait['recovery']['transition']['operation']['recovery']['health'])
        print(f"  WAIT: {wait['action']}")
    elif stage == 'preview':
        preview = events['recovery_preview']
        report_health(preview['health'])
        print(f"  Decision after backup repair (preview): {preview['action'].replace('_', ' ').upper()}")
        if preview['plan'] is not None:
            report_changes('Recovery plan', preview['plan']['changes'])
    elif stage == 'verified':
        result = events['recovery']
        snap = events['after_apply']
        check = snap['plan']['transition']
        print('\n6. Apply and verify')
        print(f"  Pipeline decision: {result['action']}")
        report_changes('Applied', result['changes'])
        report_snapshot(snap)
        services = result['transition_verification']['services']
        print(f"  Allowed TCP: {sum(services.values())}/{len(services)}; "
              f"route consistency: {not check['inconsistent']}; "
              f"accepted path: {snap['accepted_path']}; pending: {check['unfinished']}")
        print(f"  Apply to verified: {events['apply_to_verified_s']:.2f}s; "
              f"fault to verified: {events['fault_to_verified_s']:.2f}s "
              f"({events['presenter_wait_before_verification_s']:.2f}s presenter input, "
              f"{events['fault_to_verified_excluding_input_s']:.2f}s excluding input)")
    elif stage == 'cleanup':
        snap = events['cleanup']
        print('\n7. Cleanup')
        print(f"  Accepted path: {snap['accepted_path']}; "
              f"remaining plan changes: {len(snap['plan']['changes'])}")
        report_health(snap['health'])
        print(f"  Tenant ping: {sum(p['ping'] for p in snap['traffic'].values())}/{len(snap['traffic'])}")

    sys.stdout.flush()
    if interactive and stage != 'cleanup':
        start = time.monotonic()
        try:
            prompt = 'Inspect the recovered lab from terminal 2, then press Enter to clean up' if stage == 'verified' else 'Press Enter to continue'
            print(f'  {prompt} ({timeout:g}s timeout). ', end='', flush=True)
            if not select.select([sys.stdin], [], [], timeout)[0]:
                raise TimeoutError('Presenter input timed out')
            if not sys.stdin.readline():
                raise EOFError('Presenter input closed')
        finally:
            events['presenter_wait_s'][stage] = time.monotonic() - start


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--writer', action='store_true')
    mode.add_argument('--interactive', action='store_true')
    mode.add_argument('--verbose', action='store_true')
    mode.add_argument('--baseline', action='store_true')
    parser.add_argument('--pause-timeout', type=float, default=60, metavar='SECONDS')
    args = parser.parse_args()
    if args.writer:
        writer()
    elif args.verbose or args.baseline:
        result = run(args.baseline)
        print(json.dumps(result, indent=2))
        print(f"Full JSON evidence: {result['evidence_path']}", file=sys.stderr)
    else:
        if args.interactive and not sys.stdin.isatty():
            parser.error('--interactive requires a terminal')
        if not 0 < args.pause_timeout <= 90:
            parser.error('--pause-timeout must be greater than 0 and at most 90 seconds')
        try:
            run(presenter=lambda stage, events: present(stage, events, args.interactive,
                                                        args.pause_timeout))
        except (TimeoutError, EOFError, KeyboardInterrupt) as exc:
            print(f"\nDemonstration stopped: {str(exc) or 'Ctrl+C'}", file=sys.stderr)
            raise SystemExit(130 if isinstance(exc, KeyboardInterrupt) else 1)
