"""PostgreSQL realization of the selected tenant-partitioned execution contract."""

from copy import deepcopy
from contextvars import ContextVar
from sqlalchemy.orm import Session
import json
from sqlalchemy import text
from .repository import TABLES, empty, validate, scope_tenant
from .lifecycle import Repository
from .identity import canonical


class PostgresRepository(Repository):
    def __init__(self, engine, proof_reader, tenants, now=0):
        self.engine, self.proof_reader, self.now = engine, proof_reader, now
        self._active_connection = ContextVar("canonical_sql_connection", default=None)
        self.tenants = frozenset(tenants)
        if not self.tenants:
            raise ValueError("explicit tenant inventory required")

    def scoped(self, conn, tenant):
        if tenant not in self.tenants:
            raise ValueError("tenant outside repository context")
        conn.execute(
            text("SELECT set_config('nested.execution_tenant', :tenant, true)"), {"tenant": tenant}
        )
        conn.exec_driver_sql("SET LOCAL lock_timeout = '5s'")

    def read(self, conn, tenant):
        state = empty()
        for bucket, key, body in conn.execute(
            text("SELECT bucket,id,body FROM execution_records WHERE tenant=:tenant"),
            {"tenant": tenant},
        ):
            state[bucket][key] = body
        return state

    def tenant_snapshot(self, tenant):
        with self.engine.begin() as conn:
            self.scoped(conn, tenant)
            return self.read(conn, tenant)

    def snapshot(self):
        # Diagnostic projection. Runtime accessors use a single tenant.
        # Not a cross-tenant transaction or authorization.
        state = empty()
        for tenant in sorted(self.tenants):
            part = self.tenant_snapshot(tenant)
            for bucket in TABLES:
                state[bucket].update(part[bucket])
        return state

    def coordination_snapshot(self, parent):
        return self.tenant_snapshot(json.loads(parent)[0])

    def compensation_snapshot(self, source, effect, tenant, principal):
        return self.tenant_snapshot(tenant)

    def verify_authorization(self, tenant, principal, intent, decision):
        checker = getattr(self, "governance_check", None)
        if checker is None:
            return True
        conn = self._active_connection.get()
        if conn is None:
            return checker(tenant, principal, intent, decision)
        # A read-only governance Session joins the canonical transaction for
        # exact policy/approval validation and tenant authority lock.
        with Session(bind=conn, join_transaction_mode="rollback_only") as db:
            return checker(tenant, principal, intent, decision, db=db)

    def workforce_capacity(self, tenant, principal, ids=()):
        """Trusted capacity and role inventory from existing organization/workforce
        owners; join the canonical transaction when making a commitment."""
        from backend.agents.integration.governance_hooks import GovernanceHooks
        from backend.database.models import Workforce as HostWorkforce
        from .workforce import CAPACITY_ROLES
        from collections import Counter

        def read(db, locked):
            if locked:
                GovernanceHooks.lock_authority(db, tenant)
            _, cfg = GovernanceHooks.execution_authority(db, tenant, principal)
            if cfg is None or "workforce_role_capacity" not in cfg:
                return None
            caps = cfg["workforce_role_capacity"]
            if (
                not isinstance(caps, dict)
                or not caps
                or set(caps) - CAPACITY_ROLES
                or any(type(v) is not int or not 0 <= v <= 64 for v in caps.values())
            ):
                raise ValueError("Invalid trusted workforce role capacity")
            rows = (
                db.query(HostWorkforce)
                .filter(
                    HostWorkforce.tenant_id == tenant,
                    HostWorkforce.is_active.is_(True),
                    HostWorkforce.id.in_(set(ids)),
                )
                .all()
                if ids
                else []
            )
            roles = {r.id: dict(Counter(x["role"] for x in r.roles)) for r in rows}
            return {"caps": dict(caps), "roles": roles}

        conn = self._active_connection.get()
        if conn is not None:
            with Session(bind=conn, join_transaction_mode="rollback_only") as db:
                return read(db, True)
        with Session(self.engine) as db:
            return read(db, False)

    def verify_qualification(self, tenant, binding):
        from backend.ile_engine.sql_store import locked_evidence, committed_evidence
        from backend.observation.verified_outcome import (
            VerifiedOutcomeObserver,
            requirement_matches,
        )

        keys = {"mode", "capability", "category", "dependencies"}
        if (
            not isinstance(binding, dict)
            or set(binding) not in (keys, keys | {"required_proof"})
            or not isinstance(binding["capability"], str)
            or not isinstance(binding["category"], str)
            or not isinstance(binding["dependencies"], list)
            or not all(isinstance(x, str) for x in binding["dependencies"])
        ):
            return False
        if binding["mode"] == "trial":
            return not binding["dependencies"] and "required_proof" not in binding
        if binding["mode"] != "qualified" or not binding["dependencies"]:
            return False
        requirement = None
        if "required_proof" in binding:
            proof = binding["required_proof"]
            if not isinstance(proof, dict) or not {"path", "category"} <= set(proof):
                return False
            requirement = {k: proof[k] for k in ("path", "category")}
            if not requirement_matches(binding, {"required_proof": requirement}):
                return False

        focuses = (
            VerifiedOutcomeObserver.qualification_relation(
                binding["capability"], binding["category"]
            ),
        )
        if requirement is not None:
            focuses += (VerifiedOutcomeObserver.proof_relation(binding["capability"], requirement),)

        def verify(conn, locked=True):
            ledger = (
                locked_evidence(conn, tenant, focuses=focuses)
                if locked
                else committed_evidence(conn, tenant, focuses=focuses)
            )
            if ledger is None:
                return False
            live = VerifiedOutcomeObserver.qualification_from(
                ledger, binding["capability"], binding["category"], required_proof=requirement
            )
            if live["mode"] != "qualified" or not set(binding["dependencies"]) <= set(
                live["dependencies"]
            ):
                return False
            return requirement is None or set(binding["required_proof"]["dependencies"]) <= set(
                live["required_proof"]["dependencies"]
            )

        conn = self._active_connection.get()
        if conn is not None:
            return verify(conn)
        with self.engine.connect().execution_options(isolation_level="REPEATABLE READ") as conn:
            with conn.begin():
                self.scoped(conn, tenant)
                return verify(conn, locked=False)

    def verify_cold(self, tenant, capability, category):
        from backend.ile_engine.sql_store import locked_evidence
        from backend.observation.verified_outcome import VerifiedOutcomeObserver

        conn = self._active_connection.get()
        if conn is None:
            return False
        ledger = locked_evidence(
            conn,
            tenant,
            focuses=(VerifiedOutcomeObserver.qualification_relation(capability, category),),
        )
        return bool(
            ledger is not None
            and VerifiedOutcomeObserver.qualification_from(ledger, capability, category)["mode"]
            == "unqualified"
        )

    def transact(self, operation, fault=False, *, scope=None):
        tenant = scope_tenant(scope)
        with self.engine.connect() as conn:
            tx = conn.begin()
            try:
                self.scoped(conn, tenant)
                # Separate execution lock namespace from native ILE's tenant-row lock.
                # PostgreSQL releases it on commit or process/connection loss.
                conn.execute(
                    text("SELECT pg_advisory_xact_lock(hashtextextended(:key,0))"),
                    {"key": "nested.execution:" + tenant},
                )
                before = self.read(conn, tenant)
                staged = deepcopy(before)
                context = self._active_connection.set(conn)
                try:
                    result = operation(staged)
                finally:
                    self._active_connection.reset(context)
                if result is None or fault:
                    tx.rollback()
                    return None
                validate(before, staged, tenant)
                for bucket in TABLES:
                    for key, value in staged[bucket].items():
                        args = {
                            "tenant": tenant,
                            "bucket": bucket,
                            "id": key,
                            "body": canonical(value),
                        }
                        if key not in before[bucket]:
                            conn.execute(
                                text(
                                    "INSERT INTO execution_records(tenant,bucket,id,body) "
                                    "VALUES (:tenant,:bucket,:id,CAST(:body AS jsonb))"
                                ),
                                args,
                            )
                        elif before[bucket][key] != value:
                            updated = conn.execute(
                                text(
                                    "UPDATE execution_records SET body=CAST(:body AS "
                                    "jsonb) WHERE tenant=:tenant AND bucket=:bucket AND "
                                    "id=:id"
                                ),
                                args,
                            )
                            if updated.rowcount != 1:
                                raise RuntimeError("lost canonical row")
                projection = getattr(self, "event_projection", None)
                if projection is not None:
                    projection(conn, before, staged, tenant)
                tx.commit()
                return result
            except BaseException:
                tx.rollback()
                raise

    def pending_events(self, tenant, limit=1000):
        with self.engine.begin() as conn:
            self.scoped(conn, tenant)
            return [
                (row[0], row[1])
                for row in conn.execute(
                    text(
                        """
                SELECT r.id,r.body FROM execution_records r
                LEFT JOIN execution_delivery_acks a ON a.tenant=r.tenant AND a.event_id=r.id
                WHERE r.tenant=:tenant AND r.bucket='events' AND a.event_id IS NULL
                ORDER BY r.id LIMIT :limit
            """
                    ),
                    {"tenant": tenant, "limit": limit},
                )
            ]

    def acknowledge_publication(self, tenant, event_id, stream, sequence):
        with self.engine.begin() as conn:
            self.scoped(conn, tenant)
            conn.execute(
                text(
                    "INSERT INTO execution_delivery_acks(tenant,event_id,stream,sequence)\n"
                    "                   VALUES (:tenant,:id,:stream,:sequence) ON CONFLICT "
                    "(tenant,event_id) DO NOTHING"
                ),
                {"tenant": tenant, "id": event_id, "stream": stream, "sequence": sequence},
            )

    def publication_inventory(self, tenant):
        with self.engine.begin() as conn:
            self.scoped(conn, tenant)
            return [
                dict(row)
                for row in conn.execute(
                    text(
                        "SELECT event_id,stream,sequence FROM execution_delivery_acks "
                        "WHERE tenant=:tenant ORDER BY event_id"
                    ),
                    {"tenant": tenant},
                ).mappings()
            ]
