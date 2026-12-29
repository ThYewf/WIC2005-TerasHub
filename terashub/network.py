"""Persistent namespace underlay and isolated dual-stack VXLAN tenants."""
import json
import ipaddress
from .system import cmd, ip, js

# The four router namespaces of the underlay. Edges host the tenant bridges and
# VTEPs; cores only route the outer packets between the two edges.
ROUTERS = ('edge1', 'edge2', 'core1', 'core2')
# Extra edge loopback addresses used only for health checks: (edge1, edge2).
# Each pair is always routed through one fixed core (primary = core1,
# backup = core2), so both paths can be tested whichever one is active.
PROBES = {'primary': ('10.40.0.31', '10.40.0.32'), 'backup': ('10.40.0.41', '10.40.0.42')}

def addr(value):
    """Return the address without its prefix, e.g. 10.40.0.11/32 -> 10.40.0.11."""
    return str(ipaddress.ip_interface(value).ip)

def namespaces(c):
    """List every project namespace: four routers, then all tenant endpoints.

    Names are returned without the 'th-' prefix that the kernel objects carry.
    """
    return list(ROUTERS) + [h['name'] for t in c['tenants'] for h in t['endpoints']]

def exists(ns):
    """Return True if the project namespace is present in the kernel."""
    return 'th-' + ns in [x['name'] for x in js('ip', '-j', 'netns', 'list')]

def veth(a, ai, b, bi):
    """Create one virtual cable joining interface ai in a to interface bi in b.

    A namespace of None means the lab container's own root namespace.
    """
    # Both ends start in the root namespace under temporary names, because the
    # final names (l1, eth0, ...) are reused in several namespaces and could clash.
    cmd('ip','link','add','th-tmp-a','type','veth','peer','name','th-tmp-b')
    for tmp,ns,name in [('th-tmp-a',a,ai),('th-tmp-b',b,bi)]:
        # Move this end into its namespace, then give it its final name.
        if ns:
            cmd('ip','link','set',tmp,'netns','th-'+ns)
        ip(ns,'link','set',tmp,'name',name)
        ip(ns,'link','set',name,'up')

def address(ns, dev, value):
    """Assign an IPv4 or IPv6 address; 'replace' makes repeated calls safe."""
    args=['addr','replace',value,'dev',dev]
    # A colon means IPv6. 'nodad' skips duplicate address detection so that the
    # address is usable immediately; lab addresses are fixed by the intent.
    if ':' in value: args+=['nodad']
    ip(ns,*args)

