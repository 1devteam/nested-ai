"""Versioned reconciliation of cooperative linguistic mechanisms.

The historical subject remains unchanged for evidence replay. This candidate
reuses its primitive implementations; it is not a second operational engine.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
import re
from unicodedata import category

from .language_cooperation import Objective

from .language_cooperation_v3 import (
    CooperationV3,
    ScopedUnderstandingV3,
    QualifiedObjective,
    QualifiedGeography,
)


@dataclass(frozen=True)
class PolarityObjective(QualifiedObjective):
    """Unresolved exclusion fragments are separate from absent exclusions."""

    exclusion_residuals: tuple[str, ...] = ()


@dataclass(frozen=True)
class PolarityGeography(QualifiedGeography):
    """Bounded negative list syntax, sharing existing geographic conversion."""

    @staticmethod
    def parts(expression: str) -> tuple[str, tuple[str, ...]]:
        chunks = re.split(r"(?:(?:,\s*)?\s*\b(?:excluding|except)\s+|,\s*not\s+)", expression)
        negative = tuple(
            item.strip()
            for chunk in chunks[1:]
            for item in re.split(r"\s*(?:,|\bor\b|\band\b)\s*", chunk)
        )
        return chunks[0].strip(), negative


class CooperationV4(CooperationV3):
    """Bounded semantic composition over actual shared primitive instances."""

    def __init__(self) -> None:
        super().__init__()
        self.geography = PolarityGeography()

    def clause_units(self, source: str):
        return re.split(r"[.;]+", source.casefold().strip())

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
            # Parse polarity separately from positive geographic recognition.
            positive, negatives = self.geography.parts(city)
            residuals: list[str] = []
            exclusions: set[str] = set()
            try:
                rel, loc = self.use("geography", (rel, positive), "interpret", "digest")
            except ValueError:
                loc = None
                issue("unknown_location")
            for excluded in negatives:
                try:
                    _, excluded_city = self.use(
                        "geography", ("not", excluded), "interpret", "digest"
                    )
                    exclusions.add(excluded_city)
                except ValueError:
                    residuals.append(excluded)
                    issue("unknown_exclusion")
            if loc in exclusions:
                issue("conflicting_geography")
            if tentative:
                issue("tentative_quantity")
            objectives.append(
                PolarityObjective(
                    concept,
                    quantity,
                    rel,
                    loc,
                    tuple(sorted(global_restrictions)),
                    tentative,
                    tuple(sorted(exclusions)),
                    tuple(residuals),
                )
            )
            current.append(len(objectives) - 1)

        for clause in self.clause_units(source):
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
                # Within an explicit exclusion list, conjunctions bind to the
                # negative list unless a following geographic objective is introduced.
                parts = re.split(r" and ", clause)
                grouped: list[str] = []
                for part in parts:
                    if (
                        grouped
                        and re.search(r"(?:,\s*not |\bexcluding |\bexcept )", grouped[-1])
                        and not re.match(r"^(find|research) ", part)
                        and not re.search(r"\b(?:in|near) ", part)
                    ):
                        grouped[-1] += " and " + part
                    else:
                        grouped.append(part)
                for index, part in enumerate(grouped):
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
        """Do not produce a complete directive from unresolved exclusions."""
        if not isinstance(meaning, ScopedUnderstandingV3) or any(
            not isinstance(obj, PolarityObjective) or obj.exclusion_residuals
            for obj in meaning.objectives
        ):
            return None
        return super().produce(meaning, consumer)

    def reconstruct(self, meaning: ScopedUnderstandingV3) -> str:
        """Keep normalized unresolved negative fragments visible alongside source."""
        text = super().reconstruct(meaning)
        residuals = [
            r
            for obj in meaning.objectives
            if isinstance(obj, PolarityObjective)
            for r in obj.exclusion_residuals
        ]
        if residuals:
            text += " Unresolved exclusion expressions: " + repr(tuple(residuals)) + "."
        return text
