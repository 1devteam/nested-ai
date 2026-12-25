"""Read-only experimental semantic projection of the existing lexical owner.

A witnessed usage is not an independently established linguistic relation. No
resource mutation, global synonym declaration or activation occurs here.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, Protocol

from .linguistic_resources import ResourceSnapshot, normalized_key


class LexicalUse(Protocol):
    def __call__(self, name: str, value: str, direction: str, consumer: str) -> str: ...


@dataclass(frozen=True)
class RelationWitness:
    """A source-bound observation of a lexical service or provider usage."""

    kind: Literal["service_usage", "provider_role_usage"]
    term: str
    concept: str
    expression: str
    generation: str
    epistemic_status: Literal["observed_usage"] = "observed_usage"


@dataclass(frozen=True)
class SemanticProjection:
    """Partial compositional hypothesis; residual terms must not be discarded."""

    source: str
    generation: str
    services: tuple[RelationWitness, ...]
    roles: tuple[RelationWitness, ...]
    residual: tuple[str, ...]
    service: str | None
    role: str | None
    candidate: str | None


def project(
    snapshot: ResourceSnapshot,
    use: LexicalUse,
    expression: str,
    *,
    consumer: str = "semantic_projection",
) -> SemanticProjection:
    """Expose observed relationships through actual lexical-owner operations.

    Only the existing canonical service + single role pattern is projected.
    Other words, polarity and competing services remain unresolved. The caller
    must establish objective scope separately before proposing an alias.
    """
    text = normalized_key(expression)
    words = tuple(text.split())
    services: list[RelationWitness] = []
    roles: list[RelationWitness] = []
    positions: dict[str, set[int]] = {}
    if words and all(word.isalpha() for word in words):
        for concept, aliases in snapshot.entries:
            try:
                canonical = use("lexicon", concept, "produce", consumer)
                if (
                    canonical != aliases[0]
                    or use("lexicon", canonical, "interpret", consumer) != concept
                ):
                    continue
            except ValueError:
                continue
            prefix, separator, _ = canonical.rpartition(" ")
            if not separator or not prefix:
                continue
            prefix_words = tuple(prefix.split())
            matches = [
                i
                for i in range(len(words) - len(prefix_words) + 1)
                if words[i : i + len(prefix_words)] == prefix_words
            ]
            if matches:
                positions[concept] = {i + j for i in matches for j in range(len(prefix_words))}
                services.append(
                    RelationWitness("service_usage", prefix, concept, canonical, snapshot.digest)
                )
            for alias in aliases:
                if alias != prefix + " " + words[-1]:
                    continue
                try:
                    observed = use("lexicon", alias, "interpret", consumer)
                except ValueError:
                    continue
                if observed == concept:
                    roles.append(
                        RelationWitness(
                            "provider_role_usage", words[-1], concept, alias, snapshot.digest
                        )
                    )
    service = services[0].concept if len(services) == 1 else None
    role_witnesses = tuple(w for w in roles if w.concept != service)
    role = words[-1] if words and role_witnesses else None
    occupied = set(positions.get(service, set())) if service is not None else set()
    # A repeated service term is not a complete single service expression.
    if service is not None and len(occupied) != len(services[0].term.split()):
        occupied.clear()
    if role is not None and len(words) - 1 not in occupied:
        occupied.add(len(words) - 1)
    else:
        role = None
    residual = tuple(word for i, word in enumerate(words) if i not in occupied)
    # Require service then role, not merely a bag of recognized words.
    candidate = (
        service
        if service is not None
        and role is not None
        and not residual
        and text == services[0].term + " " + role
        else None
    )
    return SemanticProjection(
        expression,
        snapshot.digest,
        tuple(services),
        role_witnesses,
        residual,
        service,
        role,
        candidate,
    )


def realize_candidate(
    snapshot: ResourceSnapshot, use: LexicalUse, projection: SemanticProjection
) -> str | None:
    """Produce advisory canonical language only after recomputing the projection.

    This is not ordinary production of accepted meaning. A stale, altered or
    incomplete hypothesis cannot be realized as a complete candidate phrase.
    """
    if not isinstance(projection, SemanticProjection) or projection.generation != snapshot.digest:
        return None
    if project(snapshot, use, projection.source) != projection or projection.candidate is None:
        return None
    try:
        return use("lexicon", projection.candidate, "produce", "semantic_realization")
    except ValueError:
        return None
