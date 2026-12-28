"""Operator convenience launcher for A1 public-source, model-disabled local operation.

No new runtime, governance, source or financial mechanism. Uses exact existing
entrypoints. Never points at an existing .env/database, never removes volumes.
Run with an isolated checkout and a Python 3.12 environment.
"""
from __future__ import annotations

import argparse
import fcntl
import getpass
import json
import os
from pathlib import Path
import secrets
import shutil
import signal
import socket
import subprocess
import sys
import time

import httpx
import psycopg2

ROOT = Path(__file__).resolve().parents[1]
STATE = ROOT / ".a1-local"
API = "http://127.0.0.1:18000"
UI = "http://127.0.0.1:13000"
GATEWAY = "http://127.0.0.1:19001"
DB_PORT = 15473
NATS = "nats://127.0.0.1:14273"
SOURCE = "austin_issued_permits"
OWNER = "nested_a1_owner"
RUNTIME = "nested_a1_runtime"
DB = "nested_a1"


def save_private(path, data):
    if path.is_symlink():
        raise RuntimeError("Refusing symlinked private state")
    tmp = path.with_name(path.name + "." + secrets.token_hex(6))
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as stream:
        json.dump(data, stream)
        stream.flush()
        os.fsync(stream.fileno())
    tmp.replace(path)


def read_private(path):
    if path.is_symlink() or path.stat().st_mode & 0o077:
        raise RuntimeError("Private state must be non-symlink and owner-only")
    return json.loads(path.read_text())


def local_env():
    keep = {"PATH", "HOME", "USER", "LOGNAME", "LANG", "TERM", "TZ",
            "SSL_CERT_FILE", "SSL_CERT_DIR", "DOCKER_HOST", "DOCKER_CONTEXT",
            "DOCKER_CONFIG", "XDG_RUNTIME_DIR"}
    return {k: v for k, v in os.environ.items() if k in keep or k.startswith("LC_")} | {
        "NO_PROXY": "localhost,127.0.0.1,::1", "no_proxy": "localhost,127.0.0.1,::1",
        "PYTHONDONTWRITEBYTECODE": "1", "LANGCHAIN_TRACING_V2": "false",
        "LANGSMITH_TRACING": "false",
    }


def db_url(user, password):
    return f"postgresql://{user}:{password}@127.0.0.1:{DB_PORT}/{DB}"


def app_env(state, *, configured):
    return local_env() | {
        "ENVIRONMENT": "staging", "DEBUG": "false",
        "DATABASE_URL": db_url(RUNTIME, state["runtime_password"]),
        "JWT_SECRET_KEY": state["jwt"], "SECRET_KEY": state["app_secret"],
        "RATE_LIMIT_ENABLED": "false", "OTEL_ENABLED": "false",
        "NATS_ENABLED": "true", "NATS_URL": NATS,
        "CANONICAL_RUNTIME_MODE": "paper" if configured else "disabled",
        "CANONICAL_TENANTS": json.dumps([state["tenant"]]) if configured else "[]",
        "CANONICAL_BROKER_NAMESPACE": state["project"].replace("-", "_"),
        "PAPER_GATEWAY_URL": GATEWAY,
        "PAPER_GATEWAY_CREDENTIAL_FILE": str(STATE / "runtime-credentials.json"),
        "PAPER_MODEL_MODE": "disabled", "PAPER_MODEL_NAME": "", "PAPER_MODEL_URL": "",
        "PAPER_RESEARCH_SOURCE": SOURCE,
        "PAPER_PUBLIC_WEBSITE_READ": "true" if state.get("public_web_research") else "false",
        "PAPER_PUBLIC_DOCUMENT_READ": "true" if state.get("public_document_research") else "false",
        "PAPER_PUBLIC_SOURCE_PROXY": os.environ.get("NESTED_A1_PUBLIC_SOURCE_PROXY", ""),
        "PAPER_WORK_LEASE_SECONDS": "60",
    }


