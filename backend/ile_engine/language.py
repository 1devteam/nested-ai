"""Host bridge for pinned ILE interpretation and work expression.

No execution, approval, knowledge activation, or work-outcome feedback occurs here.
"""

from __future__ import annotations

import asyncio
from collections import Counter
from dataclasses import dataclass, replace
from hashlib import sha256
import json
import logging
from uuid import uuid4
from typing import Any, Literal

from backend.ile_engine.ile import AsyncILELearningRuntime, Observation
from backend.ile_engine.ile.linguistic.english_support import EnglishSupport
from backend.ile_engine.ile.linguistic.findings import Findings
from backend.ile_engine.ile.linguistic.findings_v2 import render_findings_v2
from backend.ile_engine.ile.linguistic.linguistic_resources import ResourceSnapshot
from backend.ile_engine.ile.linguistic.owner_observation import ObservedCooperation
from backend.ile_engine.resources import seed_snapshot, snapshot_for
from backend.ile_engine.sql_store import SQLAlchemyObservationStore

logger = logging.getLogger(__name__)

# Actual research effect is strictly read-only, more restrictive than any
# accepted contact sub-prohibition. Source restrictions stay in the directive.
CONTACT_RESTRICTIONS = frozenset(("no_contact", "no_call", "no_email", "no_message"))
READ_ONLY_RESTRICTIONS = CONTACT_RESTRICTIONS | {"no_record_write", "no_form_submit"}


@dataclass(frozen=True)
class MissionLanguageInput:
    """Internal dispatch provenance; never an authority or supplied interpretation."""

    source: str
    consumer: Literal["workforce_child", "scheduled_mission", "communication_draft"]
    related_operations: tuple[str, ...]


@dataclass(frozen=True)
class WorkforceLanguageInput:
    """Commercial source and host locators separate from constructed work prompts."""

    source: str
    consumer: Literal["commercial_discovery", "commercial_qualification", "commercial_proposal"]
    related_operations: tuple[str, ...]


@dataclass(frozen=True)
class WorkLanguage:
    """One reciprocal interpretation/expression, bound to its source and resource."""

    source: str
    directive: str | None
    issues: tuple[str, ...]
    generation: str
    operations: tuple[tuple[str, str, str, int], ...]
    findings: Findings | None = None
    gap_hashes: tuple[str, ...] = ()
    generation_binding: str | None = None
    research_scope: tuple[str, str, int] | None = None
    research_objectives: tuple[tuple[str, str, int, str], ...] = ()
    candidate_assessment: dict | None = None
    document_scope: tuple[str, str] | None = None

    def prompt_context(self) -> str:
        """Supplement the unchanged host input only when ILE resolved its scope."""
        if self.directive is None:
            return ""
        return (
            "\nILE bounded interpretation (supplementary; "
            "original objective remains authoritative): " + self.directive + "\n"
        )

    def observation_frame(
        self, consumer: str, operation_id: str, related_operations: tuple[str, ...] = ()
    ) -> tuple[Observation, ...]:
        """Record neutral mechanism utilization, never assert the meaning is true.

        Hash the original source rather than copying arbitrary user text into the
        observation store. The host operation locator and resource generation
        retain correlation; counters describe actual mechanism calls.
        """
        event = f"language:{uuid4().hex}"
        origin = f"nested:{consumer}"
        subject = sha256(self.source.encode("utf-8")).hexdigest()
        context = (self.generation, operation_id, *related_operations)
        if self.generation_binding is not None:
            context += (self.generation_binding,)
        mechanisms = []
        for i, (name, direction, status, count) in enumerate(self.operations):
            mechanisms.append(
                Observation(
                    identity=f"{event}:{i}",
                    event=event,
                    evidence_group=event,
                    origin=origin,
                    subject=subject,
                    relationship=f"{name}:{direction}",
                    object=status,
                    context=context,
                    outcome=json.dumps({"count": count}),
                )
            )
        for i, gap in enumerate(self.gap_hashes):
            mechanisms.append(
                Observation(
                    identity=f"{event}:gap:{i}",
                    event=event,
                    evidence_group=event,
                    origin=origin,
                    subject=subject,
                    relationship="lexical_gap",
                    object=gap,
                    context=context,
                    outcome="unrecognized",
                )
            )
        collective = Observation(
            identity=f"{event}:collective",
            event=event,
            evidence_group=event,
            origin=origin,
            subject=subject,
            relationship="reciprocal_expression",
            object="resolved" if self.directive is not None else "unresolved",
            context=context,
            outcome=json.dumps({"issues": self.issues}),
            dependencies=tuple(row.identity for row in mechanisms),
        )
        return (*mechanisms, collective)


