"""Append-only, correlated observations for ILE's shared evidence graph.

Evidence-group identifiers express producer-declared correlation. They are not
authentication, proof of independence, or a trust score.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
import json
from typing import Literal
import builtins

Polarity = Literal["supports", "refutes", "neutral"]
Kind = Literal["relation", "utilization"]


@dataclass(frozen=True)
class Observation:
    """A single perspective on an event, linked to the common evidence graph."""

    identity: str
    event: str
    evidence_group: str
    origin: str
    subject: str
    relationship: str
    object: str
    context: tuple[str, ...] = ()
    outcome: str = "observed"
    dependencies: tuple[str, ...] = ()
    contradictions: tuple[str, ...] = ()
    polarity: Polarity = "neutral"
    kind: Kind = "relation"

    def __post_init__(self) -> None:
        for name in (
            "identity",
            "event",
            "evidence_group",
            "origin",
            "subject",
            "relationship",
            "object",
        ):
            value = getattr(self, name)
            if type(value) is not str or not value or len(value) > 256:
                raise ValueError(f"invalid observation {name}")
        if type(self.outcome) is not str or not self.outcome or len(self.outcome) > 8192:
            raise ValueError("invalid observation outcome")
        if self.polarity not in ("supports", "refutes", "neutral"):
            raise ValueError("invalid observation polarity")
        if self.kind not in ("relation", "utilization"):
            raise ValueError("invalid observation kind")
        for name in ("context", "dependencies", "contradictions"):
            values = getattr(self, name)
            if (
                type(values) is not tuple
                or len(values) > 64
                or any(type(value) is not str or not value or len(value) > 256 for value in values)
            ):
                raise ValueError(f"invalid observation {name}")
            if len(set(values)) != len(values):
                raise ValueError(f"duplicate observation {name}")
        if self.kind == "utilization" and self.outcome not in ("success", "failure"):
            raise ValueError("utilization outcome must be success or failure")

    def as_dict(self) -> dict[str, builtins.object]:
        """Return the canonical JSON-compatible representation."""
        return {
            "identity": self.identity,
            "event": self.event,
            "evidence_group": self.evidence_group,
            "origin": self.origin,
            "subject": self.subject,
            "relationship": self.relationship,
            "object": self.object,
            "context": list(self.context),
            "outcome": self.outcome,
            "dependencies": list(self.dependencies),
            "contradictions": list(self.contradictions),
            "polarity": self.polarity,
            "kind": self.kind,
        }

    def encode(self) -> bytes:
        return json.dumps(self.as_dict(), sort_keys=True, separators=(",", ":")).encode()


@dataclass(frozen=True)
class ObservationLedger:
    """Immutable observation graph with explicit withdrawal and stable replay."""

    observations: tuple[Observation, ...] = ()
    withdrawn: tuple[str, ...] = ()

    def append(self, observation: Observation) -> ObservationLedger:
        if not isinstance(observation, Observation):
            raise ValueError("invalid observation")
        if len(self.observations) >= 4096 or any(
            row.identity == observation.identity for row in self.observations
        ):
            raise ValueError("duplicate identity or ledger bound exceeded")
        known = {row.identity for row in self.observations}
        if any(ref not in known for ref in observation.dependencies + observation.contradictions):
            raise ValueError("observation references unknown evidence")
        rows = self.observations + (observation,)
        if len(observation.encode()) > 16_384:
            raise ValueError("observation size bound exceeded")
        return replace(self, observations=rows)

    def append_frame(self, rows: tuple[Observation, ...]) -> ObservationLedger:
        """Atomically append one same-event DAG, resolving local dependencies."""
        if type(rows) is not tuple or not rows or len(rows) > 256:
            raise ValueError("invalid or oversized observation frame")
        event = rows[0].event
        identities = {row.identity for row in rows if isinstance(row, Observation)}
        if len(identities) != len(rows) or any(row.event != event for row in rows):
            raise ValueError("frame identities must be unique and share one event")
        if identities.intersection(row.identity for row in self.observations):
            raise ValueError("duplicate observation identity")
        known = {row.identity for row in self.observations}
        pending = list(rows)
        result = self
        while pending:
            ready = next(
                (row for row in pending if set(row.dependencies + row.contradictions) <= known),
                None,
            )
            if ready is None:
                raise ValueError("frame contains unknown references or a dependency cycle")
            result = result.append(ready)
            known.add(ready.identity)
            pending.remove(ready)
        return result

    def withdraw(self, identity: str) -> ObservationLedger:
        """Append a correction marker; evidence history itself is retained."""
        if identity in self.withdrawn or not any(
            row.identity == identity for row in self.observations
        ):
            raise ValueError("unknown or already withdrawn evidence")
        return replace(self, withdrawn=self.withdrawn + (identity,))

    def active(self) -> tuple[Observation, ...]:
        withdrawn = set(self.withdrawn)
        return tuple(row for row in self.observations if row.identity not in withdrawn)

    def encode(self) -> bytes:
        return json.dumps(
            {
                "observations": [row.as_dict() for row in self.observations],
                "withdrawn": list(self.withdrawn),
            },
            sort_keys=True,
            separators=(",", ":"),
        ).encode()

    @classmethod
    def replay(cls, raw: bytes) -> ObservationLedger:
        if type(raw) is not bytes or len(raw) > 2_000_000:
            raise ValueError("invalid or oversized ledger")
        data = json.loads(raw)
        if type(data) is not dict or set(data) != {"observations", "withdrawn"}:
            raise ValueError("invalid ledger schema")
        if (
            not isinstance(data["observations"], list)
            or len(data["observations"]) > 4096
            or not isinstance(data["withdrawn"], list)
        ):
            raise ValueError("invalid ledger bounds")
        rows = []
        known = set()
        for item in data["observations"]:
            if type(item) is not dict or set(item) != {
                "identity",
                "event",
                "evidence_group",
                "origin",
                "subject",
                "relationship",
                "object",
                "context",
                "outcome",
                "dependencies",
                "contradictions",
                "polarity",
                "kind",
            }:
                raise ValueError("invalid observation schema")
            for name in ("context", "dependencies", "contradictions"):
                item[name] = tuple(item[name])
            row = Observation(**item)
            if (
                row.identity in known
                or not set(row.dependencies + row.contradictions) <= known
                or len(row.encode()) > 16_384
            ):
                raise ValueError("invalid ledger observation")
            rows.append(row)
            known.add(row.identity)
        withdrawn = []
        seen = set()
        for identity in data["withdrawn"]:
            if not isinstance(identity, str) or identity not in known or identity in seen:
                raise ValueError("invalid ledger withdrawal")
            withdrawn.append(identity)
            seen.add(identity)
        ledger = cls(tuple(rows), tuple(withdrawn))
        if ledger.encode() != raw:
            raise ValueError("noncanonical observation ledger")
        return ledger


def frame_observations(rows: tuple[Observation, ...]) -> tuple[Observation, ...]:
    """Validate a same-event contribution set; same evidence group stays correlated."""
    if type(rows) is not tuple or not rows:
        raise ValueError("observation frame must be a nonempty tuple")
    event = rows[0].event
    if any(not isinstance(row, Observation) or row.event != event for row in rows):
        raise ValueError("frame observations must share one event")
    if len({row.identity for row in rows}) != len(rows):
        raise ValueError("duplicate frame identity")
    return rows