def compose(state, *args):
    docker_env = local_env()
    if docker_env.get("DOCKER_HOST"):
        endpoint = docker_env["DOCKER_HOST"]
    else:
        endpoint = subprocess.check_output(
            ["docker", "context", "inspect", "--format", "{{.Endpoints.docker.Host}}"],
            env=docker_env, text=True,
        ).strip()
    if not endpoint.startswith(("unix://", "npipe://")):
        raise RuntimeError("Local Docker Unix socket required; refusing remote Docker endpoint")
    subprocess.run(
        ["docker", "compose", "-p", state["project"], "-f",
         str(ROOT / "docker-compose.a1-local.yml"), *args],
        cwd=ROOT, env=docker_env | {"A1_DB_PASSWORD": state["db_password"]}, check=True,
    )


def db_ready(state):
    for _ in range(90):
        try:
            return psycopg2.connect(db_url(OWNER, state["db_password"]), connect_timeout=1)
        except psycopg2.OperationalError:
            time.sleep(1)
    raise RuntimeError("Dedicated PostgreSQL did not become ready")


def schema_revisions(state):
    """Read the exact known migration revision using the existing database owner."""
    from contextlib import closing
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    cfg = Config()
    cfg.set_main_option("script_location", str(ROOT / "alembic"))
    expected = set(ScriptDirectory.from_config(cfg).get_heads())
    with closing(db_ready(state)) as conn, conn.cursor() as cur:
        cur.execute("SELECT version_num FROM alembic_version")
        actual = {row[0] for row in cur.fetchall()}
    return actual, expected


def backup_stopped_native_state():
    """A reversible, owner-only copy outside the checkout before schema changes."""
    if (STATE / "postgres" / "postmaster.pid").exists():
        raise RuntimeError("Stop the existing private PostgreSQL cleanly before upgrade")
    if not (STATE / "postgres" / "PG_VERSION").is_file() or not (STATE / "jetstream").is_dir():
        raise RuntimeError("Existing native state is incomplete; restore it before upgrade")
    for directory, dirs, files in os.walk(STATE, followlinks=False):
        if any((Path(directory) / entry).is_symlink() for entry in (*dirs, *files)):
            raise RuntimeError("Symlinked native state requires an operator-managed backup")
    name = f"{ROOT.name}-a1-native-backup-{time.strftime('%Y%m%d-%H%M%S')}-{secrets.token_hex(4)}"
    target = ROOT.parent / name
    partial = target.with_name(target.name + ".partial")
    # Copy only while holding the launcher lock and before starting native services.
    # Preserve all existing data and credentials; never overwrite a previous backup.
    shutil.copytree(STATE, partial, ignore=shutil.ignore_patterns("launcher.lock"))
    partial.chmod(0o700)
    partial.rename(target)
    print(f"Private stopped-state backup: {target}", flush=True)
    return target


def configure_database(state):
    """Same migration/grant contract as the selected native service witness."""
    env = app_env(state, configured=False) | {
        "DATABASE_URL": db_url(OWNER, state["db_password"]), "NATS_ENABLED": "false",
    }
    subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=ROOT,
                   env=env, check=True)
    from contextlib import closing
    with closing(db_ready(state)) as conn, conn, conn.cursor() as cur:
        cur.execute("SELECT rolsuper,rolcreatedb,rolcreaterole,rolbypassrls,rolinherit "
                    "FROM pg_roles WHERE rolname=%s", (RUNTIME,))
        existing = cur.fetchone()
        if existing is None:
            cur.execute("CREATE ROLE nested_a1_runtime LOGIN NOSUPERUSER NOCREATEDB "
                        "NOCREATEROLE NOBYPASSRLS NOINHERIT PASSWORD %s",
                        (state["runtime_password"],))
        elif any(existing):
            raise RuntimeError("Unexpected runtime role privileges; refusing setup")
        cur.execute("GRANT USAGE ON SCHEMA public TO nested_a1_runtime")
        cur.execute("GRANT SELECT,INSERT,UPDATE,DELETE ON ALL TABLES IN SCHEMA public TO nested_a1_runtime")
        cur.execute("REVOKE DELETE ON execution_records,execution_delivery_acks FROM nested_a1_runtime")
        cur.execute("REVOKE UPDATE ON execution_delivery_acks FROM nested_a1_runtime")
        cur.execute("REVOKE UPDATE,DELETE ON governance_audit_events,event_store FROM nested_a1_runtime")
        cur.execute("REVOKE INSERT,UPDATE,DELETE ON missions,scheduled_jobs FROM nested_a1_runtime")
        cur.execute("REVOKE UPDATE,DELETE ON ile_observation_records,ile_observation_withdrawals,"
                    "ile_observation_index FROM nested_a1_runtime")
        cur.execute("GRANT USAGE,SELECT ON ALL SEQUENCES IN SCHEMA public TO nested_a1_runtime")
    with closing(psycopg2.connect(db_url(RUNTIME, state["runtime_password"]), connect_timeout=3)):
        pass


