"""Versioned polarity refinement; existing shared composition is unchanged."""

from __future__ import annotations

from dataclasses import dataclass
import re

from .language_cooperation_v4 import CooperationV4, PolarityGeography


@dataclass(frozen=True)
class PolarityGeographyV2(PolarityGeography):
    """Preserve known members and distinguish dangling negation from absence."""

    @staticmethod
    def parts(expression: str) -> tuple[str, tuple[str, ...]]:
        chunks = re.split(
            r"(?:(?:,\s*)?\s*\b(?:excluding|except)(?:\s+|$)|,\s*not(?:\s+|$))",
            expression,
        )
        negatives = tuple(
            re.sub(r"^not(?:\s+|$)", "", item.strip()).strip()
            for chunk in chunks[1:]
            for item in re.split(r"\s*(?:,|\bor\b|\band\b)\s*", chunk)
        )
        return chunks[0].strip(), negatives


class CooperationV5(CooperationV4):
    """Reuse all established operations with a refined geography implementation."""

    def __init__(self) -> None:
        super().__init__()
        self.geography = PolarityGeographyV2()
