#!/usr/bin/env bash

set -Eeuo pipefail

trap 'echo "FAIL: preflight stopped at line $LINENO"' ERR

echo "========================================"
echo " TERAS HUB ENVIRONMENT PREFLIGHT v0.1"
echo "========================================"

echo "Kernel: $(uname -r)"
echo "Architecture: $(uname -m)"
echo "Python: $(python --version)"

cleanup() {
    ovs-vsctl --timeout=5 --if-exists \
        del-br thp-ovs 2>/dev/null || true

    nft delete table bridge thp_test \
        2>/dev/null || true

    ip link del thp-vx 2>/dev/null || true
    ip link del thp-br 2>/dev/null || true
    ip link del thp-v1 2>/dev/null || true
    ip netns del thp-ns 2>/dev/null || true

    if [ -n "${TMP_DIR:-}" ]; then
        rm -rf "$TMP_DIR"
    fi
}

trap cleanup EXIT

echo "[1/12] Required commands"

for cmd in python mn ovs-vsctl ovs-ofctl \
    ip bridge nft yanglint pyang pytest \
    tcpdump iperf3 curl jq
do
    command -v "$cmd" >/dev/null
done

echo "PASS: Required commands"

echo "[2/12] Python dependencies"

python - <<'PY'
import fastapi
import uvicorn
import yaml
import requests
import pytest
import httpx
import mininet
PY

echo "PASS: Python dependencies"

echo "[3/12] Network namespaces"

ip netns add thp-ns
ip -n thp-ns link set lo up

echo "PASS: Network namespaces"

echo "[4/12] Veth and IPv4 connectivity"

ip link add thp-v1 type veth peer name thp-v2
ip link set thp-v2 netns thp-ns

ip addr add 192.0.2.1/30 dev thp-v1
ip -n thp-ns addr add 192.0.2.2/30 dev thp-v2

ip link set thp-v1 up
ip -n thp-ns link set thp-v2 up

ping -c 2 -W 2 -I thp-v1 192.0.2.2

echo "PASS: Veth and IPv4 connectivity"

echo "[5/12] IPv6 connectivity"

ip -6 addr add fd00:3540:ffff::1/64 \
    dev thp-v1 nodad

ip -n thp-ns -6 addr add \
    fd00:3540:ffff::2/64 \
    dev thp-v2 nodad

ping -6 -c 2 -W 2 -I thp-v1 \
    fd00:3540:ffff::2

echo "PASS: IPv6 connectivity"

echo "[6/12] Linux bridge"

ip link add thp-br type bridge
ip link set thp-br up

echo "PASS: Linux bridge creation"

echo "[7/12] VXLAN"

ip link add thp-vx type vxlan \
    id 40100 dstport 4789

ip link set thp-vx up

echo "PASS: VXLAN interface creation"

echo "[8/12] Open vSwitch services"

ovs-vsctl --timeout=5 show
pgrep -x ovs-vswitchd >/dev/null

echo "PASS: OVS services"

echo "[9/12] OpenFlow 1.3"

ovs-vsctl --timeout=5 add-br thp-ovs

ovs-vsctl --timeout=5 set bridge thp-ovs \
    protocols=OpenFlow13 datapath_type=system

timeout 10s ovs-ofctl -O OpenFlow13 \
    add-flow thp-ovs \
    "priority=0,actions=drop"

timeout 10s ovs-ofctl -O OpenFlow13 \
    dump-flows thp-ovs | grep "actions=drop"

ovs-vsctl --timeout=5 del-br thp-ovs

echo "PASS: OpenFlow 1.3"

echo "[10/12] nftables bridge rules"

nft add table bridge thp_test

nft 'add chain bridge thp_test forward {
    type filter hook forward priority 0;
    policy accept;
}'

nft add rule bridge thp_test forward \
    ether type ip counter accept

nft list table bridge thp_test

echo "PASS: nftables bridge rules"

echo "[11/12] YANG validation"

TMP_DIR=$(mktemp -d)

cat > "$TMP_DIR/preflight.yang" <<'YANG'
module preflight {
    yang-version 1.1;
    namespace "urn:terashub:preflight";
    prefix pf;

    container test {
        leaf vni {
            type uint32 {
                range "1..16777215";
            }
            mandatory true;
        }
    }
}
YANG

printf '%s\n' \
    '{"preflight:test":{"vni":40100}}' \
    > "$TMP_DIR/valid.json"

printf '%s\n' \
    '{"preflight:test":{"vni":0}}' \
    > "$TMP_DIR/invalid.json"

pyang "$TMP_DIR/preflight.yang"

yanglint "$TMP_DIR/preflight.yang" \
    "$TMP_DIR/valid.json"

if yanglint "$TMP_DIR/preflight.yang" \
    "$TMP_DIR/invalid.json" \
    >/dev/null 2>&1
then
    echo "FAIL: Invalid YANG instance accepted"
    exit 1
fi

echo "PASS: Valid accepted, invalid rejected"

echo "[12/12] Mininet connectivity"

RESULT=$(timeout 60s mn \
    --topo single,2 \
    --mac \
    --switch ovsbr \
    --controller none \
    --test pingall 2>&1)

echo "$RESULT"

grep -F "0% dropped (2/2 received)" \
    <<< "$RESULT"

echo "PASS: Mininet connectivity"

echo "========================================"
echo " RESULT: 12/12 CHECKS PASSED"
echo "========================================"
