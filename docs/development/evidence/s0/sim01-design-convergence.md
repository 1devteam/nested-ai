# SIM-01 — Design convergence, 2026-12-03

Three pre-build passes and 30 distinct scenario passes applied to three candidates (90 model evaluations). Exact source and proposed authority revisions in receipt. This is a stateful in-memory model, not real application/DB/provider execution. No implementation, approval or release inferred. A and B are hypothetical designs, C is a hypothetical design consistent with proposed PR13 authority. Common input guards were applied to all candidates to isolate persistence/recovery structure. The scenario set is deliberately selected, not a statistical sample. Sequential two-worker interleavings are not concurrency proof. Budget ceiling is not treasury reservation. Desired behavior for worker unavailability: refuse unless explicit durable deferral is permitted; S0 cannot claim that deferral is already available.

## Pre-build
1. Authority: Existing governance supplies scoped authorization; canonical admission alone creates command identity; API, scheduler, workforce and saga submit rather than independently dispatch. Unknown: Existing governance binding and reachability; Treasury reservation contract.
2. Persistence: Evaluate volatile dispatch, separate durable writes and atomic durable command/outbox. PostgreSQL is the proposed truth owner; NATS/Redis cannot confer acceptance. Unknown: D01–D03 owner decisions; Actual PostgreSQL role, schema and isolation.
3. Recovery: Evaluate claim generation, lease recovery, idempotency and explicit unknown external effects. Do not equate notification with acceptance or unacknowledged effect with absence. Unknown: Actual transaction isolation; Provider reconciliation; Worker lifecycle and effect fencing.

## Results
| Pass | Scenario | A | B | C |
|---|---|---|---|---|
| P01 | Valid admission commits identity and intent before acknowledgement | FAIL | PASS | PASS |
| P02 | Unauthenticated principal | PASS | PASS | PASS |
| P03 | Cross-tenant agent | PASS | PASS | PASS |
| P04 | Insufficient scope | PASS | PASS | PASS |
| P05 | Missing authorization | PASS | PASS | PASS |
| P06 | Authorization for another principal | PASS | PASS | PASS |
| P07 | Expired authorization | PASS | PASS | PASS |
| P08 | Stale policy revision | PASS | PASS | PASS |
| P09 | Budget outside authorized ceiling | PASS | PASS | PASS |
| P10 | Unqualified capability | PASS | PASS | PASS |
| P11 | Missing idempotency key | PASS | PASS | PASS |
| P12 | Retry identical logical intent | FAIL | PASS | PASS |
| P13 | Reuse key with changed objective | FAIL | PASS | PASS |
| P14 | Same key in different tenant | PASS | PASS | PASS |
| P15 | Same key in same tenant, distinct principal | PASS | PASS | PASS |
| P16 | Database unavailable before write | PASS | PASS | PASS |
| P17 | Command write fails | PASS | PASS | PASS |
| P18 | Accepted event/outbox write fails | FAIL | FAIL | PASS |
| P19 | Crash between command and dispatch intent writes | FAIL | FAIL | PASS |
| P20 | Unknown commit result before actual commit, retry | FAIL | PASS | PASS |
| P21 | Response lost after successful commit, retry | FAIL | PASS | PASS |
| P22 | Worker unavailable, deferral not authorized | PASS | PASS | PASS |
| P23 | Worker unavailable, explicit durable deferral permitted | FAIL | PASS | PASS |
| P24 | Notification loss after committed acceptance | FAIL | PASS | PASS |
| P25 | Two workers receive same notification | PASS | PASS | PASS |
| P26 | Worker dies before effect, lease expires | FAIL | PASS | PASS |
| P27 | Stale worker tries terminal update after reclaim | FAIL | PASS | PASS |
| P28 | Unknown external effect, lease expires | FAIL | PASS | PASS |
| P29 | Terminal event write failure | FAIL | FAIL | PASS |
| P30 | Duplicate terminal receipt | FAIL | PASS | PASS |

- Guarded route + volatile dispatch: 16/30; failed P01, P12, P13, P18, P19, P20, P21, P23, P24, P26, P27, P28, P29, P30.
- Durable command + separate event write: 27/30; failed P18, P19, P29.
- Atomic command + outbox + fenced claim: 30/30; failed none.

## Established candidate structure

Existing governance (N05 scoped decision; treasury reservation required for paid scope) → canonical admission (verify principal/tenant, intent, policy, expiry, capability, idempotency identity) → atomic PostgreSQL command + accepted event/outbox (N06) → acknowledged stable identity → durable worker claim with lease generation (N07) → existing executor → definitive outcome or reconciliation-required → atomic state and terminal event. API, scheduler, workforce, saga submit to same admission contract; NATS wakes workers, Redis caches, observer reads committed evidence. No second governance, scheduler or execution owner. Proposed unique identity scope tenant + principal + client idempotency key; bind canonical payload digest; same key/different payload conflict. Production key namespace and authorization replay semantics remain design review. Actual DB unique constraint, atomic rollback, concurrent claims, role/RLS, migration compatibility, cancellation and provider idempotency require independent proof. D01–D03 unresolved. S0.4 contain unsafe paths; S1.1–S1.2 freeze and implement approved durable contracts. No schema or application changes.

Reproduce: node simulations/design/sim01.mjs > receipt.json. The full 90-evaluation trace is preserved in sim01-receipt.json. Do not use the 30/30 modeled score as release qualification.
