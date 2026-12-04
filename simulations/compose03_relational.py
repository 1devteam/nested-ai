"""Relational simulation adapter retaining the original operation callbacks.

Explicit scoped locks, row-level deltas, SQL constraints, no parallel domain owner.
Full snapshot reconstruction is intentionally retained for matched correctness.
"""
from __future__ import annotations

from copy import deepcopy
import json
from pathlib import Path
from typing import Any, Callable

from psycopg import sql
from psycopg.types.json import Jsonb

from compose03 import Repository, identity
from compose03_postgres import connect

ORDER = ("commands","keys","attempts","effects","receipts","events","schedules","occurrences")
MUTABLE = {"commands","effects","schedules"}


def initialize() -> None:
    with connect() as conn:
        conn.execute(Path(__file__).with_suffix(".sql").read_text(encoding="utf-8"))


def tenant_for(key: str) -> str:
    return json.loads(key)[0]


def columns(table: str, key: str, value: Any) -> dict:
    """Map the compatibility view into typed relational records."""
    if table == "keys":
        tenant, principal, token = json.loads(key)
        return {"key":key,"tenant_id":tenant,"principal_id":principal,"token":token,"command":value}
    row = {"key":key,**value}
    if table == "commands":
        row["intent"] = Jsonb(value["intent"])
    elif table == "schedules":
        row["tenant_id"], row["schedule_id"] = json.loads(key)
    elif table == "occurrences":
        tenant, schedule, kind, slot = json.loads(key)
        row.update(tenant_id=tenant,schedule_key=identity(tenant,schedule),kind=kind,slot=slot)
    else:
        row["tenant_id"] = tenant_for(value["command"])
        if table == "receipts":
            row["receipt_id"] = json.loads(key)[1]
    return row


def insert(conn, table: str, row: dict) -> None:
    query = sql.SQL("INSERT INTO compose03_relational.{} ({}) VALUES ({})").format(
        sql.Identifier(table), sql.SQL(",").join(map(sql.Identifier,row)),
        sql.SQL(",").join(sql.Placeholder() for _ in row))
    conn.execute(query,tuple(row.values()))


def update(conn, table: str, row: dict, old: dict) -> None:
    changed = [name for name in row if name!="key" and row[name]!=old[name]]
    if not changed:
        return
    query=sql.SQL("UPDATE compose03_relational.{} SET {} WHERE key=%s").format(
        sql.Identifier(table),sql.SQL(",").join(sql.SQL("{}=%s").format(sql.Identifier(n)) for n in changed))
    if conn.execute(query,tuple(row[n] for n in changed)+(row["key"],)).rowcount!=1:
        raise RuntimeError("Missing relational row")


class RelationalRepository(Repository):
    """Lock only admission tenant or individual command, plus receipt identity."""
    def __init__(self) -> None:
        self.now=0

    @staticmethod
    def read(conn) -> dict:
        return conn.execute("SELECT body FROM compose03_relational.snapshot").fetchone()[0]

    def snapshot(self) -> dict:
        with connect() as conn:
            conn.execute("SET TRANSACTION READ ONLY")
            return self.read(conn)

    def transact(self, operation: Callable[[dict], Any], fault: bool=False, *,
                 scope: tuple[str,...] | None=None) -> Any:
        if not scope or scope[0] not in {"admission","command"} or len(scope)<2:
            raise ValueError("Explicit operation scope required")
        with connect() as conn:
            conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))",(identity(*scope[:2]),))
            if scope[0]=="command" and len(scope)==3:
                conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))",
                             (identity("receipt",tenant_for(scope[1]),scope[2]),))
            before=self.read(conn)
            staged=deepcopy(before)
            result=operation(staged)
            if result is None:
                conn.rollback()
                return None
            for table in ORDER:
                if before[table].keys()-staged[table].keys():
                    raise ValueError("No deletion supported in qualification adapter")
                for key,value in staged[table].items():
                    if key not in before[table]:
                        insert(conn,table,columns(table,key,value))
                        if table=="commands":
                            for effect,payload in value["intent"]["effects"].items():
                                insert(conn,"required_effects",{"tenant_id":value["tenant"],
                                    "command":key,"effect":effect,"payload":Jsonb(payload)})
                    elif value!=before[table][key]:
                        if table not in MUTABLE:
                            raise ValueError("Immutable record changed")
                        update(conn,table,columns(table,key,value),columns(table,key,before[table][key]))
            if fault:
                conn.rollback()
                return None
            conn.commit()
            return result
