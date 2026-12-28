# Nested A1 local realization (R8)

This is a restricted first local release, not production. The model is **disabled**
and actual research reads City of Austin public permit records. The independent
loopback paper receipt service is only a simulator of receipts/economics; it is
never the source of the business records. No live payment, outreach or publishing.

## Clean Ubuntu / WSL checkout

Requirements: Python 3.12 with venv, Docker Engine + Compose plugin, Node.js 20+
and npm; direct HTTPS access to data.austintexas.gov with ordinary CA verification.
Do not reuse an existing .env or database. On Windows run these commands inside
your Ubuntu/WSL terminal. Check Docker access first.

```bash
docker compose version
python3.12 --version
node --version
mkdir -p ~/projects
cd ~/projects
git clone --branch integration/ile-tenant-observation-store https://github.com/1devteam/nested-ai.git nested-a1
cd nested-a1
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements-a1-lock.txt
(cd frontend && npm ci)
.venv/bin/python -m scripts.start_a1_local
```

Choose a new local login email and password when prompted. Open
http://127.0.0.1:13000 and sign in. API http://127.0.0.1:18000/health should show
paper mode and model_mode disabled. Use agent `paper-actor` for the first mission:

> Find 2 HVAC companies in Austin. Do not contact anyone.

Observe completion, records, actual source references and paper—not real—cost.
A valid source outage yields no-effect failure, not invented records. No model
need be installed. This is a bounded actual source capability, not general
unrestricted natural-language intelligence.

## Docker-free Ubuntu / WSL startup

For a machine where Docker Desktop is unavailable, install the native Ubuntu
packages once (no Docker engine, Docker context, Docker socket or Desktop
integration is required):

```bash
sudo apt update
sudo apt install -y postgresql-16 nats-server
cd ~/projects/nested-a1
git pull --ff-only origin integration/ile-tenant-observation-store
.venv/bin/python -m scripts.start_a1_local --native-services
```

If this is a fresh clone, install Python and frontend dependencies using the
previous section before the final command. Run the launcher as your normal user,
not sudo. It locates PostgreSQL 16/17 and NATS binaries, initializes a separate
private cluster with SCRAM authentication, starts both services only on the
dedicated loopback ports 15473/14273 and uses the existing authenticated
application, paper receipt owner and local browser. The system PostgreSQL
cluster and the system NATS service are not used, changed or stopped.

Native mode writes a separate private `.a1-local-native/` tree (including
PostgreSQL data, JetStream, receipts, credentials and logs). Failed prior Docker
setup in `.a1-local/` remains untouched. This is a separate local installation,
not migration of existing operational Docker data. Always restart using
`--native-services`; Ctrl-C stops all its child processes, including PostgreSQL
and NATS, while preserving the data. A configured cluster cannot be silently
recreated or switched to another PostgreSQL major. An occupied port refuses
startup without stopping the other process.

The exact same mission and browser instructions apply: http://127.0.0.1:13000,
agent `paper-actor`, model disabled, actual read-only Austin permit research,
paper-only economics. Ubuntu 24.04 packages use PostgreSQL 16 and NATS 2.10.x.
The native transport qualification used PostgreSQL 17.12 and NATS 2.10.27; the
first Ubuntu package-version startup should be checked before making stronger
claims.

## Persistence and isolation (Docker transport)

Dedicated random Docker Compose project (PostgreSQL and NATS), loopback-only
ports 15473/14273, API 18000, UI 13000 and paper receipt service 19001. Data and
credentials are persisted separately in the dedicated named volumes and private
`.a1-local/` (mode 0700); back them up together. Do not commit the directory,
delete volumes or copy operational credentials into this checkout. Existing
Ajenda and Nested services and databases are untouched. The launcher uses the
existing explicit migration owner/runtime split and existing operator bootstrap,
and does not provision again after successful setup.

Ctrl-C stops the foreground frontend, normal ASGI API and local paper receipt
service. PostgreSQL and NATS remain running; subsequent launcher runs use the
same state. To stop only those two containers without deleting data:

```bash
.venv/bin/python - <<'PY'
from scripts.start_a1_local import STATE, read_private, compose
compose(read_private(STATE / "state.json"), "stop")
PY
```

