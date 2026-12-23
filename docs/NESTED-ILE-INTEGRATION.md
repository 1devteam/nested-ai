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

The existing findings renderer is present as ILE source; generic web search
results lack its typed category/city/identity contract, so they are not coerced
into findings. Other traced language edges (analyst-specific objectives, revenue, external
communications) and resource acquisition/activation remain. Analyst mode selectors and raw data are not
interpreted as objectives; developer debug/review/test code stays outside the
bounded natural-language grammar. Downstream specialized agents retain the
existing enriched goal contract; this pass separates assigned text from prior
work at the child mission interpretation boundary. Existing workforce budget
enforcement, dependency failure/admission behavior, process-local run tracking,
and scheduler outcome accounting/distributed occurrence claims are not replaced
or qualified by this language integration.

The native observation ledger has the upstream 4096-row and 2 MB bounds.
Continued high-volume durable observation needs capacity/lifecycle work; this
change does not silently discard historical evidence or assert indefinite storage.
Native dictionary ABI is included in both Dockerfiles; a Docker image has not
been built locally. Broader live host and deployment verification remains separate
from these source-level tests.
