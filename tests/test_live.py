"""Opt-in real lab acceptance tests. Intentional hand drift is test-only."""
import copy
import json
import os
from pathlib import Path
import signal
import subprocess
import time
import pytest
import requests
from terashub.system import ROOT,RUN,cmd,ip,save
from terashub import network as net,policy,controller as ctl
from terashub.__main__ import request,BASE

pytestmark=pytest.mark.live
E = Path(os.environ.get('TERASHUB_TEST_EVIDENCE', ROOT / 'evidence/baseline'))

def apply(c):return request('POST','/apply',{'intent':c})
def fault(router,link,up):return request('POST','/fault',{'router':router,'link':link,'up':up})
def http(ns,dest,port=80):
    return cmd('curl','--noproxy','*','-g','-fsS','--connect-timeout','1','--max-time','2',f'http://[{dest}]:{port}/' if ':' in dest else f'http://{dest}:{port}/',ns=ns,check=False,timeout=4)

class Capture:
    def __init__(self,ns,dev,name,expression):
        self.path=E/(name+'.pcap');self.log=(E/(name+'-capture.log')).open('w')
        self.p=subprocess.Popen(['ip','netns','exec','th-'+ns,'tcpdump','-n','--immediate-mode','-U','-i',dev,'-w',str(self.path),*expression],stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=self.log)
        time.sleep(.25)
        assert self.p.poll() is None
    def stop(self):
        self.p.send_signal(signal.SIGINT);self.p.wait(timeout=4);self.log.close()
        text=cmd('tcpdump','-nn','-e','-vv','-r',self.path).stdout
        self.path.with_suffix('.txt').write_text(text)
        return text

def test_live_auth_and_local_binding(live_config):
    assert requests.get(BASE+'/health',timeout=3).status_code==401
    assert requests.get(BASE+'/state',headers={'Authorization':'Bearer invalid'},timeout=3).status_code==401
    assert request('GET','/health')['status']=='ok'
    sockets=cmd('ss','-lntp').stdout;(E/'listening-sockets.txt').write_text(sockets)
    assert '127.0.0.1:8040' in sockets and '0.0.0.0:8040' not in sockets and '[::]:8040' not in sockets
    save(E/'api-auth.json',{'unauthenticated':401,'wrong_token':401,'authenticated':200})

def test_live_plan_invalid_zero_mutations_idempotence(live_config):
    before=ctl.normalize(net.discover(live_config));fingerprint=policy.fingerprint()
    state=(RUN/'state.json').read_bytes();audit=(RUN/'audit.jsonl').read_bytes()
    p=request('POST','/plan',{'intent':live_config});assert p['changes']==[]
    assert before==ctl.normalize(net.discover(live_config)) and fingerprint==policy.fingerprint()
    assert state==(RUN/'state.json').read_bytes() and audit==(RUN/'audit.jsonl').read_bytes()
    bad=copy.deepcopy(live_config);bad['tenants'][0]['vni']=0
    token=(RUN/'api.token').read_text().strip()
    r=requests.post(BASE+'/apply',json={'intent':bad},headers={'Authorization':'Bearer '+token},timeout=5)
    assert r.status_code==422
    assert before==ctl.normalize(net.discover(live_config)) and fingerprint==policy.fingerprint()
    assert state==(RUN/'state.json').read_bytes() and audit==(RUN/'audit.jsonl').read_bytes()
    result=apply(live_config);assert result['changes']==[]
    save(E/'pipeline-basics.json',{'plan':p,'invalid_status':r.status_code,'invalid_error':r.json(),'state_unchanged':True,'idempotent':result})

def test_live_dual_stack_routes_endpoints(live_config):
    results=net.connectivity(live_config);assert all(results.values())
    raw=net.discover(live_config)
    assert len(raw)==10
    for t in live_config['tenants']:
        for h in t['endpoints']:
            actual=ctl.normalize(raw)[h['name']]['addresses']['eth0']
            assert sorted((h['ipv4'],h['ipv6']))==actual
    for f in ('ipv4','ipv6'):
        target=next(r[f] for r in live_config['underlay']['routers'] if r['name']=='edge2')
        assert cmd('ping','-c','1','-W','1',net.addr(target),ns='edge1').returncode==0
    assert all(net.probe(p)['available'] for p in net.PROBES)
    save(E/'dual-stack-and-routes.json',{'connectivity':results,'state':raw,'paths':{p:net.probe(p) for p in net.PROBES}})

