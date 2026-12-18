"""Bounded successor: stable ordinary bindings and advisory failure containment.

This is not an adversarial Python sandbox or an evolutionary authority.
Historical candidates remain unchanged for replay.
"""

from __future__ import annotations

from typing import Any
import re

from .english_support import EnglishSupport, SupportedCooperation, WordObservation
from .language_cooperation import Quantities
from .linguistic_resources import ResourceSnapshot


class StrictQuantities(Quantities):
    """Accept only integer values or explicit integer/word representations."""

    def convert(self, value: Any, direction: str) -> int | str:
        if direction == "interpret":
            if type(value) is not int and not (
                isinstance(value, str) and (value in self.words or re.fullmatch(r"\d+", value))
            ):
                raise ValueError("invalid quantity representation")
        return super().convert(value, direction)


class ReconciledCooperation(SupportedCooperation):
    """Pin existing mechanism bindings for the lifetime of a runtime instance."""

    _bindings = frozenset(
        {
            "snapshot",
            "lexicon",
            "quantities",
            "geography",
            "restrictions",
            "support",
            "_sealed",
            "_bindings",
        }
    )

    def __init__(self, snapshot: ResourceSnapshot, support: EnglishSupport | None) -> None:
        super().__init__(snapshot, support)
        self.quantities = StrictQuantities(snapshot.number_words)
        self._sealed = True

    def __setattr__(self, name: str, value: Any) -> None:
        if getattr(self, "_sealed", False) and name in self._bindings:
            raise AttributeError("pinned mechanism binding: " + name)
        super().__setattr__(name, value)

    def __delattr__(self, name: str) -> None:
        if getattr(self, "_sealed", False) and name in self._bindings:
            raise AttributeError("pinned mechanism binding: " + name)
        super().__delattr__(name)

    def inspect_text(self, text: str, consumer: str) -> tuple[WordObservation, ...]:
        """Record expected advisory runtime failure without changing meaning."""
        try:
            return super().inspect_text(text, consumer)
        except RuntimeError as exc:
            self.support_trace.append(
                {
                    "consumer": consumer,
                    "instance": id(self.support),
                    "source": text,
                    "status": "unavailable",
                    "error": str(exc),
                }
            )
            return ()
