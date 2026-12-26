"""Strict YAML, actual YANG instance validation, then cross-field semantics."""
import ipaddress as ia
import json
import tempfile
import yaml
from .system import ROOT, cmd

class IntentError(ValueError): pass

class UniqueLoader(yaml.SafeLoader): pass

def mapping(loader,node,deep=False):
    out={}
    for k,v in node.value:
        key=loader.construct_object(k,deep=deep)
        if key in out: raise IntentError('Duplicate YAML key: '+str(key))
        out[key]=loader.construct_object(v,deep=deep)
    return out
UniqueLoader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG,mapping)

def load(path=None):
    return validate(yaml.load((path or ROOT/'intent/teras.yaml').read_text(),Loader=UniqueLoader))

def require(ok,message):
    if not ok: raise IntentError(message)

def validate(c):
    try:
        require(isinstance(c,dict),'Intent must be a mapping')
        # Serialize without custom objects, NaN or arbitrary YAML Python tags.
        instance=json.dumps({'teras:teras':c},allow_nan=False)
        cmd('pyang',ROOT/'models/teras.yang')
        with tempfile.TemporaryDirectory(prefix='teras-validate-') as d:
            from pathlib import Path
            p=Path(d)/'instance.json'; p.write_text(instance)
            cmd('yanglint','-t','config',ROOT/'models/teras.yang',p)
        u=c['underlay']; o=c['overlay']; ts=c['tenants']; p=c['policy']
        require(o['mtu']+50<=u['mtu'],'Tenant MTU must leave 50 bytes for IPv4 VXLAN')
        require(p['allow_icmp'] is True,'Baseline requires ICMP diagnostics')
        require(not(set(p['permit_tcp']) & set(p['deny_tcp'])),'Conflicting permit/deny ports')
        require(80 in p['permit_tcp'] and 5201 in p['permit_tcp'] and 8080 in p['deny_tcp'],'Baseline service policy must be preserved')
        require({r['name'] for r in u['routers']}=={'edge1','edge2','core1','core2'},'Four named routers required')
        require({t['name'] for t in ts}=={'startup','research','building'},'Three client tenants required')
        pools={4:ia.ip_network('10.40.0.0/16'),6:ia.ip_network('fd00:3540::/32')}
        seen={4:set(),6:set()}; networks={4:[],6:[]}
        def parse(value,f):
            v=ia.ip_interface(value)
            require(v.version==f and v.ip in pools[f],f'Address outside IPv{f} allocation: {value}')
            require(not v.ip.is_multicast and not v.ip.is_unspecified,'Unusable address')
            return v
        for r in u['routers']:
            for f in (4,6):
                v=parse(r['ipv'+str(f)],f)
                require(v.network.prefixlen==(32 if f==4 else 128),'Loopbacks must be host prefixes')
                require(v.ip not in seen[f],'Duplicate underlay address');seen[f].add(v.ip)
        probes={ia.ip_address('10.40.0.'+str(n)) for n in (31,32,41,42)}
        require(not seen[4]&probes,'Router loopback conflicts with pinned probe')
        seen[4]|=probes
        pairs=set()
        for l in u['links']:
            pair=frozenset((l['a'],l['b'])); require(pair not in pairs,'Duplicate transit adjacency');pairs.add(pair)
            require(l['name'] in ('l1','l2','l3','l4'),'Transit names must be l1..l4')
            for f in (4,6):
                a,b=[parse(l[s+str(f)],f) for s in ('a','b')]
                require(a.network==b.network and a.ip!=b.ip,'Transit endpoint subnet mismatch')
                require(a.network.prefixlen==(30 if f==4 else 64),'Transit prefix must be /30 or /64')
                require(not any(a.network.overlaps(n) for n in networks[f]),'Overlapping transit subnets')
                require(not any(v in a.network for v in seen[f]),'Transit conflicts with loopback')
                for v in (a,b):
                    require(v.ip not in seen[f],'Duplicate underlay address')
                    require(v.ip not in (v.network.network_address,v.network.broadcast_address) if f==4 else v.ip!=v.network.network_address,'Reserved subnet address')
                    seen[f].add(v.ip)
                networks[f].append(a.network)
        require(pairs=={frozenset((a,b)) for a,b in [('edge1','core1'),('edge2','core1'),('edge1','core2'),('edge2','core2')]},'Diamond adjacency required')
        hosts=set(); prefixes={'startup':'st','research':'rs','building':'iot'}
        for t in ts:
            for f in (4,6):
                net=ia.ip_network(t['subnet'+str(f)],strict=True)
                require(net.version==f and net.subnet_of(pools[f]),'Tenant subnet outside allocation')
                require(not any(net.overlaps(n) for n in networks[f]) and not any(v in net for v in seen[f]),'Tenant subnet conflicts with underlay')
                used=set()
                for h in t['endpoints']:
                    require(h['name']==prefixes[t['name']]+str(h['floor']),'Endpoint name/floor inconsistency')
                    v=parse(h['ipv'+str(f)],f)
                    require(v.ip in net and v.network==net,'Endpoint subnet/prefix mismatch')
                    require(v.ip!=net.network_address and (f==6 or v.ip!=net.broadcast_address),'Reserved tenant address')
                    require(v.ip not in used,'Conflicting address inside tenant');used.add(v.ip)
            for h in t['endpoints']:
                require(h['name'] not in hosts,'Duplicate endpoint name');hosts.add(h['name'])
        return c
    except IntentError: raise
    except Exception as e: raise IntentError(str(e)) from e
