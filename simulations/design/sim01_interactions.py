"""Second-level PostgreSQL interaction challenge; disposable database only."""
import unittest
from concurrent.futures import ThreadPoolExecutor
from threading import Event

import psycopg

from sim01_postgres import connect


class InteractionTests(unittest.TestCase):
    """Challenge persistence boundaries in combination, not just isolation."""

    def setUp(self):
        with connect() as conn:
            conn.execute("DROP SCHEMA IF EXISTS sim01_interactions CASCADE")
            conn.execute("CREATE SCHEMA sim01_interactions")
            conn.execute("""CREATE TABLE sim01_interactions.commands (
                id text PRIMARY KEY, tenant text NOT NULL, state text NOT NULL,
                worker text NOT NULL, generation integer NOT NULL,
                lease_until timestamptz NOT NULL, UNIQUE (tenant,id))""")
            conn.execute("""CREATE TABLE sim01_interactions.effects (
                tenant text NOT NULL, command_id text NOT NULL, effect_id text NOT NULL,
                generation integer NOT NULL, outcome text NOT NULL
                    CHECK (outcome IN ('intent','SUCCESS','NO_EFFECT')),
                PRIMARY KEY (tenant,command_id,effect_id),
                FOREIGN KEY (tenant,command_id) REFERENCES sim01_interactions.commands(tenant,id))""")
            conn.execute("""CREATE TABLE sim01_interactions.receipts (
                receipt_id text PRIMARY KEY, tenant text NOT NULL, command_id text NOT NULL,
                effect_id text NOT NULL, fingerprint text NOT NULL,
                UNIQUE(tenant,command_id,effect_id),
                FOREIGN KEY (tenant,command_id,effect_id)
                    REFERENCES sim01_interactions.effects(tenant,command_id,effect_id))""")
            conn.execute("""INSERT INTO sim01_interactions.commands
                VALUES ('c1','t1','running','w1',1,clock_timestamp()+interval '10 minutes'),
                       ('c2','t2','running','w2',1,clock_timestamp()+interval '10 minutes')""")

    @staticmethod
    def begin_effect(conn, command, tenant, worker, generation, effect):
        # Lock command first; the recovery path uses the same lock order.
        row = conn.execute("""SELECT state,worker,generation,lease_until>clock_timestamp()
            FROM sim01_interactions.commands WHERE id=%s AND tenant=%s FOR UPDATE""",
            (command,tenant)).fetchone()
        if row != ("running",worker,generation,True):
            return False
        return conn.execute("""INSERT INTO sim01_interactions.effects
            VALUES (%s,%s,%s,%s,'intent') ON CONFLICT DO NOTHING RETURNING effect_id""",
            (tenant,command,effect,generation)).fetchone() is not None

    @staticmethod
    def recover(conn, command, tenant):
        row = conn.execute("""SELECT state,lease_until<=clock_timestamp()
            FROM sim01_interactions.commands WHERE id=%s AND tenant=%s FOR UPDATE""",
            (command,tenant)).fetchone()
        if row != ("running",True):
            return None
        # Separate statement after taking lock: fresh READ COMMITTED snapshot.
        unknown = conn.execute("""SELECT EXISTS(SELECT 1 FROM sim01_interactions.effects
            WHERE command_id=%s AND tenant=%s AND outcome='intent')""",
            (command,tenant)).fetchone()[0]
        if unknown:
            conn.execute("""UPDATE sim01_interactions.commands SET state='reconciliation_required'
                WHERE id=%s AND tenant=%s""",(command,tenant))
            return "reconciliation_required"
        conn.execute("""UPDATE sim01_interactions.commands SET worker='recovery',
            generation=generation+1,lease_until=clock_timestamp()+interval '10 minutes'
            WHERE id=%s AND tenant=%s""",(command,tenant))
        return "reclaimed"

    def test_recovery_wins_then_old_worker_cannot_create_effect(self):
        with connect() as conn:
            conn.execute("""UPDATE sim01_interactions.commands SET
                lease_until=clock_timestamp()-interval '1 second' WHERE id='c1'""")
        locked = Event()
        contender = Event()

        def recover_first():
            with connect() as conn:
                self.assertEqual(self.recover(conn,"c1","t1"),"reclaimed")
                locked.set()
                self.assertTrue(contender.wait(5))

        def old_worker():
            self.assertTrue(locked.wait(5))
            with connect() as conn:
                contender.set()
                return self.begin_effect(conn,"c1","t1","w1",1,"e1")

        with ThreadPoolExecutor(max_workers=2) as pool:
            recovery=pool.submit(recover_first)
            old=pool.submit(old_worker)
            recovery.result(timeout=15)
            self.assertFalse(old.result(timeout=15))
        with connect() as conn:
            self.assertEqual(conn.execute("SELECT count(*) FROM sim01_interactions.effects").fetchone()[0],0)

    def test_effect_wins_then_recovery_observes_intent(self):
        ready=Event()
        contender=Event()

        def effect_first():
            with connect() as conn:
                self.assertTrue(self.begin_effect(conn,"c1","t1","w1",1,"e1"))
                # Fault injection: expire lease within the holding transaction.
                conn.execute("""UPDATE sim01_interactions.commands SET
                    lease_until=clock_timestamp()-interval '1 second' WHERE id='c1'""")
                ready.set()
                self.assertTrue(contender.wait(5))

        def recovery_second():
            self.assertTrue(ready.wait(5))
            with connect() as conn:
                contender.set()
                return self.recover(conn,"c1","t1")

        with ThreadPoolExecutor(max_workers=2) as pool:
            first=pool.submit(effect_first)
            second=pool.submit(recovery_second)
            first.result(timeout=15)
            self.assertEqual(second.result(timeout=15),"reconciliation_required")

    def test_backend_termination_rolls_back_uncommitted_intent(self):
        victim=connect()
        try:
            pid=victim.execute("SELECT pg_backend_pid()").fetchone()[0]
            self.assertTrue(self.begin_effect(victim,"c1","t1","w1",1,"e1"))
            with connect() as observer:
                self.assertEqual(observer.execute("SELECT count(*) FROM sim01_interactions.effects").fetchone()[0],0)
                self.assertTrue(observer.execute("SELECT pg_terminate_backend(%s)",(pid,)).fetchone()[0])
            with self.assertRaises(psycopg.Error):
                victim.execute("SELECT 1")
        finally:
            victim.close()
        with connect() as conn:
            self.assertEqual(conn.execute("SELECT count(*) FROM sim01_interactions.effects").fetchone()[0],0)

    def test_committed_intent_survives_connection_termination(self):
        victim=connect()
        try:
            pid=victim.execute("SELECT pg_backend_pid()").fetchone()[0]
            self.assertTrue(self.begin_effect(victim,"c1","t1","w1",1,"e1"))
            victim.commit()
            with connect() as observer:
                self.assertTrue(observer.execute("SELECT pg_terminate_backend(%s)",(pid,)).fetchone()[0])
            with connect() as conn:
                conn.execute("""UPDATE sim01_interactions.commands SET
                    lease_until=clock_timestamp()-interval '1 second' WHERE id='c1'""")
                self.assertEqual(self.recover(conn,"c1","t1"),"reconciliation_required")
        finally:
            victim.close()

    def test_receipt_identity_and_completed_effect_resume(self):
        with connect() as conn:
            self.assertTrue(self.begin_effect(conn,"c1","t1","w1",1,"e1"))
            conn.execute("""INSERT INTO sim01_interactions.receipts
                VALUES ('r1','t1','c1','e1','digest-1')""")
            conn.execute("""UPDATE sim01_interactions.effects SET outcome='SUCCESS'
                WHERE tenant='t1' AND command_id='c1' AND effect_id='e1'""")
        with self.assertRaises(psycopg.errors.UniqueViolation):
            with connect() as conn:
                conn.execute("""INSERT INTO sim01_interactions.receipts
                    VALUES ('r1','t1','c1','e1','conflicting-digest')""")
        with connect() as conn:
            conn.execute("""UPDATE sim01_interactions.commands SET
                lease_until=clock_timestamp()-interval '1 second' WHERE id='c1'""")
            self.assertEqual(self.recover(conn,"c1","t1"),"reclaimed")
            self.assertFalse(self.begin_effect(conn,"c1","t1","recovery",2,"e1"))
            self.assertTrue(self.begin_effect(conn,"c1","t1","recovery",2,"e2"))
            self.assertEqual(conn.execute("""SELECT fingerprint FROM sim01_interactions.receipts
                WHERE receipt_id='r1'""").fetchone()[0],"digest-1")

    def test_nonowner_tenant_and_observer_privileges(self):
        # Per-tenant roles in this probe, not a proposed production identity mapping.
        with connect() as conn:
            for role in ("sim01_tenant1","sim01_observer"):
                conn.execute(psycopg.sql.SQL("DROP ROLE IF EXISTS {}").format(psycopg.sql.Identifier(role)))
                conn.execute(psycopg.sql.SQL("CREATE ROLE {} NOLOGIN NOSUPERUSER NOBYPASSRLS").format(psycopg.sql.Identifier(role)))
            conn.execute("GRANT USAGE ON SCHEMA sim01_interactions TO sim01_tenant1,sim01_observer")
            conn.execute("GRANT SELECT,UPDATE ON sim01_interactions.commands TO sim01_tenant1")
            conn.execute("GRANT SELECT ON sim01_interactions.commands TO sim01_observer")
            conn.execute("ALTER TABLE sim01_interactions.commands ENABLE ROW LEVEL SECURITY")
            conn.execute("ALTER TABLE sim01_interactions.commands FORCE ROW LEVEL SECURITY")
            conn.execute("""CREATE POLICY tenant1 ON sim01_interactions.commands TO sim01_tenant1
                USING (tenant='t1') WITH CHECK (tenant='t1')""")
            conn.execute("""CREATE POLICY observer_read ON sim01_interactions.commands FOR SELECT
                TO sim01_observer USING (true)""")
        try:
            with connect() as conn:
                conn.execute("SET LOCAL ROLE sim01_tenant1")
                self.assertEqual(conn.execute("SELECT id FROM sim01_interactions.commands").fetchall(),[("c1",)])
                self.assertEqual(conn.execute("UPDATE sim01_interactions.commands SET state='failed' WHERE id='c2'").rowcount,0)
            with self.assertRaises(psycopg.errors.InsufficientPrivilege):
                with connect() as conn:
                    conn.execute("SET LOCAL ROLE sim01_tenant1")
                    conn.execute("UPDATE sim01_interactions.commands SET tenant='t2' WHERE id='c1'")
            with connect() as conn:
                conn.execute("SET LOCAL ROLE sim01_observer")
                self.assertEqual(conn.execute("SELECT count(*) FROM sim01_interactions.commands").fetchone()[0],2)
            with self.assertRaises(psycopg.errors.InsufficientPrivilege):
                with connect() as conn:
                    conn.execute("SET LOCAL ROLE sim01_observer")
                    conn.execute("UPDATE sim01_interactions.commands SET state='completed' WHERE id='c1'")
        finally:
            with connect() as conn:
                conn.execute("DROP SCHEMA sim01_interactions CASCADE")
                conn.execute("DROP ROLE sim01_tenant1,sim01_observer")


if __name__ == "__main__":
    unittest.main(verbosity=2)