def check_ports(*extra):
    for port in (13000, 18000, 19001, *extra):
        with socket.socket() as probe:
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                probe.bind(("127.0.0.1", port))
            except OSError as exc:
                raise RuntimeError(f"Local port {port} is occupied; no existing process was stopped") from exc


def spawn(children, name, command, env, cwd=ROOT):
    with (STATE / (name + ".log")).open("ab") as log:
        child = subprocess.Popen(command, cwd=cwd, env=env, stdout=log, stderr=subprocess.STDOUT)
    children.append(child)
    return child


def native_tools(pg_data):
    """Resolve installed binaries, retaining the cluster's original major."""
    pinned = (pg_data / "PG_VERSION").read_text().strip() if (pg_data / "PG_VERSION").is_file() else None
    override = os.environ.get("NESTED_A1_PG_BIN")
    candidates = (
        [Path(override)] if override else
        sorted(
            (path.parent for path in Path("/usr/lib/postgresql").glob("*/bin/postgres")),
            key=lambda path: int(path.parent.name) if path.parent.name.isdigit() else 0,
            reverse=True,
        )
    )
    if not candidates and shutil.which("postgres"):
        candidates = [Path(shutil.which("postgres")).parent]
    env = local_env()
    if os.environ.get("LD_LIBRARY_PATH"):
        env["LD_LIBRARY_PATH"] = os.environ["LD_LIBRARY_PATH"]
    for pgbin in candidates:
        if not all((pgbin / name).is_file() for name in ("postgres", "initdb")):
            continue
        version = subprocess.check_output([str(pgbin / "postgres"), "--version"], env=env, text=True).strip()
        major = version.split()[-1].split(".")[0]
        if major in {"16", "17"} and (pinned is None or major == pinned):
            break
    else:
        raise RuntimeError("Install PostgreSQL 16 or 17; an existing private cluster requires its original major")
    natsbin = os.environ.get("NESTED_A1_NATS_BINARY") or shutil.which("nats-server")
    if not natsbin or not Path(natsbin).is_file():
        raise RuntimeError("Install nats-server with JetStream support")
    if not Path(natsbin).is_absolute() or not pgbin.is_absolute():
        raise RuntimeError("Native service executable paths must be absolute")
    return pgbin, str(natsbin), env


