# C1: YANG plus semantic validation

Decision recorded during implementation, 14 December 2026.

Options were JSON Schema alone or a YANG 1.1 model plus semantic Python checks. Choose YANG, as explicitly required by the official brief. YAML is converted to a module-qualified RFC7951 JSON container and validated by yanglint; pyang validates the actual schema. Python additionally checks allocated blocks, usable addresses, diamond consistency and per-tenant conflicts while permitting addresses shared between tenants. Duplicate YAML keys are errors.

Bad intent must be rejected before discovery or mutation. Tests will exercise individual failure rules and compare kernel state across rejected API requests. Unknown fields and references are rejected by YANG, not silently ignored.

Cost: two validation layers must evolve together. The baseline deliberately supports three named tenants and a four-router diamond; new topology shapes require schema and semantic updates plus new tests. A general schema-driven network controller would cost more than this project needs.
