"""Persistent namespace underlay and isolated dual-stack VXLAN tenants."""
import json
import ipaddress
from .system import cmd, ip, js

# Core underlay routers and dedicated /32 probe IP pairs used to test primary vs backup paths
ROUTERS = ('edge1', 'edge2', 'core1', 'core2')
PROBES = {'primary': ('10.40.0.31', '10.40.0.32'), 'backup': ('10.40.0.41', '10.40.0.42')}

def addr(value):
    """Strip the prefix length (e.g., '/24' or '/32') and return only the bare IP string."""
    return str(ipaddress.ip_interface(value).ip)

def namespaces(c):
    """Return the full list of logical node names (4 routers + all tenant endpoints)."""
    return list(ROUTERS) + [h['name'] for t in c['tenants'] for h in t['endpoints']]

def exists(ns):
    """Check whether the Linux network namespace 'th-<ns>' already exists."""
    return 'th-' + ns in [x['name'] for x in js('ip', '-j', 'netns', 'list')]

def veth(a, ai, b, bi):
    """Create a virtual Ethernet cable (veth pair) connecting interface ai in ns a to bi in ns b."""
    cmd('ip', 'link', 'add', 'th-tmp-a', 'type', 'veth', 'peer', 'name', 'th-tmp-b')
    for tmp, ns, name in [('th-tmp-a', a, ai), ('th-tmp-b', b, bi)]:
        if ns:
            cmd('ip', 'link', 'set', tmp, 'netns', 'th-' + ns)
        ip(ns, 'link', 'set', tmp, 'name', name)
        ip(ns, 'link', 'set', name, 'up')

def address(ns, dev, value):
    """Assign/replace an IPv4 or IPv6 address on an interface (nodad speeds up IPv6 bring-up)."""
    args = ['addr', 'replace', value, 'dev', dev]
    if ':' in value:
        args += ['nodad']
    ip(ns, *args)

def build(c):
    """Build the full underlay namespaces, links, dual-stack VXLAN overlays, routes, and C6 tunnel guard."""
    # Refuse to overwrite if any project namespaces are already present
    occupied = [n for n in namespaces(c) if exists(n)]
    if occupied:
        raise ValueError('Project resources already exist; reconcile or explicitly rebuild: ' + str(occupied))

    # 1. Create namespaces and disable rp_filter so asymmetric/probe paths aren't dropped
    for ns in namespaces(c):
        cmd('ip', 'netns', 'add', 'th-' + ns)
        ip(ns, 'link', 'set', 'lo', 'up')
        cmd('sysctl', '-qw',
            'net.ipv4.conf.all.rp_filter=0', 'net.ipv4.conf.default.rp_filter=0',
            'net.ipv6.conf.all.keep_addr_on_down=1', 'net.ipv6.conf.default.keep_addr_on_down=1',
            ns=ns)

    # 2. Configure router loopbacks and enable IPv4/IPv6 forwarding
    for r in c['underlay']['routers']:
        for value in [r['ipv4'], r['ipv6']]:
            address(r['name'], 'lo', value)
        cmd('sysctl', '-qw', 'net.ipv4.ip_forward=1', 'net.ipv6.conf.all.forwarding=1', ns=r['name'])

    # 3. Wire underlay point-to-point links with dual-stack IPs and underlay MTU
    for link in c['underlay']['links']:
        veth(link['a'], link['name'], link['b'], link['name'])
        for side in ('a', 'b'):
            for family in ('4', '6'):
                address(link[side], link['name'], link[side + family])
            ip(link[side], 'link', 'set', link['name'], 'mtu', c['underlay']['mtu'])

    # 4. Bind dedicated /32 probe IPs to edge1 and edge2 loopbacks for C5 path health checks
    for path, values in PROBES.items():
        for edge, value in zip(('edge1', 'edge2'), values):
            address(edge, 'lo', value + '/32')

    # 5. Create an isolated Linux bridge + VXLAN tunnel per tenant on both edge routers
    for t in c['tenants']:
        for floor in (1, 2):
            edge = 'edge' + str(floor)
            other = 'edge' + str(3 - floor)
            local = next(addr(r['ipv4']) for r in c['underlay']['routers'] if r['name'] == edge)
            remote = next(addr(r['ipv4']) for r in c['underlay']['routers'] if r['name'] == other)
            br = 'br-' + t['name']
            vx = 'vx-' + t['name']
            ip(edge, 'link', 'add', br, 'type', 'bridge')
            ip(edge, 'link', 'set', br, 'up')
            # nolearning keeps MAC learning static/controlled rather than flooding unknown peers
            ip(edge, 'link', 'add', vx, 'type', 'vxlan', 'id', t['vni'],
               'local', local, 'remote', remote, 'dstport', c['overlay']['port'], 'nolearning')
            ip(edge, 'link', 'set', vx, 'mtu', c['overlay']['mtu'], 'master', br, 'up')
            ip(edge, 'link', 'set', br, 'mtu', c['overlay']['mtu'])

        # Attach each tenant endpoint to its floor's edge bridge (st1 goes through the OVS policy bridge)
        for h in t['endpoints']:
            edge = 'edge' + str(h['floor'])
            access = 'ac-' + t['name']
            if h['name'] == 'st1':
                veth(h['name'], 'eth0', None, 'pol-st1')
                veth(None, 'pol-edge1', edge, access)
            else:
                veth(h['name'], 'eth0', edge, access)
            ip(edge, 'link', 'set', access, 'mtu', c['overlay']['mtu'], 'master', 'br-' + t['name'])
            ip(h['name'], 'link', 'set', 'eth0', 'mtu', c['overlay']['mtu'])
            for family in ('ipv4', 'ipv6'):
                address(h['name'], 'eth0', h[family])

    # Install initial routing table and C6 VXLAN tunnel ingress guard
    routes(c, c['underlay']['active_path'])
    tunnel_guard(c)

