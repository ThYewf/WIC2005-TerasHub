"""Read-only view of the live lab and the existing monitor's observations."""
import argparse
from collections import deque
import json
from pathlib import Path
import subprocess
import sys
import time

import requests

from . import controller as ctl, monitor, network as net
from .__main__ import request
from .intent import load
from .system import RUN


def monitor_running():
    # The authoritative monitor is a foreground CLI process inside this container.
    for proc in Path('/proc').glob('[0-9]*/cmdline'):
        try:
            args = proc.read_bytes().split(b'\0')
        except OSError:
            continue
        if args[1:4] == [b'-m', b'terashub', b'monitor']:
            return True
    return False


def audit_events():
    try:
        with (RUN / 'audit.jsonl').open() as log:
            lines = deque(log, maxlen=80)
    except FileNotFoundError:
        return []
    events = []
    for line in lines:
        try:
            events.append(json.loads(line))
        except json.JSONDecodeError:
            # A concurrent append can leave the last line incomplete.
            continue
    return events


def sample(intent):
    warnings = []
    try:
        controller = request('GET', '/health', timeout=1)['status'] == 'ok'
    except (OSError, RuntimeError, requests.RequestException):
        controller = False
    if not controller:
        warnings.append('API unavailable. Local kernel and runtime observations are shown.')

    accepted = ctl.read(ctl.STATE, {}).get('intent')
    current = accepted or intent
    if net.exists('edge1'):
        try:
            view = monitor.telemetry(current)
        except (RuntimeError, OSError, subprocess.TimeoutExpired) as exc:
            warnings.append(f'Live telemetry unavailable ({type(exc).__name__}).')
            view = {}
    else:
        warnings.append('Edge1 namespace unavailable.')
        view = {}
    if not view:
        view = {'paths': {}, 'interface_counters': {}, 'monitor': ctl.read(monitor.MON, {}),
                'override': ctl.read(ctl.OVERRIDE, {}), 'transition': ctl.transition_status(current)}

    transition = view['transition']
    operation = transition['operation']
    unfinished = transition['unfinished']
    previous = operation['previous'] if unfinished else None
    settings = (previous['intent'] if previous else current)['monitoring']
    accepted_path = previous['path'] if previous else (
        view['override'].get('path', accepted['underlay']['active_path']) if accepted else None)
    effective = view['override'].get('path', current['underlay']['active_path'])

    now = time.time()
    record = view['monitor']
    polled = record.get('time')
    last_attempt = record.get('last_attempt')
    age = now - polled if polled is not None else None
    stale = age is None or age > max(5, settings['interval'] * 3)
    running = monitor_running()
    if stale:
        warnings.append('No recent authoritative monitor poll. Path probes above are dashboard observations.')
    if not running:
        warnings.append('Foreground monitor inactive. Dashboard never requests remediation.')

    paths = view['paths']
    if unfinished or transition['inconsistent']:
        state = 'INTERRUPTED'
    elif not paths or not transition['observed_path'] or not controller:
        state = 'UNAVAILABLE'
    elif not paths[transition['observed_path']]['available']:
        state = 'DEGRADED'
    elif (operation and operation['phase'] == 'committed'
          and operation['selected_path'] == transition['observed_path']
          and (operation['selected_path'] == 'backup' or operation['recovery'])):
        state = 'RECOVERED'
    elif not all(path['available'] for path in paths.values()):
        state = 'DEGRADED'
    else:
        state = 'HEALTHY'

    events = []
    for row in audit_events():
        kind = row.get('operation')
        result = row.get('result', {})
        if kind == 'monitor' and result.get('action') == 'healthy':
            continue
        if kind == 'fault':
            detail = f"{row['router']}/{row['link']} {'up' if row['up'] else 'down'}"
        elif kind == 'monitor':
            detail = result.get('action', 'unknown')
            if result.get('error') or result.get('recovery', {}).get('error'):
                detail += ' (verification or apply error)'
        elif kind == 'apply' and (row.get('success') is False or result.get('changes')
                                  or result.get('operation_id')):
            verified = result.get('effective_path')
            detail = f'verified {verified}' if verified else 'failed'
        else:
            continue
        events.append({'time': row['time'], 'operation': kind, 'detail': detail})

    return {'time': now, 'state': state, 'controller': controller, 'monitor_running': running,
            'preferred': intent['underlay']['active_path'], 'effective': effective,
            'accepted': accepted_path, 'paths': paths, 'routes': transition['observed_routes'],
            'counters': view['interface_counters'], 'unfinished': unfinished,
            'inconsistent': transition['inconsistent'], 'phase': operation['phase'] if operation else None,
            'target': operation['target']['path'] if unfinished else None,
            'last_poll': polled, 'poll_age_s': age, 'poll_stale': stale,
            'failures': record.get('failures'), 'threshold': settings['failures'],
            'attempts': record.get('attempts'), 'max_attempts': settings['max_attempts'],
            'cooldown_s': max(0, settings['cooldown'] - (now - last_attempt)) if last_attempt else 0,
            'automatic': settings['automatic'], 'events': events[-5:], 'warnings': warnings}


