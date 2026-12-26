"""Small serialized reconciler: validate, discover, plan, apply, verify, audit."""
import copy
import fcntl
import hashlib
import json
import time
import ipaddress as ia
from contextlib import contextmanager
from uuid import uuid4
from .system import ROOT, RUN, runtime, cmd, ip, js, save
from .intent import load, validate, IntentError
from . import network as net, policy

STATE=RUN/'state.json'
OVERRIDE=RUN/'override.json'
TRANSITION = RUN / 'transition.json'
MONITOR = RUN / 'monitor.json'

def digest(c): return hashlib.sha256(json.dumps(c,sort_keys=True).encode()).hexdigest()

def read(path, default=None):
    return json.loads(path.read_text()) if path.exists() else default

@contextmanager
def locked():
    runtime()
    with (RUN/'change.lock').open('a') as f:
        fcntl.flock(f,fcntl.LOCK_EX)
        yield

def effective(c,override=None):
    c=copy.deepcopy(c)
    over=read(OVERRIDE,{}) if override is None else override
    if over:
        if over.get('path') not in ('primary','backup'): raise IntentError('Invalid operational override')
        c['underlay']['active_path']=over['path']
    return validate(c)

def expected(c):
    out={n:{'links':{},'addresses':{},'routes':[]} for n in net.namespaces(c)}
    def link(n,d,kind,mtu,master=None,up=True,**extra):
        out[n]['links'][d]={'kind':kind,'mtu':mtu,'master':master,**({'up':True} if up else {}),**extra}
        out[n]['addresses'].setdefault(d,[])
    def address(n,d,a): out[n]['addresses'].setdefault(d,[]).append(str(ia.ip_interface(a)))
    for n in out: link(n,'lo','loopback',65536)
    for r in c['underlay']['routers']:
        for f in (4,6): address(r['name'],'lo',r['ipv'+str(f)])
    for path,values in net.PROBES.items():
        for n,a in zip(('edge1','edge2'),values):address(n,'lo',a+'/32')
    for l in c['underlay']['links']:
        for s in ('a','b'):
            # Transit availability is observed independently; do not "repair" a physical fault during failover.
            link(l[s],l['name'],'veth',c['underlay']['mtu'],up=False)
            for f in (4,6): address(l[s],l['name'],l[s+str(f)])
    for t in c['tenants']:
        for floor in (1,2):
            n='edge'+str(floor); other='edge'+str(3-floor)
            link(n,'br-'+t['name'],'bridge',c['overlay']['mtu'])
            link(n,'vx-'+t['name'],'vxlan',c['overlay']['mtu'],'br-'+t['name'],vni=t['vni'],local=net.addr(next(r['ipv4'] for r in c['underlay']['routers'] if r['name']==n)),remote=net.addr(next(r['ipv4'] for r in c['underlay']['routers'] if r['name']==other)),port=c['overlay']['port'])
        for h in t['endpoints']:
            n='edge'+str(h['floor'])
            link(n,'ac-'+t['name'],'veth',c['overlay']['mtu'],'br-'+t['name'])
            link(h['name'],'eth0','veth',c['overlay']['mtu'])
            for f in (4,6): address(h['name'],'eth0',h['ipv'+str(f)])
    for n,dest,via,dev in net.route_specs(c,c['underlay']['active_path']):out[n]['routes'].append([str(ia.ip_network(dest)),via,dev])
    for n in out:
        for d in out[n]['addresses']:out[n]['addresses'][d].sort()
        out[n]['routes'].sort()
    return out

def normalize(raw):
    out={}
    for n,s in raw.items():
        out[n]={'links':{},'addresses':{},'routes':[]}
        for l in s['links']:
            info=l.get('linkinfo',{}); kind=info.get('info_kind',l.get('link_type'))
            x={'kind':kind,'mtu':l['mtu'],'master':l.get('master'),'up':'UP' in l['flags']}
            if kind=='vxlan':
                v=info['info_data'];x.update(vni=v['id'],local=v.get('local'),remote=v.get('remote'),port=v.get('port'))
            out[n]['links'][l['ifname']]=x
        for l in s['addresses']:
            out[n]['addresses'][l['ifname']]=sorted(a['local']+'/'+str(a['prefixlen']) for a in l['addr_info'] if a['scope']=='global' and a['local'] not in ('127.0.0.1','::1'))
        for r in s['routes4']+s['routes6']:
            d=r.get('dst','default')
            attached={str(ia.ip_interface(a).network) for values in out[n]['addresses'].values() for a in values}
            canonical=str(ia.ip_network(d if '/' in d else d+('/128' if ':' in d else '/32'))) if d!='default' else d
            if r.get('protocol')=='kernel' and not r.get('gateway') and canonical in attached:continue
            if d.startswith('fe80:'): continue
            if d!='default' and '/' not in d:d+='/'+('128' if ':' in d else '32')
            out[n]['routes'].append([d,r.get('gateway'),r.get('dev')])
        out[n]['routes'].sort(key=str)
    return out

