"""Bounded cooperative linguistic mechanisms, independent of host execution."""

from dataclasses import dataclass, replace
import re
from .lexicon import Lexicon
from .linguistic_resources import NUMBER_WORDS


@dataclass(frozen=True)
class Objective:
    concept: str | None
    quantity: int | None
    relation: str
    location: str | None
    restrictions: tuple[str, ...] = ()
    tentative: bool = False


@dataclass(frozen=True)
class Understanding:
    source: str
    objectives: tuple[Objective, ...]
    issues: tuple[str, ...]


@dataclass(frozen=True)
class Vocabulary:
    entries: tuple = tuple(
        (c, a + (s,))
        for (c, a), s in zip(Lexicon().entries, ("roofing company", "plumber", "hvac contractor"))
    )

    def convert(self, value: str, direction: str) -> str:
        return Lexicon(self.entries).convert(value, direction)


@dataclass(frozen=True)
class Quantities:
    words: tuple[str, ...] = NUMBER_WORDS

    def convert(self, value, direction):
        if direction == "produce":
            if type(value) is not int or not 1 <= value <= 50:
                raise ValueError("quantity")
            return str(value)
        if direction != "interpret":
            raise ValueError("direction")
        n = self.words.index(value) if value in self.words else int(value)
        if not 1 <= n <= 50:
            raise ValueError("quantity")
        return n


@dataclass(frozen=True)
class Geography:
    cities: tuple[str, ...] = ("Dallas", "Austin", "San Antonio", "Houston")

    def convert(self, value, direction):
        if direction not in ("interpret", "produce"):
            raise ValueError("direction")
        relation, city = value
        if relation not in ("in", "near"):
            raise ValueError("relation")
        for c in self.cities:
            if c.casefold() == city.casefold():
                return (relation, c)
        raise ValueError("city")


@dataclass(frozen=True)
class Restrictions:
    def convert(self, value, direction):
        if direction == "interpret":
            m = re.fullmatch(r"(?:do not|don't) (contact|call|email) (them|anyone)", value)
            if m:
                return ("no_" + m[1], m[2])
        elif direction == "produce" and value in ("no_contact", "no_call", "no_email"):
            return "Do not " + value[3:] + " them"
        raise ValueError("restriction")


class Cooperation:
    """Bounded grammar and semantic composition over shared immutable primitives."""

    def __init__(self):
        self.lexicon = Vocabulary()
        self.quantities = Quantities()
        self.geography = Geography()
        self.restrictions = Restrictions()
        self.trace = []

    def use(self, name, value, direction, consumer):
        if not isinstance(consumer, str) or not consumer.strip():
            raise ValueError("consumer")
        if name not in (
            "lexicon",
            "quantities",
            "geography",
            "restrictions",
            "document",
        ) or not hasattr(self, name):
            raise ValueError("mechanism")
        obj = getattr(self, name)
        try:
            result = obj.convert(value, direction)
        except ValueError:
            self.trace.append(
                dict(
                    mechanism=name,
                    instance=id(obj),
                    direction=direction,
                    consumer=consumer,
                    input=value,
                    status="rejected",
                )
            )
            raise
        self.trace.append(
            dict(
                mechanism=name,
                instance=id(obj),
                direction=direction,
                consumer=consumer,
                input=value,
                output=result,
                status="accepted",
            )
        )
        return result

    def interpret(self, source):
        if not isinstance(source, str) or len(source) > 500:
            return Understanding(str(source), (), ("invalid_input",))
        if not source.strip():
            return Understanding(source, (), ("empty_input",))
        objectives = []
        issues = []
        current = []
        num = r"(?:\d+|" + "|".join(self.quantities.words) + r")"

        def issue(x):
            if x not in issues:
                issues.append(x)

        def add(phrase, q, rel, city, tentative=False):
            try:
                concept = self.use("lexicon", phrase, "interpret", "digest")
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
            try:
                rel, loc = self.use("geography", (rel, city), "interpret", "digest")
            except ValueError:
                loc = None
                issue("unknown_location")
            if tentative:
                issue("tentative_quantity")
            objectives.append(Objective(concept, quantity, rel, loc, (), tentative))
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
                objectives[0] = replace(objectives[0], quantity=q)
                continue
            try:
                restriction, target = self.use("restrictions", clause, "interpret", "digest")
            except ValueError:
                pass
            else:
                ids = list(range(len(objectives))) if target == "anyone" else current
                if not ids or (target == "them" and len(ids) != 1):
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
                # Only split conjunctions that introduce another geographic objective.
                parts = re.split(r" and (?=(?:find |research )?[^.;]+? (?:in|near) )", clause)
                for part in parts:
                    part = re.sub(r"^(find|research) ", "", part)
                    m = re.fullmatch(
                        r"(?:(?P<q>" + num + r") )?(?P<phrase>.+?) (?P<rel>in|near) (?P<city>.+)",
                        part,
                    )
                    if m:
                        add(m["phrase"], m["q"], m["rel"], m["city"])
                    else:
                        issue("unrecognized_clause")
            else:
                issue("unrecognized_clause")
        return Understanding(source, tuple(objectives), tuple(issues))

    def produce(self, meaning, consumer="work"):
        if meaning.issues or not meaning.objectives:
            return None
        output = []
        for o in meaning.objectives:
            if o.tentative or o.concept is None or o.quantity is None or o.location is None:
                return None
            phrase = self.use("lexicon", o.concept, "produce", consumer)
            q = self.use("quantities", o.quantity, "produce", consumer)
            rel, city = self.use("geography", (o.relation, o.location), "produce", consumer)
            output.append(f"Research {q} {phrase} {rel} {city}.")
            for r in o.restrictions:
                output.append(self.use("restrictions", r, "produce", consumer) + ".")
        return " ".join(output)


def projection(meaning):
    return [
        [o.concept, o.quantity, o.relation, o.location, list(o.restrictions), o.tentative]
        for o in meaning.objectives
    ]
