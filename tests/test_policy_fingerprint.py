"""Offline regression checks for C3 policy drift detection."""
import unittest
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import patch

from terashub import policy


class TestPolicyFingerprint(unittest.TestCase):
    def setUp(self):
        self.links = [
            {"ifname": "pol-st1", "master": "th-policy", "mtu": 1450, "flags": ["UP"]},
            {"ifname": "pol-edge1", "master": "th-policy", "mtu": 1450, "flags": ["UP"]},
        ]
        self.nft = {
            "backend": "nft",
            "nft": "tcp dport 80 counter packets 1 bytes 64 accept\ncounter packets 0 bytes 0 drop",
            "openflow": "",
            "ports": "",
        }
        self.ovs = {
            "backend": "ovs",
            "nft": "",
            "openflow": (
                "cookie=0x0, duration=1.0s, n_packets=1, n_bytes=64, priority=100,in_port=1,tcp,tp_dst=80 actions=output:2\n"
                "cookie=0x0, duration=1.0s, n_packets=0, n_bytes=0, priority=0 actions=drop"
            ),
            "ports": "",
        }

    def fingerprint(self, snapshot, links=None, ofports="ports:1,2", settings="OpenFlow13 secure"):
        def fake_cmd(*args):
            if "--columns=name,ofport" in args:
                return SimpleNamespace(stdout=ofports)
            return SimpleNamespace(stdout=settings)

        with patch.object(policy, "snapshot", return_value=snapshot), \
             patch.object(policy, "js", return_value=self.links if links is None else links), \
             patch.object(policy, "cmd", side_effect=fake_cmd):
            return policy.fingerprint()

    def test_nft_counter_changes_do_not_trigger_drift(self):
        changed = {**self.nft, "nft": self.nft["nft"].replace("packets 1 bytes 64", "packets 20 bytes 1280")}
        self.assertEqual(self.fingerprint(self.nft), self.fingerprint(changed))

    def test_nft_rule_change_triggers_drift(self):
        changed = {**self.nft, "nft": self.nft["nft"].replace("dport 80", "dport 443")}
        self.assertNotEqual(self.fingerprint(self.nft), self.fingerprint(changed))

    def test_ovs_statistics_and_rule_order_do_not_trigger_drift(self):
        lines = self.ovs["openflow"].replace("duration=1.0s", "duration=2.5s").replace(
            "n_packets=1, n_bytes=64", "n_packets=2, n_bytes=128"
        ).splitlines()
        changed = {**self.ovs, "openflow": "\n".join(reversed(lines))}
        self.assertEqual(self.fingerprint(self.ovs), self.fingerprint(changed))

    def test_ovs_action_change_triggers_drift(self):
        changed = {**self.ovs, "openflow": self.ovs["openflow"].replace("output:2", "drop")}
        self.assertNotEqual(self.fingerprint(self.ovs), self.fingerprint(changed))

    def test_attachment_changes_trigger_drift(self):
        baseline = self.fingerprint(self.nft)
        for update in ({"master": None}, {"mtu": 1400}, {"flags": []}):
            with self.subTest(update=update):
                links = deepcopy(self.links)
                links[0].update(update)
                self.assertNotEqual(baseline, self.fingerprint(self.nft, links=links))

    def test_ovs_port_and_bridge_settings_changes_trigger_drift(self):
        baseline = self.fingerprint(self.ovs)
        self.assertNotEqual(baseline, self.fingerprint(self.ovs, ofports="ports:1,3"))
        self.assertNotEqual(baseline, self.fingerprint(self.ovs, settings="OpenFlow13 standalone"))
