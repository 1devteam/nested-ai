# Nested AI — Development handoff and burden of proof

**Read this file in full before undertaking any investigation, correction, implementation, review or continuation of Nested AI.** It applies equally to human developers, AI coding agents, reviewers and replacement agents. It is the operational workflow companion to the development authority, not a new architecture, permission system or runtime component.

Revision 1.0 | 2026-12-01 | Proposed alongside the development specification; governing upon approved adoption.

## 1. Mission and development standard

Nested is intended to become a self-financing artificial organization: discover legitimate opportunities, reason about economic truth, organize resources, perform authorized work, verify outcomes, learn and earn further operating capacity. The agreed starting experiment is a finite $500 paper allocation without automatic replenishment. Paper and real accounts use the same financial doctrine, but their funds, obligations, credentials and receipts remain distinct. This is a development objective, not permission to transact, deploy or make commitments.

**Stability before ability. Source before assumption. Understanding before modification. Evidence before qualification. Coherence before speed.**

Work toward the intended architecture from the documented recovered broken baseline. Do not restore obsolete behavior merely to pass inherited tests, nor use the broken baseline as permission to introduce new defects. Preserve established useful behavior and authoritative state. Resolve security and data-integrity hazards before affected paths are used. Complete coherent work packages in dependency order; do not let the next red test become the development roadmap.

PRIDE means taking proper actions throughout the process. The target is at least 95% proper actions, but do not invent a score or treat a percentage as proof. Read, understand, plan, execute, test, document and review. If a shortcut or assumption is discovered, acknowledge it, identify the correct action, redo the affected work and preserve the lesson.

## 2. Establish authority and grounding before work

The entry point is [README.md](README.md). Read the following in their entirety at the selected development-specification revision: [BASELINE.md](BASELINE.md), [ARCHITECTURE.md](ARCHITECTURE.md), [CONTRACTS.md](CONTRACTS.md), [ROADMAP.md](ROADMAP.md), [QUALIFICATION.md](QUALIFICATION.md), [DECISIONS.md](DECISIONS.md) and [roadmap.json](roadmap.json). Review the current work record, relevant PRs, their complete CI outcomes, and the most recent accepted handoff. Do not rely on conversation history alone.

Keep three distinct authorities:

- **Intent:** the owner-approved development specification and recorded decisions define what should be built and permitted. Proposed text is not approved policy. If documents conflict, identify the exact conflict and resolve it through the appropriate decision authority; do not silently choose historical or convenient instructions.
- **Implementation:** exact source, dependency manifests, configuration, migrations and build composition establish what is implemented or declared at a particular revision. A class, route, test or README claim does not establish live wiring.
- **Observed behavior:** actual execution, persisted state, independent observations and external receipts establish what happened under identified conditions. Neither source nor a runtime log alone proves every property of a system.

At the start of each session, record repository, intended branch, exact commit, working-tree state, upstream relationship, active PR heads, CI runs and deployment identity if applicable. The original B0 commit is `d00604ed474b545318f49e516ff1ab9d8f65230a`; it is historical evidence, not a command to reset current work. Resolve the actual current accepted revision and candidate before acting.

For a local checkout, read-only grounding may begin with:

```bash
git rev-parse --show-toplevel
git status --short --branch
git branch -vv
git rev-parse HEAD
git log -1 --format='%H %s'
git diff --stat
git diff --cached --stat
```

Check the selected remote branch and PR through authorized access. A remote name or repository filename is not proof of the correct target. Do not reset, clean, stash, switch, overwrite or discard another contributor's work without authorization. Isolate a candidate if necessary. If only a connector or archive is available, identify its revision and limitations; do not claim local or live execution.

Before edits, identify the current stage/work-package ID, its prerequisites and exit gate, affected contract IDs, required decisions and what work is actually authorized. A previous assistant's plan, a draft PR, successful test or merged document is not independent authorization. If a prerequisite is missing, perform safe investigation and record the blocker. Resolve routine technical choices from evidence and existing decisions; present material unresolved architectural, financial, security or release choices with options and a recommended default. Do not repeatedly ask questions already answered.

## 3. Burden of proof