def available(wanted,actual):
    # An administratively failed transit interface loses kernel routes. Repair its
    # configuration when restored, rather than trying to route through a failed device.
    wanted=copy.deepcopy(wanted)
    for n,w in wanted.items():
        a=actual.get(n,{})
        down={d for d,l in a.get('links',{}).items() if d.startswith('l') and d!='lo' and not l.get('up')}
        w['routes']=[r for r in w['routes'] if r[2] not in down]
        for d in down:w['addresses'][d]=a.get('addresses',{}).get(d,[])
        if n in actual:actual[n]['routes']=[r for r in a['routes'] if r[2] not in down]
    return wanted

def guard_fingerprint():
    import re
    values=[]
    for n in ('edge1','edge2'):
        p=cmd('nft','list','table','inet','th_tunnel',ns=n,check=False)
        values.append(re.sub(r'counter packets \d+ bytes \d+','counter',p.stdout))
    return digest(values)

def plan(c,override=None):
    validate(c)
    e=effective(c,override)
    actual=normalize(net.discover(e)); wanted=available(expected(e),actual); state=read(STATE,{})
    changes=[]; rebuild=[]
    if not actual:
        changes.append({'kind':'build','detail':'Create complete lab'})
    else:
        for n,w in wanted.items():
            a=actual.get(n)
            if a is None: rebuild.append('Missing namespace '+n);continue
            if set(a['links'])!=set(w['links']):rebuild.append('Interface inventory differs in '+n);continue
            for dev,props in w['links'].items():
                observed=a['links'][dev]
                if any(observed.get(k)!=v for k,v in props.items()):
                    if any(observed.get(k)!=v for k,v in props.items() if k in ('kind','vni','local','remote','port')):
                        rebuild.append('Structural link difference '+n+'/'+dev)
                    else:changes.append({'kind':'attributes','namespace':n,'device':dev})
            if a['addresses']!=w['addresses']:changes.append({'kind':'addresses','namespace':n})
            if a['routes']!=w['routes']:changes.append({'kind':'routes','namespace':n})
        if state.get('structural') and state['structural']!=structural(c):rebuild.append('Intent topology/addressing/MTU changed; explicit rebuild required')
        if policy.backend()!=e['policy']['backend'] or state.get('policy_spec')!=digest(e['policy']) or state.get('policy_fingerprint')!=policy.fingerprint():
            changes.append({'kind':'policy','backend':e['policy']['backend']})
        if state.get('guard_version')!=2 or state.get('guard')!=guard_fingerprint():changes.append({'kind':'tunnel_guard'})
        for n in net.ROUTERS:
            if n not in actual:continue
            for setting in ('net.ipv4.ip_forward','net.ipv6.conf.all.forwarding'):
                if cmd('sysctl','-n',setting,ns=n).stdout.strip()!='1':changes.append({'kind':'forwarding','namespace':n,'setting':setting})
    return {'changes':changes,'rebuild_required':rebuild,'effective_path':e['underlay']['active_path'],'intent_hash':digest(c),'override':read(OVERRIDE,{}) if override is None else override,'transition':transition_status(e),'offline_interfaces':[n+'/'+d for n,a in actual.items() for d,l in a['links'].items() if d.startswith('l') and d!='lo' and not l['up']]}

def structural(c):
    c=copy.deepcopy(c);c['underlay'].pop('active_path');c.pop('policy');c.pop('monitoring')
    return digest(c)

def audit(event):
    runtime()
    with (RUN/'audit.jsonl').open('a') as f:f.write(json.dumps({'time':time.time(),**event})+'\n')

def pending():
    operation = read(TRANSITION)
    return operation if operation and operation['phase'] != 'committed' else None


def route_paths(routes):
    return {row['path'] for edge in routes.values() for row in edge.values()}


def transition_status(c):
    operation = read(TRANSITION)
    routes = net.path_routes(c)
    paths = route_paths(routes)
    return {'unfinished': bool(operation and operation['phase'] != 'committed'),
            'inconsistent': len(paths) > 1, 'observed_routes': routes,
            'observed_path': next(iter(paths)) if len(paths) == 1 else None,
            'operation': operation}


def journal(operation, **changes):
    operation.update(changes, updated_at=time.time())
    save(TRANSITION, operation)


