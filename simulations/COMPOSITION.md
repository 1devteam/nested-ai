# Progressive composition — active before SIM-04 completion

This supersedes sequential-only design qualification, not the historical source models or evidence. Keep isolated executable sections, retain original receipts and distinguish source_model, mock, disposable_postgresql and application_runtime evidence. See `composition-plan.json` for the stage gates.

## Execution order

1. COMPOSE-03: reconcile actual SIM-01/02 repository interfaces and SIM-03 occurrence extension. Map shared identities, fields, authority and transaction boundaries; explicitly resolve incompatible mappings. Preserve the SIM-02 handoff obligations and challenge SIM-03 residuals (including readback at cap, pause/delete, UTC normalization, configuration revisions, authorization expiry and receipt provenance).
2. COMPOSE-04: design workforce against that shared repository. Retain three prebuild reviews and 30 distinct comparative local scenarios; exercise the chosen design through connected admission/state/scheduling/workforce interactions before qualification. Repeat this progressive composition for SIM-05 through SIM-07.
3. Each iteration runs local, relational and collective assertions; on divergence, narrow the trace to the first incompatible contract and rerun affected local cases plus combined history. Unaffected prior receipts are immutable, not automatically requalified.
4. Reproduce shared-state behavior with disposable PostgreSQL after mock convergence. Actual application wiring remains separate evidence. SIM-08 remains an evidence reconciliation operation; it must not be described as a runtime composition.

## Required interaction probes for COMPOSE-04

- Schedule occurrence admits exactly one canonical parent; retries after acknowledgement loss resolve the same parent.
- Workforce DAG validates all references and cycles before admission, including forward references; a failed or unknown predecessor never authorizes dependent dispatch.
- Stable tenant-scoped child command identity survives retries while attempt generations change; stale attempts cannot mutate canonical state.
- Parent cancellation during child effects preserves definitive receipts; unknown external outcome remains reconciliation_required, not false cancellation.
- Parent and child authority, intent, cap and evidence are bound explicitly. Paid effects remain excluded; no claim about live treasury enforcement.
- Atomic failure and crash recovery preserve command, occurrence, state, event and receipt linkage; duplicate/reordered delivery cannot regress authoritative projections.
- Negative controls intentionally violate each critical invariant and must be detected; include independent tenants, mismatched actor, missing proof and duplicate operations.

## Completion rule

No SIM-04 design qualification or progression to SIM-05 until COMPOSE-03 and COMPOSE-04 have actual execution receipts with required assertions passing and explicit residuals. A report containing independent model results is not a composition receipt. Each combined case uses the same state history and calls connected model operations rather than substituting expected output. Preserve scoped prior evidence; a new failure is a new finding, not a reason to rewrite history.

Current status: process change only. Shared adapters, combined runner, and qualification evidence are still outstanding. No application change or E0 closure authorized.

## Helper boundary

Use `composition_helper.run_case` for deterministic JSON snapshots, exact probe inventory, first-divergence traces and case receipts in mock scenarios. The helper does not seed model randomness, provide a repository, authenticate actors, inject domain effects or confer stage qualification. Model owners supply connected operations; independent assertions supply observations. Use only synthetic JSON-safe data. Snapshot failures propagate and block evidence. Its unit controls are helper evidence only, not COMPOSE-03/04 evidence. Database and runtime adapters need separately qualified evidence capture.