The person or agent asserting a claim owns the burden of proving it. Reviewers and the owner do not have to disprove unsupported assertions. The stronger the claim, the stronger and more relevant the evidence required. Qualify claims by scope, revision, environment and time. An unknown must remain unknown until investigated.

| Claim | Minimum evidence |
|---|---|
| A component or defect exists | Exact revision, full relevant source, file/symbol/line references, demonstrated contract or trace; distinguish potential defect from reproduced failure. |
| A component is connected or disconnected | Actual registration, import/binding, call sites, producer/receiver and consumer, configuration and conditional paths. Verify dynamic relationships where needed. No static caller found is not proof of absence. |
| A correction is implemented | Actual candidate diff and all affected contracts/consumers, reviewed against intended change; verify the remote commit if submitted. |
| A defect is fixed | Reproduced failure or precise source-backed negative case, passing successor proof on exact candidate, affected-path regression and invariant checks. If not reproduced, state exactly what was demonstrated. |
| A test/CI gate passed | Executed command or exact workflow/job URL, head SHA, exit status, assertions, collected/executed/skipped/failed counts and required service prerequisites. No extrapolation from collection, lint or partial steps. |
| A feature works end to end | Actual entry point → receiving interface → execution → durable effect or explicit failure → independently verified consumer/output; same correlated identity across the path. |
| A capability is earned | Predeclared criteria, immutable proof manifest, representative independent evidence, negative cases, versioned dependencies, scope and reviewed qualification. No permanent badge or implicit authorization. |
| Financial success | Actual authorized account/receipt/settlement, accepted deliverable when applicable, reconciled ledger and all attributable costs; separate paper, estimated, invoiced and paid values. |
| Production ready | Mandatory release checks, actual staging/production-relevant evidence, security/data integrity, fault/recovery and rollback, independent assessment and explicit release approval. |

A successful HTTP response, successful process exit, event emitted, mock provider response, historical proof, graph node or passing isolated test is not automatically proof of the business outcome. A screenshot may demonstrate visible state, not its underlying accounting or authorization integrity. A timeout or missing evidence is not success. A failure observed in one environment is not automatically universal.

When evidence contradicts the intended architecture, preserve both and investigate the first divergent boundary. Prefer falsifiable claims: define what result would disprove the proposed interpretation. Do not select only favorable observations or move criteria after seeing results.

Use **PASS, FAIL, BLOCKED, UNVERIFIED** for check results. Use the capability lifecycle in QUALIFICATION.md for qualification status. Distinguish verified source, verified runtime, and inference/proposal. No confidence percentage substitutes for evidence.

## 4. Read the source and understand the whole affected contract

Before modifying a file, read it completely. Read the full failing trace and relevant tests, not just the error line or failing assertion. Inspect dependency versions, settings, actual startup registration, migrations, schema constraints and runtime topology as needed. Search all instances of the affected symbol, interface, field, event, configuration, route and behavior across the repository, including aliases/reexports, callbacks, dynamic bindings, scheduled work, tests, scripts, frontend and CLI.

For each change, construct a source-anchored contract record:

- **Giver:** who originates the request, data, event, identity or effect?
- **Receiver:** what exact callable/interface consumes it, under which prerequisites and authority?
- **Taker:** who consumes its output, state, artifact, error or notification afterward?
- **Truth owner:** which component owns the authoritative state, identity or decision? Are alternate writers, caches or competing interfaces present?
- **Semantics:** inputs/outputs, units, types, schema/version, identity, authorization, transaction, ordering, idempotency, timeout, failure, cancellation, retry, unknown effect and recovery.
- **Dependencies:** all affected upstream providers, downstream consumers, shared state, infrastructure, external providers and proof/learning dependencies. Include exact source anchors and unknown boundaries.
- **Change:** existing versus intended semantics, retain/modify/replace/retire disposition, all required consumer changes, migration, compatibility, regression tests and rollback.

Follow the contract through its complete lifecycle, not merely the first successful call. Inspect where values originate and where they are subsequently interpreted. A change to a return shape, status, event or identity is an interface change even if the function name and signature stay the same. A schema-compatible change may still break behavioral semantics. Do not add a second authority to work around a broken first authority.