def start_native_services(state, children):
    """Native transport only. Never touch a system cluster or system service."""
    from contextlib import closing
    from psycopg2 import sql

    if os.geteuid() == 0:
        raise RuntimeError("Run Nested as your normal user, not sudo/root")
    pg_data = STATE / "postgres"
    jetstream = STATE / "jetstream"
    for path in (pg_data, jetstream):
        if path.is_symlink():
            raise RuntimeError("Refusing symlinked native data directory")
        if path.exists() and (not path.is_dir() or path.stat().st_mode & 0o077):
            raise RuntimeError("Native data directories must be owner-only")
    if state["configured"] and (not (pg_data / "PG_VERSION").is_file() or not jetstream.is_dir()):
        raise RuntimeError("Configured native service data is missing. Restore it; no automatic reinitialization.")
    pgbin, natsbin, env = native_tools(pg_data)
    if not (pg_data / "PG_VERSION").is_file():
        if pg_data.exists() and any(pg_data.iterdir()):
            raise RuntimeError("Incomplete native PostgreSQL directory; preserve it for inspection")
        # The password is never sent on the command line or retained in an init file.
        pw = STATE / ("pg-init-" + secrets.token_hex(8))
        fd = os.open(pw, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        try:
            with os.fdopen(fd, "w") as stream:
                stream.write(state["db_password"] + "\n")
            command = [
                str(pgbin / "initdb"), "-D", str(pg_data), "--username=" + OWNER,
                "--auth-local=scram-sha-256", "--auth-host=scram-sha-256",
                "--pwfile=" + str(pw), "--no-locale", "-E", "UTF8",
            ]
            if os.environ.get("NESTED_A1_PG_SHARE"):
                command += ["-L", os.environ["NESTED_A1_PG_SHARE"]]
            with (STATE / "postgres-init.log").open("ab") as log:
                subprocess.run(command, cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT, check=True)
        finally:
            pw.unlink(missing_ok=True)

    postgres = spawn(children, "postgres", [
        str(pgbin / "postgres"), "-D", str(pg_data), "-h", "127.0.0.1", "-p", str(DB_PORT),
        "-c", "unix_socket_directories=", "-c", "max_connections=100",
    ], env)
    connection = None
    for _ in range(120):
        if postgres.poll() is not None:
            raise RuntimeError("Private PostgreSQL exited; inspect postgres.log")
        try:
            connection = psycopg2.connect(
                host="127.0.0.1", port=DB_PORT, user=OWNER, password=state["db_password"],
                dbname="postgres", connect_timeout=1,
            )
            break
        except psycopg2.OperationalError:
            time.sleep(0.25)
    if connection is None:
        raise RuntimeError("Private PostgreSQL did not become ready")
    with closing(connection) as conn:
        conn.autocommit = True
        with conn.cursor() as cur:
            cur.execute("SELECT 1 FROM pg_database WHERE datname=%s", (DB,))
            if not cur.fetchone():
                if state["configured"] or state.get("tenant"):
                    raise RuntimeError("Previously configured native database is missing; refusing to recreate")
                cur.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(DB)))
    jetstream.mkdir(mode=0o700, exist_ok=True)
    broker = spawn(children, "nats", [
        natsbin, "-js", "-a", "127.0.0.1", "-p", "14273", "-sd", str(jetstream),
    ], env)
    for _ in range(120):
        if broker.poll() is not None:
            raise RuntimeError("Private NATS exited; inspect nats.log")
        try:
            with socket.create_connection(("127.0.0.1", 14273), timeout=0.5) as connection:
                if connection.recv(4096).startswith(b"INFO "):
                    return postgres, broker
        except OSError:
            pass
        time.sleep(0.25)
    raise RuntimeError("Private NATS did not become ready")


def stop(child):
    if child.poll() is None:
        child.terminate()
        try:
            child.wait(20)
        except subprocess.TimeoutExpired:
            child.kill()
            child.wait()


def wait_http(client, child, url, expected, timeout=60):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if child.poll() is not None:
            raise RuntimeError(f"Local process exited; check {STATE.name} logs")
        try:
            response = client.get(url)
            if response.status_code == expected:
                return response
        except httpx.HTTPError:
            pass
        time.sleep(0.25)
    raise RuntimeError(f"Timed out waiting for {url} (expected {expected})")


def start_api(children, state, configured):
    return spawn(children, "api", [
        sys.executable, "-m", "uvicorn", "backend.main:app", "--host", "127.0.0.1",
        "--port", "18000", "--no-access-log",
    ], app_env(state, configured=configured))


