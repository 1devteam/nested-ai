# Nested A1: configured paper runtime (development/staging only)

Selected canonical backend is executable and has a normal program entry point. All value in this lane belongs to the paper economy; its operational decisions use verified paper receipts, while configuration, credentials and effect boundaries prevent them from becoming real spending authority. No production mode is enabled.

## Prerequisites
- A distinctly named disposable PostgreSQL database, migrations applied by a separate migration/owner role. Runtime login must be a nonadministrator (not superuser, owner of execution tables, create-db/create-role or RLS bypass); existing execution tables must enforce and force RLS. Runtime may read/insert/update canonical records but not delete execution history or update broker acknowledgments. Existing native audit/event append protections remain.
- A dedicated locally bound NATS JetStream instance. Set explicit namespace; do not reuse another environment's stream.
- A separately configured compatible paper provider gateway and a local Ollama service with an explicitly installed model. The independent test services in simulations/a1r4 are a controlled proof of the protocol, not real-world provider integrations or real models. Never use them as live sources. The paper gateway owns its independent source/receipt data and exposes only the declared operations in paper_gateway.py. Its authenticated JSON envelope is {"tenant": "...", "mode":"paper", "result": ...}; requests are fixed-method POST with tenant-scoped bearer credential, exact localhost origin, no redirects. Seed external demand/receipts outside the application via the independent source operator; there is no runtime seed/payment endpoint.
- A credential JSON file mapping each listed tenant to its unique opaque bearer token (owner-only permissions, non-symlink, atomic replacement for rotation). Use actual OS-protected local config; do not commit real credentials. JWT_SECRET_KEY must be explicitly set (at least 32 characters).
- A configured tenant must already have the native paper book and scoped governance. No startup seeding or policy invention.

## Configure
Use a local shell with the selected Python environment; these are example **paper** settings only. Substitute your own isolated database/role and local service ports, never operational credentials.

```bash
export ENVIRONMENT=staging DEBUG=false
export DATABASE_URL='postgresql://paper_runtime@127.0.0.1:5432/nested_paper'
export NATS_ENABLED=true NATS_URL='nats://127.0.0.1:4222'
export CANONICAL_RUNTIME_MODE=paper
export CANONICAL_TENANTS='["your-paper-tenant"]'
export CANONICAL_BROKER_NAMESPACE=nested_paper
export PAPER_GATEWAY_URL='http://127.0.0.1:9001'
export PAPER_GATEWAY_CREDENTIAL_FILE='/path/to/private/paper-credentials.json'
export PAPER_MODEL_URL='http://127.0.0.1:11434'
export PAPER_MODEL_NAME='your-explicit-local-model:tag'
export PAPER_WORK_LEASE_SECONDS=60
# Set JWT_SECRET_KEY securely via your environment; do not echo it.
python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

The runtime refuses unconfigured/malformed/production composition or privileged DB role. There is no legacy executor fallback. Health is authoritative for selected mode and currently available dependencies; aggregate readiness holds the entire configured paper composition if an identified dependency is unavailable. Actual local provider/model service isolation and security are operator prerequisites. The runtime uses real wall-clock seconds for operational worker lease fencing/recovery (renewed by the same lifecycle); paper offer expiry remains in explicit paper-world units, not wall-time financial semantics. General live financial time/provider credential semantics are not qualified.

## Fresh local paper tenant setup
For a migrated new database, run the ordinary ASGI entry point with CANONICAL_RUNTIME_MODE=disabled on loopback; operational routes are held. Use existing /api/v1/auth/register to create a new isolated tenant and /api/v1/auth/login for identity. Public registration cannot attach a user to an existing tenant. Stop setup-only process. Once explicit tenant, permitted local principal and model config are known, run **locally as operator** with the restricted paper DB credentials and the paper environment:
```bash
python -m scripts.provision_paper --tenant YOUR_TENANT --principal YOUR_EXISTING_USER \
  --agent paper-actor --confirm-paper-only
