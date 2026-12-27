"""Exploratory, single-store resource evolution authority.

Existing mechanisms continue to operate on immutable snapshots. This is not a
mechanism-code updater, host authorization service, or a hostile-process security
boundary. The explicitly configured external installation anchor, process and filesystem
administrator are trusted in this bounded experiment.
"""

from __future__ import annotations

from contextlib import closing
from dataclasses import dataclass
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from .linguistic_resources import ResourceSnapshot
from .installation import (
    Installation,
    InstallationError,
    create_installation,
    load_installation,
    reserve_anchor,
    write_anchor,
)
from .qualification import PLANS, QualificationError, canonical, verify_evidence


class Rejected(ValueError):
    """A proposed activation or generation read failed its bounded contract."""


@dataclass(frozen=True)
class Proposal:
    """Unprivileged proposal for a resource-only activation or retained rollback."""

    store_id: str
    installation_id: str
    base_epoch: int
    base_digest: str
    raw: bytes
    rationale: str
    rollback_to: int | None = None


@dataclass(frozen=True)
class Generation:
    """A retained, self-contained resource generation; no live authority dependency."""

    store_id: str
    installation_id: str
    epoch: int
    digest: str
    version: str
    raw: bytes
    base_digest: str | None
    rationale: str
    rollback_to: int | None
    evidence: bytes
    reviewer_signature: bytes
    authority_signature: bytes

    def snapshot(self) -> ResourceSnapshot:
        """Validate the actual retained resource bytes against their identity."""
        snapshot = _snapshot(self.raw)
        if snapshot.digest != self.digest or snapshot.version != self.version:
            raise Rejected("generation identity mismatch")
        return snapshot


def _version_tuple(text: str) -> tuple[int, ...]:
    """Bound activation version parsing and reject ambiguous numeric encodings."""
    if not isinstance(text, str) or not re.fullmatch(
        r"(?:0|[1-9][0-9]{0,8})(?:\.(?:0|[1-9][0-9]{0,8})){2}", text
    ):
        raise Rejected("invalid activation resource version")
    return tuple(int(part) for part in text.split("."))


def _snapshot(raw: bytes) -> ResourceSnapshot:
    try:
        snapshot = ResourceSnapshot.parse(raw)
        _version_tuple(snapshot.version)
        return snapshot
    except (ValueError, TypeError, KeyError, UnicodeError, RecursionError) as exc:
        raise Rejected("invalid resource") from exc


def _public(key: Ed25519PublicKey) -> bytes:
    return key.public_bytes(Encoding.Raw, PublicFormat.Raw)


def _label(value: object, limit: int) -> bool:
    return (
        isinstance(value, str)
        and bool(value.strip())
        and len(value) <= limit
        and value.isprintable()
    )