def build(c):
    """Create the complete C2 network from a validated intent.

    Order: namespaces, router loopbacks, transit links, probe addresses, tenant
    overlays and endpoints, then routes and the tunnel guard. The st1 access link
    is left open for policy.py (C3), which inserts the policy switch.
    """
    # Never build over an existing lab: a partial overwrite would be hard to
    # diagnose. The caller must reconcile or explicitly rebuild.
    occupied=[n for n in namespaces(c) if exists(n)]
    if occupied: raise ValueError('Project resources already exist; reconcile or explicitly rebuild: '+str(occupied))
    for ns in namespaces(c):
        # Each namespace has its own interfaces, routes and neighbour tables. This is
        # what lets two tenants own the same IP address at the same time.
        cmd('ip','netns','add','th-'+ns)
        ip(ns,'link','set','lo','up')
        # rp_filter=0: do not drop packets whose return route uses another interface,
        # which can happen while the two edges are on different paths.
        # keep_addr_on_down=1: keep IPv6 addresses when a link is taken down, so that
        # a restored link does not lose its addressing.
        cmd('sysctl','-qw','net.ipv4.conf.all.rp_filter=0','net.ipv4.conf.default.rp_filter=0','net.ipv6.conf.all.keep_addr_on_down=1','net.ipv6.conf.default.keep_addr_on_down=1',ns=ns)
    # Router loopbacks are stable identities that do not belong to any one link.
    # The edge IPv4 loopbacks are also the VXLAN tunnel endpoints (VTEPs).
    for r in c['underlay']['routers']:
        for value in [r['ipv4'],r['ipv6']]: address(r['name'],'lo',value)
        # Forwarding is enabled on routers only; tenant hosts never forward.
        cmd('sysctl','-qw','net.ipv4.ip_forward=1','net.ipv6.conf.all.forwarding=1',ns=r['name'])
    # Transit links l1-l4. Both ends of a link use the same interface name, and each
    # end gets an IPv4 /30 and an IPv6 /64 address with the underlay MTU (1500).
    for link in c['underlay']['links']:
        veth(link['a'],link['name'],link['b'],link['name'])
        for side in ('a','b'):
            for family in ('4','6'): address(link[side],link['name'],link[side+family])
            ip(link[side],'link','set',link['name'],'mtu',c['underlay']['mtu'])
    for path,values in PROBES.items():
        # First address of the pair goes on edge1, the second on edge2.
        for edge,value in zip(('edge1','edge2'),values): address(edge,'lo',value+'/32')
    for t in c['tenants']:
        for floor in (1,2):
            # Floor 1 connects to edge1 and floor 2 to edge2. The local VTEP address is
            # this edge's loopback and the remote one is the other edge's loopback.
            edge='edge'+str(floor); other='edge'+str(3-floor)
            local=next(addr(r['ipv4']) for r in c['underlay']['routers'] if r['name']==edge)
            remote=next(addr(r['ipv4']) for r in c['underlay']['routers'] if r['name']==other)
            br='br-'+t['name']; vx='vx-'+t['name']
            # One separate bridge per tenant keeps the Layer 2 domains apart. It has no
            # IP address, so the edge does not act as a gateway between tenants.
            ip(edge,'link','add',br,'type','bridge')
            ip(edge,'link','set',br,'up')
            # The VXLAN device adds the tenant's VNI and an outer IPv4/UDP header.
            # 'nolearning' stops it learning remote VTEPs from received packets; the
            # only peer is the configured one. The bridge still learns tenant MACs.
            ip(edge,'link','add',vx,'type','vxlan','id',t['vni'],'local',local,'remote',remote,'dstport',c['overlay']['port'],'nolearning')
            # Attach the tunnel to the tenant bridge. The overlay MTU is 1450 because
            # VXLAN adds 50 bytes: IPv4 20 + UDP 8 + VXLAN 8 + inner Ethernet 14.
            ip(edge,'link','set',vx,'mtu',c['overlay']['mtu'],'master',br,'up')
            ip(edge,'link','set',br,'mtu',c['overlay']['mtu'])
        for h in t['endpoints']:
            edge='edge'+str(h['floor']); access='ac-'+t['name']
            # st1 is wired in two halves, st1<->pol-st1 and pol-edge1<->edge1. The C3
            # policy switch joins them, so Startup traffic from floor 1 is filtered.
            # Every other endpoint connects directly to its edge.
            if h['name']=='st1':
                veth(h['name'],'eth0',None,'pol-st1')
                veth(None,'pol-edge1',edge,access)
            else: veth(h['name'],'eth0',edge,access)
            # Put the access port in the tenant bridge and address the endpoint.
            ip(edge,'link','set',access,'mtu',c['overlay']['mtu'],'master','br-'+t['name'])
            ip(h['name'],'link','set','eth0','mtu',c['overlay']['mtu'])
            for family in ('ipv4','ipv6'): address(h['name'],'eth0',h[family])
    # Finish with reachability between loopbacks and protection of the tunnel.
    routes(c,c['underlay']['active_path'])
    tunnel_guard(c)

def link_between(c,a,b):
    """Return the link joining routers a and b, and which side of it b is on.

    The side ('a' or 'b') selects b's address on that link, e.g. link[side + '4'],
    which is the next hop that router a must use.
    """
    l=next(l for l in c['underlay']['links'] if {l['a'],l['b']}=={a,b})
    return l, ('a' if l['a']==b else 'b')

