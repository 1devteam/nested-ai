# Evidence, tests, qualification and controlled change

## Test policy for an inherited broken system

Keep baseline CI failures visible and reproducible. Never call failed tests passed, blanket-ignore type errors, suppress vulnerability findings, increase a timeout to conceal a hang, delete tests for convenience or equate code coverage with behavior. Distinguish:
- active security/data/invariant defect: nondeferrable for affected/exposed path; contain and resolve before use;
- existing valid contract regression: repair in owning stage or before dependent path;
- obsolete expectation: record old contract, approved replacement, affected producers/receivers/takers and successor tests; retire only after evidence of replacement;
- infrastructure/fixture failure: provide correct prerequisites or explicitly mark blocked; never use silent fallback as real integration proof;
- typing/maintenance debt: classify by contract, correct genuine interface mismatch and SQLAlchemy model typing in corresponding work package;
- unknown failure: preserve full trace, reproduce and investigate; not PASS.

Baseline record per failing nodeid/diagnostic/vulnerability: immutable baseline SHA and run, exact command and outcome, source/contract ID, severity/reachability, category, assigned stage/owner, next action, successor proof, status, review. Use actual unit and integration reports, mypy and dependency audit artifacts. Add tests for newly changed contracts; full suite remains visible. Scoped development qualification is distinct from release qualification. If branch protection prevents adopting docs or partial changes while inherited CI is red, owner must decide D02; no gate bypass, force push or altered test expectations merely to merge. Production remains NO-GO while mandatory checks fail. New test harnesses should have explicit unit/mock, isolated real PostgreSQL integration, provider sandbox and independent runtime evidence categories. Do not skip tests silently.

## Proof catalog

| Proof | Required scenarios and expected result | Stage |
|---|---|---|
| T01 Identity/auth | missing/invalid/expired token, wrong tenant/account, insufficient role, caller-supplied approver, direct/MCP bypass; exact deny and no effect | S1 |
| T02 Execution | exact API ID/readback, duplicate admission, lease expiry and stale fencing, worker restart, cancellation, timeout, missing worker, true terminal error; required-success DAG and two-worker scheduler unique fire | S1 |
| T03 Event/DB | real PostgreSQL migration and role tests, transaction crash at each boundary, duplicate/reordered outbox delivery, replay and projection parity, unique tenant/version; no partial state | S1,S2 |
| T04 Money | balanced journal, Decimal precision and rounding, invalid amount/currency, genesis once, parent/child reserves, concurrent overspend denial, duplicate receipt/reversal, cross-book/tenant denial, no virtual-to-real conversion | S2 |
| T05 Provider | persistence before effect, lost response, partial fill, duplicate webhook, cancel/fill race, unknown result keeps reserve, actual fees/retry costs; no blind retry | S2,S4 |
| T06 Decision | same normalized inputs/policy produce equivalent structured paper/live mock decisions; stale evidence, insufficient reserve, bounded risk, alternative/no-action and uncertainty; no actual live binding | S3 |
| T07 Observation | independently read state, block observer writes to business/ledger/policy, stop observer during mission, same execution outcome, durable catch-up, seeded missing event/false success/ledger discrepancy detected | S1,S4 |
| T08 Commercial | pending response not closed-won/revenue, independent acceptance vs invoice vs payment, refund/chargeback, attributable costs, statement reconcile, negative/rejected opportunity | S5 |
| T09 Improvement | frozen baseline/candidate, seeded defect, failed-before/passed-after, independent holdout, rejected trial retained, no collateral critical regression, scoped promotion/rollback and pinned in-flight versions | S6 |
| T10 Operations | clean deploy, DB role/secret checks, backup+restore, safe migration/rollback, readiness, dependency audit, service outages, load/soak and alert recovery | S0,S7 |
| T11 Sustainability | actual realized net contribution, cost/runway/reserve and stress measured over owner-approved window, repeatability, separate paper results, no automatic replenishment | S7 |

Add exact test cases and criteria before each work packet. A single proof may satisfy multiple dependencies only if evidence scope establishes them all. Where production services cannot be accessed, keep live proof UNVERIFIED.

## Capability and evidence lifecycle

Use existing registry/lineage where compatible, extend immutable dependency manifest and evidence references; avoid competing registry. Stable capability IDs, definition/criteria version, prerequisites, exact source symbols/contract versions, database/config/model/provider/policy versions, fixtures/seed/hashes, authorized scope, test and observation IDs. States: UNQUALIFIED → PROVING → QUALIFIED / FAILED / INCONCLUSIVE; change or expiry → REVIEW_REQUIRED; integrity/policy defect → SUSPENDED under existing governance/release control. Historical proof remains immutable; current qualification derived from evidence and manifests, not a permanent badge. Qualification never grants permission.

Initial capability categories: execution/identity; governed tool access; scheduler; workforce; event replay; legacy virtual credits (not money); LLM usage; treasury; economic decision; independent observation; paper execution; actual earned income; controlled improvement; sustained operation. Preserve the prior 13 existing + 7 proposed candidate register as research, reconcile exact identities with source before adopting; no current earned status. Prove minimum independent observation before first earned capability, then qualify bounded paper and commercial exercises. A stable read-only engineering mission is not a financial achievement.

Proof manifest: source SHA, instrument revision/schema and artifact hashes, dependency and migration version, config fingerprint (no secrets), model/provider version and scope, candidate vs incumbent, exact inputs, commands/attempts/artifact and receipt references, expected criteria, observed state/events and independent evaluation, completeness/failures/uncertainty, assessor and decision. Record adverse results, not only wins.

## GRAFT+ and change impact

Use canonical 1devteam/graft_plus pinned external CLI with reviewed overlay, no runtime import or fork. Generate baseline and candidate packs at meaningful changes, read receipt, ASCII topology, JSON source anchors, unresolved ledger and completeness, direct git change seeds. GRAFT+ facts are distinct from reviewed subject intent and proposed contracts; completeness check is instrument integrity, not proof of every edge. Consumer → dependency edges; reverse for possible downstream impact. Receiving intelligence computes transitive reach and proof selection, compare both graph versions (removed edges), account for config, migrations, dependency/provider/model changes and unknown boundaries. Map capabilities to anchors and runtime evidence; unjoined evidence retained. Keep source atlas as independent cross-check. No graph database or competing runtime intelligence initially. Overlay contains only reviewed declarations; unresolved/dynamic facts explicit. Cache exact-revision packs; do not reconstruct per mission.

Change workflow: read complete relevant files and traces; search all producer/consumer sites and callbacks; freeze expected contract/impact/criteria; execute coherent PR; rebuild map; compare actual versus intended; run focused, affected and critical invariants plus broader CI; independent runtime proof; document disposition/rollback; review and update current qualification. Preserve historical evidence and compatible learning; requalify affected scope, broaden if impact cannot be bounded. Never alter candidate mid-experiment and call it the same trial.

## Review and release record

Every PR includes work packet/contract IDs, pinned before/after SHA, source verified issues, test-debt disposition and complete CI outcomes, migrations/data safety/rollback, graph and residual evidence, actual runtime findings, assumptions/open decisions, qualification scope and remaining failures. Evidence classes: verified runtime, verified source issue, evidence artifact, unverified issue. States PASS/FAIL/BLOCKED/UNVERIFIED, no invented completion. Scoped dev acceptance cannot certify production. Operational release needs all required CI/security gates, live evidence, independent observation, explicit owner authorization and rollback path. No automated version bump or merge is itself a release authorization.