@pytest.mark.parametrize('backend',['nft','ovs'])
def test_live_policy_parity(live_config,services,backend):
    c=copy.deepcopy(live_config);c['policy']['backend']=backend
    try:
        apply(c)
        checks={}
        for dest in ('10.40.100.12','fd00:3540:100::12'):
            for port in (80,8080,9090):
                r=http('st1',dest,port);checks[f'{dest}:{port}']={'rc':r.returncode,'body':r.stdout,'error':r.stderr}
                assert (r.returncode==0)==(port==80)
                if port==80:assert r.stdout.strip()=='st2'
            # IPv4 and IPv6 iperf control and data policy.
            r=cmd('iperf3','-c',dest,'-t','1','-J',ns='st1',timeout=6)
            assert json.loads(r.stdout)['end']['sum_received']['bytes']>0
            checks[dest+':5201']='passed'
        capture=Capture('st2','eth0',backend+'-unlisted-udp',['udp','dst','port','5300'])
        try:
            code="import socket; s=socket.socket(socket.AF_INET,socket.SOCK_DGRAM);s.sendto(b'policy-negative',('10.40.100.12',5300));v=socket.socket(socket.AF_INET6,socket.SOCK_DGRAM);v.sendto(b'policy-negative',('fd00:3540:100::12',5300))"
            cmd('python','-c',code,ns='st1')
            time.sleep(.1)
        finally:udp_text=capture.stop()
        assert not udp_text
        checks['unlisted_udp_ipv4_ipv6']='blocked; empty destination capture'
        assert all(net.connectivity(c).values())
        save(E/('policy-'+backend+'.json'),{'checks':checks,'rules':policy.snapshot(),'fingerprint':policy.fingerprint()})
    finally:apply(live_config)

def test_live_overlap_identities_and_no_leakage(live_config,services):
    wrong=Capture('rs2','eth0','research-no-startup', ['tcp','port','80'])
    correct=Capture('st2','eth0','startup-identity',['tcp','port','80'])
    try:
        assert http('st1','10.40.100.12').stdout.strip()=='st2'
        assert http('st1','fd00:3540:100::12').stdout.strip()=='st2'
    finally:
        wrong_text=wrong.stop();right_text=correct.stop()
    assert wrong_text=='' and 'Flags' in right_text
    identities={}
    for source,expected in [('st1','st2'),('rs1','rs2'),('iot1','iot2')]:
        target='10.40.200.12' if source=='iot1' else '10.40.100.12'
        identities[source]=http(source,target).stdout.strip();assert identities[source]==expected
    # A hostile tenant forces building prefixes on-link. No router is involved; ARP/ND must remain isolated.
    try:
        ip('st1','route','add','10.40.200.0/24','dev','eth0')
        ip('st1','-6','route','add','fd00:3540:200::/64','dev','eth0')
        for target in ('10.40.200.12','fd00:3540:200::12'):
            assert cmd('ping','-c','1','-W','1',target,ns='st1',check=False).returncode!=0
        assert request('POST','/plan',{'intent':live_config})['changes']
    finally:apply(live_config)
    save(E/'tenant-isolation.json',{'identities':identities,'research_capture_empty':True,'startup_capture_contains_http':True,'forced_building_ipv4_ipv6_unreachable':True})

def test_live_vxlan_and_mtu(live_config):
    cap=Capture('core1','l1','vxlan-all-tenants',['udp','port','4789'])
    try:
        assert all(net.connectivity(live_config).values())
        # 1450-byte inner IP + 14-byte Ethernet + UDP/VXLAN/outer IP = 1500 outer IP.
        p=cmd('ping','-c','1','-W','1','-M','do','-s','1422','10.40.100.12',ns='st1');assert p.returncode==0
    finally:text=cap.stop()
    for vni in (40100,40200,40300):assert f'vni {vni}' in text
    assert 'length 1500' in text
    checks={}
    for dest,size in [('10.40.100.12',1422),('fd00:3540:100::12',1402)]:
        ok=cmd('ping','-c','1','-W','1','-M','do','-s',size,dest,ns='st1',check=False)
        bad=cmd('ping','-c','1','-W','1','-M','do','-s',size+1,dest,ns='st1',check=False)
        assert ok.returncode==0 and bad.returncode!=0
        checks[dest]={'max_payload':size,'success':ok.stdout,'oversize_rejected':bad.stderr+bad.stdout}
    save(E/'mtu.json',checks)

def test_live_drift_detection_repair(live_config):
    # These manual changes are deliberate acceptance fault injection only.
    ip('edge1','route','replace','10.40.0.12/32','via','10.40.20.10','dev','l3')
    ip('rs1','addr','del','10.40.100.11/24','dev','eth0')
    ip('iot1','link','set','eth0','mtu','1400')
    cmd('nft','add','rule','bridge','th_policy','acl','counter','accept')
    p=request('POST','/plan',{'intent':live_config})
    assert {'routes','addresses','attributes','policy'} <= {x['kind'] for x in p['changes']}
    result=apply(live_config);assert result['success']
    assert request('POST','/plan',{'intent':live_config})['changes']==[]
    save(E/'drift-repair.json',{'plan':p,'result':result})

