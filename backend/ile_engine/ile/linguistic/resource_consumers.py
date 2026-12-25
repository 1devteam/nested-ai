"""Operational consumers of the independently validated linguistic resource."""

from __future__ import annotations

from dataclasses import dataclass

from .language_cooperation import Quantities
from .language_cooperation_v5 import CooperationV5, PolarityGeographyV2
from .lexicon import Lexicon
from .linguistic_resources import ResourceSnapshot, normalized_key


@dataclass(frozen=True)
class ResourceLexicon(Lexicon):
    """Existing lexical owner with normalized lookup and validated direct inputs."""

    def convert(self, value: str, direction: str) -> str:
        if not isinstance(value, str) or not value.strip():
            raise ValueError("lexical input")
        return super().convert(
            normalized_key(value) if direction == "interpret" else value, direction
        )


class ResourceCooperation(CooperationV5):
    """Composition using a pinned resource snapshot, not runtime evolution.

    Reference descriptions are documentation, not a general executable grammar.
    The inherited restriction and grammar implementations remain unchanged.
    """

    def __init__(self, snapshot: ResourceSnapshot) -> None:
        if not isinstance(snapshot, ResourceSnapshot):
            raise ValueError("resource snapshot required")
        super().__init__()
        self.snapshot = snapshot
        self.lexicon = ResourceLexicon(snapshot.entries)
        self.quantities = Quantities(snapshot.number_words)
        self.geography = PolarityGeographyV2(snapshot.cities)
