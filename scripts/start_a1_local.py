"""Operator convenience launcher for A1 public-source, model-disabled local operation.

No new runtime, governance, source or financial mechanism. Uses exact existing
entrypoints. Never points at an existing .env/database, never removes volumes.
Run with an isolated checkout and a Python 3.12 environment.
"""
from __future__ import annotations

import fcntl
import getpass
import json
import os
from pathlib import Path
import secrets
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
        cur.execute("GRANT USAGE,SELECT ON ALL SEQUENCES IN SCHEMA public TO nested_a1_runtime")
    with closing(psycopg2.connect(db_url(RUNTIME, state["runtime_password"]), connect_timeout=3)):
        pass


def check_ports():
    for port in (13000, 18000, 19001):
        with socket.socket() as probe:
            try:
                probe.bind(("127.0.0.1", port))
            except OSError as exc:
                raise RuntimeError(f"Local port {port} is occupied; no existing process was stopped") from exc


def spawn(children, name, command, env, cwd=ROOT):
    with (STATE / (name + ".log")).open("ab") as log:
        child = subprocess.Popen(command, cwd=cwd, env=env, stdout=log, stderr=subprocess.STDOUT)
    children.append(child)
    return child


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
            raise RuntimeError("Local process exited; check .a1-local logs")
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
        check_ports()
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
        try:
            compose(state, "up", "-d")
            db_ready(state).close()
            with httpx.Client(trust_env=False, timeout=5) as client:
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
                print("Actual Austin public-source research. Paper economics only. Ctrl-C stops the app.", flush=True)
                while all(child.poll() is None for child in (gateway, api, ui)):
                    time.sleep(1)
                raise RuntimeError("Local app process exited; inspect .a1-local logs")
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