def test_live_tunnel_guard(live_config):
    before=cmd('nft','list','table','inet','th_tunnel',ns='edge1').stdout
    cmd('python','-c',"import socket;s=socket.socket(socket.AF_INET,socket.SOCK_DGRAM);s.bind(('10.40.0.21',0));s.sendto(b'unapproved-vxlan',('10.40.0.11',4789))",ns='core1')
    time.sleep(.1)
    after=cmd('nft','list','table','inet','th_tunnel',ns='edge1').stdout
    import re
    counts=lambda s:[int(n) for n in re.findall(r'counter packets (\d+) bytes \d+ drop',s)]
    assert sum(counts(after))>sum(counts(before))
    save(E/'unapproved-tunnel.json',{'before':before,'after':after})

def test_live_monitor_failover_and_safety(live_config):
    from terashub import monitor
    last=ctl.read(monitor.MON,{}).get('last_attempt')
    if last is not None:
        remaining=max(0,live_config['monitoring']['cooldown']-(time.time()-last))
        if remaining:time.sleep(remaining+.05)
    # Both independently pinned paths are checked with primary still selected.
    records=[]
    fault('core2','l3',False)
    try:
        assert net.probe('primary')['available'] and not net.probe('backup')['available']
        fault('core1','l1',False)
        for _ in range(3):records.append(request('POST','/remediate',{'action':'tick'}))
        assert records[-1]['action']=='alert_both_paths_unavailable'
        assert not ctl.read(ctl.OVERRIDE,{})
    finally:
        fault('core1','l1',True);fault('core2','l3',True)
    request('POST','/remediate',{'action':'restore-primary'})
    # Single lost sample never switches.
    fault('core1','l1',False)
    try:assert request('POST','/remediate',{'action':'tick'})['action']=='transient'
    finally:fault('core1','l1',True)
    assert request('POST','/remediate',{'action':'tick'})['action']=='healthy'
    start=time.monotonic();wall_start=time.time();fault('core1','l1',False);events=[]
    try:
        for _ in range(3):
            cycle=time.monotonic();r=request('POST','/remediate',{'action':'tick'});events.append({'elapsed_s':time.monotonic()-start,**r})
            if r['action']=='switch_backup':break
            time.sleep(max(0,live_config['monitoring']['interval']-(time.monotonic()-cycle)))
        assert events[-1]['action']=='switch_backup' and events[-1]['result']['success']
        recovery=time.monotonic()-start
        assert all(net.connectivity(live_config).values())
        result=apply(live_config);assert result['changes']==[] and result['effective_path']=='backup'
        assert request('POST','/remediate',{'action':'tick'})['action']=='attempt_limit'
        routes=request('GET','/routes')
        save(E/'recovery.json',{'unavailable_backup':records,'events':events,'fault_to_verified_recovery_s':recovery,'fault_to_detection_s':events[-1]['decision_at']-wall_start if 'decision_at' in events[-1] else None,'post_recovery':net.connectivity(live_config),'override_survives_apply':result,'backup_routes':routes})
    finally:
        fault('core1','l1',True)
        # No automatic failback, even after healthy primary probes.
        request('POST','/remediate',{'action':'tick'})
        assert ctl.read(ctl.OVERRIDE,{})['path']=='backup'
        request('POST','/remediate',{'action':'restore-primary'})

def test_live_remediation_verification_failure_is_bounded(live_config):
    from terashub import monitor
    # Wait out the real cooldown from the preceding experiment; never edit its history.
    last=ctl.read(monitor.MON,{}).get('last_attempt')
    if last is not None:
        remaining=max(0,live_config['monitoring']['cooldown']-(time.time()-last))
        if remaining:time.sleep(remaining+.05)
    request('POST','/remediate',{'action':'restore-primary'})
    rules='''table bridge th_test_failure {
chain forward { type filter hook forward priority -300; policy accept;
iifname "vx-startup" counter drop
}
}
'''
    cmd('nft','-f','-',ns='edge2',data=rules)
    fault('core1','l1',False)
    try:
        records=[request('POST','/remediate',{'action':'tick'}) for _ in range(3)]
        last=records[-1]
        assert last['action']=='switch_backup' and 'Verification failed' in last['error']
        assert ctl.read(monitor.MON,{})['attempts']==1
        assert not ctl.read(ctl.OVERRIDE,{})
        repeated=request('POST','/remediate',{'action':'tick'})
        assert repeated['action']=='attempt_limit'
        save(E/'remediation-verification-failure.json',{'events':records,'repeated':repeated,'attempt_consumed':True,'override_not_claimed':True})
    finally:
        cmd('nft','delete','table','bridge','th_test_failure',ns='edge2',check=False)
        fault('core1','l1',True)
        request('POST','/remediate',{'action':'restore-primary'})