Resume with `.venv/bin/python -m scripts.start_a1_local`. No volume reset, force
push, UI internet exposure or live financial action. This convenience launcher
targets local trusted single-operator development; Docker deployment, production
security and general live providers require separate qualification.

## Qualification of this launcher

Cloud witness: the launcher created a fresh database and restricted login role,
applied all 11 migrations, registered a local operator, provisioned the native
public-read tenant, started the ordinary API and frontend proxy with no model,
then restarted against the same persistent state. The authenticated mission
returned two actual independently checked Austin HVAC company records with
`model_used=false`. The frontend production build also passed. The cloud
witness used actual native PostgreSQL 17.12 and NATS 2.10.27 instead of Docker;
the Docker Compose transport itself still needs the first operator-machine
startup check. The prior selected R8 source has 10 independently witnessed
histories / 498 checks and 113 focused unit passes. No full production claim.

Native-mode direct entrypoint qualification: `python -m scripts.start_a1_local
--native-services` initialized and migrated a fresh private cluster, started
actual PostgreSQL 17.12 / NATS 2.10.27 without invoking Docker, authenticated
the operator, completed a real two-company Austin HVAC mission with
`model_used=false`, shut down both native services cleanly, restarted, and
read the same completed mission using the same local login. No new runtime
owner or source adapter was added. No actual commercial actions or income.

## Public homepage research (one delegated class of work)

The original Austin scope needed a geographic category and quantity; an
explicit homepage locator is a distinct document objective in the same ILE
cooperation and the same canonical read-only execution/receipt lifecycle. This
is not general search discovery, authenticated browsing or arbitrary scripts.

To delegate the public HTTPS homepage service-research capability once, stop
the running native launcher with Ctrl-C, pull the updated branch, then run:

```bash
cd ~/projects/nested-a1
git pull --ff-only origin integration/ile-tenant-observation-store
.venv/bin/python -m scripts.start_a1_local --native-services --allow-public-web-research
```

It updates only the existing tenant's restricted public read authority after an
explicit operator confirmation flag. No new book, tenant, agent or database
schema. Subsequent ordinary native launcher starts retain the grant. Every
website is not individually allowlisted: the supported class is explicit HTTPS
homepages with public global-unicast DNS addresses, port 443, pinned IP
connection and hostname TLS validation, no redirects, credentials, scripts,
subresources, forms, query strings, deep paths, private addresses or contact.
A site without an extractable main service section is held. Selection of
website-service text is deterministic; it reports source self-description,
not validated business claims or an inferred general understanding.

First mission (existing paper-actor):

> Read the public homepage of https://1devteam.com and report what services 1DevTeam offers. Do not contact anyone or submit any forms.

Canonical mission acceptance independently rereads the exact public homepage
and binds its projected service evidence. A short independent readback cache
may serve repeated proof traversal (fresh discovery always invalidates the
selected document). Website request counters are separate from Austin permit
counters. The website reader uses a direct public DNS/TLS connection; it does
not implicitly trust the permit provider's configured loopback proxy.

### R9 qualification boundary

The native configured application first rejected website research before
delegation, then completed and retained an actual Austin permit mission.
After the explicit class grant on the existing tenant, a separate actual
HTTPS discovery and independent readback of 1devteam.com's public homepage
produced the site's Software & systems, Products and Applied R&D sections.
Website counters: 1 discovery, 1 readback, 0 cache hits at completion.
The verified receipt remained readable after restarting; two corresponding
receipt-bound ILE observations were persisted with supporting polarity.
This is evidence of retained experience, not a claim of generalized learning
from one mission. Private addresses and extra contact actions were held.

The cloud witness uses a **test-only trusted proxy transport substitution**
for the selected actual homepage, because direct DNS is unavailable in that
cloud environment. Native PostgreSQL/NATS, normal ASGI, authorization,
interpretation, receipt and learning mechanisms are actual. Direct pinned
DNS/TLS is separately checked with controlled transport tests; the operator
machine's actual direct HTTPS run remains the final qualification. There is no
proxy fallback, no test shim, and no fixture website content in the shipped
launcher. 126 selected regression tests and frontend build passed.

### Local browser session renewal