def link_between(c, a, b):
    """Find the underlay link connecting routers a and b, and return which side belongs to b."""
    l = next(l for l in c['underlay']['links'] if {l['a'], l['b']} == {a, b})
    return l, ('a' if l['a'] == b else 'b')

def route_specs(c, path):
    """Compute all underlay routes (router loopbacks, transit subnets, and pinned probe /32 routes)."""
    result = []
    # Router-to-router loopback routes (edges steer via core1 for primary, core2 for backup)
    for router in ROUTERS:
        for dest in c['underlay']['routers']:
            if dest['name'] == router:
                continue
            if router.startswith('edge'):
                hop = dest['name'] if dest['name'].startswith('core') else ('core1' if path == 'primary' else 'core2')
            else:
                hop = dest['name'] if dest['name'].startswith('edge') else 'edge1'
            l, s = link_between(c, router, hop)
            for f in ('4', '6'):
                result.append((router, dest['ipv' + f], addr(l[s + f]), l['name']))

    # Make transit interface sources routable too, for ordinary underlay diagnostics.
    for router in ROUTERS:
        neighbours = {l['b'] if l['a'] == router else l['a'] for l in c['underlay']['links'] if router in (l['a'], l['b'])}
        for remote in c['underlay']['links']:
            if router in (remote['a'], remote['b']):
                continue
            hop = next(n for n in (remote['a'], remote['b']) if n in neighbours)
            l, s = link_between(c, router, hop)
            for f in ('4', '6'):
                result.append((router, str(ipaddress.ip_interface(remote['a' + f]).network), addr(l[s + f]), l['name']))

    # Pin each probe /32 pair strictly to its own core so primary/backup health checks are independent
    for path, (p1, p2) in PROBES.items():
        core = 'core1' if path == 'primary' else 'core2'
        for edge, remote in [('edge1', p2), ('edge2', p1)]:
            l, s = link_between(c, edge, core)
            result.append((edge, remote + '/32', addr(l[s + '4']), l['name']))
        for edge, probe in [('edge1', p1), ('edge2', p2)]:
            l, s = link_between(c, core, edge)
            result.append((core, probe + '/32', addr(l[s + '4']), l['name']))
    return result

def routes(c, path):
    """Apply all computed routes into each router's namespace."""
    for ns, dest, via, dev in route_specs(c, path):
        ip(ns, 'route', 'replace', dest, 'via', via, 'dev', dev)

def tunnel_guard(c):
    """C6 security control: nftables ingress guard dropping forged/spoofed VXLAN packets on edge routers."""
    for edge, peer in [('edge1', 'edge2'), ('edge2', 'edge1')]:
        remote = addr(next(r['ipv4'] for r in c['underlay']['routers'] if r['name'] == peer))
        local = addr(next(r['ipv4'] for r in c['underlay']['routers'] if r['name'] == edge))
        # Replace any previous th_tunnel table cleanly
        cmd('nft', 'delete', 'table', 'inet', 'th_tunnel', ns=edge, check=False)
        transits = [l['name'] for l in c['underlay']['links'] if edge in (l['a'], l['b'])]
        ports = ', '.join('"' + d + '"' for d in transits)
        allowed = '"lo", ' + ports
        # Input chain:
        #   - Drop packets entering from unexpected interfaces (only lo and underlay transits allowed)
        #   - Accept VXLAN UDP traffic ONLY from the peer edge loopback to this edge loopback on a transit link
        #   - Drop all other UDP packets targeting the VXLAN port (blocks spoofed/injected tunnel frames)
        # Forward chain:
        #   - Default drop; only allow forwarding between underlay transit interfaces
        rules = f'''table inet th_tunnel {{
 chain input {{ type filter hook input priority -100; policy accept;
 iifname != {{ {allowed} }} counter drop
 udp dport {c['overlay']['port']} iifname {{ {ports} }} ip saddr {remote} ip daddr {local} counter accept
 udp dport {c['overlay']['port']} counter drop
 }}
 chain forward {{ type filter hook forward priority -100; policy drop;
 iifname {{ {ports} }} oifname {{ {ports} }} counter accept
 }}
 }}'''
        cmd('nft', '-f', '-', ns=edge, data=rules)