def interpret_for_work(
    source: str,
    consumer: str,
    *,
    records: list[dict[str, Any]] | None = None,
    snapshot: ResourceSnapshot | None = None,
    generation_binding: str | None = None,
) -> WorkLanguage:
    """Use the same mechanism instances for interpretation and work expression."""
    snapshot = snapshot if snapshot is not None else seed_snapshot()
    support = None
    try:
        if len(source) <= 500:
            try:
                support = EnglishSupport()
            except OSError:
                # Advisory spelling is optional outside the packaged runtime.
                logger.warning("ILE native English advisory support unavailable")
        engine = ObservedCooperation(snapshot, support)
        evidence = engine.context_evidence(source)
        meaning = evidence["meaning"]
        directive = engine.produce(meaning, consumer)
        findings = render_findings_v2(engine, meaning, records) if records is not None else None
        # Expose the already resolved meaning to bounded artifact consumers.
        # No second parser; unsupported constraints cannot be discarded.
        objectives = []
        if (
            consumer in ("scale02_ingress", "scale02_workforce", "economic_strategy", "scale_work")
            and directive
            and not meaning.issues
            and set(meaning.global_restrictions) <= READ_ONLY_RESTRICTIONS
            and set(meaning.global_restrictions) & CONTACT_RESTRICTIONS
        ):
            for obj in meaning.objectives:
                if not (
                    obj.relation == "in"
                    and not obj.tentative
                    and not obj.exclusions
                    and not obj.exclusion_residuals
                    and obj.concept
                    and obj.location
                    and type(obj.quantity) is int
                    and obj.quantity > 0
                    and set(obj.restrictions) <= READ_ONLY_RESTRICTIONS
                    and set(meaning.global_restrictions) <= set(obj.restrictions)
                ):
                    objectives = []
                    break
                category = engine.use("lexicon", obj.concept, "produce", consumer)
                text = engine.produce(replace(meaning, objectives=(obj,)), consumer)
                if not text:
                    objectives = []
                    break
                objectives.append((category, obj.location, obj.quantity, text))
        scope = objectives[0][:3] if len(objectives) == 1 else None
        counts = Counter(
            (row["mechanism"], row["direction"], row["status"]) for row in engine.trace
        )
        counts.update(
            ("spelling", "advisory", row.get("status", "observed")) for row in engine.support_trace
        )
        operations = tuple((*key, count) for key, count in sorted(counts.items()))
        return WorkLanguage(
            source,
            directive,
            meaning.issues,
            snapshot.digest,
            operations,
            findings,
            tuple(
                sorted(
                    {
                        sha256(row.expression.encode()).hexdigest()
                        for row in evidence["observations"]
                    }
                )
            ),
            generation_binding,
            scope,
            tuple(objectives),
            document_scope=(
                getattr(meaning, "document_scope", None)
                if directive
                and not meaning.issues
                and set(meaning.global_restrictions) <= READ_ONLY_RESTRICTIONS
                and consumer in ("scale02_ingress", "scale_work")
                else None
            ),
        )
    finally:
        if support is not None:
            support.close()


async def prepare_work_language(
    source: str,
    *,
    consumer: str,
    tenant_id: str,
    operation_id: str,
    related_operations: tuple[str, ...] = (),
    records: list[dict[str, Any]] | None = None,
) -> WorkLanguage | None:
    """Invoke ILE on the actual host work path and observe its own operations.

    This connects only the mechanism observations to the existing tenant store.
    An unsupported interpretation or unavailable observer does not grant or
    deny work; Nested's existing owners retain those decisions.
    """
    if not isinstance(source, str):
        return None
    try:
        snapshot, binding = await asyncio.to_thread(snapshot_for, tenant_id)
        language = await asyncio.to_thread(
            interpret_for_work,
            source,
            consumer,
            records=records,
            snapshot=snapshot,
            generation_binding=binding,
        )
    except (OSError, ValueError, RuntimeError):
        logger.warning("ILE language preparation unavailable")
        return None
    try:
        from backend.database.session import AsyncSessionLocal

        runtime = AsyncILELearningRuntime(SQLAlchemyObservationStore(AsyncSessionLocal, tenant_id))
        from backend.ile_engine.memory_index import Scope

        observations = language.observation_frame(consumer, operation_id, related_operations)
        scope = Scope(events=(observations[0].event,), subjects=tuple(language.gap_hashes))
        committed = await runtime.observe(observations, scope=scope)
        if language.generation_binding and language.gap_hashes and language.directive is None:
            from backend.ile_engine.acquisition import assess_observed_gap

            assessment = await assess_observed_gap(
                tenant_id, operation_id, source, language, runtime, committed
            )
            if assessment:
                language = replace(language, candidate_assessment=assessment)
    except Exception as exc:
        # An unavailable/full ledger must not change host authorization or results.
        # Do not include SQL parameters or user input in operational logging.
        logger.warning("ILE mechanism observation unavailable: %s", type(exc).__name__)
    return language
