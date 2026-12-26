"""Deterministic software tests, not live-network evidence."""
from terashub.monitor import decision
S={'failures':3,'cooldown':60,'max_attempts':1,'automatic':True}

def test_threshold_transient_and_reset():
    s={}
    for i in range(2):s,a=decision(s,False,True,S,i);assert a=='transient'
    s,a=decision(s,True,True,S,2);assert a=='healthy' and s['failures']==0
    for i in range(3):s,a=decision(s,False,True,S,3+i)
    assert a=='switch_backup' and s['attempts']==1

def test_unavailable_backup_never_switches():
    s={}
    for i in range(10):s,a=decision(s,False,False,S,i)
    assert a=='alert_both_paths_unavailable' and s['attempts']==0

def test_one_attempt_even_after_failure_and_repeated_events():
    s={'failures':3,'attempts':1,'last_attempt':0}
    for i in (1,59,60,1000):
        s,a=decision(s,False,True,S,i);assert a=='attempt_limit'
    s,a=decision(s,True,True,S,1001)
    for i in range(3):s,a=decision(s,False,True,S,1002+i)
    assert a=='attempt_limit'

def test_cooldown_boundary():
    s={'failures':3,'attempts':0,'last_attempt':100}
    s,a=decision(s,False,True,S,159.999);assert a=='cooldown' and s['attempts']==0
    s,a=decision(s,False,True,S,160);assert a=='switch_backup'

def test_disabled():
    s,a=decision({'failures':3},False,True,{**S,'automatic':False},1)
    assert a=='alert_automatic_disabled' and s['attempts']==0
