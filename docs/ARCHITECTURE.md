# Nested AI — Architecture and Architectural Decisions

**Status:** current design, anchored in guided SCALE-11 selected simulation; not a description of deployed main. See [source/evidence identity](../PROJECT_SPEC.md#2-source-and-evidence-identity). The earlier v3 architecture proposal is [archived](archive/pre-scale11/docs/ARCHITECTURE.md).

## Architectural principle

One responsibility, one authoritative owner. Share behavior where the semantics are the same; vary constraints, representation or adapters rather than introduce an alternate engine. Model contributions, policy, affordability, execution, receipt, settlement and learning have different responsibilities and must not become interchangeable.

```text
objective + self/world state + experience + feasible opportunities
    -> scoped proposal / allocation (including no action)
    -> existing governance / approval + treasury affordability
    -> canonical durable admission -> workforce / delivery -> provider
    -> independently observed receipt or explicit unknown/reconciliation
    -> settlement and authoritative state -> independent evaluation
    -> retained experience -> future interpretation and choice
```

## Selected simulation responsibility map

The following module paths and symbols are from the selected simulation, not necessarily present on recovered main. The full trace, producer/consumer contracts and exact dependencies remain in checkpoint evidence.

| Owner | Selected-source anchor | Responsibilities and constraints |
|---|---|---|
| ILE | `backend/ile_engine/` | Reciprocal interpretation/expression, observation/induction/correction and scoped retention; advice/experience, never authorization |
| Allocation | `backend/economy/treasury/allocation.py: Allocation.propose, select_portfolio` | Score feasible alternatives from reusable experience; select one or multiple within limits; preserve no-action and deterministic selection |
| Economic cycle | `backend/core/execution/economic_cycle.py: EconomicCycle.fire, reconcile_existing, history` | One preparation, staging and reconciliation flow for portfolio and single work; scope/term bindings and meaningful dependency basis |
| Commercial application | `backend/core/execution/commercial_application.py: CommercialApplication.compare, reconcile` | Compare actual terms, use shared state, bind results and reconcile independent outcome/payment evidence |
| Native governance | `backend/agents/integration/governance_hooks.py: GovernanceHooks.authorize_operation` | Exact actor/tenant/principal/intent and scope; existing review and approval owner; explicit delegation of portfolio width/limits |
| Admission, scheduling and execution | `backend/core/execution/lifecycle.py: Admission, Scheduling, Lifecycle`; `application.py`, `workforce.py`, `delivery.py` in same package | Atomic admission and occurrence, legal state transitions, bounded claims, recoverable delivery, independent reconciliation; one native path |
| Persistence | `backend/core/execution/postgres_repository.py: PostgresRepository.transact` | Canonical transaction and scoped durable state; compare relevant dependency state again before admitting; replay projections without second ownership |
| Treasury & outcomes | `backend/economy/treasury/paper.py`, `commercial.py`, `experience.py` | Distinguish cash, reserves, liabilities, internal credits and verified payment; learning uses valid observed outcomes |

## Retained design decisions

1. **One economic mechanism.** SCALE-11 treats a single allocation as portfolio width one. Existing response semantics, serial conditions and historical readback remain compatible. Multi-member admission shares the same state snapshot, per-member authority, treasury and occurrence transaction; do not create a portfolio runtime beside it.
2. **Authority and evidence do not substitute for one another.** Each root and occurrence requires applicable authorization. A proposed score, model statement, policy predicate or green check cannot prove an effect. Independent review is distinct from low-risk automatic approval under configured policy; incurred effects must be reconciled even if permission changes afterward.
3. **Use causal dependencies, not arbitrary global invalidation.** The new portfolio decision basis includes cash, committed liability, workload availability, bound terms/offers and relevant independently observed cohort evidence. Unrelated schedule activity need not invalidate a plan; competing reserves, relevant exposure or changed terms must. Legacy v1 digest compatibility is retained. Do not claim an external provider/distributed transaction where there is none.
4. **State, receipts and projections remain distinct.** PostgreSQL is the durable authority for monetary and resource accounting as separate domains; NATS transports work and Redis provides rebuildable cache/temporary coordination. Unknown external outcomes require reconciliation before retry. Presentation does not create state. Credit is not cash; expected revenue is not available money.
5. **Reciprocal intelligence is reusable, not a parallel loop.** Existing ILE language mechanisms and validated experience inform future work. Contradictions revise affected beliefs without destroying unaffected valid experience. Learned advice cannot expand authority on its own.
6. **Engineering instruments are not runtime owners.** GRAFT exposes relationships, Shadow traces information flow, TGSE preserves foresight, reversible candidates/sealed witnesses and evidence. The guiding intelligence selects the architectural direction and anticipates future consumers. The instruments do not decide design, authorize work or control production runtime.

## Forward architectural note: common allocation beyond commercial work

**Proposed next extension, not yet demonstrated.** The resource allocation principle should cover commercial engagements, internal research, organizational improvement and learning, because they contend for the same finite workforce/time/resource capacity. Before extending, trace actual native admission, scheduler, workforce, research and intelligence consumers; identify common work identity, busy capacity, obligation/uncertainty and actual permissible resource bounds. Commercial liability remains treasury-owned; internal capacity is not money. Avoid a second allocator or policy layer; preserve distinct proposals, authorization, treasury, execution and observation. A single source-relevant decision basis should allow unrelated updates while blocking real competing commitments.

Prove heterogeneous contention, capacity release, late/unknown effects, unchanged commercial results, learned selection on held-out opportunities and safe no-action. Reconcile the plan with existing producer/consumer contracts and governance before realization.

## Maintaining this architecture

For every scale, record scope and source pin; what changed in each owner, producer, receiver, downstream consumer, persistence/identity and failure contract; what remains compatible; newly anticipated consumers; observed vs proposed behavior; independent witness and open boundary. Preserve prior decisions and explain explicit supersessions. Changes to this map do not create runtime authority. See [development road](READINESS_PLAN.md).
