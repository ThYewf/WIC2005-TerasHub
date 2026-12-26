"""Equivalent stateless ACLs on the isolated st1 comparison path."""
import hashlib
import json
import re
from .system import cmd, ip, js

ICMP4=(0,3,8,11,12)
ICMP6=(1,2,3,4,128,129,133,134,135,136)

def nft_rules(p):
    lines=['table bridge th_policy {', 'chain scope { type filter hook forward priority -200; policy accept;', 'iifname { "pol-st1", "pol-edge1" } jump acl', '}', 'chain acl {', 'ether type arp counter accept']
    if p['allow_icmp']:
        lines+=['ether type ip ip protocol icmp icmp type { '+', '.join(map(str,ICMP4))+' } counter accept']
    # ND/errors remain available even when echo diagnostics are disabled.
    types=ICMP6 if p['allow_icmp'] else ICMP6[:4]+ICMP6[6:]
    lines+=['ether type ip6 meta l4proto ipv6-icmp icmpv6 type { '+', '.join(map(str,types))+' } counter accept']
    for family in ('ip','ip6'):
        for port in p['permit_tcp']:
            lines += [f'ether type {family} iifname "pol-st1" tcp dport {port} counter accept', f'ether type {family} iifname "pol-edge1" tcp sport {port} tcp flags & (ack | rst) != 0 counter accept']
    lines+=['counter drop','}','}']
    return '\n'.join(lines)+'\n'

def flows(p):
    lines=['priority=0,actions=drop']
    for src,dst in ((1,2),(2,1)):
        lines.append(f'priority=100,in_port={src},arp,actions=output:{dst}')
        if p['allow_icmp']:
            for typ in ICMP4: lines.append(f'priority=100,in_port={src},icmp,icmp_type={typ},actions=output:{dst}')
        types=ICMP6 if p['allow_icmp'] else ICMP6[:4]+ICMP6[6:]
        for typ in types: lines.append(f'priority=100,in_port={src},icmp6,icmp_type={typ},actions=output:{dst}')
        for proto in ('tcp','tcp6'):
            for port in p['permit_tcp']:
                if src==1: lines.append(f'priority=100,in_port=1,{proto},tp_dst={port},actions=output:2')
                else:
                    for flag in ('+ack','+rst'):
                        lines.append(f'priority=100,in_port=2,{proto},tp_src={port},tcp_flags={flag},actions=output:1')
    return lines

def backend():
    if cmd('ovs-vsctl','--timeout=5','br-exists','th-policy',check=False).returncode==0: return 'ovs'
    if ip(None,'link','show','th-policy',check=False).returncode==0: return 'nft'
    return None

def install(p, mtu=1450):
    old=backend()
    if old!=p['backend']:
        cmd('ovs-vsctl','--timeout=5','--if-exists','del-br','th-policy')
        ip(None,'link','del','th-policy',check=False)
        if p['backend']=='nft':
            ip(None,'link','add','th-policy','type','bridge')
            for dev in ('pol-st1','pol-edge1'): ip(None,'link','set',dev,'master','th-policy')
        else:
            cmd('ovs-vsctl','--timeout=5','add-br','th-policy','--','set','bridge','th-policy','protocols=OpenFlow13','fail_mode=secure')
            for port,dev in enumerate(('pol-st1','pol-edge1'),1):
                cmd('ovs-vsctl','--timeout=5','add-port','th-policy',dev,'--','set','Interface',dev,f'ofport_request={port}')
    # Restore the two-port attachment too; reinstalling rules alone cannot repair a detached access port.
    if p['backend']=='nft':
        for item in js('ip','-j','link'):
            name=item['ifname']
            if name in ('pol-st1','pol-edge1') and item.get('master')!='th-policy':
                ip(None,'link','set',name,'master','th-policy')
            elif item.get('master')=='th-policy' and name not in ('pol-st1','pol-edge1'):
                ip(None,'link','set',name,'nomaster')
    else:
        cmd('ovs-vsctl','--timeout=5','set','bridge','th-policy','protocols=OpenFlow13','fail_mode=secure')
        actual=cmd('ovs-vsctl','--timeout=5','list-ports','th-policy').stdout.split()
        for dev in actual:
            if dev not in ('pol-st1','pol-edge1'):cmd('ovs-vsctl','--timeout=5','del-port','th-policy',dev)
        for port,dev in enumerate(('pol-st1','pol-edge1'),1):
            cmd('ovs-vsctl','--timeout=5','--may-exist','add-port','th-policy',dev,'--','set','Interface',dev,f'ofport_request={port}')
    has_table=cmd('nft','list','table','bridge','th_policy',check=False).returncode==0
    if p['backend']=='nft':
        cmd('nft','-f','-',data=('delete table bridge th_policy\n' if has_table else '')+nft_rules(p))
    else:
        if has_table: cmd('nft','delete','table','bridge','th_policy')
        cmd('ovs-ofctl','-O','OpenFlow13','--bundle','replace-flows','th-policy','-',data='\n'.join(flows(p))+'\n')
    ip(None,'link','set','th-policy','up')
    for dev in ('pol-st1','pol-edge1'): ip(None,'link','set',dev,'mtu',mtu,'up')

def snapshot():
    b=backend()
    nft=cmd('nft','list','table','bridge','th_policy',check=False).stdout
    of=cmd('ovs-ofctl','-O','OpenFlow13','dump-flows','th-policy',check=False).stdout if b=='ovs' else ''
    return {'backend':b,'nft':nft,'openflow':of,'ports':cmd('ovs-vsctl','--timeout=5','show').stdout}

def fingerprint():
    s=snapshot()
    nft=re.sub(r'counter packets \d+ bytes \d+','counter',s['nft'])
    of=[]
    for line in s['openflow'].splitlines():
        if 'actions=' not in line: continue
        line=re.sub(r'\b(cookie|duration|n_packets|n_bytes|idle_age|hard_age)=[^, ]+,? ?', '', line)
        of.append(line.strip())
    # Capture attachment and effective port numbers as well as rule content.
    links=js('ip','-j','link')
    attachment=[(x['ifname'],x.get('master'),x.get('mtu'), 'UP' in x['flags']) for x in links if x['ifname'] in ('pol-st1','pol-edge1','th-policy') or x.get('master')=='th-policy']
    ovsports=cmd('ovs-vsctl','--timeout=5','--format=json','--columns=name,ofport','list','Interface').stdout if s['backend']=='ovs' else ''
    settings=cmd('ovs-vsctl','--timeout=5','get','Bridge','th-policy','protocols','fail_mode').stdout if s['backend']=='ovs' else ''
    return hashlib.sha256(json.dumps([s['backend'],nft,sorted(of),attachment,ovsports,settings],sort_keys=True).encode()).hexdigest()
