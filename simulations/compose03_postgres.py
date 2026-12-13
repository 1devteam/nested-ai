"""Disposable PostgreSQL adapter for the exact COMPOSE-03 v0 operation model.

A single locked JSONB aggregate deliberately measures a coarse-grained baseline,
not the proposed normalized application schema. All model effects are synthetic.
"""
from __future__ import annotations

import os
from typing import Any, Callable

import psycopg
from psycopg.types.json import Jsonb

from compose03 import Repository

DSN = os.environ["COMPOSE03_TEST_DSN"]


def connect() -> psycopg.Connection:
    """Fail closed unless connected to the designated local disposable database."""
    conn = psycopg.connect(DSN, connect_timeout=5,
                           options="-c statement_timeout=15000 -c lock_timeout=10000")
    if conn.info.dbname != "compose03_disposable" or conn.info.host not in {"127.0.0.1", "localhost"}:
        conn.close()
        raise RuntimeError("Disposable local database required")
    return conn


def initialize() -> None:
    """Create the probe schema once; never drop existing objects."""
    with connect() as conn:
        conn.execute("CREATE SCHEMA compose03_empirical")
        conn.execute("""CREATE TABLE compose03_empirical.aggregate (
            id integer PRIMARY KEY CHECK (id = 1),
            body jsonb NOT NULL CHECK (jsonb_typeof(body) = 'object'))""")
        conn.execute("INSERT INTO compose03_empirical.aggregate VALUES (1,%s)",
                     (Jsonb(Repository().snapshot()),))


class PostgresRepository(Repository):
    """Use the same operation callbacks as the mock with actual commit/rollback."""
    def __init__(self) -> None:
        # Synthetic logical time is fixed during concurrent workload phases.
        self.now = 0

    def snapshot(self) -> dict:
        with connect() as conn:
            return conn.execute("SELECT body FROM compose03_empirical.aggregate WHERE id=1").fetchone()[0]

    def transact(self, operation: Callable[[dict], Any], fault: bool = False, *,
                 scope: tuple[str, ...] | None = None) -> Any:
        with connect() as conn:
            staged = conn.execute("SELECT body FROM compose03_empirical.aggregate WHERE id=1 FOR UPDATE").fetchone()[0]
            result = operation(staged)
            if result is None:
                conn.rollback()
                return None
            conn.execute("UPDATE compose03_empirical.aggregate SET body=%s WHERE id=1", (Jsonb(staged),))
            if fault:
                # Actual SQL write was issued; rollback is not a mocked branch.
                conn.rollback()
                return None
            conn.commit()
            return result
