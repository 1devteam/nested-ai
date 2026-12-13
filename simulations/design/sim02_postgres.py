"""Disposable PostgreSQL interaction probes for SIM-02; no application runtime."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event
import unittest

import psycopg
from psycopg.rows import dict_row

from sim01_postgres import connect

KEY = ("t1", "c1")
TERMINAL = {"succeeded", "failed", "cancelled"}
ACTIVE = {"claimed", "executing", "awaiting_external"}


class Repository:
    """One synthetic transaction boundary. Authentication and provider truth are inputs."""

    def __init__(self, conn, key=KEY):
        self.conn = conn
        self.key = key

    def lock(self):
        # Read database time only AFTER the row lock has been acquired.
        with self.conn.cursor(row_factory=dict_row) as cur:
            row = cur.execute(
                "SELECT * FROM sim02.command WHERE tenant_id=%s AND command_id=%s FOR UPDATE",
                self.key
            ).fetchone()
        return row

    def active(self, row, worker, generation):
        now = self.conn.execute("SELECT clock_timestamp()").fetchone()[0]
        return (row["state"] == "executing" and row["worker_id"] == worker
                and row["generation"] == generation and row["lease_until"] is not None
                and row["lease_until"] > now)

    def event(self, row, kind, fail=False):
        version = row["version"] + 1
        self.conn.execute("UPDATE sim02.command SET version=%s WHERE tenant_id=%s AND command_id=%s",
                          (version,*self.key))
        # Force a duplicate key to test atomic rollback.
        self.conn.execute("INSERT INTO sim02.domain_event VALUES (%s,%s,%s,%s)",
                          (*self.key,0 if fail else version,kind))
        return version

    def unknown(self):
        return self.conn.execute("""SELECT EXISTS(SELECT 1 FROM sim02.effect_intent
            WHERE tenant_id=%s AND command_id=%s AND outcome='intent')""", self.key).fetchone()[0]

    def all_required(self):
        return self.conn.execute("""SELECT NOT EXISTS(
            SELECT 1 FROM sim02.required_effect r LEFT JOIN sim02.effect_intent e
              USING(tenant_id,command_id,effect_id)
            WHERE r.tenant_id=%s AND r.command_id=%s AND e.outcome IS DISTINCT FROM 'SUCCESS')""",
            self.key).fetchone()[0]

    def cancel(self, principal, request, reason, fail=False):
        row = self.lock()
        if principal != "authorized_requester" or not request:
            return False
        if row["cancel_request_id"]:
            prior = self.conn.execute("""SELECT principal_id,reason FROM sim02.cancellation_request
                WHERE tenant_id=%s AND command_id=%s AND request_id=%s""", (*self.key,request)).fetchone()
            return prior == (principal,reason)
        if row["state"] in TERMINAL:
            return False
        self.conn.execute("INSERT INTO sim02.cancellation_request VALUES (%s,%s,%s,%s,%s)",
                          (*self.key,request,principal,reason))
        # Only a never-claimed command is immediately cancellable without stop evidence.
        immediate = row["state"] == "queued" and row["generation"] == 0
        next_state = "cancelled" if immediate else (
            "reconciliation_required" if row["state"] == "queued" else row["state"])
        self.conn.execute("""UPDATE sim02.command SET cancel_request_id=%s,cancel_version=%s,
            state=%s,disposition=%s WHERE tenant_id=%s AND command_id=%s""",
            (request,row["version"]+1,next_state,
             "never_started" if immediate else "requested",*self.key))
        self.event(row,"cancel_requested",fail)
        return True

    def effect(self, worker, generation, effect):
        row = self.lock()
        if not self.active(row,worker,generation) or row["cancel_request_id"] or row["acceptance_digest"]:
            return False
        result = self.conn.execute("""INSERT INTO sim02.effect_intent
            SELECT tenant_id,command_id,effect_id,%s,'intent' FROM sim02.required_effect
            WHERE tenant_id=%s AND command_id=%s AND effect_id=%s
            ON CONFLICT DO NOTHING RETURNING effect_id""",
            (generation,*self.key,effect)).fetchone()
        if result:
            self.event(row,"effect_intent")
        return result is not None

    def receipt(self, actor, generation, effect, rid, outcome, digest, fail=False):
        row = self.lock()
        allowed = (actor == "verified_reconciler" and row["state"] == "reconciliation_required"
                   or self.active(row,actor,generation))
        if not allowed or outcome not in {"SUCCESS","NO_EFFECT"} or not rid or not digest:
            return False
        prior = self.conn.execute("""SELECT command_id,effect_id,outcome,content_digest
            FROM sim02.receipt WHERE tenant_id=%s AND receipt_id=%s""",(self.key[0],rid)).fetchone()
        if prior:
            return prior == (self.key[1],effect,outcome,digest)
        current = self.conn.execute("""SELECT outcome FROM sim02.effect_intent
            WHERE tenant_id=%s AND command_id=%s AND effect_id=%s""",(*self.key,effect)).fetchone()
        if current != ("intent",):
            return False
        self.conn.execute("INSERT INTO sim02.receipt VALUES (%s,%s,%s,%s,%s,%s,%s)",
                          (self.key[0],rid,self.key[1],effect,outcome,digest,actor))
        self.conn.execute("""UPDATE sim02.effect_intent SET outcome=%s
            WHERE tenant_id=%s AND command_id=%s AND effect_id=%s""",(outcome,*self.key,effect))
        self.event(row,"effect_receipt",fail)
        return True

    def accept(self, worker, generation, artifact_digest, verified):
        row = self.lock()
        if not self.active(row,worker,generation) or not verified or not artifact_digest:
            return False
        if row["acceptance_digest"]:
            return row["acceptance_digest"] == artifact_digest
        if row["cancel_request_id"] or not self.all_required():
            return False
        self.conn.execute("""UPDATE sim02.command SET acceptance_digest=%s,acceptance_version=%s
            WHERE tenant_id=%s AND command_id=%s""",(artifact_digest,row["version"]+1,*self.key))
        self.event(row,"artifact_accepted")
        return True

    def finish(self, worker, generation, rid, digest, fail=False):
        row = self.lock()
        if row["state"] == "succeeded":
            return (row["worker_id"],row["generation"],row["terminal_receipt_id"],row["terminal_digest"]) == (
                worker,generation,rid,digest)
        if not self.active(row,worker,generation) or not rid or not digest:
            return False
        if not row["acceptance_digest"] or self.unknown() or not self.all_required():
            return False
        if row["cancel_version"] and row["acceptance_version"] >= row["cancel_version"]:
            return False
        self.conn.execute("""UPDATE sim02.command SET state='succeeded',terminal_receipt_id=%s,
            terminal_digest=%s,disposition=%s WHERE tenant_id=%s AND command_id=%s""",
            (rid,digest,"too_late_completed" if row["cancel_request_id"] else None,*self.key))
        self.event(row,"terminal_success",fail)
        return True

    def recover(self):
        row = self.lock()
        now = self.conn.execute("SELECT clock_timestamp()").fetchone()[0]
        if row["state"] not in ACTIVE or row["lease_until"] is None or row["lease_until"] > now:
            return False
        target = "reconciliation_required" if self.unknown() or row["cancel_request_id"] or row["acceptance_digest"] else "queued"
        self.conn.execute("""UPDATE sim02.command SET state=%s,worker_id=NULL
            WHERE tenant_id=%s AND command_id=%s""",(target,*self.key))
        self.event(row,"recover")
        return True

    def stop(self, actor, proof, fail=False):
        row = self.lock()
        if (actor != "verified_stop_authority" or not proof or not row["cancel_request_id"]
                or row["state"] not in ACTIVE|{"reconciliation_required"}
                or row["acceptance_digest"] or self.unknown()):
            return False
        prior = self.conn.execute("""SELECT EXISTS(SELECT 1 FROM sim02.effect_intent
            WHERE tenant_id=%s AND command_id=%s AND outcome='SUCCESS')""",self.key).fetchone()[0]
        self.conn.execute("""UPDATE sim02.command SET state='cancelled',worker_id=NULL,disposition=%s
            WHERE tenant_id=%s AND command_id=%s""",
            ("stopped_with_prior_effects" if prior else "stopped_no_effects",*self.key))
        self.event(row,"terminal_cancel",fail)
        return True


class InteractionTests(unittest.TestCase):
    def setUp(self):
        with connect() as conn:
            conn.execute("DROP SCHEMA IF EXISTS sim02 CASCADE")
            conn.execute(Path(__file__).with_name("sim02_schema.sql").read_text(encoding="utf-8"))
            conn.execute("""INSERT INTO sim02.command(tenant_id,command_id,state,generation,worker_id,lease_until)
                VALUES ('t1','c1','executing',1,'w1',clock_timestamp()+interval '10 minutes')""")
            conn.execute("INSERT INTO sim02.required_effect VALUES ('t1','c1','e1'),('t1','c1','e2')")
            conn.execute("INSERT INTO sim02.domain_event VALUES ('t1','c1',0,'seed')")

    def snapshot(self):
        with connect() as conn:
            with conn.cursor(row_factory=dict_row) as cur:
                return cur.execute("SELECT * FROM sim02.command").fetchone()

    def complete_effects(self):
        with connect() as conn:
            r=Repository(conn)
            for e in ("e1","e2"):
                self.assertTrue(r.effect("w1",1,e))
                self.assertTrue(r.receipt("w1",1,e,"r"+e,"SUCCESS","digest"))

    def expire(self):
        with connect() as conn:
            conn.execute("UPDATE sim02.command SET lease_until=clock_timestamp()-interval '1 second'")

    def ordered(self, first, second):
        holding=Event()
        attempting=Event()
        def a():
            with connect() as conn:
                result=first(Repository(conn))
                holding.set()
                if not attempting.wait(5):
                    raise TimeoutError("contender did not start")
                return result
        def b():
            if not holding.wait(5):
                raise TimeoutError("first transaction did not start")
            with connect() as conn:
                attempting.set()
                return second(Repository(conn))
        with ThreadPoolExecutor(max_workers=2) as pool:
            left=pool.submit(a); right=pool.submit(b)
            return left.result(timeout=15),right.result(timeout=15)

    def test_cancel_wins_effect_race(self):
        self.assertEqual(self.ordered(
            lambda r:r.cancel("authorized_requester","q","stop"),
            lambda r:r.effect("w1",1,"e1")),(True,False))
        self.assertEqual(self.snapshot()["state"],"executing")

    def test_effect_wins_cancel_race(self):
        self.assertEqual(self.ordered(
            lambda r:r.effect("w1",1,"e1"),
            lambda r:r.cancel("authorized_requester","q","stop")),(True,True))
        with connect() as conn:
            self.assertFalse(Repository(conn).stop("verified_stop_authority","proof"))
        self.expire()
        with connect() as conn:
            self.assertTrue(Repository(conn).recover())
        self.assertEqual(self.snapshot()["state"],"reconciliation_required")

    def test_acceptance_wins_cancel_race(self):
        self.complete_effects()
        self.assertEqual(self.ordered(
            lambda r:r.accept("w1",1,"artifact",True),
            lambda r:r.cancel("authorized_requester","q","stop")),(True,True))
        with connect() as conn:
            r=Repository(conn)
            self.assertTrue(r.finish("w1",1,"terminal","digest"))
            self.assertTrue(r.finish("w1",1,"terminal","digest"))
            self.assertFalse(r.finish("w1",1,"terminal","changed"))
            self.assertFalse(r.stop("verified_stop_authority","proof"))
        row=self.snapshot()
        self.assertEqual(row["state"],"succeeded")
        self.assertEqual(row["disposition"],"too_late_completed")
        self.assertLess(row["acceptance_version"],row["cancel_version"])
        with connect() as conn:
            self.assertEqual(conn.execute("SELECT count(*) FROM sim02.domain_event WHERE type='terminal_success'").fetchone()[0],1)

    def test_cancel_wins_acceptance_race(self):
        self.complete_effects()
        self.assertEqual(self.ordered(
            lambda r:r.cancel("authorized_requester","q","stop"),
            lambda r:r.accept("w1",1,"artifact",True)),(True,False))
        with connect() as conn:
            r=Repository(conn)
            self.assertFalse(r.finish("w1",1,"terminal","digest"))
            self.assertFalse(r.stop("w1","proof"))
            self.assertTrue(r.stop("verified_stop_authority","proof"))
        self.assertEqual(self.snapshot()["disposition"],"stopped_with_prior_effects")

    def test_required_inventory_and_actor_request_identity(self):
        with connect() as conn:
            r=Repository(conn)
            self.assertFalse(r.accept("w1",1,"artifact",True))
            self.assertFalse(r.effect("w1",1,"undeclared"))
            self.assertFalse(r.cancel("observer","q","stop"))
            self.assertTrue(r.cancel("authorized_requester","q","stop"))
            self.assertTrue(r.cancel("authorized_requester","q","stop"))
            self.assertFalse(r.cancel("authorized_requester","q","changed"))
        self.assertEqual(self.snapshot()["version"],1)

    def test_cancel_event_failure_atomic(self):
        with self.assertRaises(psycopg.errors.UniqueViolation):
            with connect() as conn:
                Repository(conn).cancel("authorized_requester","q","stop",fail=True)
        self.assertIsNone(self.snapshot()["cancel_request_id"])
        with connect() as conn:
            self.assertEqual(conn.execute("SELECT count(*) FROM sim02.cancellation_request").fetchone()[0],0)

    def test_reconciliation_receipt_failure_and_replay(self):
        with connect() as conn:
            r=Repository(conn)
            self.assertTrue(r.effect("w1",1,"e1"))
            self.assertTrue(r.effect("w1",1,"e2"))
        self.expire()
        with connect() as conn:
            self.assertTrue(Repository(conn).recover())
        version=self.snapshot()["version"]
        with self.assertRaises(psycopg.errors.UniqueViolation):
            with connect() as conn:
                Repository(conn).receipt("verified_reconciler",0,"e1","r1","SUCCESS","digest",fail=True)
        with connect() as conn:
            self.assertEqual(conn.execute("SELECT count(*) FROM sim02.receipt").fetchone()[0],0)
            r=Repository(conn)
            self.assertFalse(r.receipt("w1",1,"e1","r1","SUCCESS","digest"))
            self.assertTrue(r.receipt("verified_reconciler",0,"e1","r1","SUCCESS","digest"))
            self.assertTrue(r.receipt("verified_reconciler",0,"e1","r1","SUCCESS","digest"))
            self.assertFalse(r.receipt("verified_reconciler",0,"e1","r1","SUCCESS","changed"))
            self.assertTrue(r.unknown())
            self.assertFalse(r.finish("w1",1,"terminal","digest"))
        self.assertEqual(self.snapshot()["version"],version+1)

    def test_recovered_queued_cancel_retains_effects(self):
        with connect() as conn:
            r=Repository(conn)
            self.assertTrue(r.effect("w1",1,"e1"))
            self.assertTrue(r.receipt("w1",1,"e1","r1","SUCCESS","digest"))
        self.expire()
        with connect() as conn:
            r=Repository(conn)
            self.assertTrue(r.recover())
            self.assertTrue(r.cancel("authorized_requester","q","stop"))
            self.assertFalse(r.stop("verified_stop_authority",""))
        self.assertEqual(self.snapshot()["state"],"reconciliation_required")
        with connect() as conn:
            r=Repository(conn)
            self.assertTrue(r.stop("verified_stop_authority","synthetic-proof"))
            projected=conn.execute("SELECT canonical_state,successful_effects,disposition FROM sim02.projection").fetchone()
            self.assertEqual(projected,("cancelled",1,"stopped_with_prior_effects"))

    def test_terminal_event_failure_rolls_back(self):
        self.complete_effects()
        with connect() as conn:
            self.assertTrue(Repository(conn).accept("w1",1,"artifact",True))
        version=self.snapshot()["version"]
        with self.assertRaises(psycopg.errors.UniqueViolation):
            with connect() as conn:
                Repository(conn).finish("w1",1,"terminal","digest",fail=True)
        row=self.snapshot()
        self.assertEqual(row["state"],"executing")
        self.assertEqual(row["version"],version)
        self.assertIsNone(row["terminal_receipt_id"])

    def test_accepted_artifact_survives_expiry(self):
        self.complete_effects()
        with connect() as conn:
            self.assertTrue(Repository(conn).accept("w1",1,"artifact",True))
        self.expire()
        with connect() as conn:
            r=Repository(conn)
            self.assertTrue(r.recover())
            self.assertTrue(r.cancel("authorized_requester","q","stop"))
            self.assertFalse(r.stop("verified_stop_authority","proof"))
        row=self.snapshot()
        self.assertEqual(row["state"],"reconciliation_required")
        self.assertEqual(row["acceptance_digest"],"artifact")

    def test_readonly_observer_cannot_mutate_state_or_receipt(self):
        with connect() as conn:
            conn.execute("DROP ROLE IF EXISTS sim02_observer")
            conn.execute("CREATE ROLE sim02_observer NOLOGIN NOSUPERUSER NOBYPASSRLS")
            conn.execute("GRANT USAGE ON SCHEMA sim02 TO sim02_observer")
            conn.execute("GRANT SELECT ON sim02.projection TO sim02_observer")
        try:
            with connect() as conn:
                conn.execute("SET LOCAL ROLE sim02_observer")
                self.assertEqual(conn.execute("SELECT canonical_state FROM sim02.projection").fetchone()[0],"executing")
            for statement in ("UPDATE sim02.command SET state='succeeded'",
                              "DELETE FROM sim02.receipt",
                              "INSERT INTO sim02.domain_event VALUES ('t1','c1',99,'fake')"):
                with self.assertRaises(psycopg.errors.InsufficientPrivilege):
                    with connect() as conn:
                        conn.execute("SET LOCAL ROLE sim02_observer")
                        conn.execute(statement)
        finally:
            with connect() as conn:
                conn.execute("DROP SCHEMA sim02 CASCADE")
                conn.execute("DROP ROLE sim02_observer")


if __name__ == "__main__":
    unittest.main(verbosity=2)
