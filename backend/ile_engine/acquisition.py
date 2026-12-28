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
    from backend.ile_engine.memory_index import Scope

    subject = sha256(source.encode()).hexdigest()
    ledger = (
        await SQLAlchemyObservationStore(AsyncSessionLocal, tenant_id).select_evidence(
            scopes=(Scope(context=(operation_id,)),)
        )
    ).ledger
    active = {row.identity: row for row in ledger.active()}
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


async def assess_observed_gap(tenant_id, operation_id, source, language, runtime, committed):
    """Autonomously propose and qualify, but never activate, the existing
    resource candidate. Record neutral, reproducible provenance in ILE's
    existing evidence store. No raw source or unreviewed alias is retained.
    """
    import json
    from backend.ile_engine.ile.observations import Observation
    from backend.ile_engine.ile.linguistic.qualification import make_evidence

    if (
        language.issues != ("unknown_concept",)
        or len(language.gap_hashes) != 1
        or not language.generation_binding
    ):
        return None
    parent = await asyncio.to_thread(installation_for(tenant_id).current)
    if (parent.digest, generation_binding(parent)) != (
        language.generation,
        language.generation_binding,
    ):
        return None
    gap = language.gap_hashes[0]
    # Repeated same lexical gap within a generation is not independent semantic
    # evidence and should not spend another qualification pass.
    active = {o.identity: o for o in committed.ledger.active()}
    for o in active.values():
        if (
            o.origin == "ile:collective-proposal"
            and o.subject == gap
            and o.context[:2] == (parent.digest, language.generation_binding)
            and all(d in active for d in o.dependencies)
        ):
            return json.loads(o.outcome)
    version = parent.version.split(".")
    version[-1] = str(int(version[-1]) + 1)
    version = ".".join(version)
    try:
        proposal = await propose_from_work(
            tenant_id, operation_id, source, version, collective=True
        )
    except Rejected:
        return None
    if (proposal.base_digest, proposal.base_epoch) != (parent.digest, parent.epoch):
        return None
    evidence = await asyncio.to_thread(make_evidence, parent.raw, proposal.raw)
    verdict = json.loads(evidence)
    # An active generation can change concurrently; stale proposals remain
    # unactivated and must be recomputed from the new pinned generation.
    current = await asyncio.to_thread(installation_for(tenant_id).current)
    if (current.digest, current.epoch) != (parent.digest, parent.epoch):
        return None
    result = {
        "status": "qualified_pending_review" if verdict["qualified"] else "not_qualified",
        "candidate_digest": sha256(proposal.raw).hexdigest(),
        "evidence_digest": sha256(evidence).hexdigest(),
        "version": version,
        "activation": False,
    }
    source_hash = sha256(source.encode()).hexdigest()
    matches = [
        o
        for o in active.values()
        if o.relationship == "reciprocal_expression"
        and o.subject == source_hash
        and o.context[:2] == (parent.digest, operation_id)
        and o.object == "unresolved"
        and o.context[-1:] == (language.generation_binding,)
    ]
    if not matches:
        return None
    # Candidate assessment is a proposal observation, not positive knowledge.
    ev = "ile-proposal:" + sha256((parent.digest + gap).encode()).hexdigest()
    row = Observation(
        ev,
        ev,
        ev,
        "ile:collective-proposal",
        gap,
        "candidate_qualification",
        result["status"],
        context=(parent.digest, language.generation_binding),
        outcome=json.dumps(result, sort_keys=True),
        polarity="neutral",
        dependencies=(matches[-1].identity,),
    )
    try:
        from backend.ile_engine.memory_index import Scope

        await runtime.observe((row,), scope=Scope(identities=(row.identity, *row.dependencies)))
    except ValueError:
        # A concurrent identical proposal may already have committed; only
        # return one with active provenance and the exact same result.
        latest = await runtime.read(Scope(identities=(ev,)))
        prior = next((o for o in latest.ledger.active() if o.identity == ev), None)
        if prior is None or prior.outcome != row.outcome:
            return None
    return result