Use source references in the form `repository@full-sha:path:line-range / symbol`, supplemented by pinned links where possible. Record line ranges from that exact revision, not guesses. Do not present a search snippet, old summary or stale line number as full source inspection. If relevant files cannot be read completely, state what is missing and constrain the claim/work accordingly.

## 5. Use GRAFT+ correctly

Use the existing canonical `1devteam/graft_plus` engine, pinned by revision and graph schema, externally to Nested. Read its actual receipt, topology, JSON anchors, unresolved ledger and completeness report. Use the independent source atlas as a complementary cross-check, especially at incomplete or dynamically bound edges. Keep subject-specific intended overlays distinct from reconstructed facts. Never create a custom Nested GRAFT+ intelligence.

Compare baseline and candidate graphs on meaningful structural changes. Canonical edges point consumer to dependency; trace upstream prerequisites and reverse downstream candidates. Examine both revisions so removed edges are not overlooked. The receiving developer/intelligence interprets transitive impact, selects proofs and reasons about uncertainty; GRAFT+ does not make architectural decisions, approve merges, authorize runtime actions or prove behavior. A graph integrity pass is not completeness. Browser-port parity and deployment must be demonstrated, not inferred from a receipt label. Incomplete graph output requires source review; do not make unrelated mapper defects a permanent development blocker.

Structural observation, independent operational observation, assessment and existing governance are distinct. The observer cannot become another worker or financial writer. Neither observation nor structural mapping should synchronously control normal mission execution. Qualification/release can depend on adequate evidence without making the mapper or observer the runtime governor.

## 6. Required execution workflow

1. **Read and ground:** establish authority, current revisions, prerequisites, complete relevant files, errors and existing proof.
2. **Understand:** reconstruct affected contracts, state ownership, full dependency path, invariant and first divergence. Distinguish root cause, symptom, hypothesis and unrelated inherited debt.
3. **Plan:** choose the next dependency-ordered work package. Define intended behavior, expected structural delta, affected producers/receivers/takers, files to retain/change/retire, compatibility, migration/recovery, test matrix and falsification criteria. Identify unresolved decisions before irreversible action.
4. **Execute:** implement one coherent changeset, using existing owners where appropriate. Production-grade typed code, clear interfaces/docstrings where useful, bounded resources, security-first defaults, failure handling, concurrency, scale and recovery. Update all consumers, tests, configuration and documentation required by the actual contract. Do not mask missing behavior with dummy values, synthetic success, exception swallowing, unapproved compatibility shims or competing code paths.
5. **Test:** run new and changed contract tests, dependent regressions and critical invariants; broader CI remains visible. Use actual DB/service integration and independent runtime observation when the claim demands them. Compare against baseline; separate new failure from inherited failure with evidence. A fixture/mock proves only its scoped assertion.
6. **Document:** record exact candidate SHA, changes, proof artifacts, test results, unresolved risks, compatibility, migrations, rollback, qualification scope, and next action in source-controlled work records or PR evidence. Keep sensitive data outside public source; use sanitized references/hashes and restricted evidence storage where needed.
7. **Review:** re-read the complete changed files and diff against plan. Reconstruct structural changes, verify all callers and side effects, inspect CI at the exact head, distinguish tested from untested claims, assess requalification and disposition. Submit a coherent PR. Do not merge, release or execute external financial actions without applicable authorization.

If an experiment fails, preserve the failure and its exact candidate. Correct the underlying contract as a new revision; do not mutate the old trial or rename a failure into success. If an unexpected result exposes architectural incoherence, widen investigation to the relevant boundary before writing another patch. Finish useful authorized work rather than stop after a finding, but never fabricate evidence or exceed available access.

## 7. Inherited test debt is not the roadmap

Apply the classification and proof catalog in QUALIFICATION.md. An inherited failure is evidence of baseline condition, not an approved exception. Preserve exact test IDs, traces, run/SHA, affected contract and risk, category, assigned stage and successor proof. Do not treat unrelated legacy CI failures as newly introduced without comparison. Conversely, do not label a new regression inherited without evidence.