```
It atomically creates the original paper book (500 simulated USD capital, 10 simulated USD reserve), existing agent/asset and existing scoped governance research/report lane. Repeating exact setup is a read-only confirmation; conflicting existing history/authority is refused. It does not grant publishing, autonomous acquisition, actual payments or general enterprise permissions. Additional lanes need explicit delegated policy review at the existing owner. Configured mode accepts authentic login/refresh/logout; arbitrary registration is disabled. If the local model/gateway are unavailable or mismatched, no success is invented and no unqualified remote model fallback is allowed.

Read canonical state through authenticated /api/v1/revenue/dashboard or the existing CLI:
```bash
python -m cli.omnipath enterprise
```

## Qualification
R4 simulations start actual independent gateway/model services, native PostgreSQL and JetStream, and the ordinary uvicorn backend.main:app process with explicit environment/configuration. The controlled Ollama protocol test service returns constructed responses; real model reasoning, real provider/custodial integrations, operating-model replacement and production hardening still require qualification. See R4 sealed forecasts, evidence packet and report. Do not point the simulation runner at operational databases or accounts.

## R5: operation-scoped model dependency

The configured Ollama URL and model name are still explicit, loopback-only and
validated. They must not silently resolve to a remote provider. The model may be
temporarily unavailable without holding the entire configured application.
`GET /health` distinguishes service readiness from `model_available`;
inventory readiness is not a guarantee that inference will respond or succeed.

If the model inventory is unavailable **before** admission, a single fully
resolved no-contact research request of at most ten records and without a
caller-specified credit budget can use the existing ILE mechanisms and scoped,
independent paper inventory directly. The chosen `execution=ile_read_only`
contract is sealed in the ordinary canonical intent. It invokes no model, does
not synthesize sources, respects actual governance and effect fencing, and
returns independently checked records, source reference fields and digest.
Unsupported scope remains blocked. A malformed or negative model reply never
becomes a native pass. A model-bound operation is held while its model is
unavailable; an admitted operation is not silently reinterpreted on retry.
A bounded native result still incurs the same paper work expense, with no
financial or live-provider authority. Existing model-based workforce planning,
specialized roles and economic cycles still require a model.

Use the ordinary authenticated mission view; a native successful result includes
`model_used=false`, and the API and UI expose paper cents separately from credits.
Operational timestamps are obtained from the existing committed event projection,
not a simulated calendar date. These are development qualifications only.

## R6: evidence-scoped native learning

A failed native task is not blanket negative evidence for the researcher's
capability. Independently verified failed fulfillment is retained against
the attempt; only a receipt-bound, independently re-read scoped inventory
shortfall establishes a source limitation. The current observed source must
still match the exact learned snapshot before later work can be held.
The existing canonical admission and schedule owners make that operation-level
hold after governance. The held request creates no command, consumes no nominal
occurrence and incurs no new paper expense. A changed independent source allows
the normal scheduler to resume the existing work without expanding authority.

Existing R5 native false-negative capability observations are withdrawn only
when the exact old observation binds the same independently verified failed
receipt. They remain in historical evidence; the successor scope observation
has its own identity. Old partial-result receipts without bound inventory cannot
be retrospectively marked as source shortages. Both binary support and bound
qualification fail closed if the existing induction budget is truncated.

Operationally this is bounded. The R6 no-model evaluator starts an actual
application with a reserved but non-listening model port, uses independent
paper inventory, and measures real recurring work and evidence. Durable learning
currently has explicit limits of 4096 observations, 2 MB encoded ledger and
the configured induction work budgets. A full ledger can prevent new evidence
from materializing even if work executes; indefinite retention and compaction
are not qualified. Lexical discovery still requires the existing resource
operator to initiate a candidate, qualify it against the frozen reference,
and use separate reviewer and authority signatures before activation.

### Explicit model-free operation (A1 Round 7)

For the restricted paper runtime, set `PAPER_MODEL_MODE=disabled` and leave
`PAPER_MODEL_NAME` and `PAPER_MODEL_URL` empty. The normal application
constructs no model client in this mode. Configured mode remains the default;
its existing exact model and loopback URL requirements remain unchanged.
Do not leave contradictory model settings when disabling the model.
Known native research, typed numeric and paper-financial summaries, static
restricted arithmetic function candidates, verified-report workforce and newly
sealed bounded paper economic schedules can proceed without a model response.
Existing model-bound schedules are not silently reinterpreted. Unresolved
instructions, general code, arbitrary publication and unqualified external
providers remain outside these contracts. Financial figures remain paper only.
An authenticated enterprise dashboard reports ILE learning-storage pressure;
new native root admission holds at the conservative reserve boundary rather
than silently promising continuing learning after the finite evidence store
is full. Existing evidence, terminal readback and reconciliation remain intact.

### Actual public read-only source qualification (A1 Round 8)
Use a fresh, explicitly delegated paper tenant, not a fixture tenant with old command/schedule history.
Set `PAPER_MODEL_MODE=disabled`, empty `PAPER_MODEL_NAME` and `PAPER_MODEL_URL`, and
`PAPER_RESEARCH_SOURCE=austin_issued_permits`. Default source remains `fixture`.
The existing tenant governance configuration must name
`paper_research_source=austin_issued_permits` and delegate `public_source_read`
under the existing policy/role owner. No startup autoprovision or public effect grant.
`PAPER_PUBLIC_SOURCE_PROXY` is optional: if required by the operator's environment,
supply a literal loopback HTTP proxy origin; no credentials/redirects or generic egress.
TLS remains verified with the host trust store. No proxy required on a normal direct
network. The only real upstream is the public City of Austin Issued Construction
Permits API at https://data.austintexas.gov/resource/3syk-w9eu.json . It sends
bounded GET queries for Austin HVAC-related mechanical permit or plumbing permit
contractor companies, scoped to a recent 90-day sample, max 100 rows and 10 distinct
names per execution. It requests explicit business fields only; no contact fields,
applicants, street addresses or free-form permit descriptions. The HVAC query requires
the provider description to contain HVAC, in addition to mechanical permit/trade and
contractor-city constraints. These are provider-listed businesses and permit facts,
not verified active license/quality, exhaustive availability or authorization to contact.
Discoveries never seed the isolated paper receipt gateway. A separate readback by
permit ID and the fixed predicate binds the same source fields through canonical
acceptance. A bounded 90-second readback cache may avoid repeated independent proof
traversal requests; fresh discovery invalidates relevant cache entries. Actual source
last-read and request counters are exposed by health; status is an observed read,
not a continuously guaranteed upstream availability claim. Historic verified
learning is retained without endlessly requerying the mutable source. New work
reads the actual upstream; a source outage yields a no-effect receipt before a
successful result, not fixture data. Actual research and reports only; commercial
schedules, offers, external publication/contact and generic source/LLM fallback
remain disabled in this profile. Paper charges still belong to the separate
isolated paper book, never actual payment. No production activation.

For a newly registered isolated tenant, with the environment selections above,
the existing operator CLI provisions the public source explicitly:
```bash
python -m scripts.provision_paper --tenant YOUR_TENANT --principal YOUR_EXISTING_USER \
  --agent paper-actor --confirm-paper-only --research-source austin_issued_permits \
  --confirm-public-read-only
```
The operator stores the existing required agent model label as `ile-native`
in disabled mode (not a model name or a model client), grants only the
public-read and coordinate operations, and preserves the one-time paper genesis
and exact replay/authority refusal contracts. It cannot silently convert a
pre-existing fixture tenant or activate commercial/publication operations.
