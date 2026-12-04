"""Isolated PostgreSQL mechanism probes. Never connect to application or production DB."""
import os
import unittest
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
import psycopg

DSN = os.environ["SIM01_TEST_DSN"]


def connect():
    conn = psycopg.connect(DSN, connect_timeout=5, options="-c statement_timeout=10000 -c lock_timeout=5000")
    if conn.info.dbname != "sim01_disposable" or conn.info.host not in {"127.0.0.1", "localhost"}:
        conn.close()
        raise RuntimeError("Disposable local database required")
    return conn


class PostgreSQLTests(unittest.TestCase):
    def setUp(self):
        with connect() as conn:
            conn.execute("DROP SCHEMA IF EXISTS sim01 CASCADE")
            conn.execute("CREATE SCHEMA sim01")
            conn.execute("""CREATE TABLE sim01.commands (
                id text PRIMARY KEY, tenant text NOT NULL, principal text NOT NULL,
                intent_key text NOT NULL, fingerprint text NOT NULL,
                state text NOT NULL DEFAULT 'queued', generation integer NOT NULL DEFAULT 0,
                worker text, lease_until timestamptz,
                UNIQUE (tenant, principal, intent_key))""")
            conn.execute("""CREATE TABLE sim01.events (
                command_id text REFERENCES sim01.commands(id), kind text,
                PRIMARY KEY (command_id, kind))""")
            conn.execute("""CREATE TABLE sim01.effects (
                command_id text REFERENCES sim01.commands(id), effect_id text,
                outcome text NOT NULL CHECK (outcome IN ('intent','SUCCESS','NO_EFFECT')),
                PRIMARY KEY (command_id, effect_id))""")

    def seed(self):
        with connect() as conn:
            conn.execute("INSERT INTO sim01.commands(id,tenant,principal,intent_key,fingerprint) VALUES ('c','t','p','k','hash')")
            conn.execute("INSERT INTO sim01.events VALUES ('c','accepted')")

    def test_admission_transaction_rollback(self):
        with self.assertRaises(psycopg.errors.ForeignKeyViolation):
            with connect() as conn:
                conn.execute("INSERT INTO sim01.commands(id,tenant,principal,intent_key,fingerprint) VALUES ('c','t','p','k','hash')")
                conn.execute("INSERT INTO sim01.events VALUES ('missing','accepted')")
        with connect() as conn:
            self.assertEqual(conn.execute("SELECT count(*) FROM sim01.commands").fetchone()[0], 0)
            self.assertEqual(conn.execute("SELECT count(*) FROM sim01.events").fetchone()[0], 0)

    def test_concurrent_identity_unique(self):
        barrier = Barrier(2)
        def submit(identifier):
            with connect() as conn:
                barrier.wait(5)
                result = conn.execute("""INSERT INTO sim01.commands(id,tenant,principal,intent_key,fingerprint)
                    VALUES (%s,'t','p','k','hash') ON CONFLICT (tenant,principal,intent_key)
                    DO NOTHING RETURNING id""", (identifier,)).fetchone()
                if result:
                    conn.execute("INSERT INTO sim01.events VALUES (%s,'accepted')", (identifier,))
                return result
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(submit, ["c1", "c2"]))
        self.assertEqual(sum(r is not None for r in results), 1)
        with connect() as conn:
            self.assertEqual(conn.execute("SELECT count(*) FROM sim01.commands").fetchone()[0], 1)
            self.assertEqual(conn.execute("SELECT count(*) FROM sim01.events").fetchone()[0], 1)

    def test_concurrent_claim_and_stale_generation(self):
        self.seed()
        barrier = Barrier(2)
        def claim(worker):
            with connect() as conn:
                barrier.wait(5)
                return conn.execute("""UPDATE sim01.commands SET state='running',
                    worker=%s,generation=generation+1,lease_until=clock_timestamp()+interval '1 minute'
                    WHERE id='c' AND state='queued' RETURNING worker,generation""", (worker,)).fetchone()
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(claim, ["w1", "w2"]))
        winners = [r for r in results if r is not None]
        self.assertEqual(len(winners), 1)
        worker, generation = winners[0]
        with connect() as conn:
            conn.execute("UPDATE sim01.commands SET lease_until=clock_timestamp()-interval '1 second' WHERE id='c'")
            new = conn.execute("""UPDATE sim01.commands SET worker='w3',generation=generation+1,
                lease_until=clock_timestamp()+interval '1 minute' WHERE id='c'
                AND state='running' AND lease_until<=clock_timestamp() RETURNING generation""").fetchone()
            self.assertGreater(new[0], generation)
            stale = conn.execute("""UPDATE sim01.commands SET state='completed' WHERE id='c'
                AND worker=%s AND generation=%s AND lease_until>clock_timestamp()""", (worker,generation))
            self.assertEqual(stale.rowcount, 0)

    def test_effect_intent_blocks_reclaim(self):
        self.seed()
        with connect() as conn:
            conn.execute("UPDATE sim01.commands SET state='running',worker='w1',generation=1,lease_until=clock_timestamp()-interval '1 second' WHERE id='c'")
            conn.execute("INSERT INTO sim01.effects VALUES ('c','effect-1','intent')")
        with connect() as conn:
            row = conn.execute("""UPDATE sim01.commands SET state=CASE WHEN EXISTS
                (SELECT 1 FROM sim01.effects WHERE command_id='c' AND outcome='intent')
                THEN 'reconciliation_required' ELSE 'queued' END
                WHERE id='c' AND state='running' AND lease_until<=clock_timestamp()
                RETURNING state""").fetchone()
            self.assertEqual(row[0], "reconciliation_required")
            self.assertEqual(conn.execute("SELECT generation FROM sim01.commands WHERE id='c'").fetchone()[0], 1)

    def test_terminal_event_failure_rolls_back(self):
        self.seed()
        with self.assertRaises(psycopg.errors.UniqueViolation):
            with connect() as conn:
                conn.execute("UPDATE sim01.commands SET state='completed' WHERE id='c'")
                conn.execute("INSERT INTO sim01.events VALUES ('c','accepted')")
        with connect() as conn:
            self.assertEqual(conn.execute("SELECT state FROM sim01.commands WHERE id='c'").fetchone()[0], "queued")
            self.assertEqual(conn.execute("SELECT count(*) FROM sim01.events").fetchone()[0], 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
