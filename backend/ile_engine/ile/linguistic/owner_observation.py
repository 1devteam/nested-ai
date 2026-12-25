"""Experimental owner observations and proposal assembly; never activates a revision."""

from __future__ import annotations
from dataclasses import dataclass, field
import json
import re
from typing import Any
from .resource_consumers import ResourceLexicon
from .structural_reconciliation import ReconciledCooperation
from .linguistic_resources import ResourceSnapshot, normalized_key
from ..observations import Observation as ILEObservation, ObservationLedger


@dataclass(frozen=True)
class Observation:
    owner: str
    generation: str
    expression: str
    status: str


@dataclass(frozen=True)
class ObservingLexicon(ResourceLexicon):
    """The lexical owner reports its own failed recognition, not a new meaning."""

    generation: str = ""
    observations: list[Observation] = field(default_factory=list, compare=False, repr=False)

    def convert(self, value: str, direction: str) -> str:
        try:
            return super().convert(value, direction)
        except ValueError:
            if direction == "interpret" and isinstance(value, str) and value.strip():
                self.observations.append(
                    Observation("lexicon", self.generation, normalized_key(value), "unrecognized")
                )
            raise


class ObservedCooperation(ReconciledCooperation):
    """Bind observational lexical owner at construction; preserve ordinary contracts."""

    def __init__(self, snapshot: ResourceSnapshot, support: Any) -> None:
        super().__init__(snapshot, support)
        # Construction-time experimental substitution, never an active revision.
        object.__setattr__(self, "lexicon", ObservingLexicon(snapshot.entries, snapshot.digest))

    def context_evidence(self, source: str) -> dict[str, Any]:
        """Collect actual cooperating mechanism outcomes for one interaction."""
        start = len(self.trace)
        initial = len(self.lexicon.observations)
        meaning = self.interpret(source)
        return {
            "source": source,
            "generation": self.snapshot.digest,
            "observations": self.lexicon.observations[initial:],
            "cooperation": [dict(row) for row in self.trace[start:] if row["status"] == "accepted"],
            "meaning": meaning,
        }


def assemble_candidate(
    parent_raw: bytes, observations: list[Observation], clarifications: list[str], version: str
) -> bytes | None:
    """Assemble an unprivileged alias proposal from explicit clarification.

    The clarification is a supplied claim, not semantic truth. Qualification is separate.
    No storage, authority credentials, or active binding are accepted here.
    """
    parent = ResourceSnapshot.parse(parent_raw)
    if not observations or not clarifications:
        return None
    if any(
        not isinstance(o, Observation) or not isinstance(o.expression, str) for o in observations
    ):
        return None
    unresolved = {
        o.expression
        for o in observations
        if o.owner == "lexicon" and o.generation == parent.digest and o.status == "unrecognized"
    }
    associations: dict[str, str] = {}
    lexicon = ResourceLexicon(parent.entries)
    for clarification in clarifications:
        if not isinstance(clarification, str) or len(clarification) > 500:
            return None
        match = re.fullmatch(r"by (.+?) i mean (.+?)\.?", normalized_key(clarification))
        if not match or match[1] not in unresolved:
            return None
        try:
            concept = lexicon.convert(match[2], "interpret")
        except ValueError:
            return None
        if match[1] in associations and associations[match[1]] != concept:
            return None
        associations[match[1]] = concept
    data = json.loads(parent_raw)
    data["version"] = version
    for row in data["concepts"]:
        row["aliases"].extend(a for a, c in sorted(associations.items()) if c == row["id"])
    raw = json.dumps(data, sort_keys=True).encode()
    ResourceSnapshot.parse(raw)
    return raw


@dataclass(frozen=True)
class CorrelatedObservation:
    """Advisory witness; event identity is supplied by the evidence producer."""

    identity: str
    event: str
    owner: str
    consumer: str
    generation: str
    source: str
    status: str
    payload: str


def correlated_context(
    engine: ObservedCooperation, source: str, event: str
) -> tuple[CorrelatedObservation, ...]:
    """Capture existing mechanism and support traces, including rejected uses.

    Correlation is not authentication or proof of independent evidence.
    """
    if type(event) is not str or not 0 < len(event) <= 128:
        raise ValueError("invalid event identity")
    start, support_start = len(engine.trace), len(engine.support_trace)
    context = engine.context_evidence(source)
    rows = []
    for row in engine.trace[start:]:
        rows.append(
            (
                row["mechanism"],
                row["consumer"],
                row["status"],
                {k: v for k, v in row.items() if k != "instance"},
            )
        )
    for row in engine.support_trace[support_start:]:
        rows.append(
            (
                "spelling",
                row["consumer"],
                row.get("status", "observed"),
                {k: v for k, v in row.items() if k != "instance"},
            )
        )
    rows.append(("cooperation", "digest", "observed", {"issues": context["meaning"].issues}))
    return tuple(
        CorrelatedObservation(
            f"{event}:{i}",
            event,
            owner,
            consumer,
            engine.snapshot.digest,
            source,
            status,
            json.dumps(payload, sort_keys=True, separators=(",", ":")),
        )
        for i, (owner, consumer, status, payload) in enumerate(rows)
    )


def record_cooperative_observations(
    engine: ObservedCooperation, source: str, event: str, ledger: ObservationLedger
) -> tuple[ObservationLedger, tuple[ILEObservation, ...]]:
    """Add a cooperative interaction to ILE's shared evidence graph.

    Mechanism reports share the caller-declared event evidence group, so their
    number cannot inflate independent support. The collective result explicitly
    depends on the mechanism contributions. All are neutral by default: a trace
    is an observation of operation, not proof that its semantic content is true.
    """
    rows = correlated_context(engine, source, event)
    captured: list[ILEObservation] = []
    mechanism_ids = tuple(row.identity for row in rows if row.owner != "cooperation")
    for row in rows:
        observation = ILEObservation(
            identity=row.identity,
            event=event,
            evidence_group=event,
            origin=f"{row.owner}:{row.consumer}",
            subject=source,
            relationship=(
                "collective_interpretation"
                if row.owner == "cooperation"
                else f"operation:{row.consumer}"
            ),
            object=row.status,
            context=(row.generation, row.consumer),
            outcome=row.payload,
            dependencies=mechanism_ids if row.owner == "cooperation" else (),
            polarity="neutral",
        )
        captured.append(observation)
    frame = tuple(captured)
    return ledger.append_frame(frame), frame