Correct tests alongside the contracts that they describe. If the old assertion is valid, repair behavior. If an assertion reflects intentionally superseded behavior, document the approved replacement, migration, affected consumers and new evidence before retiring it. If a test fixture or missing service is the cause, fix the prerequisites or explicitly record BLOCKED. Do not add blanket skips, ignore typing/security failures, weaken mandatory checks or change expectations merely to achieve green CI. No timeout increase to conceal a hang. Keep active security/data hazards out of exposed paths until mitigated and prove the mitigation.

Scoped development qualification is not operational release qualification. D02 governs integration while inherited CI is red. No unapproved branch-protection bypass, force push or release. Do not spend weeks restoring historical mechanisms the approved target retires.

## 8. Protect earned ability and learning

Learning depends on the system that produced its evidence. Record source, contract, schema, configuration, model/provider, policy, environment and evaluator versions in proof manifests. Preserve original results, including failures, and distinguish historic observations from their present applicability.

Before changing a component, trace affected capabilities and lessons through the old and new dependency graphs and actual runtime bindings. Unrelated qualified abilities may retain applicability only on evidence of compatibility; affected or uncertain scopes require review and targeted requalification, broadened if impact cannot be bounded. Never reset all learning merely because Git changed, and never carry forward all qualification merely because tests pass.

Worker executes; governance authorizes; treasury owns affordability and financial state; independent observation collects; assessment judges; reviewed promotion activates. Preserve the existing authority boundaries. Independent observation is required before the first earned capability exercise. No self-approved learning update, fabricated revenue, automatic replenishment or unreviewed production source modification.

## 9. Session closeout — mandatory handoff record

A successor must be able to continue without reconstructing the conversation or repeating resolved investigations. Update the relevant PR/work-package record at every meaningful checkpoint. If there is no record yet, create one in the appropriate source-controlled development documentation or PR, not a parallel roadmap. The following template is the minimum operational handoff; link durable evidence and use exact identifiers. Keep live status in a separate record rather than rewriting this workflow with stale progress.

```text
NESTED DEVELOPMENT HANDOFF
Date/time (UTC):
Repository / target branch / accepted SHA:
Candidate branch / exact head SHA / PR:
Specification revision / stage / work-package / contracts:
Authority: approved decisions, unresolved decisions, authorized scope:
Current objective and explicit non-goals:
Last completed action and result:
Source verified issues (pinned file/symbol/line, contract, consequence):
Verified runtime (environment, commands, correlation IDs, actual outcomes):
Evidence artifacts (paths/URLs, hashes where relevant, revision):
Unverified issues / hypotheses / inaccessible evidence:
Changes (retained, corrected, replaced, retired; changed files):
Contract and state ownership impact / upstream and downstream consumers:
Tests and CI (exact run/head, pass/fail/blocked/unverified, counts):
Inherited failures vs new regressions and dispositions:
Security / data migration / compatibility / rollback:
Capability and learning impact / qualification or requalification:
Decisions made without explicit guidance / assumptions:
Remaining blockers and decisions needed (with options/recommendation):
Merge/release disposition and rationale:
NEXT ACTION (one concrete authorized step, files and evidence to inspect):
```

Use the four evidence classes prominently: **verified runtime, verified source issues, evidence artifacts, unverified issues.** If none are established in a class, say so. Never omit a failed or unrun test, inaccessible dependency, partial read, unverified merge, or unresolved risk because the overall progress looks favorable. Do not claim work was pushed, merged, uploaded, deployed, or tested until the operation and resulting state are verified.

## 10. Instruction to the receiving developer or agent

Read this handoff in full, then the development authority and associated files. Establish the exact current repository state and most recent evidence record. Continue the next approved work package; do not independently redefine Nested's objective, restart the architecture investigation, duplicate existing components, or chase unrelated red tests. Verify current evidence rather than trusting a previous agent's assertion. Make decisions inside established contracts; escalate material departures with reasons, impact and recommended options. Deliver completed, evidenced work and a usable successor handoff. If blocked, provide the best verified partial result and identify the specific missing prerequisite.

**The burden of proof remains with the contributor making the claim. Stability before ability is the standard for both Nested and the people building it.**
