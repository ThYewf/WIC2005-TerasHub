"""Offline C3 tests for policy reconciliation commands using mocked lab state."""
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from terashub import policy


class TestPolicyReconciliation(unittest.TestCase):
    def setUp(self):
        self.intent = {"backend": "nft", "permit_tcp": [80, 5201], "allow_icmp": True}

    def test_nft_repairs_detached_and_unexpected_ports(self):
        links = [
            {"ifname": "pol-st1"},
            {"ifname": "pol-edge1", "master": "th-policy"},
            {"ifname": "unexpected", "master": "th-policy"},
        ]
        with patch.object(policy, "backend", return_value="nft"), \
             patch.object(policy, "js", return_value=links), \
             patch.object(policy, "ip") as ip, \
             patch.object(policy, "cmd", return_value=SimpleNamespace(returncode=0)) as cmd:
            policy.install(self.intent, mtu=1450)

        ip.assert_any_call(None, "link", "set", "pol-st1", "master", "th-policy")
        ip.assert_any_call(None, "link", "set", "unexpected", "nomaster")
        ip.assert_any_call(None, "link", "set", "pol-st1", "mtu", 1450, "up")
        cmd.assert_any_call(
            "nft", "-f", "-", data="delete table bridge th_policy\n" + policy.nft_rules(self.intent)
        )

    def test_ovs_restores_expected_ports_and_secure_bridge(self):
        intent = {**self.intent, "backend": "ovs"}

        def fake_cmd(*args, **kwargs):
            stdout = "pol-edge1\nunexpected\n" if "list-ports" in args else ""
            return SimpleNamespace(returncode=0, stdout=stdout)

        with patch.object(policy, "backend", return_value="ovs"), \
             patch.object(policy, "ip"), \
             patch.object(policy, "cmd", side_effect=fake_cmd) as cmd:
            policy.install(intent)

        cmd.assert_any_call("ovs-vsctl", "--timeout=5", "set", "bridge", "th-policy",
                            "protocols=OpenFlow13", "fail_mode=secure")
        cmd.assert_any_call("ovs-vsctl", "--timeout=5", "del-port", "th-policy", "unexpected")
        for port, device in enumerate(("pol-st1", "pol-edge1"), 1):
            cmd.assert_any_call("ovs-vsctl", "--timeout=5", "--may-exist", "add-port",
                                "th-policy", device, "--", "set", "Interface", device,
                                f"ofport_request={port}")
        cmd.assert_any_call("nft", "delete", "table", "bridge", "th_policy")
        cmd.assert_any_call("ovs-ofctl", "-O", "OpenFlow13", "--bundle", "replace-flows",
                            "th-policy", "-", data="\n".join(policy.flows(intent)) + "\n")

    def test_nft_first_install_does_not_delete_missing_table(self):
        def fake_cmd(*args, **kwargs):
            missing = args[:3] == ("nft", "list", "table")
            return SimpleNamespace(returncode=1 if missing else 0)

        with patch.object(policy, "backend", return_value=None), \
             patch.object(policy, "js", return_value=[]), \
             patch.object(policy, "ip") as ip, \
             patch.object(policy, "cmd", side_effect=fake_cmd) as cmd:
            policy.install(self.intent)

        ip.assert_any_call(None, "link", "add", "th-policy", "type", "bridge")
        cmd.assert_any_call("nft", "-f", "-", data=policy.nft_rules(self.intent))
