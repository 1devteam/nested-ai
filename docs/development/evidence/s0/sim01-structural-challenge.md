# SIM-01 adversarial structural challenge

Subject: Design C in simulations/design/sim01.mjs at c32e070fdd941bf7096de1a76fbeaf5f6a5ac28d. Prior byte-identical reproduction: run 47269149704, success. This is a counterexample analysis of the actual model, not application execution. Preserve the previous receipt; do not reinterpret its 30/30 as invalid reproduction.

## Findings

- CH01: Authorization is not bound to the full intent. admit checks tenant/principal/policy/expiry/ceiling but not a grant digest of goal, agent ID, tool scope, context or timeout. The intent fingerprint itself contains only agentTenant, goal and budget. A changed agent within the tenant or changed tool scope is invisible.
- CH02: Authority can expire after admission and before claim. claim does not check pinned authorization expiry or revocation. A policy change needs an explicit rule distinguishing ordinary version activation from emergency revocation; do not silently reinterpret in-flight intent.
- CH03: Idempotent readback is coupled to execution availability and grant validity. admit checks worker, capability and grant expiry before searching an existing command. An authenticated authorized reader recovering a lost response can be refused even when the command exists. Separate readback authorization from new execution authorization; do not reveal cross-tenant records.
- CH04: A worker can die after an external effect but before markUnknown. claim permits expired running commands to be reclaimed, because no durable pre-effect intent exists. P28 assumes the uncertainty marker can be written; P29 assumes rollback to running is safe. Neither is enough.
- CH05: claim returns id/generation but does not persist worker identity or validate worker scope. finish uses generation as sole ownership token. A copied generation is not authorization. DB fencing prevents stale writes only, not stale external effects.
- CH06: markUnknown does not check lease expiry. An expired worker can alter the state before another claim, without a valid lease.
- CH07: finish accepts any outcome other than SUCCESS as failed, including missing/unknown/invalid results. It does not distinguish rejection, definitive failure and uncertain external effect. Duplicate completion compares outcome only, not receipt identity/content.
- CH08: Atomicity and concurrency are assumed by synchronous array mutation. No actual isolation, unique constraint, crash, WAL durability or concurrent lock behavior was tested.
- CH09: Budget ceiling is not an atomic reservation. Multiple individually valid requests may exceed shared available funds. Paid scope must remain unqualified until S2 reservation/settlement contract.
- CH10: Deferred authorization may outlive capability qualification or a permitted deadline. Need bounded queue age and explicit revalidation, not uncontrolled claim.
- CH11: Missing outbox publishing lifecycle: the model stores events but does not simulate lost publish acknowledgement, duplicates, replay or consumer dedup. Outbox is at-least-once delivery; authoritative command scan is independent.
- CH12: No explicit admission/attempt separation for multiple effects within one mission. A per-command state cannot describe which specific effect happened; need stable effect identity and durable intent per effect. Preserve existing executor as performing owner; do not add another runtime.

## Required refinement

Keep C's single atomic admission owner and PostgreSQL command truth. Add intent-bound authorization and canonical payload, separate authenticated readback from new execution, durable attempt identity/worker binding, database-clock leases with atomic claim, explicit effect-intent boundary before every external effect, receipt identity and reconciliation. At lease expiry: no effect intent -> safe reclaim under policy; unresolved effect intent -> reconciliation (or verified provider idempotent recovery); definitive receipt -> resume/settle without repeating. Terminal state and event atomic; event delivery independent. Never use DB fencing alone as provider fencing.

The above is a source-model counterexample analysis, not evidence of production reachability. Actual PostgreSQL adversarial tests and model counterexample execution are still required.
