# S0 evidence checkpoint

S0 remains OPEN. Exact subject: d00604ed474b545318f49e516ff1ab9d8f65230a. PR13 specification proposed; PR12 is a repair candidate, not the baseline. This branch is evidence-only: no application changes, no live credentials, no production or financial actions, no inherited CI suppression.

## Historical diagnostic evidence

Main CI [44948286976](https://github.com/1devteam/nested-ai/actions/runs/44948286976): 543 unit tests passed of 912 collected; 55 integration selected, 8 passed and 1 failed before timeout, 46 not completed; type parser stops at prometheus_metrics.py:138; five Bandit findings; dependency scan and Docker skipped. Candidate [46592203205](https://github.com/1devteam/nested-ai/actions/runs/46592203205): 672 mypy diagnostics in 60 files, 105 reported vulnerability rows across 23 packages, 4 integration failures, 50 passes and 2 skips; NATS cleanup errors. Unit/lint/Bandit passed. Not release-ready. ci-diagnostics.json retains visible test IDs and diagnostic rows. Candidate stage routing remains provisional.

## Fresh isolated proof — run 46619403906

[Run](https://github.com/1devteam/nested-ai/actions/runs/46619403906) — all three jobs successful.
- Recovery and archive refs verified: 10b80b695cbe9189f763870b7cc9ad81d103051e and cd07968d3061e02147caba1ece40b4203f1acd51. Main unchanged.
- PostgreSQL 15.20; Alembic head d4e5f6a7b8c9; 26 tables. Schema-only dump/restore diff empty. Synthetic baseline role was superuser with BYPASSRLS; none of 26 tables had RLS enabled in this disposable database. This is not a least-privilege or production restore proof.
- 192 resolved package entries, pip check passed, 912 tests collected. One actual TestClient health check passed in 2.57 s with disposable PG/Redis/NATS; no complete integration run or paid capability proof. Artifact 15472855697.
- Merged canonical bb4c7c805109ba43e623ef88680e307d5f6498fb: 1833 nodes, 3476 edges, 223 declarations and 3 composed routes. Artifact 15471932555.
- Unmerged canonical candidate d0e69bea4aafbd29454387de0711ae4da4238edd: 2053 nodes, 3696 edges, 223 declarations and 223 composed routes. Artifact 15472102122.
- Independent archive verification confirmed both sets of emitted artifact SHA256 hashes across repeated runs, no duplicate IDs or dangling edges, all 223 candidate composed routes matched source-derived method, path, file and decorator line (including one WebSocket). Source archive was checked against the Git blob manifest: 366/372 matched; six differences/absences were README, docs and CI only; backend source matched exactly. Both canonical maps resolve 41/51 distinct curated capability anchors, 577 unresolved import references. Instrument integrity is not full semantic completeness or runtime behavior. Browser parity remains unproven.
- Ten source-only capability anchors: AIAssetRegistry.register/get_dependencies/get_dependents; SnapshotStore.save_snapshot; DealClosingSaga.execute/_record_response/_close_deal/_record_revenue; MCPToolBridge.call_tool; AdaptiveLearningEngine.get_configuration. Direct source review required at relevant work packets; do not block on unrelated generic instrument enhancements.

## Risk triage

The original candidate audit artifact (15459906427) was reopened and compared to the fresh baseline freeze. All 23 flagged package versions match the fresh environment exactly. 105 scanner rows represent 68 distinct package/advisory-ID pairs; duplicates retained, not 105 independently established unique vulnerabilities. Fifteen baseline-only packages were absent from that audit. No fresh audit coverage or exploit reachability is claimed. Priority boundaries: FastAPI/Starlette/multipart request handling, jose/JWT authentication, LangChain/LangGraph/model and tool dependencies; development-tool findings separately reviewable. Do not equate direct imports with reachable vulnerability or absent direct imports with safety. Exact advisory rows, reported fix versions, direct backend import candidates, and version crosswalk are archived. Fresh dependency-only diagnostic checks the unchanged baseline with a separate scanner environment. No thresholds or skips altered.

## Source boundaries still relevant

Inherited test job provisions no DB/Redis/NATS and unit-only JSON summary cannot certify integration. requirements has open ranges. session.py can map default local PostgreSQL URL to SQLite; conftest creates application lifespan per synchronous client. Dockerfile.production runs migrations before four uvicorn workers; staging has no standalone worker; production declares two backend replicas and publishes internal service ports. Actual deployed exposure remains unknown. Alembic metadata includes only the explicitly registered model bases; verify full ownership before DDL.

## Stage disposition

- S0.1 PARTIAL: immutable source, recovery refs, fresh install/collection/manifest verified. Deployed environment and reproducible locked resolution still require review.
- S0.2 PARTIAL: canonical route reconciliation and repeat hashes verified; critical S1 dependencies must be bounded by direct review, reviewed overlay only if useful. No diversion into instrument development. Current browser pack parity unverified.
- S0.3 PARTIAL: measured failure inventory and advisory-version crosswalk preserved; fresh audit, individual exposure/ownership triage and PR12 disposition not complete. Critical exposed paths cannot be used until contained. No new release authorization.
- S0.4 PARTIAL: disposable PG migration, schema restore and health verified. Actual data backup/restore, least privilege, full startup readiness and service-loss behavior unverified.

E0 OPEN. D01–D03 remain owner decisions; S1 not started. Keep this evidence distinct from actual deployment and release status.

## Evidence archive

[Drive archive](https://drive.google.com/file/d/1i8hKbwbsXYojvgcHewL_bC8LpfF5-Npz/view) contains both original canonical packs, database/collection artifact, candidate audit, independent composition and capability crosswalks, dependency risk register and summary. GitHub artifacts have limited retention; preserve the archive. No runtime data or credentials included.

## 2026-12-01 — exact-baseline audit and contract risk triage

[Run 46620566173](https://github.com/1devteam/nested-ai/actions/runs/46620566173), artifact 15472532409: installed and audited 192 dependency entries at unchanged d00604ed; pip check passed, audit exit 1. 118 reported rows, 81 distinct package/advisory-ID pairs, 24 packages, four pairs without a scanner-reported fixed version. These are scanner findings, not 81 proven exploitable paths. [Security triage archive](https://drive.google.com/file/d/1tyJ9-mTVYwtpLKq7fbWnfSo8zsqILUWl/view) contains original audit, resolved dependency snapshot and per-advisory register including raw descriptions, aliases, fix versions, candidate boundary, source anchors, exposure uncertainty, owner role and next action. AST imports checked against Git blob hashes for all 146 backend Python files in the matching source archive. No direct import does not establish nonuse; installed transitive call graph and live config remain unverified. Prioritize compatible HTTP and authentication dependency sets before affected external use, then model/tool/provider dependencies as their contracts are aligned. Keep mandatory audit red until findings are resolved or handled by an explicitly approved policy; do not blanket-upgrade or suppress.

### Concrete source findings and disposition

- `backend/agents/tools/tool_registry.py:124`: PythonExecutorTool runs arbitrary Python in a normal child process without an OS isolation boundary, inheriting process privileges/environment. Its sandbox description is not established by source. Timeout is not isolation. Block this capability from qualification and any live/untrusted execution pending actual containment. PR12 does not fix this.
- `tool_registry.py:180,197,251,269`: shared-directory defaults and string-prefix path checks do not establish directory confinement. PR12 improves lexical/resolved path checks and empty-list semantics, but does not prove safe concurrent filesystem access, private tenant workspaces, permissions of existing directories or external MCP confinement. Block file tools for untrusted use until S1 scoped execution proof. No claim current deployment is contained.
- `tool_registry.py:349`: calculator uses eval. PR12 AST arithmetic evaluator and regression tests are a viable narrow candidate (including rejection of attribute access and unbounded exponents), but arbitrary NumPy support is intentionally removed; recheck all callers, arithmetic contract and edge cases before selective adoption. Not merged.
- `backend/integrations/mcp/server_registry.py`: built-in subprocess configs copy the whole environment; optional filesystem server uses shared temporary directory and invokes unpinned npx package. Do not start external MCP servers or supply real secrets to diagnostic runs. Review stdio child environment and permission scoping at S1 before tools are qualified.
- `backend/api/routes/auth.py` and `backend/middleware/auth/auth_middleware.py`: separate JWT dependencies; both restrict algorithm to configured value, default HS256, but actual live key and algorithm not verified. Route auth consults stored token, middleware constructs active User from claims without DB status/revocation lookup. Register accepts supplied tenant_id; get_current_user token lookup does not explicitly require access token type. Review complete authorization/tenant boundary at S1 (C01/N05, EX02), including registration membership, refresh token rejection at protected endpoints, revocation, role and user state. No exploit or live authorization proof asserted.
- `backend/agents/workflows/reasoning_graph.py` uses StateGraph; provider factory imports LangChain adapter libraries; no direct backend import of fastapi-users, PyJWT, or LangSmith in matched archive. This is triage, not permission to remove packages or deem them safe. Verify reverse dependencies and actual call sites.

### PR12 disposition (provisional, no merge)

Retain as evidence: metrics type-comment repair (reveals previously hidden diagnostics); HTTP 401 expectation adjustment (source contract, S1 auth slice); isolated pip-audit strategy (S0, already reproduced on unchanged baseline); bounded calculator candidate (S0/S1, requires consumer proof). Adapt/retest: NATS initial connect/cleanup (candidate log shows close failures despite mocked regression); file workspace and MCP defaults (not a sandbox, shared/global identity problem); direct bind default (deployment compatibility); workforce/revenue constructor wiring (S1/S5, actual readiness proof); dependency scanner/requirements changes (coherent lock and build policy). Retain original CI outcomes, all valid tests and historical PR. No wholesale merge.

### Next exact-baseline diagnostic

Run the unchanged API integration module against the same disposable migrated PG/Redis/NATS services, explicit timeout, independent JUnit and raw trace artifact. This distinguishes missing SQLite schema and unavailable NATS from contract assertion failures; all credentials synthetic and no mission/provider tests included. Failure remains failure. Do not update expectations to make the inherited suite green. No live infrastructure inspection is available from GitHub. E0 remains open: actual deployment inventory, explicit used-path containment, owner decisions, and final source-boundary review remain outstanding.

## 2026-12-03 — downstream contracts and synthetic fault reproduction

Trace records: [composition](https://github.com/1devteam/nested-ai/pull/14#issuecomment-7394932898), [T01–T09](https://github.com/1devteam/nested-ai/pull/14#issuecomment-7394992276). Subject remains d00604ed474b545318f49e516ff1ab9d8f65230a. Diagnostic commit 4fe418c84cc369b004421d8d2e132d01f4d07569; [run 47223982381](https://github.com/1devteam/nested-ai/actions/runs/47223982381), job 144673278978. Nine assertions executed: eight failed, one passed, five warnings, 1.51 seconds, exit 1. All eight failures were assertion failures at intended boundaries, not setup failures. Artifact [15784070424](https://github.com/1devteam/nested-ai/actions/runs/47223982381/artifacts/15784070424), upload-reported SHA256 252277d6cb7f7b96cabe1eefa6985b9014aa38a1794bb9e275671edbb567ee6c.

- T08 / NATS: injected connection failure still reports connected; local shutdown retains connected flag. Both reproduced. S0.4 lifecycle and transport truth; S2 transport/outbox semantics. Local delivery may remain a distinct supported mode, not proof of remote connectivity.
- T09 / marketplace: both charge and reward mutate memory after mocked successful primary balance mutation and injected transaction append failure. Reproduced under synthetic dependencies; not actual Redis reconciliation or money loss. S2.3 authority/atomicity; prohibit qualification of accounting paths in S0.
- MCP: required server failure after one successful synthetic start leaves client shutdown uncalled even when teardown requested. Reproduced missing cleanup call, not actual orphan process. S0.4 rollback; S1 scoped tool authority.
- T05 / scheduler: REJECTED, ERROR and FAILED each produce SQL update last_run_status=success; SUCCESS positive control passes. Mocked session captures actual compiled statement, not a real DB commit. Required invariant is non-success must never be projected as success; precise rejected/error taxonomy to be aligned in S1.4.

Next bounded proof: actual mission route with synthetic DB boundary and missing executor, lifespan resource ownership under normal repeated entry and injected startup exception. Preserve independent outcomes. No live providers, external effects or production data. E0 OPEN; D01–D03 and deployment/restore/containment remain unresolved. No application changes or release.
