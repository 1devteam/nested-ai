"""Shared reciprocal lexical primitive from ILE language_slice.py."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Lexicon:
    """One immutable bidirectional vocabulary; not a general English grammar."""

    entries: tuple[tuple[str, tuple[str, ...]], ...] = (
        ("roofing", ("roofing companies", "roofers")),
        ("plumbing", ("plumbing companies", "plumbers")),
        ("hvac", ("hvac companies", "hvac contractors")),
    )

    def convert(self, value: str, direction: str) -> str:
        for concept, aliases in self.entries:
            if direction == "interpret" and value.casefold() in aliases:
                return concept
            if direction == "produce" and value == concept:
                return aliases[0]
        raise ValueError("unknown concept or direction")
