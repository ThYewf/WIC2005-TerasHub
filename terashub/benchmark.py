"""Repeated, paired ACL experiments on this VM; no simulated measurements."""
import copy
import json
import re
import subprocess
import time
from .system import ROOT,cmd,save
from .intent import load
from .__main__ import request,start_api
from . import policy

E=ROOT/'evidence/benchmarks'

def recommendation(report):
    r=report['results']
    lines=['# Measured C3 comparison and recommendation','',report['method']+'.','',
           '| Mean ± sample standard deviation | nftables bridge | OVS OpenFlow 1.3 |',
           '|---|---:|---:|']
    for family in ('4','6'):
        for key,label,scale in [('rtt_avg_ms','RTT (ms)',1),('received_bps','received throughput (Gbit/s)',1e9)]:
            a=r['nft']['ipv'+family][key];b=r['ovs']['ipv'+family][key]
            lines.append(f"| IPv{family} {label} | {a['mean']/scale:.4f} ± {a['stdev']/scale:.4f} | {b['mean']/scale:.4f} ± {b['stdev']/scale:.4f} |")
    for key,label in [('policy_add_api_ms','Add policy via API (ms)'),('policy_remove_api_ms','Remove policy via API (ms)')]:
        lines.append(f"| {label} | {r['nft'][key]:.1f} | {r['ovs'][key]:.1f} |")
    lines.append(f"| ACL entries including drop | {report['rule_counts']['nft']} | {report['rule_counts']['openflow']} |")

    throughput_changes = []
    rtt_ranges = []
    for family in ('ipv4', 'ipv6'):
        nft = r['nft'][family]
        ovs = r['ovs'][family]
        pct = 100 * (ovs['received_bps']['mean'] / nft['received_bps']['mean'] - 1)
        label = family.replace('ipv', 'IPv')
        throughput_changes.append(f'{pct:+.1f}% for {label}')
        nft_rtt = nft['rtt_avg_ms']
        ovs_rtt = ovs['rtt_avg_ms']
        rtt_ranges.append(
            f"{label} {nft_rtt['min']:.3f}–{nft_rtt['max']:.3f} vs. "
            f"{ovs_rtt['min']:.3f}–{ovs_rtt['max']:.3f}"
        )
    add_delta = r['ovs']['policy_add_api_ms'] - r['nft']['policy_add_api_ms']
    remove_delta = r['ovs']['policy_remove_api_ms'] - r['nft']['policy_remove_api_ms']

    lines.extend(['',
        '## Reading the recorded results',
        '',
        f"Relative to nftables, mean OVS receiver throughput changed by {' and '.join(throughput_changes)} in this run. "
        f"Observed RTT ranges in milliseconds (nftables vs. OVS) were {' and '.join(rtt_ranges)}. "
        f'Mean OVS API times differed by {add_delta:+.1f} ms for adding policy and {remove_delta:+.1f} ms for removing it.',
        '',
        'Compare the [summary](summary.json) with the [per-trial data](raw.json) or the original iperf3 output '
        'for trial 0 ([nftables IPv4](nft-0-ipv4-iperf.json) and [OVS IPv4](ovs-0-ipv4-iperf.json)). '
        'In each iperf3 file, `end.sum_received.bits_per_second` is the receiver’s measurement.',
        '',
        '## Backend recommendation',
        '',
        'Both backends pass the same live IPv4/IPv6 HTTP80/iperf5201 allow and HTTP8080/unlisted9090 deny checks. Unlisted UDP is also checked negatively by destination capture in the acceptance suite. Per-trial rule dumps retain actual hit/drop counters.',
        '',
        'Recommend nftables as the small lab default for its compact scoped rules and set expressions. OVS remains available when explicit per-port match/action visibility is the priority.',
        '',
        'Manageability: both use the same intent/API, atomic rule-set replacement and no controller daemon. nft uses two scoped chains and fewer entries. OVS uses fixed ofports, secure fail mode and OpenFlow 1.3 bundle replacement; separate direction, protocol, ICMP type and ACK/RST matches produce more entries. Backend replacement briefly disconnects st1. Both repair a detached access port through reconciliation.',
        '',
        'Limits: throughput is memory/CPU forwarding inside one VM, not physical link capacity. Five two-second single-stream trials are a small project comparison, not a general performance result. RTT variability and host scheduling can dominate differences. API times include validation, discovery, install and live all-tenant verification, not only raw rule insertion. No other live experiment runs concurrently. Raw ping and iperf outputs, alternating order and sample variability are retained.',
        ''])
    (E/'recommendation.md').write_text('\n'.join(lines))