A browser signed in before this update must sign in once again: the existing
auth store now retains access and refresh credentials in same-tab session
storage, not the previous duplicated persistent access-token keys.
The existing server refresh endpoint renews a valid session on a 401, with
one shared renewal across simultaneous requests. Only reads, idempotency-keyed
operations and idempotent logout are retried; unkeyed mutations require an
explicit manual retry. A rejected refresh returns the user to sign-in rather
than inventing an empty agent list. Logout revokes the current access credential
and the matching supplied refresh credential, not a different login session.
No database migration or change to research/financial authority.

Qualified with an ordinary native PostgreSQL/NATS/ASGI instance and actual
Chromium: a deliberately expired access token produced 401, the browser made one
real server refresh, and the existing authorized agent reappeared. Logout revoked
both this session's access and refresh tokens; a separate login remained valid.
Controlled UI tests also verified rejected renewal and the existing mission UI.

### R10: public document research (model remains disabled)

Public homepage service research remains unchanged. A separately delegated
public document class opens ordinary explicit HTTPS page paths on public
hosts, using the same ILE interpretation, canonical work owner, public
provider, independent read-back and receipt-bound observations. It does not
require registering every individual URL.

For an existing local installation, stop the launcher, pull the selected
branch, and start once with the explicit class delegation:

```bash
cd ~/projects/nested-a1
.venv/bin/python -m scripts.start_a1_local --native-services --allow-public-document-research
```

Subsequent starts only need `--native-services`. The private state, tenant
and paper accounting history are retained. The explicit delegation calls the
existing operator provisioning authority, not a second policy engine. A
previous homepage-only grant cannot authorize general documents.

Example mission:

> Read the public page at https://www.iana.org/domains/reserved and report its contents. Do not contact anyone.

The result is an attributed, bounded selection of headings, paragraphs and
list items (prefer the page's main/article region; otherwise body text).
It is not an exhaustive or inferential summary. Case-sensitive URL paths
remain intact; redirects, credentials, query strings, ambiguous encoded
paths, administrative/effect-oriented endpoints, non-global DNS addresses,
forms, scripts, and subordinate requests remain outside authority. No
general search-engine discovery or crawling, external writes, real income,
or customer communication is asserted. Actual application health exposes
whether document research is configured and the observed discovery/read-back
counts. The direct network transport still requires reachable DNS and verified
TLS on the operator machine.

## R38 release: upgrade an existing native installation in place

R38 carries the reconstructed memory, scoped proof, evidence-readback and native
business workflow from the selected simulations. The actual public-data
configuration remains read-only and model-disabled; paper commercial operation
is a separate isolated configuration, not a live customer or payment adapter.

Stop the running launcher cleanly with Ctrl-C. Make sure this is the original
checkout containing your private `.a1-local-native/state.json` (do not print it).
Update the code to the approved release, leaving that directory intact. Do not
run git clean, remove the database or initialize a new profile. Then use:

```bash
cd ~/projects/nested-a1
git status --short
.venv/bin/python -m pip install -r requirements-a1-lock.txt
(cd frontend && npm ci)
.venv/bin/python -m scripts.start_a1_local --native-services --upgrade-existing
```

The explicit upgrade takes an owner-only stopped-state backup beside the checkout
before starting PostgreSQL or NATS, including PostgreSQL, JetStream, paper
receipts, private credentials, and login state. Keep that backup private; do not
upload or commit it. It requires sufficient free disk space. The launcher uses
the existing database owner for the migration and grants the restricted runtime
role only its required indexed-memory access; the schema change backfills a
read index of the original immutable observation rows. Existing observations,
withdrawals, login and receipts are not replaced. A failure stops startup and
retains the backup; do not remove or reinitialize the original state. Ordinary
startup after upgrade is `--native-services` alone.

For rollback, first stop the launcher and preserve the entire current state
directory under a different name. Restore the complete stopped-state backup
to the original private directory and check out the matching previous commit.
Do not downgrade or delete a live database. This flag is intentionally native
only: Docker installations require an operator-controlled stopped backup of
their database and broker volumes, private state and explicit owner migration
before starting the upgraded application.

Verify API health returns HTTP 200, canonical paper mode and disabled model,
then sign in with your existing local login. Read a previous completed mission;
run a new research objective, e.g. "Find 2 plumbing companies in Austin. Do not
contact anyone." Confirm actual source references and no real-income claim.
The release does not authorize contacting prospects, accepting live payments,
or exposing the native services publicly.
