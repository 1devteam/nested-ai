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

## Persistence and isolation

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
