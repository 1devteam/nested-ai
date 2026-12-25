"""Close the host observation-to-ILE proposal seam without granting authority.

The existing lexical and collective owners construct candidate bytes. Only a
persisted, still-active work observation from the same tenant and generation can
supply the lexical gap. Clarification remains a claim, not evidence of truth.
"""

from __future__ import annotations

import asyncio
from hashlib import sha256

from backend.ile_engine.ile.linguistic.collective_acquisition import candidate_bytes
from backend.ile_engine.ile.linguistic.english_support import EnglishSupport
from backend.ile_engine.ile.linguistic.evolution import Generation, Proposal, Rejected
from backend.ile_engine.ile.linguistic.owner_observation import (
    ObservedCooperation,
    assemble_candidate,
)
from backend.ile_engine.resources import generation_binding, installation_for
from backend.ile_engine.sql_store import SQLAlchemyObservationStore


def _candidate(
    parent: Generation,
    source: str,
    gap_hashes: set[str],
    clarifications: list[str],
    version: str,
    collective: bool,
) -> bytes:
    with EnglishSupport() as support:
        engine = ObservedCooperation(parent.snapshot(), support)
        evidence = engine.context_evidence(source)
        gaps = {sha256(row.expression.encode()).hexdigest() for row in evidence["observations"]}
        if not gaps or gaps != gap_hashes:
            raise Rejected("persisted lexical gap differs from replay")
        if collective:
            if clarifications:
                raise Rejected("collective and clarification acquisition are distinct")
            raw = candidate_bytes(parent.raw, engine, source, version)
        else:
            raw = assemble_candidate(parent.raw, evidence["observations"], clarifications, version)
        if raw is None:
            raise Rejected("ILE acquisition abstained")
        return raw


async def propose_from_work(
    tenant_id: str,
    operation_id: str,
    source: str,
    version: str,
    *,
    clarifications: list[str] | None = None,
    collective: bool = False,
) -> Proposal:
    """Replay a real observed lexical gap under the current tenant generation.

    Does not qualify, activate, modify missions or treat arbitrary outcome text
    as learning evidence. A stale or withdrawn observation cannot justify a
    candidate. The overseer still enforces compare-and-swap at activation.
    """
    from backend.database.session import AsyncSessionLocal

    if not isinstance(source, str) or not 0 < len(source) <= 500:
        raise Rejected("invalid source")
    if not isinstance(operation_id, str) or not operation_id:
        raise Rejected("operation identity required")
    parent = await asyncio.to_thread(installation_for(tenant_id).current)
    ledger = await SQLAlchemyObservationStore(AsyncSessionLocal, tenant_id).snapshot()
    active = {row.identity: row for row in ledger.active()}
    subject = sha256(source.encode()).hexdigest()
    matching = []
    for row in active.values():
        if (
            row.relationship == "reciprocal_expression"
            and row.object == "unresolved"
            and row.subject == subject
            and row.context[:2] == (parent.digest, operation_id)
            and row.context[-1:] == (generation_binding(parent),)
            and row.origin.startswith("nested:")
            and all(ref in active for ref in row.dependencies)
        ):
            gaps = {
                active[ref].object
                for ref in row.dependencies
                if active[ref].relationship == "lexical_gap"
                and active[ref].event == row.event
                and active[ref].context == row.context
                and active[ref].subject == subject
            }
            if gaps:
                matching.append((row.event, gaps))
    if not matching or any(gaps != matching[0][1] for _, gaps in matching):
        raise Rejected("no consistent active lexical gap for this work and generation")
    raw = await asyncio.to_thread(
        _candidate, parent, source, matching[0][1], clarifications or [], version, collective
    )
    return Proposal(
        parent.store_id,
        parent.installation_id,
        parent.epoch,
        parent.digest,
        raw,
        "Nested lexical acquisition from " + matching[0][0],
    )
