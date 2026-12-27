"""Bounded collective discovery over pinned linguistic mechanisms.

Candidates are hypotheses, not global synonym assertions. Ordinary interpretation
and production remain unchanged; only the existing overseer can activate bytes.
"""

from __future__ import annotations

from dataclasses import dataclass
import json
from typing import Literal

from .linguistic_resources import ResourceSnapshot
from .owner_observation import ObservedCooperation
from .semantic_relations import project

Contributor = Literal["lexical", "structure", "service", "role", "coverage"]


@dataclass(frozen=True)
class Discovery:
    """Preserve original context and distinguish inferred from accepted meaning."""

    source: str
    generation: str
    expression: str | None
    concept: str | None
    service_evidence: tuple[tuple[str, str], ...]
    role_evidence: tuple[tuple[str, str], ...]
    stems: tuple[str, ...]
    residual: tuple[str, ...]
    reason: str


def discover(
    engine: ObservedCooperation, source: str, *, omit: frozenset[Contributor] = frozenset()
) -> Discovery:
    """Compose a bounded service/provider hypothesis from actual lexical use.

    ``omit`` is an experimental ablation of contributions, not a production switch.
    Existing canonical expressions establish service prefixes; other recognized
    business aliases supply role usage. Neither establishes independent semantics.
    The initial grammar is intentionally limited to one complete no-contact objective.
    """
    context = engine.context_evidence(source)
    meaning = context["meaning"]
    expression = None
    services: list[tuple[str, str]] = []
    roles: list[tuple[str, str]] = []
    stems: tuple[str, ...] = ()
    residual: tuple[str, ...] = ()

    def result(reason: str, concept: str | None = None) -> Discovery:
        return Discovery(
            source,
            engine.snapshot.digest,
            expression,
            concept,
            tuple(services),
            tuple(roles),
            stems,
            residual,
            reason,
        )

    observations = context["observations"]
    if "lexical" in omit or len(observations) != 1:
        return result("no_unique_lexical_gap")
    expression = observations[0].expression
    if (
        "structure" in omit
        or len(meaning.objectives) != 1
        or meaning.issues != ("unknown_concept",)
    ):
        return result("unresolved_structure")
    objective = meaning.objectives[0]
    if (
        objective.quantity is None
        or objective.location is None
        or objective.restrictions != ("no_contact",)
        or objective.tentative
        or objective.exclusions
        or objective.exclusion_residuals
    ):
        return result("outside_experimental_scope")
    words = expression.split()
    if not words or any(not word.isalpha() for word in words):
        return result("unsupported_expression")
    projection = project(engine.snapshot, engine.use, expression, consumer="collective_discovery")
    if "service" not in omit:
        services.extend((w.concept, w.expression) for w in projection.services)
    if len(services) != 1 or projection.service is None:
        residual = tuple(words)
        return result("no_unique_service")
    concept = projection.service
    if "role" not in omit:
        roles.extend((w.concept, w.expression) for w in projection.roles)
    residual = projection.residual
    if projection.role is None:
        return result("unresolved_provider_role")
    try:
        if engine.support is not None:
            stems = engine.support.stems(projection.role)
    except (RuntimeError, ValueError):
        pass  # Morphology is advisory; it does not establish a semantic role.
    if projection.candidate is None or "coverage" in omit:
        return result("unresolved_expression_coverage")
    if not roles:
        residual = (projection.role,)
        return result("unresolved_provider_role")
    return result("inferred_service_provider", concept)


def candidate_bytes(
    parent_raw: bytes, engine: ObservedCooperation, source: str, version: str
) -> bytes | None:
    """Recompute discovery from pinned inputs; construct unprivileged bytes only."""
    parent = ResourceSnapshot.parse(parent_raw)
    if parent != engine.snapshot:
        return None
    discovery = discover(engine, source)
    if discovery.concept is None or discovery.expression is None:
        return None
    data = json.loads(parent_raw)
    data["version"] = version
    for row in data["concepts"]:
        if row["id"] == discovery.concept:
            row["aliases"].append(discovery.expression)
    raw = json.dumps(data, sort_keys=True).encode()
    ResourceSnapshot.parse(raw)
    return raw
