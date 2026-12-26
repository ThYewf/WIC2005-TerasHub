# Architecture and addressing

```mermaid
flowchart TB
  subgraph Underlay
    e1["th-edge1 · 10.40.0.11 / fd00:3540::11"]
    c1["th-core1 · .21 / ::21 · PRIMARY"]
    c2["th-core2 · .22 / ::22 · BACKUP"]
    e2["th-edge2 · .12 / ::12"]
    e1 ---|"l1: 10.40.20.0/30 · IPv6 :20:1::/64"| c1
    c1 ---|"l2: 10.40.20.4/30 · IPv6 :20:2::/64"| e2
    e1 ---|"l3: 10.40.20.8/30 · IPv6 :20:3::/64"| c2
    c2 ---|"l4: 10.40.20.12/30 · IPv6 :20:4::/64"| e2
  end
  st1[th-st1] --- p["th-policy: Linux bridge/nft OR OVS/OpenFlow 1.3"]
  p ---|pol-edge1 / ac-startup| e1
  rs1[th-rs1] --- e1
  iot1[th-iot1] --- e1
  e2 --- st2[th-st2]
  e2 --- rs2[th-rs2]
  e2 --- iot2[th-iot2]
  api["Local authenticated API · 127.0.0.1:8040"] -.-> e1
  api -.-> e2
```

Every tenant has its own bridge and VXLAN device at each edge. Diagram edges to tenant namespaces are logical access attachments, not routed tenant interfaces. Three parallel IPv4 VXLAN tunnels share stable edge loopbacks and carry dual-stack inner Ethernet frames. All resources are inside one dedicated container; management does not use the host network.

| Router | IPv4 loopback | IPv6 loopback |
|---|---|---|
| edge1 | 10.40.0.11/32 | fd00:3540::11/128 |
| edge2 | 10.40.0.12/32 | fd00:3540::12/128 |
| core1 | 10.40.0.21/32 | fd00:3540::21/128 |
| core2 | 10.40.0.22/32 | fd00:3540::22/128 |

| Link/interface | Endpoint A | Endpoint B | IPv6 prefix; A ::1, B ::2 |
|---|---|---|---|
| l1 | edge1 10.40.20.1/30 | core1 10.40.20.2/30 | fd00:3540:20:1::/64 |
| l2 | core1 10.40.20.5/30 | edge2 10.40.20.6/30 | fd00:3540:20:2::/64 |
| l3 | edge1 10.40.20.9/30 | core2 10.40.20.10/30 | fd00:3540:20:3::/64 |
| l4 | core2 10.40.20.13/30 | edge2 10.40.20.14/30 | fd00:3540:20:4::/64 |

| Tenant | VNI | Endpoint floor1 | Endpoint floor2 | IPv6 endpoint suffixes |
|---|---|---|---|---|
| startup | 40100 | st1 10.40.100.11/24 | st2 10.40.100.12/24 | fd00:3540:100::{11,12}/64 |
| research | 40200 | rs1 10.40.100.11/24 | rs2 10.40.100.12/24 | fd00:3540:100::{11,12}/64 |
| building | 40300 | iot1 10.40.200.11/24 | iot2 10.40.200.12/24 | fd00:3540:200::{11,12}/64 |

Probe pairs: primary 10.40.0.31/32 (edge1) →10.40.0.32/32 (edge2), pinned through core1; backup .41→.42 pinned through core2. Each core has the corresponding return route. These probes do not follow the selected VTEP route. The active path selects both IPv4 and IPv6 edge loopback routes; the overlays use IPv4 UDP 4789 transport in both cases.

MTU: underlay1500, tenant1450. Encapsulation adds outer IPv4 20 + UDP8 + VXLAN8 + inner Ethernet14 =50 bytes relative to the inner IP packet. Outer Ethernet adds its own frame header beyond the IP MTU. No VLAN tag is inserted. IPv4 echo data1422 and IPv6 echo data1402 fit; one more byte with do-not-fragment is rejected. Actual captures verify the outer length and VNI.

Root access wiring: `th-st1/eth0` ↔ `pol-st1` ↔ `th-policy` ↔ `pol-edge1` ↔ `th-edge1/ac-startup` ↔ `br-startup`. Other endpoints connect directly to their edge's tenant bridge. Underlay routes include remote loopbacks and transit subnets. Tenant hosts have only their connected subnet routes and no default gateway.


## Interrupted controller writes

Each edge route change is still sequential. The existing writer lock serializes updates. Before a live path change, the controller saves a local operation journal containing previous and target intent, paths and overrides. It updates the record during application and verification and marks it committed only after saving accepted state and override.

An unfinished record gates normal management writes. The reconciler looks up each remote edge loopback independently for IPv4 and IPv6, then probes Core1 and Core2 using the existing pinned IPv4 pairs. It finishes a healthy target, restores a healthy previous path if the target is unavailable, or holds if neither passes. Verified completion also requires bidirectional inner IPv4/IPv6 traffic and allowed TCP connectivity. [Recovery design and limits](adr/08-interrupted-controller-recovery.md)