def main():
    E.mkdir(parents=True,exist_ok=True);start_api();c=load()
    processes=[];rows=[]
    try:
        for argv,name in [(['python','-m','terashub.service','st2'],'http'),(['iperf3','-s'],'iperf')]:
            with (E/(name+'-server.log')).open('a') as log:
                processes.append(subprocess.Popen(['ip','netns','exec','th-st2',*argv],stdout=log,stderr=log,stdin=subprocess.DEVNULL))
        time.sleep(.4)
        assert all(p.poll() is None for p in processes),'Benchmark services did not start'
        for repetition in range(5):
            order=('nft','ovs') if repetition%2==0 else ('ovs','nft')
            for b in order:
                trial=copy.deepcopy(c);trial['policy']['backend']=b
                request('POST','/apply',{'intent':trial})
                # Warm neighbour/bridge state using the exact same endpoints.
                for dest in ('10.40.100.12','fd00:3540:100::12'):cmd('ping','-c','2','-i','0.05','-W','1',dest,ns='st1')
                values={}
                for family,dest in [(4,'10.40.100.12'),(6,'fd00:3540:100::12')]:
                    out=cmd('ping','-n','-c','20','-i','0.05','-W','1',dest,ns='st1').stdout
                    (E/f'{b}-{repetition}-ipv{family}-ping.txt').write_text(out)
                    match=re.search(r'= ([\d.]+)/([\d.]+)/([\d.]+)/([\d.]+) ms',out);assert match
                    perf=cmd('iperf3','-c',dest,'-t','2','-J',ns='st1',timeout=8)
                    data=json.loads(perf.stdout);save(E/f'{b}-{repetition}-ipv{family}-iperf.json',data)
                    assert 'error' not in data and data['end']['sum_received']['bytes']>0
                    host=f'[{dest}]' if family==6 else dest
                    allowed=cmd('curl','--noproxy','*','-g','-fsS','--max-time','2',f'http://{host}/',ns='st1')
                    denied=cmd('curl','--noproxy','*','-g','-fsS','--connect-timeout','1','--max-time','2',f'http://{host}:8080/',ns='st1',check=False)
                    assert allowed.stdout.strip()=='st2' and denied.returncode!=0
                    values[str(family)]={'rtt_avg_ms':float(match[2]),'received_bps':data['end']['sum_received']['bits_per_second'],'http80':True,'http8080_blocked':True}
                modified=copy.deepcopy(trial);modified['policy']['permit_tcp'].append(443)
                start=time.perf_counter();result=request('POST','/apply',{'intent':modified});duration=(time.perf_counter()-start)*1000
                assert any(x['kind']=='policy' for x in result['changes'])
                start=time.perf_counter();request('POST','/apply',{'intent':trial});remove=(time.perf_counter()-start)*1000
                rules=policy.snapshot();save(E/f'{b}-{repetition}-rules.json',rules)
                rows.append({'repetition':repetition,'backend':b,'order':list(order),'measurements':values,'add_policy_api_ms':duration,'remove_policy_api_ms':remove})
                save(E/'raw.json',rows)
                print(json.dumps(rows[-1]),flush=True)
        import statistics as st
        summary={}
        for b in ('nft','ovs'):
            records=[x for x in rows if x['backend']==b]
            summary[b]={'repetitions':len(records),'policy_add_api_ms':st.mean(x['add_policy_api_ms'] for x in records),'policy_remove_api_ms':st.mean(x['remove_policy_api_ms'] for x in records)}
            for f in ('4','6'):
                summary[b]['ipv'+f]={key:{'mean':st.mean(x['measurements'][f][key] for x in records),'stdev':st.stdev(x['measurements'][f][key] for x in records),'min':min(x['measurements'][f][key] for x in records),'max':max(x['measurements'][f][key] for x in records)} for key in ('rtt_avg_ms','received_bps')}
        save(E/'summary.json',{'timestamp':time.time(),'environment':cmd('uname','-a').stdout.strip(),'method':'5 paired repetitions; alternating backend order; 20 warmed pings per family; TCP iperf3 2 seconds per family; API update time includes validation, discovery, application and traffic verification; default single stream; no concurrent benchmark tasks','results':summary,'rule_counts':{'nft':policy.nft_rules(c['policy']).count('counter'),'openflow':len(policy.flows(c['policy']))}})
        recommendation(json.loads((E/'summary.json').read_text()))
        print(json.dumps(summary,indent=2),flush=True)
    finally:
        request('POST','/apply',{'intent':c})
        for p in processes:
            if p.poll() is None:p.terminate()
        for p in processes:
            try:p.wait(timeout=3)
            except subprocess.TimeoutExpired:p.kill();p.wait(timeout=2)

if __name__=='__main__':main()