def register(client, children, state):
    setup = start_api(children, state, False)
    try:
        wait_http(client, setup, API + "/health", 503)
        email = input("Local Nested login email: ").strip()
        password = getpass.getpass("Choose local Nested password: ")
        if len(password) < 12 or len(password.encode()) > 72:
            raise RuntimeError("Use 12–72 UTF-8 bytes for your password")
        response = client.post(API + "/api/v1/auth/register", json={
            "email": email, "password": password, "name": "Nested operator",
        })
        if response.status_code == 201:
            record = response.json()
            state["tenant"], state["principal"] = record["tenant_id"], record["id"]
        else:
            # An interrupted setup can recover its previously created local identity.
            result = client.post(API + "/api/v1/auth/login", json={
                "email": email, "password": password,
            })
            if result.status_code != 200:
                raise RuntimeError(f"Local registration not accepted (HTTP {response.status_code})")
            record = result.json()
            state["tenant"], state["principal"] = record["tenant_id"], record["user_id"]
        save_private(STATE / "state.json", state)
    finally:
        stop(setup)


def main():
    global STATE
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--native-services", action="store_true",
                        help="Launch private PostgreSQL and NATS processes, without Docker")
    parser.add_argument("--allow-public-web-research", action="store_true",
                        help="Explicitly delegate read-only public HTTPS homepage research once")
    parser.add_argument("--allow-public-document-research", action="store_true",
                        help="Delegate public HTTPS document text research once")
    parser.add_argument("--upgrade-existing", action="store_true",
                        help="Back up stopped existing native state and explicitly migrate it")
    args = parser.parse_args()
    if args.upgrade_existing and not args.native_services:
        parser.error("--upgrade-existing requires --native-services; use the documented Docker backup/migration procedure for container data")
    if args.native_services:
        STATE = ROOT / ".a1-local-native"
    else:
        STATE = ROOT / ".a1-local"
    if (ROOT / ".env").exists() or (ROOT / ".env").is_symlink():
        raise RuntimeError("Use a fresh A1 checkout without an existing .env")
    if not (ROOT / "frontend/node_modules/.bin/vite").exists():
        raise RuntimeError("Install frontend dependencies first: cd frontend && npm ci")
    os.umask(0o077)
    STATE.mkdir(mode=0o700, exist_ok=True)
    if STATE.is_symlink() or STATE.stat().st_mode & 0o077:
        raise RuntimeError("Local state directory must be private and non-symlink")
    children = []
    with (STATE / "launcher.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        check_ports(*((DB_PORT, 14273) if args.native_services else ()))
        state_file = STATE / "state.json"
        if state_file.exists():
            state = read_private(state_file)
        else:
            state = {
                "project": "nested-a1-" + secrets.token_hex(5),
                **{key: secrets.token_urlsafe(36) for key in
                   ("db_password", "runtime_password", "jwt", "app_secret", "gateway_key")},
                "configured": False,
            }
            save_private(state_file, state)
        if args.upgrade_existing:
            if not state["configured"]:
                raise RuntimeError("--upgrade-existing is only for a previously configured native installation")
            backup_stopped_native_state()
        try:
            services = start_native_services(state, children) if args.native_services else ()
            if not args.native_services:
                compose(state, "up", "-d")
            db_ready(state).close()
            with httpx.Client(trust_env=False, timeout=5) as client:
                if state["configured"]:
                    actual, expected = schema_revisions(state)
                    if actual != expected:
                        if not args.upgrade_existing:
                            raise RuntimeError("Existing database requires an explicit migration. "
                                               "Stop and restart with --native-services --upgrade-existing "
                                               "(native installer); no data was changed.")
                        configure_database(state)
                        if schema_revisions(state)[0] != expected:
                            raise RuntimeError("Migration head not verified; backup retained")
                    elif args.upgrade_existing:
                        # Retry after a previously committed migration/grant interruption.
                        configure_database(state)
                if not state["configured"]:
                    configure_database(state)
                    if not state.get("tenant"):
                        register(client, children, state)
                    creds = {state["tenant"]: state["gateway_key"]}
                    save_private(STATE / "gateway-credentials.json", creds)
                    save_private(STATE / "runtime-credentials.json", creds)
                    subprocess.run([
                        sys.executable, "-m", "scripts.provision_paper",
                        "--tenant", state["tenant"], "--principal", state["principal"],
                        "--agent", "paper-actor", "--confirm-paper-only", "--research-source",
                        SOURCE, "--confirm-public-read-only",
                    ], cwd=ROOT, env=app_env(state, configured=True), check=True)
                    state["configured"] = True
                    save_private(state_file, state)
                if args.allow_public_web_research or args.allow_public_document_research:
                    grant_state=state | {"public_web_research":True}
                    if args.allow_public_document_research:
                        grant_state["public_document_research"] = True
                    grant_flag = ("--delegate-public-document-read" if args.allow_public_document_research
                                  else "--delegate-public-website-read")
                    subprocess.run([sys.executable,"-m","scripts.provision_paper",
                        "--tenant",state["tenant"],"--principal",state["principal"],
                        "--agent","paper-actor","--confirm-paper-only","--research-source",SOURCE,
                        "--confirm-public-read-only",grant_flag],
                        cwd=ROOT,env=app_env(grant_state,configured=True),check=True)
                    state=grant_state
                    save_private(state_file,state)
                # Read existing private configuration on restart. Never reseed data.
                for name in ("gateway-credentials.json", "runtime-credentials.json"):
                    if read_private(STATE / name) != {state["tenant"]: state["gateway_key"]}:
                        raise RuntimeError("Local receipt credential mismatch")
                gateway = spawn(children, "paper-receipt", [
                    sys.executable, "-m", "simulations.a1r4.independent_service",
                    "--mode", "gateway", "--port", "19001", "--state", str(STATE / "gateway-state"),
                    "--credentials", str(STATE / "gateway-credentials.json"),
                    "--provider", str(STATE / "paper-receipts.sqlite3"),
                    "--log", str(STATE / "gateway-calls.jsonl"),
                ], local_env())
                # Existing paper-only service: no model process, fixture inventory, or live payments.
                for _ in range(80):
                    if gateway.poll() is not None:
                        raise RuntimeError("Paper receipt service exited")
                    try:
                        r = client.post(GATEWAY + "/v1/paper/health", json={
                            "tenant": state["tenant"], "args": [],
                        }, headers={"Authorization": "Bearer " + state["gateway_key"]})
                        if r.status_code == 200:
                            break
                    except httpx.HTTPError:
                        pass
                    time.sleep(0.25)
                else:
                    raise RuntimeError("Paper receipt service unavailable")
                api = start_api(children, state, True)
                health = wait_http(client, api, API + "/health", 200).json()
                if (health.get("mode") != "paper" or health.get("model_mode") != "disabled"
                        or health.get("research_source") != SOURCE
                        or health.get("source_data_mode") != "actual_public_read_only"):
                    raise RuntimeError("Unexpected runtime/model mode; refusing frontend startup")
                ui = spawn(children, "frontend", [
                    str(ROOT / "frontend/node_modules/.bin/vite"), "--config", "vite.a1.config.mjs",
                ], local_env(), ROOT / "frontend")
                wait_http(client, ui, UI, 200)
                wait_http(client, ui, UI + "/health", 200)
                print(f"Nested A1: {UI}  |  API: {API}  |  model: disabled", flush=True)
                print(f"Actual Austin public-source research. Paper economics only. Native services: {args.native_services}.", flush=True)
                print(f"Ctrl-C stops the app; data retained in {STATE.name}.", flush=True)
                while all(child.poll() is None for child in (*services, gateway, api, ui)):
                    time.sleep(1)
                raise RuntimeError(f"Local app process exited; inspect {STATE.name} logs")
        except KeyboardInterrupt:
            print("\nStopping local app (database and broker data preserved).", flush=True)
        finally:
            for child in reversed(children):
                stop(child)


if __name__ == "__main__":
    def interrupted(*_):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, interrupted)
    main()
