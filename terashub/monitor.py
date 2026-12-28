"""Independent path probes and a persisted, bounded incident state machine."""
import time
from . import network as net, controller as ctl
from .system import save, js

# Path to the persisted JSON file storing monitor state (failures, attempts, timestamps)
MON = ctl.MONITOR

def decision(state, primary, backup, settings, now):
    """Pure C5 state machine: decides whether to stay healthy, wait, alert, or failover."""
    s = dict(state)
    # Initialize persisted counters if this is the first run
    s.setdefault('failures', 0)
    s.setdefault('attempts', 0)
    s.setdefault('last_attempt', None)

    # Primary path is up: reset consecutive failure count and stay healthy
    if primary:
        s['failures'] = 0
        return s, 'healthy'

    # Primary path is down: increment consecutive failure counter
    s['failures'] += 1
    # Wait until consecutive failures reach the threshold (e.g., 3) to ignore brief blips
    if s['failures'] < settings['failures']:
        return s, 'transient'

    # Threshold reached: mark this as an active incident
    s['incident'] = True

    # Bounded failover guardrails (checked in order):
    # 1. Do not switch if the backup path is also down
    if not backup:
        return s, 'alert_both_paths_unavailable'
    # 2. Do not switch automatically if automatic failover is disabled in settings
    if not settings['automatic']:
        return s, 'alert_automatic_disabled'
    # 3. Stop retrying once max failover attempts are exhausted (prevents flapping)
    if s['attempts'] >= settings['max_attempts']:
        return s, 'attempt_limit'
    # 4. Enforce cooldown window between failover attempts
    if s['last_attempt'] is not None and now - s['last_attempt'] < settings['cooldown']:
        return s, 'cooldown'

    # All guardrails passed: record this attempt and trigger failover to backup
    s['attempts'] += 1
    s['last_attempt'] = now
    return s, 'switch_backup'

def counters():
    """Collect interface packet/byte/drop stats for l1 (primary) and l3 (backup) on edge1."""
    return {
        x['ifname']: x.get('stats64', x.get('stats', {}))
        for x in js('ip', '-j', '-s', 'link', ns='edge1')
        if x['ifname'] in ('l1', 'l3')
    }

def telemetry(c):
    """Return a full C5 monitoring snapshot: probes, counters, monitor state, override, and transition status."""
    return {
        'time': time.time(),
        'paths': {p: net.probe(p) for p in net.PROBES},
        'interface_counters': counters(),
        'monitor': ctl.read(MON, {}),
        'override': ctl.read(ctl.OVERRIDE, {}),
        'transition': ctl.transition_status(c),
    }

def tick(c, manual=False):
    """Run one monitoring cycle under a lock to probe paths and execute bounded failover if needed."""
    with ctl.locked():
        # Crash recovery: if a previous transition was left unfinished, recover it before probing
        operation = ctl.pending()
        if operation:
            recovery = ctl._recover(operation)
            result = {'action': recovery['action'], 'recovery': recovery}
            ctl.audit({'operation': 'monitor', 'result': result})
            return result

        # Load the latest active intent from state (fallback to passed-in config c)
        c = ctl.read(ctl.STATE, {}).get('intent', c)
        now = time.time()
        # Probe both primary and backup paths independently
        paths = {p: net.probe(p) for p in net.PROBES}
        settings = dict(c['monitoring'])
        # Allow a manual trigger to bypass automatic=False
        if manual:
            settings['automatic'] = True

        # Run the decision state machine using persisted state
        s, action = decision(
            ctl.read(MON, {}),
            paths['primary']['available'],
            paths['backup']['available'],
            settings,
            now,
        )
        # Attach latest probe results and chosen action to the state snapshot
        s.update(time=now, paths=paths, action=action)
        result = {
            'action': action,
            'paths': paths,
            'interface_counters': counters(),
            'sample_started_at': now,
            'decision_at': time.time(),
        }

        # Apply the failover override through the controller if all guardrails passed
        if action == 'switch_backup':
            try:
                result['result'] = ctl.change(
                    c,
                    override={'path': 'backup', 'reason': 'primary failure', 'time': now},
                    sample=s,
                )
                # Record recovery timing after the failure threshold was hit
                s['recovered_at'] = time.time()
                s['recovery_after_threshold_s'] = s['recovered_at'] - now
            except Exception as e:
                s['error'] = str(e)
                result['error'] = str(e)

        # Persist updated monitor state and append this cycle to the audit log
        save(MON, s)
        ctl.audit({'operation': 'monitor', 'result': result})
        return result

def restore(c):
    """Explicit operator action to fail back to the primary path once it is healthy."""
    with ctl.locked():
        # Finish or roll back any stuck/pending operation first
        operation = ctl.pending()
        if operation:
            recovered = ctl._recover(operation, explicit=True)
            if not recovered['success']:
                return recovered
            c = ctl.read(ctl.STATE)['intent']

        c = ctl.read(ctl.STATE, {}).get('intent', c)
        # Refuse to restore if the primary path is still failing
        if not net.probe('primary')['available']:
            raise ValueError('Primary path is not healthy')

        # Clear override if intent defaults to primary; otherwise explicitly override to primary
        override = {} if c['underlay']['active_path'] == 'primary' else {
            'path': 'primary', 'reason': 'operator restore', 'time': time.time(),
        }
        result = ctl.change(c, override=override)

        # Reset failure and attempt counters while keeping last_attempt for cooldown history
        previous = ctl.read(MON, {})
        save(MON, {
            'failures': 0,
            'attempts': 0,
            'last_attempt': previous.get('last_attempt'),
            'operator_restored_at': time.time(),
        })
        return result
