"""Offline tests for benchmark evidence consistency checks.

Fixtures in temporary directories are synthetic and never modify recorded evidence.
"""
import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from terashub.benchmark_audit import audit, count_snapshot_rules, main, parse_iperf, parse_ping


def ping_text(host, mean=1.0, received=20):
    return (
        f"PING {host} ({host}) 56 data bytes\n"
        f"20 packets transmitted, {received} received, {(20 - received) * 5}% packet loss\n"
        f"rtt min/avg/max/mdev = 0.5/{mean}/2.0/0.1 ms\n"
    )


def iperf_data(host, rate=8e9):
    return {
        "start": {
            "connecting_to": {"host": host, "port": 5201},
            "test_start": {"protocol": "TCP", "num_streams": 1, "duration": 2},
        },
        "end": {
            "sum_received": {"bytes": rate * 2 / 8, "seconds": 2, "bits_per_second": rate}
        },
    }


def snapshot(backend):
    nft = "counter packets 2 bytes 80 accept\ncounter packets 0 bytes 0 drop"
    ovs = "priority=100,in_port=1 actions=output:2\npriority=0 actions=drop"
    return {"backend": backend, "nft": nft if backend == "nft" else "",
            "openflow": ovs if backend == "ovs" else ""}


class TestEvidenceParsers(unittest.TestCase):
    def test_ping_ipv4_and_ipv6(self):
        for family, host in (("4", "10.40.100.12"), ("6", "fd00:3540:100::12")):
            self.assertEqual(parse_ping(ping_text(host), family)["destination"], host)

    def test_ping_missing_summary(self):
        with self.assertRaisesRegex(ValueError, "missing ping"):
            parse_ping("PING 10.40.100.12 (10.40.100.12)", "4")

    def test_ping_wrong_address_family(self):
        with self.assertRaisesRegex(ValueError, "address family"):
            parse_ping(ping_text("fd00:3540:100::12"), "4")

    def test_ping_invalid_packet_count(self):
        with self.assertRaisesRegex(ValueError, "sample counts"):
            parse_ping(ping_text("10.40.100.12", received=21), "4")

    def test_ping_invalid_rtt_range(self):
        with self.assertRaisesRegex(ValueError, "inconsistent ping"):
            parse_ping(ping_text("10.40.100.12", mean=3), "4")

    def test_iperf_reads_receiver_rate(self):
        data = iperf_data("10.40.100.12")
        data["end"]["sum_sent"] = {"bits_per_second": 100}
        self.assertEqual(parse_iperf(data, "4")["received_bps"], 8e9)

    def test_iperf_error_and_wrong_protocol(self):
        with self.assertRaisesRegex(ValueError, "contains an error"):
            parse_iperf({"error": "connection failed"}, "4")
        data = iperf_data("10.40.100.12")
        data["start"]["test_start"]["protocol"] = "UDP"
        with self.assertRaisesRegex(ValueError, "TCP stream"):
            parse_iperf(data, "4")

    def test_iperf_inconsistent_rate(self):
        data = iperf_data("10.40.100.12")
        data["end"]["sum_received"]["bits_per_second"] = 1
        with self.assertRaisesRegex(ValueError, "receiver rate"):
            parse_iperf(data, "4")

    def test_snapshots_count_drop_and_allow(self):
        for backend in ("nft", "ovs"):
            self.assertEqual(count_snapshot_rules(snapshot(backend), backend), 2)

    def test_snapshot_missing_drop_or_wrong_backend(self):
        data = snapshot("ovs")
        data["openflow"] = "priority=100,in_port=1 actions=output:2"
        with self.assertRaisesRegex(ValueError, "catch-all"):
            count_snapshot_rules(data, "ovs")
        with self.assertRaisesRegex(ValueError, "backend"):
            count_snapshot_rules(data, "nft")


