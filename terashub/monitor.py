"""Independent path probes and a persisted, bounded incident state machine."""
import time
from . import network as net, controller as ctl
from .system import save, js

MON = ctl.MONITOR

def decision(state,primary,backup,settings,now):
    s=dict(state)
    s.setdefault('failures',0);s.setdefault('attempts',0);s.setdefault('last_attempt',None)
    if primary:
        s['failures']=0
        return s,'healthy'
    s['failures']+=1
    if s['failures']<settings['failures']:return s,'transient'
    s['incident']=True
    if not backup:return s,'alert_both_paths_unavailable'
    if not settings['automatic']:return s,'alert_automatic_disabled'
    if s['attempts']>=settings['max_attempts']:return s,'attempt_limit'
    if s['last_attempt'] is not None and now-s['last_attempt']<settings['cooldown']:return s,'cooldown'
    s['attempts']+=1;s['last_attempt']=now
    return s,'switch_backup'

def counters():
    return {x['ifname']:x.get('stats64',x.get('stats',{})) for x in js('ip','-j','-s','link',ns='edge1') if x['ifname'] in ('l1','l3')}

def telemetry(c):
    return {'time':time.time(),'paths':{p:net.probe(p) for p in net.PROBES},'interface_counters':counters(),'monitor':ctl.read(MON,{}),'override':ctl.read(ctl.OVERRIDE,{}),'transition':ctl.transition_status(c)}

def tick(c,manual=False):
    with ctl.locked():
        operation = ctl.pending()
        if operation:
            recovery = ctl._recover(operation)
            result = {'action': recovery['action'], 'recovery': recovery}
            ctl.audit({'operation': 'monitor', 'result': result})
            return result
        c = ctl.read(ctl.STATE, {}).get('intent', c)
        now=time.time()
        paths={p:net.probe(p) for p in net.PROBES}
        settings=dict(c['monitoring'])
        if manual:settings['automatic']=True
        s,action=decision(ctl.read(MON,{}),paths['primary']['available'],paths['backup']['available'],settings,now)
        s.update(time=now,paths=paths,action=action)
        result={'action':action,'paths':paths,'interface_counters':counters(),'sample_started_at':now,'decision_at':time.time()}
        if action=='switch_backup':
            try:
                result['result']=ctl.change(c,override={'path':'backup','reason':'primary failure','time':now},sample=s)
                s['recovered_at']=time.time()
                s['recovery_after_threshold_s']=s['recovered_at']-now
            except Exception as e:
                s['error']=str(e);result['error']=str(e)
        save(MON,s)
        ctl.audit({'operation':'monitor','result':result})
        return result

def restore(c):
    with ctl.locked():
        operation = ctl.pending()
        if operation:
            recovered = ctl._recover(operation, explicit=True)
            if not recovered['success']:
                return recovered
            c = ctl.read(ctl.STATE)['intent']
        c = ctl.read(ctl.STATE, {}).get('intent', c)
        if not net.probe('primary')['available']:raise ValueError('Primary path is not healthy')
        override = {} if c['underlay']['active_path'] == 'primary' else {
            'path': 'primary', 'reason': 'operator restore', 'time': time.time(),
        }
        result = ctl.change(c, override=override)
        previous=ctl.read(MON,{})
        save(MON,{'failures':0,'attempts':0,'last_attempt':previous.get('last_attempt'),'operator_restored_at':time.time()})
        return result