def qualification_message(proposal: Proposal, evidence: bytes) -> bytes:
    """Canonical reviewer message binds the store, parent, payload and evidence."""
    if (
        not isinstance(proposal, Proposal)
        or not _label(proposal.store_id, 128)
        or not isinstance(proposal.installation_id, str)
        or not re.fullmatch(r"[0-9a-f]{32}", proposal.installation_id)
        or type(proposal.base_epoch) is not int
        or not 0 <= proposal.base_epoch < 2**63 - 1
        or not isinstance(proposal.base_digest, str)
        or len(proposal.base_digest) != 64
        or any(c not in "0123456789abcdef" for c in proposal.base_digest)
        or not isinstance(proposal.raw, bytes)
        or len(proposal.raw) > 100_000
        or not _label(proposal.rationale, 500)
        or (
            proposal.rollback_to is not None
            and (
                type(proposal.rollback_to) is not int
                or not 0 <= proposal.rollback_to < proposal.base_epoch
            )
        )
        or not isinstance(evidence, bytes)
        or not 0 < len(evidence) <= 1_000_000
    ):
        raise Rejected("invalid proposal or evidence envelope")
    content = {
        "scope": "resource-alias-v2",
        "store_id": proposal.store_id,
        "installation_id": proposal.installation_id,
        "base_epoch": proposal.base_epoch,
        "base_digest": proposal.base_digest,
        "resource_sha256": sha256(proposal.raw).hexdigest(),
        "rationale": proposal.rationale,
        "rollback_to": proposal.rollback_to,
        "evidence_sha256": sha256(evidence).hexdigest(),
    }
    return json.dumps(content, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode(
        "ascii"
    )


def _authority_message(message: bytes, signature: bytes) -> bytes:
    return b"ILE-authorize-resource-v2\0" + message + signature


def _verify(public: bytes, signature: bytes, message: bytes, role: str) -> None:
    if not isinstance(signature, bytes) or len(signature) != 64:
        raise Rejected(f"invalid {role} signature")
    try:
        Ed25519PublicKey.from_public_bytes(public).verify(signature, message)
    except (InvalidSignature, ValueError, TypeError) as exc:
        raise Rejected(f"invalid {role} signature") from exc


def _check_retained_evidence(
    evidence: bytes, proposal: Proposal, installation: Installation
) -> None:
    """Read-side identity checks; full experimental replay is required at activation."""
    try:
        data = json.loads(evidence)
        if (
            not isinstance(data, dict)
            or canonical(data) != evidence
            or data.get("schema") != "ile-resource-replay-v2"
            or data.get("qualified") is not True
            or data.get("scope_matched") is not True
            or data.get("parent_digest") != proposal.base_digest
            or data.get("candidate_digest") != sha256(proposal.raw).hexdigest()
            or data.get("rollback") is not (proposal.rollback_to is not None)
            or data.get("source_sha256") != installation.executable_manifest
            or data.get("plan_sha256") != PLANS
        ):
            raise Rejected("retained qualification identity mismatch")
    except (TypeError, ValueError, RecursionError) as exc:
        raise Rejected("invalid retained qualification evidence") from exc


def _installation(path: Path, anchor: Path) -> Installation:
    try:
        return load_installation(path, anchor)
    except InstallationError as exc:
        raise Rejected("invalid installation binding") from exc


def _connect(path: Path, *, read_only: bool = False) -> sqlite3.Connection:
    # A write connection must never silently create a second authority store.
    mode = "ro" if read_only else "rw"
    connection = sqlite3.connect(path.resolve().as_uri() + f"?mode={mode}", uri=True, timeout=5.0)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys=ON")
    return connection


_SCHEMA = (
    "CREATE TABLE policy (singleton INTEGER PRIMARY KEY CHECK(singleton=1), "
    "store_id TEXT NOT NULL, "
    "installation_id TEXT NOT NULL, authority BLOB NOT NULL, reviewer BLOB NOT NULL, "
    "CHECK(authority != reviewer))",
    "CREATE TABLE generations (epoch INTEGER PRIMARY KEY CHECK(epoch>=0), digest TEXT NOT NULL, "
    "version TEXT NOT NULL, raw BLOB NOT NULL, base_digest TEXT, rationale TEXT NOT NULL, "
    "rollback_to INTEGER REFERENCES generations(epoch), evidence BLOB NOT NULL, "
    "reviewer_signature BLOB NOT NULL, authority_signature BLOB NOT NULL)",
    "CREATE TABLE head (singleton INTEGER PRIMARY KEY CHECK(singleton=1), "
    "epoch INTEGER NOT NULL REFERENCES generations(epoch))",
)


def bootstrap(
    path: Path,
    store_id: str,
    raw: bytes,
    authority: Ed25519PublicKey,
    reviewer: Ed25519PublicKey,
    *,
    anchor: Path,
) -> None:
    """Trusted one-time genesis; external anchor is exclusive and required."""
    snapshot = _snapshot(raw)
    authority_bytes, reviewer_bytes = _public(authority), _public(reviewer)
    if not _label(store_id, 128) or authority_bytes == reviewer_bytes:
        raise Rejected("invalid policy or overlapping roles")
    try:
        fd = reserve_anchor(anchor, path)
    except InstallationError as exc:
        raise Rejected("cannot reserve trusted installation anchor") from exc
    try:
        with path.open("xb"):
            pass
        installation = create_installation(
            path, anchor, store_id, authority_bytes, reviewer_bytes, snapshot.digest
        )
        with closing(_connect(path)) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            for statement in _SCHEMA:
                connection.execute(statement)
            connection.execute(
                "INSERT INTO policy VALUES (1,?,?,?,?)",
                (store_id, installation.installation_id, authority_bytes, reviewer_bytes),
            )
            connection.execute(
                "INSERT INTO generations VALUES (0,?,?,?,NULL,?,NULL,?,?,?)",
                (snapshot.digest, snapshot.version, raw, "trusted genesis", b"", b"", b""),
            )
            connection.execute("INSERT INTO head VALUES (1,0)")
        write_anchor(fd, installation)
    except (sqlite3.Error, OSError, InstallationError) as exc:
        # An incomplete bootstrap is never silently retried or granted authority.
        raise Rejected("bootstrap failed; manual trusted recovery required") from exc
    finally:
        os.close(fd)


def _policy(connection: sqlite3.Connection, installation: Installation) -> sqlite3.Row:
    policy = connection.execute("SELECT * FROM policy WHERE singleton=1").fetchone()
    genesis = connection.execute("SELECT digest FROM generations WHERE epoch=0").fetchone()
    if (
        policy is None
        or genesis is None
        or not isinstance(policy["authority"], bytes)
        or len(policy["authority"]) != 32
        or not isinstance(policy["reviewer"], bytes)
        or len(policy["reviewer"]) != 32
        or policy["authority"] == policy["reviewer"]
        or policy["store_id"] != installation.store_id
        or policy["installation_id"] != installation.installation_id
        or policy["authority"].hex() != installation.authority
        or policy["reviewer"].hex() != installation.reviewer
        or genesis["digest"] != installation.genesis_digest
    ):
        raise Rejected("store policy does not match trusted installation")
    return policy


def _read(
    connection: sqlite3.Connection, installation: Installation, epoch: int | None = None
) -> Generation:
    policy = _policy(connection, installation)
    if epoch is None:
        row = connection.execute(
            "SELECT g.* FROM head h JOIN generations g ON h.epoch=g.epoch WHERE h.singleton=1"
        ).fetchone()
    else:
        if type(epoch) is not int or not 0 <= epoch < 2**63:
            raise Rejected("invalid generation epoch")
        row = connection.execute("SELECT * FROM generations WHERE epoch=?", (epoch,)).fetchone()
    if row is None:
        raise Rejected("generation unavailable")
    if (
        epoch is None
        and row["epoch"] != connection.execute("SELECT MAX(epoch) FROM generations").fetchone()[0]
    ):
        raise Rejected("active head does not match retained high-water epoch")
    generation = Generation(
        store_id=policy["store_id"], installation_id=policy["installation_id"], **dict(row)
    )
    generation.snapshot()
    if generation.epoch:
        previous = connection.execute(
            "SELECT digest FROM generations WHERE epoch=?", (generation.epoch - 1,)
        ).fetchone()
        if previous is None or previous["digest"] != generation.base_digest:
            raise Rejected("generation lineage mismatch")
        proposal = Proposal(
            generation.store_id,
            generation.installation_id,
            generation.epoch - 1,
            generation.base_digest,
            generation.raw,
            generation.rationale,
            generation.rollback_to,
        )
        message = qualification_message(proposal, generation.evidence)
        _check_retained_evidence(generation.evidence, proposal, installation)
        _verify(policy["reviewer"], generation.reviewer_signature, message, "reviewer")
        _verify(
            policy["authority"],
            generation.authority_signature,
            _authority_message(message, generation.reviewer_signature),
            "authority",
        )
        if generation.rollback_to is not None:
            target = connection.execute(
                "SELECT raw FROM generations WHERE epoch=?", (generation.rollback_to,)
            ).fetchone()
            if target is None or target["raw"] != generation.raw:
                raise Rejected("rollback lineage mismatch")
    return generation


def read_generation(path: Path, epoch: int | None = None, *, anchor: Path) -> Generation:
    """Read a consistent immutable generation without possessing any signing key."""
    installation = _installation(path, anchor)
    try:
        with closing(_connect(path, read_only=True)) as connection, connection:
            connection.execute("BEGIN")
            return _read(connection, installation, epoch)
    except sqlite3.Error as exc:
        raise Rejected("generation store unavailable") from exc


class EvolutionaryOverseer:
    """Only the configured logical authority can activate a reviewed resource revision.

    A transaction serializes concurrent clients using the same logical key. The
    reviewer has a distinct signing key, and its receipt is bound to the exact
    proposal. Neither this class nor normal consumers can qualify by themselves
    through this API. Direct filesystem access and trusted genesis are outside
    this experiment's authorization boundary.
    """

    def __init__(self, path: Path, authority: Ed25519PrivateKey, *, anchor: Path) -> None:
        self._path = path
        self._anchor = anchor
        self._authority = authority

    def activate(
        self, proposal: Proposal, evidence: bytes, reviewer_signature: bytes
    ) -> Generation:
        """Atomically retain a qualified resource and advance a compare-and-swap head."""
        message = qualification_message(proposal, evidence)
        candidate = _snapshot(proposal.raw)
        installation = _installation(self._path, self._anchor)
        if (proposal.store_id, proposal.installation_id) != (
            installation.store_id,
            installation.installation_id,
        ):
            raise Rejected("wrong installation")
        # Reject old count-only claims and bad signatures before expensive replay.
        _check_retained_evidence(evidence, proposal, installation)
        try:
            with closing(_connect(self._path)) as connection, connection:
                connection.execute("BEGIN IMMEDIATE")
                policy = _policy(connection, installation)
                if _public(self._authority.public_key()) != policy["authority"]:
                    raise Rejected("not the configured evolutionary authority")
                if proposal.store_id != policy["store_id"]:
                    raise Rejected("wrong store")
                _verify(policy["reviewer"], reviewer_signature, message, "reviewer")
                current = _read(connection, installation)
                if (proposal.base_epoch, proposal.base_digest) != (current.epoch, current.digest):
                    raise Rejected("stale parent generation")
                if candidate.digest == current.digest:
                    raise Rejected("no resource change")
                if proposal.rollback_to is None:
                    versions = [
                        _version_tuple(row[0])
                        for row in connection.execute("SELECT version FROM generations")
                    ]
                    if _version_tuple(candidate.version) <= max(versions):
                        raise Rejected("resource version must exceed retained high-water mark")
                else:
                    target = _read(connection, installation, proposal.rollback_to)
                    if target.raw != proposal.raw:
                        raise Rejected("rollback target does not match retained bytes")
                try:
                    verify_evidence(
                        evidence,
                        current.raw,
                        proposal.raw,
                        rollback=proposal.rollback_to is not None,
                        trusted_manifest=installation.executable_manifest,
                    )
                except (
                    QualificationError,
                    ValueError,
                    TypeError,
                    RuntimeError,
                    OSError,
                    subprocess.SubprocessError,
                ) as exc:
                    raise Rejected("qualification replay rejected") from exc
                authority_signature = self._authority.sign(
                    _authority_message(message, reviewer_signature)
                )
                epoch = current.epoch + 1
                connection.execute(
                    "INSERT INTO generations VALUES (?,?,?,?,?,?,?,?,?,?)",
                    (
                        epoch,
                        candidate.digest,
                        candidate.version,
                        proposal.raw,
                        current.digest,
                        proposal.rationale,
                        proposal.rollback_to,
                        evidence,
                        reviewer_signature,
                        authority_signature,
                    ),
                )
                changed = connection.execute(
                    "UPDATE head SET epoch=? WHERE singleton=1 AND epoch=?", (epoch, current.epoch)
                ).rowcount
                if changed != 1:
                    raise Rejected("head compare-and-swap failed")
                return _read(connection, installation, epoch)
        except sqlite3.Error as exc:
            raise Rejected("activation transaction failed") from exc
