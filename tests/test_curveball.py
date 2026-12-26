"""Exercise the journal, independent recovery decisions and commit ordering."""
from contextlib import nullcontext
import copy
import os
import signal

import pytest

from terashub import controller as ctl
from terashub.intent import load
from terashub.system import save


@pytest.fixture
def pipeline(tmp_path, monkeypatch):
    for name in ('STATE', 'OVERRIDE', 'TRANSITION', 'MONITOR'):
        monkeypatch.setattr(ctl, name, tmp_path / (name + '.json'))
    monkeypatch.setattr(ctl, 'locked', nullcontext)
    c = load()
    save(ctl.STATE, {'intent': c})
    health = {'primary': {'available': False}, 'backup': {'available': True}}
    actual = {'edge1': 'primary', 'edge2': 'primary'}
    monkeypatch.setattr(ctl.net, 'exists', lambda _: True)
    monkeypatch.setattr(ctl.net, 'probe', lambda path: health[path])
    monkeypatch.setattr(ctl.net, 'path_health', lambda: health)
    monkeypatch.setattr(ctl.net, 'path_routes', lambda _: {
        edge: {family: {'path': path} for family in ('ipv4', 'ipv6')}
        for edge, path in actual.items()
    })
    def routes(path):
        return {'links': {}, 'addresses': {}, 'routes': [['peer', path, 'transit']]}

    monkeypatch.setattr(ctl.net, 'discover', lambda _: {
        edge: routes(path) for edge, path in actual.items()
    })
    monkeypatch.setattr(ctl, 'normalize', lambda discovered: discovered)
    monkeypatch.setattr(ctl, 'expected', lambda config: {
        edge: routes(config['underlay']['active_path']) for edge in actual
    })
    monkeypatch.setattr(ctl, 'plan', lambda config, override: {
        'changes': [{'kind': 'routes', 'namespace': edge} for edge, path in actual.items()
                    if path != ctl.effective(config, override)['underlay']['active_path']],
        'rebuild_required': [],
    })
    def replace_route(edge, command, action, dest, via, path, dev, link):
        assert (command, action, dest, via, dev, link) == (
            'route', 'replace', 'peer', 'via', 'dev', 'transit')
        actual[edge] = path

    monkeypatch.setattr(ctl, 'ip', replace_route)
    monkeypatch.setattr(ctl.net, 'connectivity', lambda _, bidirectional: {'ping': True})
    monkeypatch.setattr(ctl.net, 'service_connectivity', lambda _: {'tcp': True})
    monkeypatch.setattr(ctl.policy, 'fingerprint', lambda: 'verified-policy')
    monkeypatch.setattr(ctl, 'guard_fingerprint', lambda: 'guard')
    monkeypatch.setattr(ctl, 'audit', lambda _: None)

    return c, health, actual


def begin(c, target=None):
    return ctl.begin_transition(target or c, {'path': 'backup'}, c, {}, sample={'attempts': 1})


def test_successful_transition(pipeline):
    c, _, actual = pipeline
    result = ctl.change(c, override={'path': 'backup'}, sample={'attempts': 1})
    assert result['success'] and result['transition_verification']['passed']
    assert ctl.pending() is None and set(actual.values()) == {'backup'}
    assert ctl.read(ctl.OVERRIDE)['path'] == 'backup'


@pytest.mark.parametrize('primary,backup,action,selected', [
    (False, True, 'complete_target', 'backup'),
    (True, True, 'complete_target', 'backup'),
    (True, False, 'restore_previous', 'primary'),
    (False, False, 'wait_no_healthy_path', None),
])
def test_recovery_decisions(pipeline, primary, backup, action, selected):
    c, health, actual = pipeline
    operation = begin(c)
    ctl.journal(operation, phase='applying')
    actual['edge1'] = 'backup'
    health['primary']['available'], health['backup']['available'] = primary, backup
    assert ctl.transition_status(c)['inconsistent']
    result = ctl._recover(operation)
    assert result['action'] == action
    assert ctl.read(ctl.MONITOR)['attempts'] == 1
    if selected:
        assert result['success'] and set(actual.values()) == {selected}
        assert ctl.recover()['action'] == 'no_pending_transition'
    else:
        assert not result['success'] and ctl.transition_status(c)['inconsistent']
        assert ctl._recover(ctl.pending())['action'] == action
        assert 'automatic_attempted_at' not in ctl.pending()['recovery']


def test_verification_failure_is_held(pipeline, monkeypatch):
    c, _, _ = pipeline
    operation = begin(c)
    monkeypatch.setattr(ctl.net, 'service_connectivity', lambda _: {'tcp': False})
    result = ctl._recover(operation)
    assert not result['success'] and 'Verification failed' in result['error']
    recorded = ctl.pending()
    assert recorded['phase'] == 'failed' and recorded['failed_phase'] == 'verifying'
    assert recorded['verification']['passed'] is False and ctl.read(ctl.OVERRIDE, {}) == {}
    assert ctl._recover(recorded)['action'] == 'attempt_limit'


def test_crash_between_accepted_files(pipeline, monkeypatch):
    c, _, actual = pipeline
    target = copy.deepcopy(c)
    target['underlay']['active_path'] = 'backup'
    operation = begin(c, target)
    pid = os.fork()
    if pid == 0:
        def interrupted_save(path, value):
            if path == ctl.OVERRIDE:
                os.kill(os.getpid(), signal.SIGKILL)
            save(path, value)
        monkeypatch.setattr(ctl, 'save', interrupted_save)
        try:
            ctl._apply(target, override={'path': 'backup'}, operation=operation)
        finally:
            os._exit(99)
    _, status = os.waitpid(pid, 0)
    assert os.waitstatus_to_exitcode(status) == -signal.SIGKILL
    assert ctl.read(ctl.STATE)['intent'] == target
    assert ctl.read(ctl.OVERRIDE, {}) == {}
    recorded = ctl.pending()
    assert recorded['phase'] == 'verifying' and recorded['verification']['passed']
    actual.update(edge1='backup', edge2='backup')  # Kernel equivalent of the child writes.
    assert ctl._recover(recorded)['success']
    assert ctl.read(ctl.OVERRIDE)['path'] == 'backup' and ctl.pending() is None


def test_interrupted_recovery_spends_automatic_budget(pipeline):
    c, _, _ = pipeline
    operation = begin(c)
    ctl.journal(operation, phase='applying', recovery={'automatic_attempted_at': 1})
    assert ctl._recover(ctl.pending())['action'] == 'attempt_limit'
    assert ctl._recover(ctl.pending(), explicit=True)['success']


def test_resume_before_first_route_write(pipeline):
    c, _, actual = pipeline
    operation = begin(c)
    assert operation['phase'] == 'pending'
    assert set(actual.values()) == {'primary'}
    result = ctl._recover(operation)
    assert result['success'] and set(actual.values()) == {'backup'}
    assert ctl.change(c)['changes'] == []


def test_pending_rejects_unrelated_apply(pipeline):
    c, _, actual = pipeline
    begin(c)
    unrelated = copy.deepcopy(c)
    unrelated['policy']['backend'] = 'ovs'
    before = ctl.TRANSITION.read_bytes()
    with pytest.raises(ValueError, match='Unfinished path transition'):
        ctl.reconcile(unrelated)
    assert ctl.TRANSITION.read_bytes() == before
    assert set(actual.values()) == {'primary'}
