"""Dedicated lab experiment. The test-only writer stops just before Edge2's update."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from terashub import controller as ctl, monitor, network as net
from terashub.__main__ import request, start_api
from terashub.intent import load
from terashub.system import ROOT, RUN, cmd, save

MARKER = RUN / 'curveball-stop.json'
EVIDENCE = ROOT / 'evidence/curveball'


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

    def stop_before_edge2(ns, *args, **kwargs):
        if ns == 'edge2' and args[:2] == ('route', 'replace') and args[-1] == 'l4':
            save(MARKER, {'time': time.time(), 'pid': os.getpid(), 'next_write': [ns, *args]})
            os.kill(os.getpid(), signal.SIGSTOP)
        return original(ns, *args, **kwargs)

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


def run(baseline=False):
    c = load()
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    start_api()
    request('POST', '/remediate', {'action': 'restore-primary'})
    last = ctl.read(monitor.MON, {}).get('last_attempt')
    if last is not None:
        time.sleep(max(0, c['monitoring']['cooldown'] - (time.time() - last)))
    request_id = 'original' if baseline else 'recovered'
    events = {}
    processes = []
    server = None
    try:
        for tenant in c['tenants']:
            for endpoint in tenant['endpoints']:
                name = endpoint['name']
                processes.append(subprocess.Popen(
                    ['ip', 'netns', 'exec', 'th-' + name, sys.executable,
                     '-m', 'terashub.service', name]))
        time.sleep(.35)
        assert all(p.poll() is None for p in processes)
        events['normal'] = snapshot(c)
        assert all(p['available'] for p in events['normal']['health'].values())
        assert traffic_matches_policy(events['normal']['traffic'])
        subprocess.run([sys.executable, '-m', 'terashub', 'api-stop'], check=True, timeout=10)

        def api_down():
            import requests
            try:
                request('GET', '/health', timeout=.25)
            except requests.ConnectionError:
                return True
            return False

        await_condition(api_down, 10, 'ordinary API shutdown')
        MARKER.unlink(missing_ok=True)
        with (RUN / 'curveball-writer.log').open('w') as log:
            server = subprocess.Popen([sys.executable, __file__, '--writer'], stdout=log, stderr=log)
        await_condition(lambda: not api_down(), 10, 'instrumented API startup')
        poll_log = RUN / 'curveball-monitor.log'
        with poll_log.open('w') as log:
            processes.append(subprocess.Popen([sys.executable, '-m', 'terashub', 'monitor'],
                                              stdout=log, stderr=log))
        await_condition(lambda: '"action": "healthy"' in poll_log.read_text(), 10, 'healthy monitor sample')
        events['fault_started_at'] = time.time()
        fault(False)
        await_condition(MARKER.exists, 25, 'writer at first Edge2 backup route')
        status = Path(f'/proc/{server.pid}/status')
        await_condition(lambda: '\nState:\tT' in status.read_text(), 5, 'SIGSTOP')
        events['interruption'] = ctl.read(MARKER)
        events['writer_stopped'] = next(line for line in status.read_text().splitlines()
                                       if line.startswith('State:'))
        events['writer_exit_code'] = stop(server)
        events['writer_killed_at'] = time.time()
        await_condition(lambda: processes[-1].poll() is not None, 10, 'monitor disconnect')
        events['polls'] = [json.loads(line) for line in poll_log.read_text().splitlines()
                           if line.startswith('{')]
        events['interrupted'] = snapshot(c)
        audit = [json.loads(line) for line in (RUN / 'audit.jsonl').read_text().splitlines()]
        events['audit_before_restart'] = [row for row in audit
                                          if row['time'] >= events['fault_started_at']]
        routes = events['interrupted']['routes']
        assert all(routes['edge1'][f][0]['dev'] == 'l3' and routes['edge2'][f][0]['dev'] == 'l2'
                   for f in ('ipv4', 'ipv6'))
        assert events['interrupted']['monitor']['failures'] == 3
        assert events['interrupted']['monitor']['action'] == 'switch_backup'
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
            # Exercise the safe hold with both pinned paths unavailable.
            request('POST', '/fault', {'router': 'core2', 'link': 'l3', 'up': False})
            try:
                events['wait'] = request('POST', '/remediate', {'action': 'tick'})
                assert events['wait']['action'] == 'wait_no_healthy_path'
                assert route_lookups(c) == routes
            finally:
                request('POST', '/fault', {'router': 'core2', 'link': 'l3', 'up': True})
            events['recovery_started_at'] = time.time()
            events['recovery'] = request('POST', '/apply', {'intent': c})
            events['verified_at'] = time.time()
            events['fault_to_verified_s'] = events['verified_at'] - events['fault_started_at']
            events['apply_to_verified_s'] = events['verified_at'] - events['recovery_started_at']
            assert events['recovery']['success'] and events['recovery']['effective_path'] == 'backup'
            events['after_apply'] = snapshot(c)
            assert traffic_matches_policy(events['after_apply']['traffic'])
            assert request('POST', '/apply', {'intent': c})['changes'] == []
    finally:
        try:
            if server is not None:
                stop(server)
            if processes and len(processes) == 7:
                stop(processes[-1])
            start_api()
            fault(True)
            cleanup = request('POST', '/remediate', {'action': 'restore-primary'})
            assert cleanup['success']
            events['cleanup'] = snapshot(c) if len(processes) == 7 else ctl.plan(c)
        finally:
            for process in processes:
                stop(process)
            save(EVIDENCE / f'{request_id}-interruption.json', events)
    return events


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--writer', action='store_true')
    mode.add_argument('--baseline', action='store_true')
    args = parser.parse_args()
    if args.writer:
        writer()
    else:
        print(json.dumps(run(args.baseline), indent=2))
