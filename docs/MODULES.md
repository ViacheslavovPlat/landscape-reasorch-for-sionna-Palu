# Modules — contracts and acceptance

Все перечисленные модули — **запланированы, не реализованы**.

| Module | Planned input | Planned output | Acceptance (future) |
|---|---|---|---|
| core | scenario definition | execution context | CLI/API contract, validations, tests |
| propagation | geometry, antenna, RF parameters | per-link radio metrics | validated Sionna RT baseline, unit checks |
| coverage | backhaul/access radio metrics, thresholds | coverage/availability map | distinct link checks, reference cases |
| constraints | UAV parameters, pose/trajectory | feasible/infeasible constraints | unit tests with boundary cases |
| io | scenario/results data | validated serialization | schema/version round-trip tests |
| visualization | traceable results | 3D presentation | provenance and numerical consistency |

Network availability requires assumptions beyond propagation; make these explicit before implementing. No test passing in an empty scaffold proves scientific validity.
