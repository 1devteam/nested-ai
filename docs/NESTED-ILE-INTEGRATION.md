# Nested ILE integration

## Source and contract

ILE is integrated at commit `eb4334df37ed232b2d8d02dde2d6f2163d51be43` on
Nested PR #30, based on `d00604ed474b545318f49e516ff1ab9d8f65230a`. The
[Nested–ILE Structural Reconciliation Register](https://docs.google.com/document/d/1V2Qpysv4jXVxcQNsI1GEqzgzqa4A3O24MKDYOQvPPoo/edit)
and the [Forward Contract Engineering Register](https://docs.google.com/document/d/1eqiKWunXwGBNAHmJSNGw_N5cuGweDuyZfsQw66sIxU8/edit)
retain the system ownership and traced language surfaces. ILE owns its
reciprocal language and induction mechanisms; Nested retains mission admission,
governance, execution, state, tool and economy ownership.

## Realized source

- The native ILE observation ledger and single induction owner remain in
  `backend/ile_engine/ile/`. Observation and withdrawal rows are tenant scoped.
  Frames are validated and persisted atomically. History is append-only.
- `backend/ile_engine/ile/linguistic/` contains the pinned ILE reciprocal
  interpretation, expression and resource mechanisms, with the source
  translation details in `UPSTREAM.md`. The same lexical, quantity,
  geographic and restriction instances handle both directions.
- `backend/ile_engine/language.py` adapts the native composition to the existing
  host. Each interaction gets its own mechanism instances and a pinned
  immutable resource. Native spelling support is advisory. Unsupported scope
  produces no directive; the original text is never rewritten.
- `MissionExecutor.execute_mission` invokes ILE once before the existing
  Guardian and Commander methods. Both receive the same bounded expression
  as supplementary context alongside the original objective. The existing
  execution, planning fallback, and agent selection interfaces retain the
  original goal.
- `ResearcherAgent.execute` invokes the same composition for direct and
  mission-dispatched research. The governed tool query and provider response
  remain unchanged. The work synthesis consumer receives the bounded
  expression alongside the original query.
- Standard mission execution and individual swarm workers invoke the same
  composition for their assigned step and retain mission identity, charging,
  original step text, execution ownership and result shape.
- Specialized researcher, analyst and developer reasoning workflows bind the
  existing tenant at construction. The executor node interprets each planner
  step (excluding only a numbered list prefix) on every actual execution,
  including retries. A unique reasoning-run locator correlates the neutral
  frames. The raw plan, graph transitions and returned result remain unchanged.
  Unscoped workflow instances retain their original behavior without observation.
- Developer code generation consumes a bounded expression of its specification
  when available. The original specification and generated code remain unchanged
  in the governed Python tool contract. Code, errors and model results are not
  recast as semantic knowledge.
- Workforce planning and multi-child synthesis share one reciprocal expression
  of the original run goal. Child dispatch passes internal source provenance
  alongside the unchanged enriched host objective. The existing mission seam
  interprets the assigned child goal, not opaque prior output; each retry has
  its own mission identity and retains the parent run and sub-mission locators.
  Existing role, dependency, execution, and output owners are retained.
- Scheduled dispatch uses the existing mission seam once per actual occurrence,
  with the persisted objective, mission ID, job ID and occurrence number.
  Job metadata, recurrence, caps, user, budget and mission payload stay with
  the scheduler and its original execution contract. No precomputation at job
  creation, no cached meaning across edited payloads.
- Workforce startup now supplies the existing LLM service and marketplace.
  The workforce API consumes the actual authenticated dictionary contract,
  routes its real execution ID into the coordinator, normalizes configured
  role strings at the coordinator, and updates counters using an independently
  opened tenant-scoped session. Member removal and run lookup respect the
  existing tenant/workforce boundaries.
- Mission-dispatched analysts receive the original objective as a separate
  field alongside their existing data and mode. Direct analysts with an
  explicit objective use the same reciprocal composition. If the data already
  consists of assertion rows with id/name/category/city/evidence fields, the
  existing pinned findings renderer runs on the same understanding and
  mechanism instances. Its separate supplied-assertion report is returned
  without claiming independent verification; duplicate and out-of-scope
  assertions are not counted. Generic web results and numeric data are not
  converted into these records.
- The commercial discovery, qualification and proposal consumers now reach
  the existing WorkforceCoordinator with the supplied principal, logical
  commercial lane and actual final_output/status contract. The original
  revenue objective, ICP or value proposition is separately interpreted at
  the workforce planning/synthesis boundary, correlated to revenue run and
  lead/opportunity locators when applicable; constructed prompts keep the
  original inputs. Revenue startup uses the existing workforce service.
  Qualification scores remain model assessments and proposal drafts remain
  drafts. Invalid qualification scores are rejected, and lead creation
  retains the authenticated creator. Direct pipeline callers must supply the
  existing requesting user/service principal. No live outreach is enabled.
- Social campaign drafting interprets the actual brief at the mission seam
  and correlates the existing campaign and post index. Draft and existing
  compliance validation consume the real mission output/status contract;
  the existing validator must return explicit approval before posting.
  The original platform and posting adapters are unchanged. No external
  platform operation or authenticated delivery receipt was tested.
- Actual mechanism operation counts are persisted as neutral ILE observations
  via the existing async runtime and tenant-bound SQLAlchemy observation store,
  with one correlated collective observation. The resource digest, host operation
  identity and source hash retain correlation without copying arbitrary user
  text into the ledger. This is operational observation, not work-result feedback.
  An unavailable or full ledger is reported in logs and is not a new authorization
  or execution gate.

## Unchanged boundaries and remaining source work

No new feedback loop, host governance owner, evaluation authority, or automatic
activation mechanism is introduced. Work outcomes, model output and caller claims
are not admitted as semantic support. The bounded ILE language resource is not a
general-purpose natural language engine. Unrecognized objectives continue through
Nested's existing path unchanged.

The findings renderer is connected only where supplied assertion rows
already match the typed contract. Generic web search results lack that
contract and are not coerced into findings. Resource acquisition/activation is connected in P05-G (below). Developer debug/review/test code stays outside the bounded
natural-language grammar. Downstream specialized agents retain the existing
enriched goal contract; this pass separates assigned text from prior work
at the child mission interpretation boundary. Existing workforce budget
enforcement, dependency failure/admission behavior, process-local run tracking,
scheduler outcome accounting/distributed occurrence claims, campaign
route/event-store integration and commercial outreach/delivery/acceptance/
settlement receipts are not replaced or qualified by this language integration.
The legacy deal saga's optimistic closure and mismatched event store calls
remain unresolved; no claim of live sales or publishing readiness is made.

The native observation ledger has the upstream 4096-row and 2 MB bounds.
Continued high-volume durable observation needs capacity/lifecycle work; this
change does not silently discard historical evidence or assert indefinite storage.
Native dictionary ABI is included in both Dockerfiles; a Docker image has not
been built locally. Broader live host and deployment verification remains separate
from these source-level tests.

## P05-G — connected native resource lifecycle

The existing ILE pin is unchanged. `ObservedCooperation` replaces the bare
`ReconciledCooperation` construction in the shared `prepare_work_language` path;
it uses the same inherited reciprocal mechanisms and records the lexical owner's
actual rejected calls. Hashed lexical gaps, the exact source hash, work identity,
resource digest and installation/epoch binding are recorded in the existing
tenant observation frame; they remain neutral, not learned facts.

`acquisition.propose_from_work` reads that same host ledger, requires a still-active
correlated gap from the current generation, replays the original work and calls
ILE's pinned owner/collective acquisition functions. Explicit clarifications
remain claims. `EvolutionaryOverseer` remains the **only** resource activation
owner; its existing deterministic replay, distinct reviewer/authority signatures,
parent CAS, retained generations and rollback are preserved. Normal work only
reads a pinned, verified generation, with no private signing key or extra
execution/approval gate. After activation subsequent work consumes the new
generation automatically; rollback restores the original bytes at a new epoch.
Missing/invalid configured installations yield no ILE directive, never a silent
fall-back to an earlier learned generation or a new authorization decision.

The resource authority retains the upstream local SQLite/anchor contract for
its resource history only. Nested's PostgreSQL/SQLAlchemy host-owned tenant
observation ledger remains authoritative for observations; no new host database,
mission-state owner, migration, or provider effect is introduced. Separate
trusted per-tenant installations are selected by a digest of the existing tenant
ID. The current local installation contract is not a distributed deployment
claim. See [operator procedures](ILE-RESOURCE-LIFECYCLE.md).

Fixture evidence: existing 27 focused tests preserved. A lifecycle witness
qualifies the actual ILE candidate against 100 frozen comparison cases, 18
structural controls, 24 fixed controls and alias/semantic controls, then runs
30 held-out work inputs through actual Nested ResearcherAgent (15) and
MissionExecutor Guardian/Commander (15), with mocked model/provider boundaries.
Wrong clarification, missing/foreign/stale/withdrawn evidence, wrong reviewer,
stale proposal, rollback, tenant isolation and retained unrelated understanding
are checked. Neutral operation observations do not become hypotheses. No
independent provider outcome receipt or live effect, generalized language
learning, or deployment proof is implied.

## P05-H — connected verification, not a replacement of the host

The first integrated candidate revealed legacy verification failures that were
previously obscured by the NATS retry timeout and the type-comment parser
obstruction. Corrected the native owners rather than adding another scheduler,
execution service, feedback gate or policy language:

- bounded NATS initial connection and affected cleanup, preserving existing
  in-process delivery and configured reconnect policy;
- MCP built-ins select the running interpreter; capability keys with empty
  objects are discovered correctly, startup is bounded, failed/exited servers
  are cleaned up and never reported as started. A real calculator stdio
  discovery/call and exited/silent process controls exercise this path;
- API tests use a fresh host database and the existing in-process tool bridge;
  the data-lifecycle test no longer installs a global DB override at collection;
  missing credentials are verified as 401 with Bearer challenge;
- mission span resolution is deferred until execution. Disabling or lacking
  telemetry does not block mission, Guardian, Commander, worker, archive or
  reward paths. The existing Guardian denies malformed/unavailable assessments
  rather than auto-approving them; a negative control proves no work dispatch;
- specialized integration tests use explicit local model messages and synthetic
  search responses while executing the actual agents and mission/graph paths.
  Removed broad exception-to-skip wrappers and require success, including
  independent transaction readback for the research workflow;
- type analysis is no longer blocked by the reserved type-comment spelling in
  Prometheus metrics. Native ILE annotations and probe variables reconcile
  without changing the induction algorithm or frozen qualification outcomes.

Local combined `-m 'unit or integration'` suite: **630 passed, zero skipped**
(314 other tests deselected; 575 unit + 55 integration). The 30 held-out
resource-consumption cases run inside the lifecycle test, which also verifies
a separate process reads the newly active resource. No live provider or paid
operations, PostgreSQL migration qualification, or production deployment was
performed. Repo-wide mypy now actually reaches downstream code: 673 errors in
60 files at the measured source, none attributed to the `backend/ile_engine/`
package. Existing broad Bandit findings remain a separate release blocker;
no suppressions or CI exit masking. Keep PR #30 draft until these and the
remaining evidence/deployment contracts are addressed. Independent verified
work-result receipt ingestion is still not represented as solved.
