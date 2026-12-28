"""Offline C3 checks for the generated ACLs, without modifying the lab network."""
import unittest

from terashub.policy import flows, nft_rules


class TestPolicyGeneration(unittest.TestCase):
    def setUp(self):
        self.policy = {
            "permit_tcp": [80, 5201],
            "deny_tcp": [8080],
            "allow_icmp": True,
        }

    def test_nft_tcp_rules_in_both_directions_and_families(self):
        rules = nft_rules(self.policy).splitlines()
        tcp_rules = {rule for rule in rules if " tcp " in rule}
        expected = set()
        for family in ("ip", "ip6"):
            for port in (80, 5201):
                expected.add(
                    f'ether type {family} iifname "pol-st1" tcp dport {port} counter accept'
                )
                expected.add(
                    f'ether type {family} iifname "pol-edge1" tcp sport {port} '
                    "tcp flags & (ack | rst) != 0 counter accept"
                )
        self.assertEqual(tcp_rules, expected)
        self.assertIn('iifname { "pol-st1", "pol-edge1" } jump acl', rules)
        self.assertEqual(rules[-3:], ["counter drop", "}", "}"])

    def test_openflow_tcp_rules_in_both_directions_and_families(self):
        rules = flows(self.policy)
        tcp_rules = {
            rule for rule in rules if ",tcp," in rule or ",tcp6," in rule
        }
        expected = set()
        for protocol in ("tcp", "tcp6"):
            for port in (80, 5201):
                expected.add(
                    f"priority=100,in_port=1,{protocol},tp_dst={port},actions=output:2"
                )
                for flag in ("+ack", "+rst"):
                    expected.add(
                        f"priority=100,in_port=2,{protocol},tp_src={port},"
                        f"tcp_flags={flag},actions=output:1"
                    )
        self.assertEqual(tcp_rules, expected)
        self.assertIn("priority=0,actions=drop", rules)

    def test_add_and_remove_permitted_port(self):
        # Check generation from different intents without applying either one.
        original_nft = nft_rules(self.policy)
        original_ovs = flows(self.policy)
        updated = {**self.policy, "permit_tcp": [80, 5201, 443]}
        new_nft = nft_rules(updated)
        new_ovs = flows(updated)

        self.assertEqual(len(set(new_nft.splitlines()) - set(original_nft.splitlines())), 4)
        self.assertEqual(len(set(new_ovs) - set(original_ovs)), 6)
        self.assertTrue(set(original_nft.splitlines()).issubset(new_nft.splitlines()))
        self.assertTrue(set(original_ovs).issubset(new_ovs))
        self.assertIn('ether type ip6 iifname "pol-st1" tcp dport 443 counter accept', new_nft)
        self.assertIn("priority=100,in_port=1,tcp6,tp_dst=443,actions=output:2", new_ovs)
        self.assertEqual(nft_rules(self.policy), original_nft)
        self.assertEqual(flows(self.policy), original_ovs)

    def test_neighbour_discovery_and_icmp_rules(self):
        nft = nft_rules(self.policy)
        ovs = flows(self.policy)
        self.assertIn("ether type arp counter accept", nft)
        for src, dst in ((1, 2), (2, 1)):
            self.assertIn(f"priority=100,in_port={src},arp,actions=output:{dst}", ovs)
            for kind in (0, 3, 8, 11, 12):
                self.assertIn(
                    f"priority=100,in_port={src},icmp,icmp_type={kind},actions=output:{dst}",
                    ovs,
                )
            for kind in (1, 2, 3, 4, 128, 129, 133, 134, 135, 136):
                self.assertIn(
                    f"priority=100,in_port={src},icmp6,icmp_type={kind},actions=output:{dst}",
                    ovs,
                )
        self.assertIn("icmp type { 0, 3, 8, 11, 12 } counter accept", nft)
        self.assertIn("icmpv6 type { 1, 2, 3, 4, 128, 129, 133, 134, 135, 136 } counter accept", nft)
