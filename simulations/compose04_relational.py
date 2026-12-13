"""Workforce extension of R2 transactions, locks and canonical row writers."""
from __future__ import annotations

import json
from pathlib import Path

from psycopg.types.json import Jsonb

from compose03 import identity, fingerprint
from compose03_postgres import connect
from compose03_relational import RelationalRepository, ORDER, columns, tenant_for


def initialize() -> None:
    with connect() as conn:
        conn.execute(Path(__file__).with_suffix(".sql").read_text(encoding="utf-8"))


class WorkforceRelationalRepository(RelationalRepository):
    order = ORDER + ("plans", "bindings")

    @staticmethod
    def admission_scope(tenant,principal,token):
        return ("identity",tenant,principal,token)

    @staticmethod
    def occurrence_scope(tenant,schedule,principal,oid):
        # Schedule config/pause still share the tenant lock. Only exact admission
        # identity overlaps with workforce/direct admission.
        return ("occurrence",tenant,schedule,principal,oid)

    @staticmethod
    def lock_identity(conn,tenant,principal,token):
        conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))",
                     (identity("admission-key",tenant,principal,token),))

    @staticmethod
    def lock_scope(conn, scope):
        if scope and scope[0]=="workforce":
            if len(scope) not in (3,5) or tenant_for(scope[2])!=scope[1]:
                raise ValueError("Invalid workforce scope")
            # Exact identity before parent. No tenant-wide lock for workforce.
            if len(scope)==5:
                WorkforceRelationalRepository.lock_identity(
                    conn,scope[1],scope[3],identity("workforce-child",scope[2],scope[4]))
            RelationalRepository.lock_scope(conn,("command",scope[2]))
        elif scope and scope[0]=="compensation":
            if len(scope)!=5 or tenant_for(scope[3])!=scope[1]:
                raise ValueError("Invalid compensation scope")
            _,tenant,principal,source,effect=scope
            WorkforceRelationalRepository.lock_identity(conn,tenant,principal,
                identity("saga-compensation",source,effect))
            WorkforceRelationalRepository.lock_scope(conn,("command",source))
        elif scope and scope[0]=="identity":
            if len(scope)!=4:
                raise ValueError("Invalid identity scope")
            WorkforceRelationalRepository.lock_identity(conn,*scope[1:])
        elif scope and scope[0]=="occurrence":
            if len(scope)!=5:
                raise ValueError("Invalid occurrence scope")
            RelationalRepository.lock_scope(conn,("admission",scope[1]))
            WorkforceRelationalRepository.lock_identity(conn,scope[1],scope[3],scope[4])
        elif scope and scope[0] in {"command","cancel"}:
            if len(scope) not in (2,3) or (scope[0]=="cancel" and len(scope)!=2):
                raise ValueError("Invalid command scope")
            # The binding is immutable and becomes visible atomically with admission.
            # Every bound child operation acquires the parent before its own lock.
            parent=conn.execute("""SELECT parent FROM compose03_relational.bindings
                WHERE child=%s""",(scope[1],)).fetchone()
            if parent:
                RelationalRepository.lock_scope(conn,("command",parent[0]))
            RelationalRepository.lock_scope(conn,("command",*scope[1:]))
        else:
            RelationalRepository.lock_scope(conn,scope)

    @staticmethod
    def cancellation_scope(key):
        return ("cancel",key)

    @staticmethod
    def read_scope(conn, scope):
        if scope[0]=="workforce":
            binding=identity(scope[1],scope[3],identity("workforce-child",scope[2],scope[4])) if len(scope)==5 else None
            return WorkforceRelationalRepository.parent_snapshot(conn,scope[2],binding)
        if scope[0]=="compensation":
            return WorkforceRelationalRepository.saga_snapshot(conn,*scope[1:])
        if scope[0]=="identity":
            return WorkforceRelationalRepository.parent_snapshot(conn,None,identity(*scope[1:]))
        if scope[0]=="occurrence":
            return conn.execute("""SELECT compose03_relational.admission_snapshot(%s)
                || jsonb_build_object('plans','{}'::jsonb,'bindings','{}'::jsonb)""",
                (scope[1],)).fetchone()[0]
        if scope[0] in {"command","cancel"}:
            receipt=identity(tenant_for(scope[1]),scope[2]) if len(scope)==3 else None
            return conn.execute("""WITH base AS (
                SELECT compose03_relational.command_snapshot(%s,%s)
                    || compose03_relational.workforce_snapshot(%s) AS body
            ) SELECT body || jsonb_build_object(
                'commands',(body->'commands') ||
                COALESCE((SELECT jsonb_object_agg(c.key,to_jsonb(c)-'key')
                  FROM compose03_relational.bindings b
                  JOIN compose03_relational.commands c ON
                    (b.parent=%s AND c.key=b.child) OR (b.child=%s AND c.key=b.parent)
                  WHERE b.parent=%s OR b.child=%s),'{}'::jsonb),
                'bindings',(body->'bindings') ||
                COALESCE((SELECT jsonb_object_agg(b.key,to_jsonb(b.child))
                  FROM compose03_relational.bindings b WHERE b.child=%s),'{}'::jsonb))
                FROM base""",
                (scope[1],receipt,scope[1],scope[1],scope[1],scope[1],scope[1],scope[1])).fetchone()[0]
        result=RelationalRepository.read_scope(conn,scope)
        result.update(plans={},bindings={})
        return result

    @staticmethod
    def parent_snapshot(conn,parent,binding=None):
        """Bounded by one plan and its children, not accumulated tenant history."""
        return conn.execute("""SELECT compose03_relational.command_snapshot(%s,NULL)
            || compose03_relational.workforce_snapshot(%s)
            || jsonb_build_object(
                'commands',COALESCE((SELECT jsonb_object_agg(c.key,to_jsonb(c)-'key')
                  FROM compose03_relational.commands c
                  WHERE c.key=%s OR c.key IN (
                    SELECT child FROM compose03_relational.bindings WHERE parent=%s)
                  OR c.key IN (SELECT command FROM compose03_relational.keys WHERE key=%s)),
                  '{}'::jsonb),
                'keys',COALESCE((SELECT jsonb_object_agg(key,to_jsonb(command))
                   FROM compose03_relational.keys WHERE key=%s),'{}'::jsonb))
            """,(parent,parent,parent,parent,binding,binding)).fetchone()[0]

    def coordination_snapshot(self,parent):
        with connect() as conn:
            conn.execute("SET TRANSACTION READ ONLY")
            return self.parent_snapshot(conn,parent)

    @staticmethod
    def saga_snapshot(conn,tenant,principal,source,effect):
        # One statement over the source's immutable workforce scope, or
        # the standalone source. No new saga graph or tenant-wide snapshot.
        return conn.execute("""WITH source_row AS (
            SELECT key,intent FROM compose03_relational.commands
            WHERE key=%s AND tenant=%s AND principal=%s
        ), family AS (
            SELECT key FROM source_row
            UNION SELECT b.child FROM compose03_relational.bindings b JOIN source_row s ON b.parent=s.key
            UNION SELECT b.parent FROM compose03_relational.bindings b JOIN source_row s ON b.child=s.key
            UNION SELECT sibling.child FROM compose03_relational.bindings b
                JOIN source_row s ON b.child=s.key
                JOIN compose03_relational.bindings sibling ON sibling.parent=b.parent
        ), target AS (
            SELECT k.key,k.command FROM family f
            JOIN compose03_relational.commands c ON c.tenant=%s AND c.principal=%s
              AND c.intent->'compensation_of'->>'source'=f.key
            JOIN compose03_relational.keys k ON k.command=c.key
        ) SELECT compose03_relational.command_snapshot(%s,NULL) ||
            jsonb_build_object(
            'commands',COALESCE((SELECT jsonb_object_agg(key,to_jsonb(c)-'key')
                FROM compose03_relational.commands c WHERE key IN (SELECT key FROM family)
                OR key IN (SELECT command FROM target)),'{}'::jsonb),
            'keys',COALESCE((SELECT jsonb_object_agg(key,to_jsonb(command))
                FROM target),'{}'::jsonb),
            'effects',COALESCE((SELECT jsonb_object_agg(key,to_jsonb(e)-'key'-'tenant_id')
                FROM compose03_relational.effects e WHERE command IN (SELECT key FROM family)
                OR command IN (SELECT command FROM target)),'{}'::jsonb),
            'receipts',COALESCE((SELECT jsonb_object_agg(key,to_jsonb(r)-'key'-'tenant_id'-'receipt_id')
                FROM compose03_relational.receipts r WHERE command IN (SELECT key FROM family)
                OR command IN (SELECT command FROM target)),'{}'::jsonb),
            'plans',COALESCE((SELECT jsonb_object_agg(key,to_jsonb(p)-'key')
                FROM compose03_relational.plans p WHERE key IN (SELECT key FROM family)),'{}'::jsonb),
            'bindings',COALESCE((SELECT jsonb_object_agg(key,to_jsonb(child))
                FROM compose03_relational.bindings WHERE parent IN (SELECT key FROM family)),'{}'::jsonb)
            )""",(source,tenant,principal,tenant,principal,source)).fetchone()[0]

    def compensation_snapshot(self,source,effect,tenant,principal):
        with connect() as conn:
            conn.execute("SET TRANSACTION READ ONLY")
            return self.saga_snapshot(conn,tenant,principal,source,effect)

    @staticmethod
    def read(conn):
        return conn.execute("""SELECT body || jsonb_build_object(
          'plans',COALESCE((SELECT jsonb_object_agg(key,to_jsonb(p)-'key')
            FROM compose03_relational.plans p),'{}'::jsonb),
          'bindings',COALESCE((SELECT jsonb_object_agg(key,to_jsonb(child))
            FROM compose03_relational.bindings),'{}'::jsonb))
          FROM compose03_relational.snapshot""").fetchone()[0]

    @staticmethod
    def validate_delta(scope, before, staged):
        if scope[0]=="compensation":
            _,tenant,principal,source,effect=scope
            mapped=("identity",tenant,principal,identity("saga-compensation",source,effect))
            WorkforceRelationalRepository.validate_delta(mapped,before,staged)
            # Validate the new command against the same immutable source evidence.
            from compose05 import Saga
            for key in set(staged["commands"])-set(before["commands"]):
                intent=staged["commands"][key]["intent"]
                if Saga._proposal(before,source,effect,tenant,principal,intent.get("deadline"))!=intent:
                    raise ValueError("Compensation source evidence mismatch")
            return
        if scope[0] in {"identity","workforce","occurrence"}:
            # Exact token lock must cover every newly admitted identity.
            expected=None
            if scope[0]=="identity":
                expected=identity(*scope[1:])
            elif scope[0]=="workforce" and len(scope)==5:
                expected=identity(scope[1],scope[3],identity("workforce-child",scope[2],scope[4]))
            elif scope[0]=="occurrence":
                expected=identity(scope[1],scope[3],scope[4])
            new_keys=set(staged["keys"])-set(before["keys"])
            new_commands=set(staged["commands"])-set(before["commands"])
            if new_keys-({expected} if expected else set()):
                raise ValueError("Admission outside exact identity lock")
            if new_commands!={staged["keys"][k] for k in new_keys}:
                raise ValueError("New command without exact admission key")
            if any(key!=identity(scope[1],fingerprint(k))
                   for k in new_keys for key in (staged["keys"][k],)):
                raise ValueError("Command identity mismatch")
            if scope[0]=="workforce":
                expected_binding=identity(scope[2],scope[4]) if len(scope)==5 else None
                new_bindings=set(staged["bindings"])-set(before["bindings"])
                if new_bindings-({expected_binding} if expected_binding else set()):
                    raise ValueError("Binding outside task scope")
                if new_commands!={staged["bindings"][k] for k in new_bindings}:
                    raise ValueError("Workforce admission and binding must agree")
            return
        if scope[0]!="cancel":
            return
        parent=scope[1]
        allowed={parent}
        allowed.update(child for key,child in before["bindings"].items()
                       if json.loads(key)[0]==parent)
        for table in staged:
            for key,value in staged[table].items():
                if before[table].get(key)==value:
                    continue
                if table=="commands":
                    old=before[table].get(key)
                    if (key not in allowed or old is None
                            or set(k for k in value if value[k]!=old[k])-
                               {"cancel","state","version"}):
                        raise ValueError("Cancellation changed unrelated command fields")
                elif table=="events":
                    if (key in before[table] or value["command"] not in allowed
                            or value["kind"]!="cancel_requested"):
                        raise ValueError("Cancellation wrote unrelated event")
                else:
                    raise ValueError("Cancellation write outside command/event scope")

    @staticmethod
    def validate_write(scope, table, key, value, existing):
        if scope[0]=="compensation":
            _,tenant,principal,source,effect=scope
            WorkforceRelationalRepository.validate_write(
                ("identity",tenant,principal,identity("saga-compensation",source,effect)),
                table,key,value,existing)
            return
        if scope[0]=="cancel":
            if (table=="commands" and existing and tenant_for(key)==tenant_for(scope[1])):
                return
            if (table=="events" and not existing and tenant_for(value["command"])==tenant_for(scope[1])):
                return
            raise ValueError("Cancellation write outside scope")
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
        if scope[0] in {"workforce","identity","occurrence"}:
            if table=="events":
                expected=None
                if scope[0]=="identity":
                    expected=identity(*scope[1:])
                elif scope[0]=="workforce" and len(scope)==5:
                    expected=identity(scope[1],scope[3],identity("workforce-child",scope[2],scope[4]))
                elif scope[0]=="occurrence":
                    expected=identity(scope[1],scope[3],scope[4])
                if not expected or value["command"]!=identity(scope[1],fingerprint(expected)) or value["kind"]!="admitted":
                    raise ValueError("Admission event outside exact identity")
            if table in {"schedules","occurrences"} and scope[0]!="occurrence":
                raise ValueError("Schedule write outside occurrence scope")
            if scope[0]=="occurrence":
                if table=="schedules" and key!=identity(scope[1],scope[2]):
                    raise ValueError("Schedule outside occurrence scope")
                if table=="occurrences" and key!=scope[4]:
                    raise ValueError("Occurrence outside exact scope")
            mapped=("admission",scope[1])
        else:
            mapped=scope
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
