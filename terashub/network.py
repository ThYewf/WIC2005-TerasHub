"""Persistent namespace underlay and isolated dual-stack VXLAN tenants."""
import ipaddress
from .system import cmd, ip, js

ROUTERS = ('edge1', 'edge2', 'core1', 'core2')
PROBES = {'primary': ('10.40.0.31', '10.40.0.32'), 'backup': ('10.40.0.41', '10.40.0.42')}

def addr(value):
    return str(ipaddress.ip_interface(value).ip)

def namespaces(c):
    return list(ROUTERS) + [h['name'] for t in c['tenants'] for h in t['endpoints']]

def exists(ns):
    return 'th-' + ns in [x['name'] for x in js('ip', '-j', 'netns', 'list')]

def veth(a, ai, b, bi):
    cmd('ip','link','add','th-tmp-a','type','veth','peer','name','th-tmp-b')
    for tmp,ns,name in [('th-tmp-a',a,ai),('th-tmp-b',b,bi)]:
        if ns:
            cmd('ip','link','set',tmp,'netns','th-'+ns)
        ip(ns,'link','set',tmp,'name',name)
        ip(ns,'link','set',name,'up')

def address(ns, dev, value):
    args=['addr','replace',value,'dev',dev]
    if ':' in value: args+=['nodad']
    ip(ns,*args)

def build(c):
    occupied=[n for n in namespaces(c) if exists(n)]
    if occupied: raise ValueError('Project resources already exist; reconcile or explicitly rebuild: '+str(occupied))
    for ns in namespaces(c):
        cmd('ip','netns','add','th-'+ns)
        ip(ns,'link','set','lo','up')
        cmd('sysctl','-qw','net.ipv4.conf.all.rp_filter=0','net.ipv4.conf.default.rp_filter=0','net.ipv6.conf.all.keep_addr_on_down=1','net.ipv6.conf.default.keep_addr_on_down=1',ns=ns)
    for r in c['underlay']['routers']:
        for value in [r['ipv4'],r['ipv6']]: address(r['name'],'lo',value)
        cmd('sysctl','-qw','net.ipv4.ip_forward=1','net.ipv6.conf.all.forwarding=1',ns=r['name'])
    for link in c['underlay']['links']:
        veth(link['a'],link['name'],link['b'],link['name'])
        for side in ('a','b'):
            for family in ('4','6'): address(link[side],link['name'],link[side+family])
            ip(link[side],'link','set',link['name'],'mtu',c['underlay']['mtu'])
    for path,values in PROBES.items():
        for edge,value in zip(('edge1','edge2'),values): address(edge,'lo',value+'/32')
    for t in c['tenants']:
        for floor in (1,2):
            edge='edge'+str(floor); other='edge'+str(3-floor)
            local=next(addr(r['ipv4']) for r in c['underlay']['routers'] if r['name']==edge)
            remote=next(addr(r['ipv4']) for r in c['underlay']['routers'] if r['name']==other)
            br='br-'+t['name']; vx='vx-'+t['name']
            ip(edge,'link','add',br,'type','bridge')
            ip(edge,'link','set',br,'up')
            ip(edge,'link','add',vx,'type','vxlan','id',t['vni'],'local',local,'remote',remote,'dstport',c['overlay']['port'],'nolearning')
            ip(edge,'link','set',vx,'mtu',c['overlay']['mtu'],'master',br,'up')
            ip(edge,'link','set',br,'mtu',c['overlay']['mtu'])
        for h in t['endpoints']:
            edge='edge'+str(h['floor']); access='ac-'+t['name']
            if h['name']=='st1':
                veth(h['name'],'eth0',None,'pol-st1')
                veth(None,'pol-edge1',edge,access)
            else: veth(h['name'],'eth0',edge,access)
            ip(edge,'link','set',access,'mtu',c['overlay']['mtu'],'master','br-'+t['name'])
            ip(h['name'],'link','set','eth0','mtu',c['overlay']['mtu'])
            for family in ('ipv4','ipv6'): address(h['name'],'eth0',h[family])
    routes(c,c['underlay']['active_path'])
    tunnel_guard(c)

def link_between(c,a,b):
    l=next(l for l in c['underlay']['links'] if {l['a'],l['b']}=={a,b})
    return l, ('a' if l['a']==b else 'b')

