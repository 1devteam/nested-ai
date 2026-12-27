"""Two real transaction/storage alternatives for the same domain callbacks.

SQLite is an isolated development instrument, not a PostgreSQL deployment claim.
Both alternatives serialize writers; the partitioned rows variant limits reads to
one tenant and writes deltas. Complete snapshots belong to the observer only.
"""

from __future__ import annotations
from copy import deepcopy
from contextlib import closing
import json
import sqlite3
from pathlib import Path
from .lifecycle import Repository, canonical

TABLES = (
    "commands",
    "keys",
    "attempts",
    "effects",
    "receipts",
    "events",
    "schedules",
    "occurrences",
    "plans",
    "bindings",
    "books",
    "reservations",
    "journals",
    "proofs",
    "acceptances",
    "payment_receipts",
)
MUTABLE = {"commands", "effects", "schedules", "reservations"}


def empty():
    return {name: {} for name in TABLES}


def tenant_of(table, k, v):
    if table in (
        "plans",
        "books",
        "reservations",
        "journals",
        "proofs",
        "acceptances",
        "payment_receipts",
    ):
        return v["tenant"]
    if table in ("commands", "keys", "receipts", "schedules", "occurrences"):
        return json.loads(k)[0]
    if table == "bindings":
        return json.loads(json.loads(k)[0])[0]
    if table in ("attempts", "effects", "events"):
        return json.loads(v["command"])[0]
    raise ValueError("unknown table")


def scope_tenant(scope):
    if not scope:
        raise ValueError("explicit transaction scope required")
    if scope[0] in ("admission", "workforce", "paper", "payment", "evidence"):
        return scope[1]
    if scope[0] == "command":
        return json.loads(scope[1])[0]
    if scope[0] == "compensation":
        return scope[1]
    raise ValueError(f"unknown scope {scope[0]}")


def partition(state, tenant):
    return {
        t: {k: v for k, v in rows.items() if tenant_of(t, k, v) == tenant}
        for t, rows in state.items()
    }


def validate(before, after, tenant):
    if set(before) != set(after):
        raise ValueError("changed table inventory")
    for table in TABLES:
        if set(before[table]) - set(after[table]):
            raise ValueError("delete prohibited")
        for k, v in after[table].items():
            if k in before[table] and before[table][k] == v:
                continue
            if tenant_of(table, k, v) != tenant:
                raise ValueError("cross-tenant write")
            if k in before[table] and table not in MUTABLE:
                raise ValueError("immutable history changed")


class SQLiteCandidate(Repository):
    def __init__(self, path: Path, mode: str, proof_reader, now=0):
        if mode not in ("aggregate", "partitioned"):
            raise ValueError("unknown storage candidate")
        self.path, self.mode, self.proof_reader, self.now = Path(path), mode, proof_reader, now
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self.connect()) as c:
            c.execute("PRAGMA journal_mode=WAL")
            c.execute(
                "CREATE TABLE IF NOT EXISTS metadata (name TEXT PRIMARY KEY,value TEXT NOT NULL)"
            )
            c.execute("INSERT OR IGNORE INTO metadata VALUES (?,?)", ("mode", mode))
            if (
                c.execute("SELECT value FROM metadata WHERE name=?", ("mode",)).fetchone()[0]
                != mode
            ):
                raise ValueError("storage model mismatch")
            if mode == "aggregate":
                c.execute(
                    "CREATE TABLE IF NOT EXISTS whole (id INTEGER PRIMARY KEY "
                    "CHECK(id=1),body TEXT NOT NULL)"
                )
                c.execute("INSERT OR IGNORE INTO whole VALUES(1,?)", (canonical(empty()),))
            else:
                c.execute(
                    "CREATE TABLE IF NOT EXISTS records (tenant TEXT NOT NULL,bucket TEXT "
                    "NOT NULL,id TEXT NOT NULL,body TEXT NOT NULL,PRIMARY KEY(bucket,id))"
                )
                c.execute("CREATE INDEX IF NOT EXISTS ix_records_tenant ON records(tenant,bucket)")
                c.execute(
                    "CREATE TRIGGER IF NOT EXISTS no_delete BEFORE DELETE ON records BEGIN "
                    "SELECT RAISE(ABORT,'append history'); END"
                )
                c.execute(
                    "CREATE TRIGGER IF NOT EXISTS no_immutable_update BEFORE UPDATE ON "
                    "records WHEN OLD.bucket NOT IN ('commands','effects','schedules','rese"
                    "rvations') OR OLD.tenant!=NEW.tenant OR OLD.bucket!=NEW.bucket OR "
                    "OLD.id!=NEW.id BEGIN SELECT RAISE(ABORT,'immutable history'); END"
                )
            c.commit()

    def connect(self):
        c = sqlite3.connect(self.path, timeout=15)
        c.execute("PRAGMA busy_timeout=15000")
        return c

    def read(self, c, tenant=None):
        if self.mode == "aggregate":
            s = json.loads(c.execute("SELECT body FROM whole WHERE id=1").fetchone()[0])
            return partition(s, tenant) if tenant else s
        state = empty()
        sql = "SELECT bucket,id,body FROM records" + (" WHERE tenant=?" if tenant else "")
        for bucket, k, v in c.execute(sql, (tenant,) if tenant else ()):
            state[bucket][k] = json.loads(v)
        return state

    def snapshot(self):
        with closing(self.connect()) as c:
            c.execute("BEGIN")
            return self.read(c)

    def tenant_snapshot(self, tenant):
        with closing(self.connect()) as c:
            c.execute("BEGIN")
            return self.read(c, tenant)

    def coordination_snapshot(self, parent):
        return self.tenant_snapshot(json.loads(parent)[0])

    def compensation_snapshot(self, source, effect, tenant, principal):
        return self.tenant_snapshot(tenant)

    def transact(self, operation, fault=False, *, scope=None):
        tenant = scope_tenant(scope)
        with closing(self.connect()) as c:
            c.execute("BEGIN IMMEDIATE")
            full = self.read(c) if self.mode == "aggregate" else None
            before = partition(full, tenant) if full is not None else self.read(c, tenant)
            staged = deepcopy(before)
            result = operation(staged)
            if result is None:
                c.rollback()
                return None
            validate(before, staged, tenant)
            if full is not None:
                for t in TABLES:
                    full[t].update(staged[t])
                c.execute("UPDATE whole SET body=? WHERE id=1", (canonical(full),))
            else:
                for t in TABLES:
                    for k, v in staged[t].items():
                        if k not in before[t]:
                            c.execute(
                                "INSERT INTO records VALUES(?,?,?,?)", (tenant, t, k, canonical(v))
                            )
                        elif v != before[t][k]:
                            c.execute(
                                "UPDATE records SET body=? WHERE tenant=? AND bucket=? AND id=?",
                                (canonical(v), tenant, t, k),
                            )
            if fault:
                c.rollback()
                return None
            c.commit()
            return result
