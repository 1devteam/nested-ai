"""Transactional, file-backed storage for ILE's shared observation ledger.

The store persists evidence only. It does not evaluate, promote, or activate
understanding; callers pass a snapshot to ILE's single induction owner.
"""
from __future__ import annotations

import json
from pathlib import Path
import sqlite3
from contextlib import contextmanager
from typing import Iterator, TypeAlias

from .observations import Observation, ObservationLedger

DatabasePath: TypeAlias = str | Path
_SCHEMA_VERSION = "1"


class SQLiteObservationStore:
    """Persist immutable observations and withdrawals in SQLite transactions.

    Each write takes an immediate SQLite transaction, validates against the
    full current ledger, and commits the complete frame or withdrawal. The
    ledger's existing hard bounds and validation remain authoritative.
    """

    def __init__(self, database: DatabasePath) -> None:
        if not isinstance(database, (str, Path)):
            raise TypeError("database must be a filesystem path")
        database_text = str(database)
        if not database_text or database_text == ":memory:":
            raise ValueError("a persistent filesystem database path is required")
        self.database = Path(database_text)
        self.database.parent.mkdir(parents=True, exist_ok=True)
        self._initialize()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.database, timeout=10, isolation_level=None)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA busy_timeout = 10000")
        return connection

    @contextmanager
    def _connection(self) -> Iterator[sqlite3.Connection]:
        """Commit or roll back work, then always release the file handle."""
        connection = self._connect()
        try:
            with connection:
                yield connection
        finally:
            connection.close()

    def _initialize(self) -> None:
        """Create the first schema or reject an unknown schema version."""
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute(
                "CREATE TABLE IF NOT EXISTS ile_metadata "
                "(key TEXT PRIMARY KEY, value TEXT NOT NULL)"
            )
            connection.execute(
                "CREATE TABLE IF NOT EXISTS ile_observations "
                "(sequence INTEGER PRIMARY KEY AUTOINCREMENT, "
                "identity TEXT NOT NULL UNIQUE, payload BLOB NOT NULL)"
            )
            connection.execute(
                "CREATE TABLE IF NOT EXISTS ile_withdrawals "
                "(sequence INTEGER PRIMARY KEY AUTOINCREMENT, "
                "identity TEXT NOT NULL UNIQUE, "
                "FOREIGN KEY(identity) REFERENCES ile_observations(identity))"
            )
            for table in ("ile_observations", "ile_withdrawals"):
                connection.execute(
                    f"CREATE TRIGGER IF NOT EXISTS {table}_reject_update "
                    f"BEFORE UPDATE ON {table} "
                    "BEGIN SELECT RAISE(ABORT, 'observation history is append-only'); END"
                )
                connection.execute(
                    f"CREATE TRIGGER IF NOT EXISTS {table}_reject_delete "
                    f"BEFORE DELETE ON {table} "
                    "BEGIN SELECT RAISE(ABORT, 'observation history is append-only'); END"
                )
            connection.execute(
                "INSERT OR IGNORE INTO ile_metadata(key, value) "
                "VALUES ('schema_version', ?)", (_SCHEMA_VERSION,)
            )
            version = connection.execute(
                "SELECT value FROM ile_metadata WHERE key = 'schema_version'"
            ).fetchone()[0]
            if version != _SCHEMA_VERSION:
                raise RuntimeError(f"unsupported observation-store schema: {version}")

    @staticmethod
    def _snapshot(connection: sqlite3.Connection) -> ObservationLedger:
        """Read and validate a canonical ledger snapshot inside a transaction."""
        payloads = [json.loads(bytes(row[0])) for row in connection.execute(
            "SELECT payload FROM ile_observations ORDER BY sequence"
        )]
        withdrawn = [row[0] for row in connection.execute(
            "SELECT identity FROM ile_withdrawals ORDER BY sequence"
        )]
        raw = json.dumps(
            {"observations": payloads, "withdrawn": withdrawn},
            sort_keys=True,
            separators=(",", ":"),
        ).encode()
        return ObservationLedger.replay(raw)

    def snapshot(self) -> ObservationLedger:
        """Return a validated immutable snapshot of all persisted evidence."""
        with self._connection() as connection:
            connection.execute("BEGIN")
            return self._snapshot(connection)

    def append_frame(self, rows: tuple[Observation, ...]) -> ObservationLedger:
        """Atomically append one event frame, including its dependency order."""
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            current = self._snapshot(connection)
            updated = current.append_frame(rows)
            if len(updated.encode()) > 2_000_000:
                raise ValueError("observation ledger size bound exceeded")
            for observation in updated.observations[len(current.observations):]:
                connection.execute(
                    "INSERT INTO ile_observations(identity, payload) VALUES (?, ?)",
                    (observation.identity, observation.encode()),
                )
            return updated

    def withdraw(self, identity: str) -> ObservationLedger:
        """Append a durable withdrawal marker without erasing evidence."""
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            current = self._snapshot(connection)
            updated = current.withdraw(identity)
            if len(updated.encode()) > 2_000_000:
                raise ValueError("observation ledger size bound exceeded")
            connection.execute(
                "INSERT INTO ile_withdrawals(identity) VALUES (?)", (identity,)
            )
            return updated