def route_specs(c,path):
    """Calculate every static route for the chosen path without changing anything.

    path is 'primary' (through core1) or 'backup' (through core2). Each result is
    (router, destination, next-hop address, outgoing interface). The controller
    also uses this list as the desired state when it checks for drift.
    """
    result=[]
    for router in ROUTERS:
        # Part 1: a route from this router to every other router's loopback.
        for dest in c['underlay']['routers']:
            if dest['name']==router: continue
            if router.startswith('edge'):
                # Edge: a core is directly connected. The other edge is reached through
                # the selected core; this is the only choice that failover changes.
                hop=dest['name'] if dest['name'].startswith('core') else ('core1' if path=='primary' else 'core2')
            else:
                # Core: an edge is directly connected. The other core is always reached
                # through edge1, so core-to-core traffic depends on edge1's links.
                hop=dest['name'] if dest['name'].startswith('edge') else 'edge1'
            l,s=link_between(c,router,hop)
            for f in ('4','6'): result.append((router,dest['ipv'+f],addr(l[s+f]),l['name']))
    # Part 2: routes to the transit subnets that a router is not attached to.
    # Make transit interface sources routable too, for ordinary underlay diagnostics.
    for router in ROUTERS:
        neighbours={l['b'] if l['a']==router else l['a'] for l in c['underlay']['links'] if router in (l['a'],l['b'])}
        for remote in c['underlay']['links']:
            if router in (remote['a'],remote['b']):continue
            # Use whichever end of the remote link is a direct neighbour.
            hop=next(n for n in (remote['a'],remote['b']) if n in neighbours)
            l,s=link_between(c,router,hop)
            for f in ('4','6'):
                result.append((router,str(ipaddress.ip_interface(remote['a'+f]).network),addr(l[s+f]),l['name']))
    for path,(p1,p2) in PROBES.items():
        # Part 3: probe routes. They ignore the active path: primary probes always
        # cross core1 and backup probes always cross core2.
        core='core1' if path=='primary' else 'core2'
        # Edge side: reach the far probe address through this fixed core.
        for edge,remote in [('edge1',p2),('edge2',p1)]:
            l,s=link_between(c,edge,core)
            result.append((edge,remote+'/32',addr(l[s+'4']),l['name']))
        # Core side: deliver each probe address to the edge that owns it.
        for edge,probe in [('edge1',p1),('edge2',p2)]:
            l,s=link_between(c,core,edge)
            result.append((core,probe+'/32',addr(l[s+'4']),l['name']))
    return result

def routes(c,path):
    """Install the calculated routes; 'replace' adds a route or updates its next hop."""
    for ns,dest,via,dev in route_specs(c,path): ip(ns,'route','replace',dest,'via',via,'dev',dev)

def tunnel_guard(c):
    """Allow VXLAN into each edge only from its peer VTEP on a transit link (C6).

    Without this, a tenant could forge VXLAN packets and inject frames into another
    tenant's network. The rules in each edge's th_tunnel table are:

    input chain (packets addressed to the edge itself)
      1. Drop anything not arriving on loopback or a transit link.
      2. Accept UDP 4789 from the peer VTEP to the local VTEP on a transit link.
      3. Drop all other UDP 4789.
    forward chain (packets routed through the edge)
      Drop by default; allow transit-to-transit only, so tenants are not routed.

    Counters show how many packets matched each rule.
    """
    for edge,peer in [('edge1','edge2'),('edge2','edge1')]:
        remote=addr(next(r['ipv4'] for r in c['underlay']['routers'] if r['name']==peer))
        local=addr(next(r['ipv4'] for r in c['underlay']['routers'] if r['name']==edge))
        # Remove any old table first so repeated calls do not stack duplicate rules.
        # check=False because the table does not exist on the first run.
        cmd('nft','delete','table','inet','th_tunnel',ns=edge,check=False)
        # Only the links attached to this edge, quoted for use in an nft set.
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
    """Read the actual links, addresses and routes of each namespace from the kernel.

    The controller compares this with the intent to plan changes and verify them.
    Missing namespaces are left out of the result.
    """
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
    """Remove the project's own resources, leaving anything else untouched."""
    # Explicit project resources only; never mn -c or global OVS cleanup.
    # The policy switch may be either an OVS bridge or a Linux bridge, so the
    # removal of both is attempted.
    cmd('ovs-vsctl','--timeout=5','--if-exists','del-br','th-policy')
    cmd('nft','delete','table','bridge','th_policy',check=False)
    ip(None,'link','del','th-policy',check=False)
    for ns in namespaces(c):
        if exists(ns):
            # Kill only processes held in our named namespace (services/captures).
            for pid in cmd('ip','netns','pids','th-'+ns).stdout.split():
                cmd('kill','-TERM',pid,check=False)
            cmd('ip','netns','del','th-'+ns)
    # Leftover root-namespace interfaces, e.g. from an interrupted build. Those
    # already removed together with their namespace are ignored.
    for dev in ('pol-st1','pol-edge1','th-tmp-a','th-tmp-b'): ip(None,'link','del',dev,check=False)

