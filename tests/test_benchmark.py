import json
import re

from terashub import benchmark


def test_recommendation_uses_current_benchmark_results(monkeypatch, tmp_path):
    evidence = benchmark.E
    summary = json.loads((evidence / 'summary.json').read_text())
    nft_ipv4 = summary['results']['nft']['ipv4']
    ovs_ipv4 = summary['results']['ovs']['ipv4']
    nft_ipv4['rtt_avg_ms'].update(min=0.135, max=0.165)
    ovs_ipv4['received_bps']['mean'] = nft_ipv4['received_bps']['mean'] * 0.8
    ovs_ipv4['rtt_avg_ms'].update(min=0.250, max=0.300)
    nft_ipv6 = summary['results']['nft']['ipv6']
    ovs_ipv6 = summary['results']['ovs']['ipv6']
    ovs_ipv6['received_bps']['mean'] = nft_ipv6['received_bps']['mean'] * 1.1
    monkeypatch.setattr(benchmark, 'E', tmp_path)

    benchmark.recommendation(summary)

    report = (tmp_path / 'recommendation.md').read_text()
    assert '-20.0% for IPv4 and +10.0% for IPv6' in report
    assert 'IPv4 0.135–0.165 vs. 0.250–0.300' in report
    links = re.findall(r'\]\(([^)]+)\)', report)
    assert set(links) == {
        'summary.json', 'raw.json', 'nft-0-ipv4-iperf.json', 'ovs-0-ipv4-iperf.json',
    }
    assert all((evidence / link).is_file() for link in links)