def discover(c):
    """Inspect and return live links, addresses, and IPv4/IPv6 routes across all existing namespaces."""
    state = {}
    for ns in namespaces(c):
        if not exists(ns):
            continue
        state[ns] = {
            'links': js('ip', '-j', '-d', 'link', ns=ns),
            'addresses': js('ip', '-j', 'addr', ns=ns),
            'routes4': js('ip', '-j', 'route', ns=ns),
            'routes6': js('ip', '-j', '-6', 'route', ns=ns),
        }
    return state

def cleanup(c):
    """Delete only this project's namespaces, OVS bridge, nftables table, and temp veths."""
    # Explicit project resources only; never mn -c or global OVS cleanup.
    cmd('ovs-vsctl', '--timeout=5', '--if-exists', 'del-br', 'th-policy')
    cmd('nft', 'delete', 'table', 'bridge', 'th_policy', check=False)
    ip(None, 'link', 'del', 'th-policy', check=False)
    for ns in namespaces(c):
        if exists(ns):
            # Kill only processes held in our named namespace (services/captures).
            for pid in cmd('ip', 'netns', 'pids', 'th-' + ns).stdout.split():
                cmd('kill', '-TERM', pid, check=False)
            cmd('ip', 'netns', 'del', 'th-' + ns)
    for dev in ('pol-st1', 'pol-edge1', 'th-tmp-a', 'th-tmp-b'):
        ip(None, 'link', 'del', dev, check=False)

def probe(path):
    """C5 health probe: send 1 ICMP echo from edge1's probe IP to edge2's probe IP for the given path."""
    a, b = PROBES[path]
    p = cmd('ping', '-n', '-c', '1', '-W', '1', '-I', a, b, ns='edge1', check=False, timeout=3)
    import re
    m = re.search(r'time[=<]([\d.]+)', p.stdout)
    return {'available': p.returncode == 0, 'rtt_ms': float(m[1]) if m else None}

def connectivity(c, bidirectional=False):
    """Test IPv4 and IPv6 ping reachability between each tenant's floor-1 and floor-2 endpoints."""
    from concurrent.futures import ThreadPoolExecutor

    def ping(source, destination):
        result = cmd('ping', '-n', '-c', 1, '-W', 2, destination,
                     ns=source, check=False, timeout=4)
        return result.returncode == 0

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
    """Look up the remote loopbacks with the actual local VTEP/loopback source."""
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
    """Return current availability and RTT for both primary and backup probe paths."""
    return {path: probe(path) for path in PROBES}


def service_connectivity(c):
    """Check an allowed Startup flow and new Research connections in both directions."""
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
    argv = ['ip', 'netns', 'exec', 'th-' + target, sys.executable, '-c', listener, address, str(port)]
    with subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True) as server:
        try:
            ready, _, _ = select.select([server.stdout], [], [], 2)
            if not ready or not (bound := server.stdout.readline().strip()).isdigit():
                return False
            client = 'import socket, sys; socket.create_connection((sys.argv[1], int(sys.argv[2])), 2).close()'
            return cmd(sys.executable, '-c', client, address, bound, ns=source,
                       check=False, timeout=3).returncode == 0
        finally:
            if server.poll() is None:
                server.terminate()
            try:
                server.wait(timeout=2)
            except subprocess.TimeoutExpired:
                server.kill()
                server.wait(timeout=2)


def repair_transit(c, router, device):
    """Repair routes of the restored link, excluding both edge-loopback selections."""
    edge_loopbacks = {r[family] for r in c['underlay']['routers'] if r['name'].startswith('edge')
                      for family in ('ipv4', 'ipv6')}
    for namespace, destination, gateway, interface in route_specs(c, 'primary'):
        if (namespace, interface) != (router, device):
            continue
        if router.startswith('edge') and destination in edge_loopbacks:
            continue
        ip(router, 'route', 'replace', destination, 'via', gateway, 'dev', device)
