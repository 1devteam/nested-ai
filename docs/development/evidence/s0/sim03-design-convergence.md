# SIM-03 — Scheduler design convergence

Source subject bd0943c5eefc2baafbdcfa93f9ec358da3ee2e6c; parent SIM-02 qualification 017f99f0f227114023d76e59eed72a97d99c1cf7. Three pre-build reviews; 30 distinct scenarios x 3 designs = 90 executed model evaluations. Source anchors: backend/core/scheduler/scheduler_service.py (609 lines), backend/api/routes/scheduler.py, ScheduledJob in backend/database/models.py, migration b2c3d4e5f6a7, tests/test_phase2_scheduled_agent.py. Default-branch search results for ScheduledJob, last_run_status, trigger_now, scheduler.job.completed/triggered identify bounded consumers, not exhaustive pinned reverse closure. Existing tests primarily trigger validation, serialization and event swallowing; no concurrency claim proof. Earlier T05 actual synthetic scheduler failure evidence preserved.

- A: 4/30; failed P01, P02, P03, P04, P05, P06, P07, P08, P09, P10, P11, P12, P13, P16, P18, P19, P20, P21, P22, P23, P24, P25, P26, P28, P29, P30
- B: 15/30; failed P08, P09, P10, P11, P12, P13, P18, P19, P20, P23, P26, P27, P28, P29, P30
- C: 30/30; failed none

| Scenario | A | B | C |
|---|---|---|---|
| P01 Stable durable command before accepted response | FAIL | PASS | PASS |
| P02 Duplicate scheduled occurrence returns same command | FAIL | PASS | PASS |
| P03 Distinct scheduled occurrences create distinct commands | FAIL | PASS | PASS |
| P04 Manual retry is idempotent | FAIL | PASS | PASS |
| P05 Manual and scheduled occurrences cannot collide | FAIL | PASS | PASS |
| P06 Same occurrence changed payload conflicts | FAIL | PASS | PASS |
| P07 Tenant namespaces independent | FAIL | PASS | PASS |
| P08 Unqualified principal denied | FAIL | FAIL | PASS |
| P09 Cross-tenant agent denied | FAIL | FAIL | PASS |
| P10 Scheduled creator impersonation denied | FAIL | FAIL | PASS |
| P11 Paid execution excluded | FAIL | FAIL | PASS |
| P12 Stale configuration revision denied | FAIL | FAIL | PASS |
| P13 Missing occurrence identity denied | FAIL | FAIL | PASS |
| P14 Paused schedule cannot admit new fire | PASS | PASS | PASS |
| P15 Max admitted runs enforced | PASS | PASS | PASS |
| P16 Duplicate does not consume second run | FAIL | PASS | PASS |
| P17 Database down leaves no accepted work | PASS | PASS | PASS |
| P18 Command write failure rolls back fire and cap | FAIL | FAIL | PASS |
| P19 Event failure rolls back command and fire | FAIL | FAIL | PASS |
| P20 Interruption between writes leaves no partial admission | FAIL | FAIL | PASS |
| P21 Lost acknowledgement recovers same committed command | FAIL | PASS | PASS |
| P22 Raw REJECTED cannot declare success | FAIL | PASS | PASS |
| P23 Raw SUCCESS cannot replace durable acceptance | FAIL | FAIL | PASS |
| P24 Authoritative accepted success projects success | FAIL | PASS | PASS |
| P25 Unknown result retains explicit reconciliation state | FAIL | PASS | PASS |
| P26 Stale event cannot overwrite latest version | FAIL | FAIL | PASS |
| P27 Older fire completion cannot replace latest fire projection | PASS | FAIL | PASS |
| P28 Schedule deletion preserves admitted fire evidence | FAIL | FAIL | PASS |
| P29 Bounded catchup preserves explicit omitted occurrences | FAIL | FAIL | PASS |
| P30 Terminal projection cannot regress | FAIL | FAIL | PASS |

Candidate C preserves shared command ownership and adds schedule/occurrence entities in simulations/shared/SIM-03-extension.json. No change to prior schema or evidence. Explicitly provisional design: counts admitted fires, not attempts or successful results; schedule pause/delete affects new admission only; readback and cap edge cases must be challenged. Raw executor result is not terminal evidence. Latest fire projection by admission sequence, not completion arrival. Independent reproduction pending.

## Residuals
- Hypothetical models, not actual scheduler or database execution
- Sequential operations model contention but do not prove locking
- Occurrence slot and manual request identity supplied as trusted fixture; canonical UTC and schedule generation not proved
- Candidate lookup occurs after active/cap checks; lost acknowledgement at cap or after pause may fail readback
- Authorization uses synthetic booleans and actor strings; payload digest and actual policy binding unproved
- Catch-up policy provisional, no actual APScheduler restart or cron/DST evaluation
- Projection accepts synthetic authoritative snapshots; receipt binding and actual outbox delivery unproved
- No paid effects; complete transition lifecycle inherited open

E0 open; no application modifications or merges. Next: challenge exact original candidate, including readback after cap/pause/delete, schedule identity normalization, immutable configuration revisions, authorization expiry and projection provenance, then mock and disposable PostgreSQL qualification.
