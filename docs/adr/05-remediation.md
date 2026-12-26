# C5: Pinned probes and one bounded failover

Decision recorded during implementation, 14 December 2026.

Options: probing only the active VTEP route, or separate source/destination loopbacks whose forward and return routes are pinned through each core. Choose pinned pairs so a healthy active path cannot conceal a failed backup. Display path reachability/RTT and tenant dual-stack reachability.

Three consecutive failed primary probes, healthy backup, 60-second cooldown and one attempt per incident gate the automatic API pipeline change. Persist the attempt before mutation. A verified switch creates an operational backup override; synchronization respects it. Only an operator restores primary and resets the incident, retaining cooldown history. No automatic failback.

Cost: software probes share the same VM and do not prove an independent physical failure domain. Nominal two-second scheduling includes probe execution time. Failed verification consumes the attempt and needs operator investigation. Evidence must include live failure timing and deterministic state-machine boundary tests.
