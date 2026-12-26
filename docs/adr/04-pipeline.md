# C4: A local API and explicit reconciliation

Decision recorded during implementation, 14 December 2026.

Options: an SSH command runner, a NETCONF/RESTCONF server, or a small authenticated FastAPI service. Choose FastAPI because the brief requires API-mediated changes, not a specific management protocol. The model is still genuinely validated by YANG tooling. The CLI validates, requests a read-only plan, applies through localhost HTTP and receives live verification. A file lock serializes writers, including monitoring and deliberate project faults.

The reconciler computes expected addresses, attachments, MTUs and routes from intent, reads kernel JSON and OVS rules, and repairs supported drift. Effective routes respect a persisted operational override. It verifies state and tenant traffic before recording acceptance. Partial changes are audited as failures; no pretend rollback. Topology, VNI, addressing and MTU intent changes require an explicit rebuild. Missing namespace/link resources also require a rebuild.

Cost: cached normalized rule fingerprints detect rule drift, while desired rule generation lives in Python. The controller is single-host and synchronous; there is no transactional kernel rollback. Reconsider candidate configuration and a richer protocol for larger deployments.