def begin_transition(c, override, previous, previous_override, sample=None):
    now = time.time()
    operation_id = uuid4().hex
    if sample is not None:
        sample['operation_id'] = operation_id
    operation = {
        'id': operation_id, 'created_at': now, 'phase': 'pending',
        'reason': override.get('reason', 'requested path change'),
        'previous': {'intent': previous, 'intent_hash': digest(previous),
                     'override': previous_override,
                     'path': effective(previous, previous_override)['underlay']['active_path']},
        'target': {'intent': c, 'intent_hash': digest(c), 'override': override,
                   'path': effective(c, override)['underlay']['active_path']},
        'completed_changes': [], 'verification': None, 'recovery': {},
        'monitor_sample': sample,
    }
    journal(operation)
    consume_monitor_sample(operation)
    return operation


def consume_monitor_sample(operation):
    sample = operation['monitor_sample']
    if sample is not None and read(MONITOR, {}).get('operation_id') != operation['id']:
        save(MONITOR, sample)


def recovery_choice(operation, health):
    if health[operation['target']['path']]['available']:
        return 'complete_target', operation['target']
    if health[operation['previous']['path']]['available']:
        return 'restore_previous', operation['previous']
    return 'wait_no_healthy_path', None


def _recover(operation, explicit=False):
    consume_monitor_sample(operation)
    before = net.path_routes(operation['target']['intent'])
    health = net.path_health()
    action, selected = recovery_choice(operation, health)
    recovery = dict(operation['recovery'], action=action, observed_at=time.time(),
                    observed_routes=before, health=health)
    if operation['phase'] == 'failed' or recovery.get('automatic_attempted_at'):
        if not explicit and selected is not None:
            action, selected = 'attempt_limit', None
    if explicit and selected is not None:
        last = recovery.get('operator_attempted_at')
        cooldown = operation['target']['intent']['monitoring']['cooldown']
        if last is not None and time.time() - last < cooldown:
            action, selected = 'recovery_cooldown', None
    recovery['action'] = action
    if selected is None:
        journal(operation, recovery=recovery)
        return {'success': False, 'action': action, 'alert': True, 'operation_id': operation['id'],
                'transition': transition_status(operation['target']['intent'])}

    key = 'operator_attempted_at' if explicit else 'automatic_attempted_at'
    recovery[key] = time.time()
    journal(operation, recovery=recovery)
    try:
        result = _apply(selected['intent'], override=selected['override'], operation=operation)
    except Exception as exc:
        return {'success': False, 'action': action, 'alert': True, 'error': str(exc),
                'transition': transition_status(selected['intent'])}
    return {**result, 'action': action, 'recovery': recovery}


def recover():
    with locked():
        operation = pending()
        return _recover(operation, explicit=True) if operation else {'success': True, 'action': 'no_pending_transition'}


def reconcile(c, rebuild=False, override=None):
    validate(c)  # No lock file, discovery or network changes before validation.
    with locked():
        operation = pending()
        if operation:
            if rebuild or digest(c) not in (operation['target']['intent_hash'], operation['previous']['intent_hash']):
                raise ValueError('Unfinished path transition; resolve it before applying unrelated intent')
            return _recover(operation)
        return change(c, rebuild, override)


def change(c, rebuild=False, override=None, sample=None):
    """Start a new change with the writer lock held and no unfinished transition."""
    previous = read(STATE, {}).get('intent')
    previous_override = read(OVERRIDE, {})
    desired_override = previous_override if override is None else override
    target = effective(c, desired_override)['underlay']['active_path']
    operation = None
    if not rebuild and previous and net.exists('edge1'):
        old_path = effective(previous, previous_override)['underlay']['active_path']
        if old_path != target:
            if plan(c, desired_override)['rebuild_required']:
                raise ValueError('Explicit rebuild required before switching path')
            if sample is None and not net.probe(target)['available']:
                raise ValueError('Requested path is not healthy')
            operation = begin_transition(c, desired_override, previous, previous_override, sample)
    return _apply(c, rebuild, override, operation)


