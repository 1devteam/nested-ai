# SIM-02 — State design convergence

Source subject bd0943c5eefc2baafbdcfa93f9ec358da3ee2e6c; inherited SIM-01 scoped qualification cffb0c28. Three pre-build reviews, 30 distinct scenarios, 90 model executions. Candidate A normalized mutable status; B guarded FSM with immediate cancellation; C evidence-gated transitions and orthogonal cancellation. No actual app or SQL behavior inferred.

- A: 5/30; failed P02, P03, P04, P05, P07, P08, P09, P10, P12, P13, P14, P15, P16, P17, P18, P19, P20, P22, P24, P25, P26, P27, P28, P29, P30
- B: 13/30; failed P03, P04, P05, P10, P12, P13, P15, P18, P20, P23, P24, P25, P26, P27, P28, P29, P30
- C: 30/30; failed none

## Matrix
| Scenario | A | B | C |
|---|---|---|---|
| P01 Queued command is claimed before executing | PASS | PASS | PASS |
| P02 Start without claim denied | FAIL | PASS | PASS |
| P03 Direct API status write denied | FAIL | FAIL | PASS |
| P04 Saga cannot declare cancellation directly | FAIL | FAIL | PASS |
| P05 Observer cannot mutate | FAIL | FAIL | PASS |
| P06 Cross-tenant cancellation denied | PASS | PASS | PASS |
| P07 Wrong worker cannot finish | FAIL | PASS | PASS |
| P08 Expired worker cannot finish | FAIL | PASS | PASS |
| P09 Stale generation cannot finish after recovery | FAIL | PASS | PASS |
| P10 Optimistic version conflict rejected | FAIL | FAIL | PASS |
| P11 Definitive success with artifact | PASS | PASS | PASS |
| P12 Missing artifact cannot establish success | FAIL | FAIL | PASS |
| P13 Unknown outcome not converted to failure | FAIL | FAIL | PASS |
| P14 Terminal state cannot be overwritten | FAIL | PASS | PASS |
| P15 Duplicate terminal receipt is idempotent | FAIL | FAIL | PASS |
| P16 Conflicting terminal receipt denied | FAIL | PASS | PASS |
| P17 Queued cancellation prevents future claim | FAIL | PASS | PASS |
| P18 Running cancellation is a request, not termination | FAIL | FAIL | PASS |
| P19 Cancellation blocks new effects | FAIL | PASS | PASS |
| P20 Cancellation while effect unresolved cannot stop definitively | FAIL | FAIL | PASS |
| P21 Confirmed stop without unknown effect cancels | PASS | PASS | PASS |
| P22 Cancellation after terminal success rejected | FAIL | PASS | PASS |
| P23 Completion racing cancellation preserves definitive success | PASS | FAIL | PASS |
| P24 Unknown effect survives lease loss | FAIL | FAIL | PASS |
| P25 Unverified reconciliation rejected | FAIL | FAIL | PASS |
| P26 Completed effect not reissued after safe reclaim | FAIL | FAIL | PASS |
| P27 Terminal event failure rolls back state | FAIL | FAIL | PASS |
| P28 Cancellation event failure leaves no cancellation | FAIL | FAIL | PASS |
| P29 Phase updates do not create competing lifecycle state | FAIL | FAIL | PASS |
| P30 Terminal archive retains identity and evidence | FAIL | FAIL | PASS |

## Shared schema
simulations/shared/schema-v1.json defines entity identity, owner, fields, receipt envelope and phases. SIM-01's qualified mechanisms are inherited; running split is candidate refinement, not modification of earlier proof. New simulation builds should use this envelope. Existing historical receipts retained. No application schema migration.

## Residuals
- Hypothetical candidates; not literal source execution
- No SQL transaction or provider effect execution
- Artifact truth, actor authentication and receipt provenance are assumed
- Completion racing cancellation needs exact evidence ordering, including proof no new effects after cancellation
- Reconciliation and cancellation after lease expiry need adversarial challenge; no claim of physical worker stopping
- Legacy state and projection migration unverified

Source anchors: missions.py complete; domain/mission.py; mission_executor.py; saga_orchestrator.py:463–521; performance.py:88–90,278; frontend/src/services/api.ts, MissionDetailPage.tsx, types/index.ts. Model C is a candidate, not qualified. Challenge exact transition/receipt and cancellation ordering, lease expiry, cancellation after committed effect, replay, permission and transaction coherence before acceptance. E0 open.
