"""Versioned reconciliation of cooperative linguistic mechanisms.

The historical subject remains unchanged for evidence replay. This candidate
reuses its primitive implementations; it is not a second operational engine.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
import re
from unicodedata import category
from typing import cast

from .language_cooperation import (
    Cooperation,
    Geography,
    Objective,
    Quantities,
    Restrictions,
    Understanding,
    Vocabulary,
)
from .lexicon import Lexicon


@dataclass(frozen=True)
class ScopedUnderstandingV3(Understanding):
    """Retain global declarations separately from effective objective scope."""

    global_restrictions: tuple[str, ...] = ()


@dataclass(frozen=True)
class QualifiedObjective(Objective):
    """Geographical exclusions retain objective-local scope."""

    exclusions: tuple[str, ...] = ()


@dataclass(frozen=True)
class QualifiedGeography(Geography):
    """Reuse the city vocabulary for both positive and negative relationships."""

    def convert(self, value: tuple[str, str], direction: str) -> tuple[str, str]:
        if (
            not isinstance(value, tuple)
            or len(value) != 2
            or not all(isinstance(v, str) for v in value)
        ):
            raise ValueError("geography input")
        if value[0] == "not":
            _, city = super().convert(("in", value[1]), direction)
            return "not", city
        return super().convert(value, direction)


@dataclass(frozen=True)
class ScopedRestrictions(Restrictions):
    """Extend the existing reversible restriction contract with a target."""

    def convert(self, value: str | tuple[str, str], direction: str) -> str | tuple[str, str]:
        additional = {
            "no_message": "Do not send messages",
            "no_record_write": "Do not modify records",
            "no_form_submit": "Do not submit forms",
        }
        if direction == "interpret" and isinstance(value, str):
            for key, phrase in additional.items():
                if value in (phrase.casefold(), phrase.casefold().replace("do not", "don't", 1)):
                    return key, "anyone"
            if value in ("do not submit any forms", "don't submit any forms"):
                return "no_form_submit", "anyone"
            if value == "no contact":
                return "no_contact", "anyone"
        if direction == "produce":
            if (
                isinstance(value, tuple)
                and len(value) == 2
                and value[0] in additional
                and value[1] == "anyone"
            ):
                return additional[value[0]]
            if isinstance(value, str) and value in additional:
                return additional[value]
        if direction == "produce" and isinstance(value, tuple):
            if len(value) != 2 or value[1] not in ("them", "anyone"):
                raise ValueError("restriction target")
            return super().convert(value[0], direction).removesuffix("them") + value[1]
        if not isinstance(value, str):
            raise ValueError("restriction value")
        return super().convert(value, direction)


class CooperationV3(Cooperation):
    """Bounded semantic composition over actual shared primitive instances."""

    def __init__(self) -> None:
        self.lexicon = Lexicon(Vocabulary.entries)
        self.quantities = Quantities()
        self.geography = QualifiedGeography()
        self.restrictions = ScopedRestrictions()
        self.trace: list[dict] = []

    def interpret(self, source: str) -> ScopedUnderstandingV3:
        """Preserve understood portions and block complete directives on residuals."""
        if not isinstance(source, str) or len(source) > 500:
            return ScopedUnderstandingV3(str(source), (), ("invalid_input",))
        if all(c.isspace() or category(c).startswith("P") for c in source):
            return ScopedUnderstandingV3(source, (), ("empty_input",))
        objectives: list[Objective] = []
        issues: list[str] = []
        current: list[int] = []
        global_restrictions: set[str] = set()
        num = r"(?:\d+|" + "|".join(self.quantities.words) + r")"

        def issue(value: str) -> None:
            if value not in issues:
                issues.append(value)

        def add(
            phrase: str,
            q: str | None,
            rel: str,
            city: str,
            tentative: bool = False,
            recognized: str | None = None,
        ) -> None:
            try:
                concept = (
                    recognized
                    if recognized is not None
                    else self.use("lexicon", phrase, "interpret", "digest")
                )
            except ValueError:
                concept = None
                issue("unknown_concept")
            if q is None:
                quantity = None
                issue("missing_quantity")
            else:
                try:
                    quantity = self.use("quantities", q, "interpret", "digest")
                except ValueError:
                    quantity = None
                    issue("invalid_quantity")
            # Exclusion syntax is bounded; unsupported suffixes remain unresolved.
            parts = re.split(r",\s*not\s+", city)
            exclusions: set[str] = set()
            try:
                rel, loc = self.use("geography", (rel, parts[0]), "interpret", "digest")
            except ValueError:
                loc = None
                issue("unknown_location")
            for excluded in parts[1:]:
                try:
                    _, excluded_city = self.use(
                        "geography", ("not", excluded), "interpret", "digest"
                    )
                    exclusions.add(excluded_city)
                except ValueError:
                    issue("unknown_exclusion")
            if loc in exclusions:
                issue("conflicting_geography")
            if tentative:
                issue("tentative_quantity")
            objectives.append(
                QualifiedObjective(
                    concept,
                    quantity,
                    rel,
                    loc,
                    tuple(sorted(global_restrictions)),
                    tentative,
                    tuple(sorted(exclusions)),
                )
            )
            current.append(len(objectives) - 1)

        for clause in re.split(r"[.;]+", source.casefold().strip()):
            clause = clause.strip()
            if not clause:
                continue
            rev = re.fullmatch(r"actually,? make it (" + num + r")", clause)
            if rev:
                if len(objectives) != 1:
                    issue("ambiguous_revision")
                    continue
                try:
                    q = self.use("quantities", rev[1], "interpret", "revision")
                except ValueError:
                    issue("invalid_revision")
                    continue
                objectives[0] = replace(objectives[0], quantity=q, tentative=False)
                # A valid explicit correction of the sole objective resolves its
                # earlier quantity-specific uncertainty, not unrelated residuals.
                issues[:] = [
                    item
                    for item in issues
                    if item not in {"tentative_quantity", "missing_quantity", "invalid_quantity"}
                ]
                continue
            try:
                restriction, target = self.use("restrictions", clause, "interpret", "digest")
            except ValueError:
                pass
            else:
                if target == "anyone":
                    global_restrictions.add(restriction)
                    ids = list(range(len(objectives)))
                else:
                    ids = current
                    if len(ids) != 1:
                        issue("ambiguous_restriction")
                        continue
                for i in ids:
                    objectives[i] = replace(
                        objectives[i],
                        restrictions=tuple(sorted(set(objectives[i].restrictions) | {restriction})),
                    )
                continue
            fragment = re.fullmatch(r"(.+?) (in|near) (.+?), (" + num + r")", clause)
            if fragment:
                current = []
                add(fragment[1], fragment[4], fragment[2], fragment[3])
                continue
            tentative = re.fullmatch(
                r"(.+?) ("
                + "|".join(c.casefold() for c in self.geography.cities)
                + r") maybe ("
                + num
                + r")",
                clause,
            )
            if tentative:
                current = []
                add(tentative[1], tentative[3], "in", tentative[2], True)
                continue
            if re.match(r"(find|research) ", clause):
                current = []
                # The bounded seed has no conjunction-bearing entity or city names.
                # Preserve recognized prefixes; arbitrary residual verbs are not objectives.
                for index, part in enumerate(re.split(r" and ", clause)):
                    explicit = bool(re.match(r"^(find|research) ", part))
                    part = re.sub(r"^(find|research) ", "", part)
                    m = re.fullmatch(
                        r"(?:(?P<q>" + num + r") )?(?P<phrase>.+?) "
                        r"(?P<rel>in|near) (?P<city>.+)",
                        part,
                    )
                    if not m:
                        issue("unrecognized_clause")
                        continue
                    recognized = None
                    if index and not explicit and m["q"] is None:
                        try:
                            recognized = self.use("lexicon", m["phrase"], "interpret", "digest")
                        except ValueError:
                            issue("unrecognized_clause")
                            continue
                    add(m["phrase"], m["q"], m["rel"], m["city"], recognized=recognized)
            else:
                issue("unrecognized_clause")
        if global_restrictions and not objectives:
            issue("missing_objective")
        return ScopedUnderstandingV3(
            source, tuple(objectives), tuple(issues), tuple(sorted(global_restrictions))
        )

    def produce(self, meaning: ScopedUnderstandingV3, consumer: str = "work") -> str | None:
        """Re-express complete meaning, retaining global restriction semantics."""
        if (
            not isinstance(meaning, ScopedUnderstandingV3)
            or meaning.issues
            or not meaning.objectives
        ):
            return None
        output: list[str] = []
        for objective in meaning.objectives:
            if (
                objective.tentative
                or objective.concept is None
                or objective.quantity is None
                or objective.location is None
                or not set(meaning.global_restrictions) <= set(objective.restrictions)
            ):
                return None
            try:
                phrase = self.use("lexicon", objective.concept, "produce", consumer)
                q = self.use("quantities", objective.quantity, "produce", consumer)
                rel, city = self.use(
                    "geography", (objective.relation, objective.location), "produce", consumer
                )
                if not isinstance(objective, QualifiedObjective) or city in objective.exclusions:
                    return None
                suffix = "".join(
                    ", not " + self.use("geography", ("not", x), "produce", consumer)[1]
                    for x in objective.exclusions
                )
                output.append(f"Research {q} {phrase} {rel} {city}{suffix}.")
                for restriction in objective.restrictions:
                    if restriction not in meaning.global_restrictions:
                        output.append(
                            self.use("restrictions", restriction, "produce", consumer) + "."
                        )
            except (ValueError, TypeError, AttributeError):
                return None
        try:
            for restriction in meaning.global_restrictions:
                output.append(
                    self.use("restrictions", (restriction, "anyone"), "produce", consumer) + "."
                )
        except (ValueError, TypeError, AttributeError):
            return None
        return " ".join(output)

    def reconstruct(self, meaning: ScopedUnderstandingV3) -> str:
        """Return a bounded description of known meaning and explicit residuals.

        This is an internal research-scope summary, not a claim of completed work.
        """
        if not isinstance(meaning, ScopedUnderstandingV3):
            raise ValueError("understanding contract")
        lines = []
        for obj in meaning.objectives:
            phrase = (
                self.use("lexicon", obj.concept, "produce", "scope_summary")
                if obj.concept is not None
                else "unrecognized business category"
            )
            quantity = (
                self.use("quantities", obj.quantity, "produce", "scope_summary")
                if obj.quantity is not None
                else "undetermined quantity of"
            )
            if obj.tentative:
                quantity = "tentatively " + quantity
            where = (
                "location unresolved"
                if obj.location is None
                else " ".join(
                    self.use("geography", (obj.relation, obj.location), "produce", "scope_summary")
                )
            )
            exclusions = "".join(
                ", excluding " + self.use("geography", ("not", x), "produce", "scope_summary")[1]
                for x in cast(QualifiedObjective, obj).exclusions
            )
            restrictions = "; ".join(
                self.use("restrictions", r, "produce", "scope_summary")
                for r in obj.restrictions
                if r not in meaning.global_restrictions
            )
            lines.append(
                f"{quantity} {phrase}, {where}{exclusions}"
                + (f"; {restrictions}" if restrictions else "")
            )
        lines.extend(
            self.use("restrictions", (r, "anyone"), "produce", "scope_summary")
            for r in meaning.global_restrictions
        )
        text = (
            "I understand your request to be: "
            + ("; ".join(lines) if lines else "not yet established")
            + "."
        )
        if meaning.issues:
            text += " Unresolved: " + ", ".join(meaning.issues) + "."
        return text
