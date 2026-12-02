# Modules — contracts and acceptance

С 2026-10-31 приоритеты определяет ENGINEERING_METHOD.md; первый модуль и критерии — M01_SINGLE_LINK.md. Таблица ниже сохраняет плановую декомпозицию, не утверждает точные интерфейсы. Наличие free_space.py не означает реализации M01. Приёмка требует отдельных свидетельств инженерной готовности, независимой проверки 02 и понимания пользователя.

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
