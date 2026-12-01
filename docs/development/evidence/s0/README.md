# S0 evidence checkpoint

Evidence-only candidate against d00604ed474b545318f49e516ff1ab9d8f65230a. PR13 development specification is proposed, PR12 repair candidate is not baseline. No production changes, no CI gate suppression, no paid actions.

## Known evidence
Main CI [44948286976](https://github.com/1devteam/nested-ai/actions/runs/44948286976): 543 unit tests passed of 912 collected, 55 integration selected, 8 passed and 1 failed before timeout, 46 not completed; type parser stops at prometheus_metrics.py:138; five Bandit findings; dependency scan and Docker skipped. Candidate [46592203205](https://github.com/1devteam/nested-ai/actions/runs/46592203205): 672 mypy errors in 60 files, 105 vulnerabilities across 23 packages, 4 integration failures, 50 pass and 2 skips, NATS cleanup errors. Unit/lint/Bandit pass; not release-ready. ci-diagnostics.json records actual visible node IDs and diagnostics; stage assignments preliminary. [Dependency audit](https://github.com/1devteam/nested-ai/actions/runs/46592203205/artifacts/15459906427).

## Source-confirmed boundaries
Recovery ref: 10b80b695cbe9189f763870b7cc9ad81d103051e. Archive ref: cd07968d3061e02147caba1ece40b4203f1acd51. VERSION 6.6.0. Existing CI test job provisions no DB/Redis/NATS; unit-only JSON summary is not integration truth; requirements has open ranges. session.py maps default local PostgreSQL URL to SQLite; conftest creates application lifespan per synchronous test client. Production Dockerfile runs migrations then four uvicorn workers; staging has no standalone worker; production declares two backend replicas and publishes internal service ports. Actual deployment exposure remains unknown. Alembic env imports models with Base.metadata; verify all ORM metadata. These are source findings, not live proof.

## Fresh evidence
The workflow checks out exact unchanged main, reconstructs twice with canonical merged bb4c7c805109ba43e623ef88680e307d5f6498fb and separately unmerged d0e69bea4aafbd29454387de0711ae4da4238edd, records receipts and deterministic artifact hashes. A disposable PG15 job records resolver freeze, collection, migration, schema-only restore and bounded health check with no real provider keys. Synthetic superuser and schema restore are not least-privilege or production data recovery proof. Full browser/canonical reconciliation remains pending. No existing checks changed.

## Gate status
- S0.1 PARTIAL: source refs and prior CI verified; fresh resolver/collection and actual deployment inventory pending.
- S0.2 PARTIAL: prior atlas/browser pack exist; new canonical packs and reconciliation pending.
- S0.3 PARTIAL: measured diagnostics retained; individual vulnerability reachability and contract ownership pending. PR12 changes remain candidates, not approved.
- S0.4 BLOCKED for actual environment: disposable schema proof is not production data backup/restore. Need actual deployment inventory and approved isolated target.

E0 OPEN. D01–D03 pending. S1 not started. Inspect diagnostic artifacts and address only S0 prerequisites and critical exposure. No restructuring.