class TestBenchmarkAudit(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.rows = []
        self.summary = {"results": {}, "rule_counts": {"nft": 2, "openflow": 2}}
        for backend in ("nft", "ovs"):
            measurements = {}
            stats = {"repetitions": 1, "policy_add_api_ms": 100, "policy_remove_api_ms": 80}
            for family, host in (("4", "10.40.100.12"), ("6", "fd00:3540:100::12")):
                measurements[family] = {
                    "rtt_avg_ms": 1, "received_bps": 8e9,
                    "http80": True, "http8080_blocked": True,
                }
                stats["ipv" + family] = {
                    key: {"mean": value, "min": value, "max": value, "stdev": None}
                    for key, value in (("rtt_avg_ms", 1), ("received_bps", 8e9))
                }
                prefix = f"{backend}-0-ipv{family}"
                (self.folder / (prefix + "-ping.txt")).write_text(ping_text(host))
                self.write(prefix + "-iperf.json", iperf_data(host))
            self.write(f"{backend}-0-rules.json", snapshot(backend))
            self.summary["results"][backend] = stats
            self.rows.append({
                "repetition": 0, "backend": backend, "order": ["nft", "ovs"],
                "measurements": measurements, "add_policy_api_ms": 100, "remove_policy_api_ms": 80,
            })
        self.write("raw.json", self.rows)
        self.write("summary.json", self.summary)

    def write(self, filename, value):
        (self.folder / filename).write_text(json.dumps(value), encoding="utf-8")

    def test_valid_records_and_read_only_operation(self):
        before = {p.name: p.read_bytes() for p in self.folder.iterdir()}
        report = audit(self.folder)
        self.assertTrue(report["consistent"])
        self.assertEqual(report["checks"], {"ping": 4, "iperf": 4, "snapshot": 2, "summary": 2})
        self.assertEqual(report["warnings"], [])
        self.assertEqual(before, {p.name: p.read_bytes() for p in self.folder.iterdir()})

    def test_missing_and_malformed_files_reported_together(self):
        (self.folder / "nft-0-ipv4-ping.txt").unlink()
        (self.folder / "ovs-0-ipv6-iperf.json").write_text("{")
        report = audit(self.folder)
        self.assertFalse(report["consistent"])
        self.assertEqual({x["source"] for x in report["errors"]},
                         {"nft-0-ipv4-ping.txt", "ovs-0-ipv6-iperf.json"})

    def test_raw_rtt_mismatch(self):
        self.rows[0]["measurements"]["4"]["rtt_avg_ms"] = 1.5
        self.write("raw.json", self.rows)
        report = audit(self.folder)
        self.assertTrue(any(x["check"] == "ping" for x in report["errors"]))
        self.assertTrue(any(x["check"] == "summary" for x in report["errors"]))

    def test_raw_throughput_mismatch(self):
        self.rows[0]["measurements"]["6"]["received_bps"] = 2e9
        self.write("raw.json", self.rows)
        self.assertTrue(any(x["check"] == "iperf" for x in audit(self.folder)["errors"]))

    def test_summary_rule_count_mismatch(self):
        self.summary["rule_counts"]["nft"] = 3
        self.write("summary.json", self.summary)
        report = audit(self.folder)
        self.assertFalse(report["consistent"])
        self.assertEqual(report["checks"]["snapshot"], 1)

    def test_summary_timing_mismatch(self):
        self.summary["results"]["ovs"]["policy_add_api_ms"] = 101
        self.write("summary.json", self.summary)
        self.assertEqual(audit(self.folder)["checks"]["summary"], 1)

    def test_destination_mismatch_even_if_metrics_match(self):
        self.write("nft-0-ipv4-iperf.json", iperf_data("10.40.100.13"))
        self.assertTrue(any(x["check"] == "destination" for x in audit(self.folder)["errors"]))

    def test_packet_loss_and_http_failure_are_reported_as_warnings(self):
        (self.folder / "nft-0-ipv4-ping.txt").write_text(ping_text("10.40.100.12", received=19))
        self.rows[1]["measurements"]["4"]["http80"] = False
        self.write("raw.json", self.rows)
        report = audit(self.folder)
        self.assertTrue(report["consistent"])
        self.assertEqual(len(report["warnings"]), 2)

    def test_cli_status_and_json_output(self):
        args = ["--directory", str(self.folder), "--format", "json"]
        with contextlib.redirect_stdout(io.StringIO()) as stream:
            self.assertEqual(main(args), 0)
        self.assertTrue(json.loads(stream.getvalue())["consistent"])
        (self.folder / "nft-0-rules.json").unlink()
        with contextlib.redirect_stdout(io.StringIO()) as stream:
            self.assertEqual(main(args), 1)
        self.assertFalse(json.loads(stream.getvalue())["consistent"])

    def test_cli_invalid_raw_json_returns_two(self):
        (self.folder / "raw.json").write_text("{")
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as exc:
            main(["--directory", str(self.folder)])
        self.assertEqual(exc.exception.code, 2)