def stamp(value):
    return time.strftime('%H:%M:%S UTC', time.gmtime(value)) if value is not None else 'unavailable'


def render(data):
    display = lambda value: '—' if value is None else str(value)
    lines = [
        f"TERAS HUB  {data['state']}   |   observed {stamp(data['time'])}",
        f"API {'online' if data['controller'] else 'unavailable'}   |   "
        f"Monitor {'running' if data['monitor_running'] else 'inactive'}   |   "
        f"last poll {stamp(data['last_poll'])}",
        f"Preferred {data['preferred']}   |   effective {data['effective']}   |   "
        f"last accepted {display(data['accepted'])}",
    ]
    lines.append('Path probes   ' + '   |   '.join(
        f"{name}: " + (f"UP {row['rtt_ms']} ms" if row['available'] else 'DOWN')
        for name, row in data['paths'].items()) if data['paths'] else 'Path probes unavailable')
    for edge, families in data['routes'].items():
        for family, route in families.items():
            forward = (f"{route['destination']} via {route['gateway'] or '—'} dev {route['device']}"
                       if route['device'] else 'route unavailable')
            lines.append(f"  {edge} {family}   {display(route['path']):7} {forward}")
    for device, counts in data['counters'].items():
        totals = '   |   '.join(f"{direction.upper()} {stats['packets']:,} pkt / {stats['bytes']:,} B"
                                for direction in ('rx', 'tx') if (stats := counts.get(direction)))
        lines.append(f'  edge1/{device}   {totals or "counters unavailable"}')
    lines.extend([
        f"Failed polls {display(data['failures'])}/{data['threshold']}   |   "
        f"attempts {display(data['attempts'])}/{data['max_attempts']}   |   "
        f"cooldown {data['cooldown_s']:.0f}s   |   automatic {'on' if data['automatic'] else 'off'}",
        f"Pending {'yes' if data['unfinished'] else 'no'}   |   "
        f"route inconsistency {'yes' if data['inconsistent'] else 'no'}   |   "
        f"journal {display(data['phase'])}   |   pending target {display(data['target'])}",
    ])
    lines.extend(f"! {warning}" for warning in data['warnings'])
    lines.append('Recent events')
    lines.extend(f"  {stamp(event['time'])}  {event['operation']}  {event['detail']}"
                 for event in data['events'])
    if not data['events']:
        lines.append('  No recent incidents or configuration changes')
    return '\n'.join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--once', action='store_true', help='print one sample')
    parser.add_argument('--json', action='store_true', help='emit observations as JSON lines')
    args = parser.parse_args()
    intent = load()
    try:
        while True:
            start = time.monotonic()
            data = sample(intent)
            if sys.stdout.isatty() and not (args.once or args.json):
                print('\033[H\033[2J', end='')
            print(json.dumps(data) if args.json else render(data), flush=True)
            if args.once:
                return
            time.sleep(max(0, intent['monitoring']['interval'] - (time.monotonic() - start)))
    except KeyboardInterrupt:
        return


if __name__ == '__main__':
    main()