def probe(path):
    """Send one ping from edge1 to edge2 through the fixed core for this path.

    Returns whether a reply arrived and the round-trip time in milliseconds.
    """
    a,b=PROBES[path]
    # -I sets the probe source address, so the reply uses the same core.
    p=cmd('ping','-n','-c','1','-W','1','-I',a,b,ns='edge1',check=False,timeout=3)
    import re
    m=re.search(r'time[=<]([\d.]+)',p.stdout)
    return {'available':p.returncode==0,'rtt_ms':float(m[1]) if m else None}

def connectivity(c, bidirectional=False):
    """Ping between floors for every tenant in IPv4 and IPv6.

    By default only floor 1 to floor 2 is tested. With bidirectional=True the
    reverse direction is tested as well. Returns {check name: True/False}.
    """
    from concurrent.futures import ThreadPoolExecutor

    def ping(source, destination):
        result = cmd('ping', '-n', '-c', 1, '-W', 2, destination,
                     ns=source, check=False, timeout=4)
        return result.returncode == 0

    # 3 tenants x 2 families x 2 directions = at most 12 pings, run in parallel.
    with ThreadPoolExecutor(max_workers=12) as pool:
        checks = {}
        for tenant in c['tenants']:
            a, b = sorted(tenant['endpoints'], key=lambda endpoint: endpoint['floor'])
            for family in ('ipv4', 'ipv6'):
                key = tenant['name'] + '-' + family
                checks[key] = pool.submit(ping, a['name'], addr(b[family]))
                if bidirectional:
                    checks[key + '-reverse'] = pool.submit(ping, b['name'], addr(a[family]))
        return {key: check.result() for key, check in checks.items()}


def path_routes(c):
    """Report which core each edge would really use to reach the other edge.

    Asks the kernel with 'ip route get', using the local loopback as the source,
    instead of trusting the saved state. 'path' is primary, backup or None if the
    answer matches neither. Edges can disagree after an interrupted failover.
    """
    routers = {router['name']: router for router in c['underlay']['routers']}
    observations = {}
    for edge, peer in (('edge1', 'edge2'), ('edge2', 'edge1')):
        observations[edge] = {}
        for family in ('ipv4', 'ipv6'):
            dest = addr(routers[peer][family])
            source = addr(routers[edge][family])
            flag = '-4' if family == 'ipv4' else '-6'
            result = ip(edge, flag, '-j', 'route', 'get', dest, 'from', source, check=False)
            route = json.loads(result.stdout)[0] if result.returncode == 0 else {}
            selected = None
            # Match the interface and next hop against the link to each core.
            for path, core in (('primary', 'core1'), ('backup', 'core2')):
                link, side = link_between(c, edge, core)
                if (route.get('dev'), route.get('gateway')) == (link['name'], addr(link[side + family[-1]])):
                    selected = path
            observations[edge][family] = {
                'destination': dest, 'source': source, 'device': route.get('dev'),
                'gateway': route.get('gateway'), 'path': selected,
                'error': result.stderr.strip() or None,
            }
    return observations