def test_live_forged_vtep_from_tenant_denied(live_config):
    import struct
    import socket
    raw=net.discover(live_config)
    router_mac=next(l['address'] for l in raw['edge1']['links'] if l['ifname']=='br-research')
    attacker_mac='02:40:00:66:66:66'
    mac=lambda s:bytes.fromhex(s.replace(':',''))
    # A tenant spoofs the approved peer source and embeds an ARP frame for another VNI.
    inner=b'\xff'*6+mac(attacker_mac)+struct.pack('!H',0x0806)+struct.pack('!HHBBH',1,0x0800,6,4,1)+mac(attacker_mac)+socket.inet_aton('10.40.100.99')+b'\0'*6+socket.inet_aton('10.40.100.11')
    payload=b'\x08\0\0\0'+(40100).to_bytes(3,'big')+b'\0'+inner
    udp=struct.pack('!HHHH',47000,4789,8+len(payload),0)+payload
    header=struct.pack('!BBHHHBBH4s4s',0x45,0,20+len(udp),1,0,64,17,0,socket.inet_aton('10.40.0.12'),socket.inet_aton('10.40.0.11'))
    words=struct.unpack('!10H',header);checksum=sum(words);checksum=(checksum&0xffff)+(checksum>>16);checksum=(checksum&0xffff)+(checksum>>16)
    header=header[:10]+struct.pack('!H',(~checksum)&0xffff)+header[12:]
    packet=mac(router_mac)+mac(attacker_mac)+b'\x08\x00'+header+udp
    before=cmd('nft','list','table','inet','th_tunnel',ns='edge1').stdout
    cap=Capture('st1','eth0','forged-vtep-denied',['ether','src',attacker_mac])
    try:
        code="import socket;s=socket.socket(socket.AF_PACKET,socket.SOCK_RAW);s.bind(('eth0',0));s.send(bytes.fromhex('"+packet.hex()+"'))"
        cmd('python','-c',code,ns='rs1')
        time.sleep(.15)
    finally:text=cap.stop()
    after=cmd('nft','list','table','inet','th_tunnel',ns='edge1').stdout
    import re
    drops=lambda s:[int(n) for n in re.findall(r'counter packets (\d+) bytes \d+ drop',s)]
    assert not text and sum(drops(after))>sum(drops(before))
    save(E/'forged-vtep.json',{'before':before,'after':after,'wrong_tenant_capture_empty':True,'source_spoofed_approved_peer':True,'injected_from':'rs1','target_vni':40100})

def test_live_structural_change_requires_explicit_rebuild(live_config):
    modified=copy.deepcopy(live_config);modified['tenants'][0]['vni']=40101
    before=ctl.normalize(net.discover(live_config))
    p=request('POST','/plan',{'intent':modified});assert p['rebuild_required']
    with pytest.raises(RuntimeError,match='409'):
        request('POST','/apply',{'intent':modified})
    assert ctl.normalize(net.discover(live_config))==before
    save(E/'structural-change-safety.json',{'plan':p,'apply_rejected':True,'kernel_unchanged':True})

def test_live_serialized_conflicting_updates(live_config):
    from concurrent.futures import ThreadPoolExecutor
    a=copy.deepcopy(live_config);a['policy']['permit_tcp'].append(443)
    b=copy.deepcopy(live_config);b['policy']['backend']='ovs'
    try:
        with ThreadPoolExecutor(max_workers=2) as executor:
            futures=[executor.submit(apply,c) for c in (a,b)]
            results=[f.result(timeout=30) for f in futures]
        assert all(r['success'] for r in results)
        accepted=ctl.read(ctl.STATE)['intent']
        assert accepted in (a,b) and policy.backend()==accepted['policy']['backend']
        assert request('POST','/plan',{'intent':accepted})['changes']==[]
        save(E/'serialized-updates.json',{'results':results,'last_accepted_backend':accepted['policy']['backend'],'final_state_matches_accepted_intent':True})
    finally:apply(live_config)

@pytest.mark.parametrize('backend',['nft','ovs'])
def test_live_policy_attachment_drift_repair(live_config,backend):
    c=copy.deepcopy(live_config);c['policy']['backend']=backend
    try:
        apply(c)
        if backend=='nft':ip(None,'link','set','pol-st1','nomaster')
        else:cmd('ovs-vsctl','--timeout=5','del-port','th-policy','pol-st1')
        p=request('POST','/plan',{'intent':c})
        assert any(x['kind']=='policy' for x in p['changes'])
        result=apply(c);assert all(result['verification'].values())
        assert request('POST','/plan',{'intent':c})['changes']==[]
        save(E/('attachment-drift-'+backend+'.json'),{'plan':p,'repair':result})
    finally:apply(live_config)