def route_specs(c,path):
    result=[]
    for router in ROUTERS:
        for dest in c['underlay']['routers']:
            if dest['name']==router: continue
            if router.startswith('edge'):
                hop=dest['name'] if dest['name'].startswith('core') else ('core1' if path=='primary' else 'core2')
            else:
                hop=dest['name'] if dest['name'].startswith('edge') else 'edge1'
            l,s=link_between(c,router,hop)
            for f in ('4','6'): result.append((router,dest['ipv'+f],addr(l[s+f]),l['name']))
    # Make transit interface sources routable too, for ordinary underlay diagnostics.
    for router in ROUTERS:
        neighbours={l['b'] if l['a']==router else l['a'] for l in c['underlay']['links'] if router in (l['a'],l['b'])}
        for remote in c['underlay']['links']:
            if router in (remote['a'],remote['b']):continue
            hop=next(n for n in (remote['a'],remote['b']) if n in neighbours)
            l,s=link_between(c,router,hop)
            for f in ('4','6'):
                result.append((router,str(ipaddress.ip_interface(remote['a'+f]).network),addr(l[s+f]),l['name']))
    for path,(p1,p2) in PROBES.items():
        core='core1' if path=='primary' else 'core2'
        for edge,remote in [('edge1',p2),('edge2',p1)]:
            l,s=link_between(c,edge,core)
            result.append((edge,remote+'/32',addr(l[s+'4']),l['name']))
        for edge,probe in [('edge1',p1),('edge2',p2)]:
            l,s=link_between(c,core,edge)
            result.append((core,probe+'/32',addr(l[s+'4']),l['name']))
    return result

def routes(c,path):
    for ns,dest,via,dev in route_specs(c,path): ip(ns,'route','replace',dest,'via',via,'dev',dev)

def tunnel_guard(c):
    for edge,peer in [('edge1','edge2'),('edge2','edge1')]:
        remote=addr(next(r['ipv4'] for r in c['underlay']['routers'] if r['name']==peer))
        local=addr(next(r['ipv4'] for r in c['underlay']['routers'] if r['name']==edge))
        cmd('nft','delete','table','inet','th_tunnel',ns=edge,check=False)
        transits=[l['name'] for l in c['underlay']['links'] if edge in (l['a'],l['b'])]
        ports=', '.join('"'+d+'"' for d in transits)
        allowed='"lo", '+ports
        rules=f'''table inet th_tunnel {{
 chain input {{ type filter hook input priority -100; policy accept;
 iifname != {{ {allowed} }} counter drop
 udp dport {c['overlay']['port']} iifname {{ {ports} }} ip saddr {remote} ip daddr {local} counter accept
 udp dport {c['overlay']['port']} counter drop
 }}
 chain forward {{ type filter hook forward priority -100; policy drop;
 iifname {{ {ports} }} oifname {{ {ports} }} counter accept
 }}
 }}'''
        cmd('nft','-f','-',ns=edge,data=rules)

def discover(c):
    state={}
    for ns in namespaces(c):
        if not exists(ns): continue
        state[ns]={
            'links':js('ip','-j','-d','link',ns=ns),
            'addresses':js('ip','-j','addr',ns=ns),
            'routes4':js('ip','-j','route',ns=ns),
            'routes6':js('ip','-j','-6','route',ns=ns),
        }
    return state

def cleanup(c):
    # Explicit project resources only; never mn -c or global OVS cleanup.
    cmd('ovs-vsctl','--timeout=5','--if-exists','del-br','th-policy')
    cmd('nft','delete','table','bridge','th_policy',check=False)
    ip(None,'link','del','th-policy',check=False)
    for ns in namespaces(c):
        if exists(ns):
            # Kill only processes held in our named namespace (services/captures).
            for pid in cmd('ip','netns','pids','th-'+ns).stdout.split():
                cmd('kill','-TERM',pid,check=False)
            cmd('ip','netns','del','th-'+ns)
    for dev in ('pol-st1','pol-edge1','th-tmp-a','th-tmp-b'): ip(None,'link','del',dev,check=False)

def probe(path):
    a,b=PROBES[path]
    p=cmd('ping','-n','-c','1','-W','1','-I',a,b,ns='edge1',check=False,timeout=3)
    import re
    m=re.search(r'time[=<]([\d.]+)',p.stdout)
    return {'available':p.returncode==0,'rtt_ms':float(m[1]) if m else None}

def connectivity(c):
    results={}
    for t in c['tenants']:
        a,b=sorted(t['endpoints'],key=lambda h:h['floor'])
        for family in ('ipv4','ipv6'):
            p=cmd('ping','-n','-c','1','-W','2',addr(b[family]),ns=a['name'],check=False,timeout=4)
            results[t['name']+'-'+family]=p.returncode==0
    return results