def path_health():
    """Probe both paths and return the result for each."""
    return {path: probe(path) for path in PROBES}


def service_connectivity(c):
    """Check that allowed TCP connections work, not only ping.

    Tests Startup st1 -> st2 on permitted port 80 and Research in both directions,
    each in IPv4 and IPv6. Port 0 lets the kernel choose a free port.
    """
    from concurrent.futures import ThreadPoolExecutor

    startup, research = (next(t for t in c['tenants'] if t['name'] == name)
                         for name in ('startup', 'research'))
    st1, st2 = sorted(startup['endpoints'], key=lambda endpoint: endpoint['floor'])
    rs1, rs2 = research['endpoints']
    with ThreadPoolExecutor(max_workers=6) as pool:
        checks = {
            f"{source['name']}->{target['name']}-{family}": pool.submit(
                tcp_check, source['name'], target['name'], addr(target[family]), port)
            for source, target, port in ((st1, st2, 80), (rs1, rs2, 0), (rs2, rs1, 0))
            for family in ('ipv4', 'ipv6')
        }
        return {name: check.result() for name, check in checks.items()}


def tcp_check(source, target, address, port):
    """Open one TCP connection from source to target and return True on success."""
    # A short-lived listener supplies a service when the lab has no application
    # running. If the allowed port is occupied, check the existing TCP listener.
    import select
    import subprocess
    import sys

    listener = """
import errno, socket, sys
address, port = sys.argv[1], int(sys.argv[2])
family = socket.AF_INET6 if ':' in address else socket.AF_INET
with socket.socket(family) as server:
    if family == socket.AF_INET6:
        server.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
    server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        server.bind((address, port))
        server.listen()
    except OSError as error:
        if error.errno != errno.EADDRINUSE or not port:
            raise
        print(port, flush=True)
    else:
        print(server.getsockname()[1], flush=True)
        server.settimeout(4)
        connection, _ = server.accept()
        connection.close()
"""
    # Start the listener inside the target namespace. It prints the port it is
    # using once ready, which the client then connects to.
    argv = ['ip', 'netns', 'exec', 'th-' + target, sys.executable, '-c', listener, address, str(port)]
    with subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True) as server:
        try:
            # Wait at most two seconds for the port number; no number means failure.
            ready, _, _ = select.select([server.stdout], [], [], 2)
            if not ready or not (bound := server.stdout.readline().strip()).isdigit():
                return False
            client = 'import socket, sys; socket.create_connection((sys.argv[1], int(sys.argv[2])), 2).close()'
            return cmd(sys.executable, '-c', client, address, bound, ns=source,
                       check=False, timeout=3).returncode == 0
        finally:
            # Always stop the listener, using kill only if it ignores terminate.
            if server.poll() is None:
                server.terminate()
            try:
                server.wait(timeout=2)
            except subprocess.TimeoutExpired:
                server.kill()
                server.wait(timeout=2)


def repair_transit(c, router, device):
    """Restore routes on a link that has come back up, without failing back.

    The kernel removes a link's routes when it goes down. This reinstalls them for
    one router and interface, but leaves the edges' routes to each other alone:
    those select the active path, and only the controller may change that.
    """
    edge_loopbacks = {r[family] for r in c['underlay']['routers'] if r['name'].startswith('edge')
                      for family in ('ipv4', 'ipv6')}
    for namespace, destination, gateway, interface in route_specs(c, 'primary'):
        # Skip routes that do not belong to the restored interface.
        if (namespace, interface) != (router, device):
            continue
        # This route decides the active path, so leave it as it is.
        if router.startswith('edge') and destination in edge_loopbacks:
            continue
        ip(router, 'route', 'replace', destination, 'via', gateway, 'dev', device)
