"""Workforce extension of R2 transactions, locks and canonical row writers."""
from __future__ import annotations

import json
from pathlib import Path

from psycopg.types.json import Jsonb

from compose03 import identity
from compose03_postgres import connect
from compose03_relational import RelationalRepository, ORDER, columns, tenant_for


def initialize() -> None:
    with connect() as conn:
        conn.execute(Path(__file__).with_suffix(".sql").read_text(encoding="utf-8"))


class WorkforceRelationalRepository(RelationalRepository):
    order = ORDER + ("plans", "bindings")

    @staticmethod
    def lock_scope(conn, scope):
        if scope and scope[0]=="workforce":
            if len(scope)!=3 or tenant_for(scope[2])!=scope[1]:
                raise ValueError("Invalid workforce scope")
            # Lock ordering: tenant admission, then parent command.
            RelationalRepository.lock_scope(conn,("admission",scope[1]))
            RelationalRepository.lock_scope(conn,("command",scope[2]))
        else:
            RelationalRepository.lock_scope(conn,scope)

    @staticmethod
    def read_scope(conn, scope):
        if scope[0]=="workforce":
            return conn.execute("""SELECT compose03_relational.admission_snapshot(%s)
                || compose03_relational.workforce_snapshot(%s)""",(scope[1],scope[2])).fetchone()[0]
        if scope[0]=="command":
            receipt=identity(tenant_for(scope[1]),scope[2]) if len(scope)==3 else None
            # Child terminal evidence is read-only under parent completion.
            return conn.execute("""WITH base AS (
                SELECT compose03_relational.command_snapshot(%s,%s)
                    || compose03_relational.workforce_snapshot(%s) AS body
            ) SELECT body || jsonb_build_object('commands',(body->'commands') ||
                COALESCE((SELECT jsonb_object_agg(c.key,to_jsonb(c)-'key')
                  FROM compose03_relational.bindings b
                  JOIN compose03_relational.commands c ON c.key=b.child
                  WHERE b.parent=%s),'{}'::jsonb)) FROM base""",
                (scope[1],receipt,scope[1],scope[1])).fetchone()[0]
        result=RelationalRepository.read_scope(conn,scope)
        result.update(plans={},bindings={})
        return result

    @staticmethod
    def read(conn):
        return conn.execute("""SELECT body || jsonb_build_object(
          'plans',COALESCE((SELECT jsonb_object_agg(key,to_jsonb(p)-'key')
            FROM compose03_relational.plans p),'{}'::jsonb),
          'bindings',COALESCE((SELECT jsonb_object_agg(key,to_jsonb(child))
            FROM compose03_relational.bindings),'{}'::jsonb))
          FROM compose03_relational.snapshot""").fetchone()[0]

    @staticmethod
    def validate_write(scope, table, key, value, existing):
        if table in {"plans","bindings"}:
            if not scope or scope[0]!="workforce" or existing:
                raise ValueError("Coordination write outside immutable parent scope")
            parent=key if table=="plans" else json.loads(key)[0]
            if parent!=scope[2] or tenant_for(parent)!=scope[1]:
                raise ValueError("Coordination write outside parent")
            if table=="plans" and value["tenant"]!=scope[1]:
                raise ValueError("Plan tenant mismatch")
            if table=="bindings" and tenant_for(value)!=scope[1]:
                raise ValueError("Child tenant mismatch")
            return
        mapped=("admission",scope[1]) if scope[0]=="workforce" else scope
        RelationalRepository.validate_write(mapped,table,key,value,existing)

    @staticmethod
    def row_columns(table,key,value,staged):
        if table=="plans":
            return {"key":key,**value,"nodes":Jsonb(value["nodes"])}
        if table=="bindings":
            parent,task=json.loads(key)
            plan=staged["plans"][parent]
            if task not in plan["nodes"]:
                raise ValueError("Unknown task binding")
            child=staged["commands"][value]
            if (child["tenant"],child["principal"])!=(plan["tenant"],plan["principal"]):
                raise ValueError("Child owner mismatch")
            if (child["intent"].get("parent"),child["intent"].get("task"))!=(parent,task):
                raise ValueError("Child intent binding mismatch")
            return {"key":key,"tenant":plan["tenant"],"principal":plan["principal"],
                    "parent":parent,"task":task,"child":value}
        return columns(table,key,value)