def _apply(c,rebuild=False,override=None,operation=None):
    completed = []
    try:
        p = plan(c, override)
        e = effective(c, override)
        if operation:
            journal(operation, phase='applying', completed_changes=[], verification=None,
                    selected_path=e['underlay']['active_path'], error=None)
        if p['rebuild_required'] and not rebuild:raise ValueError('Explicit rebuild required: '+str(p['rebuild_required']))
        if rebuild:
            old=read(STATE,{}).get('intent',c)
            net.cleanup(old);completed.append({'kind':'cleanup'})
            net.build(e);policy.install(e['policy'],e['overlay']['mtu']);completed.append({'kind':'build'})
        elif any(x['kind']=='build' for x in p['changes']):
            net.build(e);policy.install(e['policy'],e['overlay']['mtu']);completed.append({'kind':'build'})
        else:
            actual=normalize(net.discover(e)); wanted=available(expected(e),actual)
            for x in p['changes']:
                kind=x['kind'];n=x.get('namespace');w=wanted.get(n,{})
                if kind=='attributes':
                    d=x['device']; props=w['links'][d]
                    ip(n,'link','set',d,'mtu',props['mtu'])
                    ip(n,'link','set',d,'master',props['master']) if props['master'] else ip(n,'link','set',d,'nomaster')
                    if props.get('up'):ip(n,'link','set',d,'up')
                elif kind=='addresses':
                    actual=normalize(net.discover(e))[n]['addresses']
                    for d,values in actual.items():
                        for value in set(values)-set(w['addresses'].get(d,[])):ip(n,'addr','del',value,'dev',d)
                    for d,values in w['addresses'].items():
                        for value in set(values)-set(actual.get(d,[])):net.address(n,d,value)
                elif kind=='routes':
                    actual=normalize(net.discover(e))[n]['routes']
                    for dest,via,dev in actual:
                        if [dest,via,dev] not in w['routes'] and not any(r[0]==dest for r in w['routes']):ip(n,'route','del',dest)
                    for dest,via,dev in w['routes']:
                        if [dest,via,dev] not in actual:ip(n,'route','replace',dest,'via',via,'dev',dev)
                elif kind=='policy':policy.install(e['policy'],e['overlay']['mtu'])
                elif kind=='tunnel_guard':net.tunnel_guard(e)
                elif kind=='forwarding':cmd('sysctl','-qw',x['setting']+'=1',ns=n)
                completed.append(x)
                if operation:
                    journal(operation, completed_changes=completed)
        if operation:
            journal(operation, phase='verifying')
        # Verify actual structural/kernel state against intent and effective path.
        normalized=normalize(net.discover(e)); desired=available(expected(e),normalized)
        faults=[]
        for n,w in desired.items():
            a=normalized.get(n,{})
            if set(a.get('links',{}))!=set(w['links']):faults.append(n+': interface inventory')
            for d,props in w['links'].items():
                if any(a.get('links',{}).get(d,{}).get(k)!=v for k,v in props.items()):faults.append(n+'/'+d+': attributes')
            for section in ('addresses','routes'):
                if a.get(section)!=w[section]:faults.append(n+': '+section)
        traffic = net.connectivity(e, bidirectional=bool(operation))
        if operation:
            chosen = e['underlay']['active_path']
            routes = net.path_routes(e)
            health = net.path_health()
            services = net.service_connectivity(e) if all(traffic.values()) else {}
            if route_paths(routes) != {chosen}:
                faults.append('Remote loopback route lookup differs from selected path')
            if not health[chosen]['available']:
                faults.append('Selected path failed a fresh pinned probe')
            if services and not all(services.values()):
                faults.append('Allowed TCP connection failed')
            journal(operation, verification={'state_faults': faults, 'traffic': traffic,
                                             'observed_routes': routes, 'health': health,
                                             'services': services,
                                             'passed': not faults and all(traffic.values())})
        if faults or not all(traffic.values()):
            raise RuntimeError('Verification failed: '+str({'state':faults,'traffic':traffic}))
        # Cache only after live verification; failures preserve last accepted state.
        save(STATE,{'intent':c,'structural':structural(c),'policy_spec':digest(e['policy']),'policy_fingerprint':policy.fingerprint(),'guard':guard_fingerprint(),'guard_version':2})
        if override is not None: save(OVERRIDE,override)
        if operation:
            journal(operation, phase='committed', committed_at=time.time())
        result={'success':True,'changes':completed,'verification':traffic,'effective_path':e['underlay']['active_path']}
        if operation:
            result['operation_id'] = operation['id']
            result['transition_verification'] = operation['verification']
        audit({'operation':'apply','intent_hash':digest(c),'result':result})
        return result
    except Exception as ex:
        if operation and operation['phase'] != 'committed':
            journal(operation, phase='failed', failed_phase=operation['phase'], error=str(ex))
        audit({'operation':'apply','intent_hash':digest(c),'success':False,'completed':completed,'error':str(ex)})
        raise

def down(c):
    validate(c)
    with locked():
        if pending():
            raise ValueError('Unfinished path transition; resolve it before tearing down the lab')
        net.cleanup(read(STATE,{}).get('intent',c))
        for path in (STATE,OVERRIDE,TRANSITION):path.unlink(missing_ok=True)
        audit({'operation':'down','success':True})
        return {'success':True}
