"""Software-only tests for the read-only paired benchmark report."""
import contextlib
import copy
import io
import json
import tempfile
import unittest
from pathlib import Path

from terashub.benchmark_report import compare, main, markdown


def trial(rep, backend, *, rtt, throughput, add=100, remove=80, passed=True):
    order = ["nft", "ovs"] if rep % 2 == 0 else ["ovs", "nft"]
    return {
        "repetition": rep,
        "backend": backend,
        "order": order,
        "measurements": {
            family: {
                "rtt_avg_ms": rtt,
                "received_bps": throughput,
                "http80": passed,
                "http8080_blocked": True,
            }
            for family in ("4", "6")
        },
        "add_policy_api_ms": add,
        "remove_policy_api_ms": remove,
    }


class TestBenchmarkReport(unittest.TestCase):
    def setUp(self):
        # Synthetic records only for checking arithmetic, not project evidence.
        self.rows = [
            trial(0, "nft", rtt=1, throughput=2e9),
            trial(0, "ovs", rtt=0.5, throughput=4e9, add=110),
            trial(1, "ovs", rtt=3, throughput=1e9, add=90),
            trial(1, "nft", rtt=2, throughput=3e9),
        ]

    def metric(self, name):
        return next(x for x in compare(self.rows)["metrics"] if x["metric"] == name)

    def test_matching_is_by_repetition_not_input_order(self):
        reference = compare(self.rows)
        self.assertEqual(compare(list(reversed(self.rows))), reference)
        self.assertEqual(reference["paired_trials"], 2)
        self.assertEqual(reference["declared_first_backend_counts"], {"nft": 1, "ovs": 1})

    def test_mean_and_paired_delta_calculations(self):
        rtt = self.metric("IPv4 RTT")
        self.assertEqual(rtt["nft"]["mean"], 1.5)
        self.assertEqual(rtt["ovs"]["mean"], 1.75)
        self.assertEqual(rtt["paired_difference"]["min"], -0.5)
        self.assertEqual(rtt["paired_difference"]["max"], 1)
        self.assertEqual(rtt["paired_difference"]["mean"], 0.25)
        self.assertAlmostEqual(rtt["paired_difference"]["stdev"], 1.0606601718)
        self.assertAlmostEqual(rtt["relative_change_pct"], 100 / 6)

    def test_direction_and_units(self):
        throughput = self.metric("IPv6 throughput")
        self.assertEqual(throughput["unit"], "Gbit/s")
        self.assertEqual(throughput["preferred_direction"], "higher")
        self.assertEqual(throughput["nft"]["mean"], 2.5)
        self.assertEqual(throughput["ovs"]["mean"], 2.5)
        self.assertEqual(throughput["ovs_better_pairs"], 1)
        self.assertEqual(throughput["nft_better_pairs"], 1)
        self.assertEqual(self.metric("Remove policy API")["ties"], 2)

    def test_one_pair_does_not_invent_spread(self):
        report = compare(self.rows[:2])
        self.assertIsNone(report["metrics"][0]["nft"]["stdev"])
        self.assertIsNone(report["metrics"][0]["paired_difference"]["stdev"])
        self.assertIn("n/a", markdown(report))

    def test_zero_baseline_has_no_relative_change(self):
        for row in self.rows:
            if row["backend"] == "nft":
                row["add_policy_api_ms"] = 0
        self.assertIsNone(self.metric("Add policy API")["relative_change_pct"])

    def test_pass_counts_and_warning(self):
        report = compare(self.rows)
        self.assertTrue(report["all_recorded_http_checks_pass"])
        self.rows[0]["measurements"]["6"]["http80"] = False
        report = compare(self.rows)
        self.assertFalse(report["all_recorded_http_checks_pass"])
        self.assertEqual(report["recorded_http_pass_counts"]["nft"]["ipv6"]["http80"], 1)
        self.assertIn("Warning:", markdown(report))

    def test_input_is_not_mutated(self):
        before = copy.deepcopy(self.rows)
        compare(self.rows)
        self.assertEqual(self.rows, before)

    def test_missing_pair_rejected(self):
        with self.assertRaisesRegex(ValueError, "missing a backend"):
            compare(self.rows[:-1])

    def test_duplicate_pair_rejected(self):
        with self.assertRaisesRegex(ValueError, "duplicate"):
            compare(self.rows + [self.rows[0]])

    def test_inconsistent_order_rejected(self):
        self.rows[0]["order"].reverse()
        with self.assertRaisesRegex(ValueError, "inconsistent backend order"):
            compare(self.rows)

    def test_invalid_values_rejected(self):
        for value in (True, "1", -1, float("nan"), float("inf")):
            with self.subTest(value=value):
                self.rows[0]["measurements"]["4"]["rtt_avg_ms"] = value
                with self.assertRaises(ValueError):
                    compare(self.rows)

    def test_missing_field_rejected(self):
        del self.rows[0]["measurements"]["6"]["received_bps"]
        with self.assertRaisesRegex(ValueError, "measurements.6.received_bps"):
            compare(self.rows)

    def test_invalid_http_flag_rejected(self):
        self.rows[0]["measurements"]["4"]["http80"] = 1
        with self.assertRaisesRegex(ValueError, "boolean"):
            compare(self.rows)

    def test_cli_outputs_json_without_rewriting_input(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "raw.json"
            original = json.dumps(self.rows)
            source.write_text(original, encoding="utf-8")
            stdout = io.StringIO()
            with contextlib.redirect_stdout(stdout):
                self.assertEqual(main(["--input", str(source), "--format", "json"]), 0)
            self.assertEqual(json.loads(stdout.getvalue()), compare(self.rows))
            self.assertEqual(source.read_text(encoding="utf-8"), original)
            self.assertEqual(list(Path(directory).iterdir()), [source])

    def test_cli_rejects_bad_json(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "raw.json"
            source.write_text("{", encoding="utf-8")
            stderr = io.StringIO()
            with contextlib.redirect_stderr(stderr), self.assertRaises(SystemExit) as exc:
                main(["--input", str(source)])
            self.assertEqual(exc.exception.code, 2)
            self.assertIn("benchmark report:", stderr.getvalue())
