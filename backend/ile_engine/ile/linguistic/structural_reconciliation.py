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
from .document_scope import DocumentScope, DocumentUnderstanding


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
            "document",
            "support",
            "_sealed",
            "_bindings",
        }
    )

    def __init__(self, snapshot: ResourceSnapshot, support: EnglishSupport | None) -> None:
        super().__init__(snapshot, support)
        self.quantities = StrictQuantities(snapshot.number_words)
        self.document = DocumentScope()
        self._sealed = True

    def __setattr__(self, name: str, value: Any) -> None:
        if getattr(self, "_sealed", False) and name in self._bindings:
            raise AttributeError("pinned mechanism binding: " + name)
        super().__setattr__(name, value)

    def __delattr__(self, name: str) -> None:
        if getattr(self, "_sealed", False) and name in self._bindings:
            raise AttributeError("pinned mechanism binding: " + name)
        super().__delattr__(name)

    def clause_units(self, source: str):
        """Normalize complete syntactic units, never silently drop a residual.
        Same V4 composition/lexical/geographic owners interpret every unit.
        """
        num = r"(?:\d+|" + "|".join(map(re.escape, self.quantities.words)) + r")"
        for unit in super().clause_units(source):
            clause = unit.strip()
            if clause.startswith("please "):
                clause = clause[7:].strip()
            # A three-part fragment explicitly names category, location and quantity.
            fragment = re.fullmatch(r"([^,]+),\s*([^,]+),\s*(" + num + r")", clause)
            if fragment:
                clause = f"{fragment[1]} in {fragment[2]}, {fragment[3]}"
            # Only a wholly recognized disjunction under one explicit negation
            # can distribute that negation across its targets. Unknown remains.
            negative = re.fullmatch(r"(do not|don't) (.+)", clause)
            if negative and " or " in negative[2]:
                parts = [negative[1] + " " + p for p in negative[2].split(" or ")]
                try:
                    interpreted = [self.restrictions.convert(p, "interpret") for p in parts]
                except ValueError:
                    pass
                else:
                    if all(x[1] == "anyone" for x in interpreted):
                        yield from parts
                        continue
            yield clause

    def interpret(self, source):
        # A document has a typed locator, not a geographic objective. Dispatch
        # through this same cooperation/trace and shared restriction owner.
        if not isinstance(source, str) or "https://" not in source.casefold():
            return super().interpret(source)
        if len(source) > 500:
            return DocumentUnderstanding(str(source), (), ("invalid_input",))
        units = [
            u.strip().rstrip(".") for u in re.split(r"(?<=\.)\s+|;", source.strip()) if u.strip()
        ]
        try:
            target = self.use("document", units[0], "interpret", "digest")
        except (ValueError, IndexError):
            return DocumentUnderstanding(source, (), ("unresolved_document_objective",))
        restrictions = set()
        for unit in units[1:]:
            unit = unit.casefold()
            pieces = [unit]
            negative = re.fullmatch(r"(do not|don't) (.+)", unit)
            if negative and " or " in negative[2]:
                pieces = [negative[1] + " " + part for part in negative[2].split(" or ")]
            for piece in pieces:
                try:
                    key, whom = self.use("restrictions", piece, "interpret", "digest")
                    if whom != "anyone":
                        raise ValueError("unresolved target")
                    restrictions.add(key)
                except ValueError:
                    return DocumentUnderstanding(
                        source,
                        (),
                        ("unresolved_document_restriction",),
                        tuple(sorted(restrictions)),
                        target,
                    )
        return DocumentUnderstanding(source, (), (), tuple(sorted(restrictions)), target)

    def produce(self, meaning, consumer="work"):
        if not isinstance(meaning, DocumentUnderstanding):
            return super().produce(meaning, consumer)
        if meaning.issues or not meaning.document_scope:
            return None
        try:
            parts = [self.use("document", meaning.document_scope, "produce", consumer) + "."]
            parts += [
                self.use("restrictions", (r, "anyone"), "produce", consumer) + "."
                for r in meaning.global_restrictions
            ]
            return " ".join(parts)
        except ValueError:
            return None

    def reconstruct(self, meaning):
        if isinstance(meaning, DocumentUnderstanding):
            return self.produce(meaning, "scope_summary") or "Document scope unresolved."
        return super().reconstruct(meaning)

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
