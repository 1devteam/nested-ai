"""Immutable, versioned resource seed and non-authoritative linguistic helpers."""

from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path
import re
from typing import Any

DEFAULT = Path(__file__).parent / "resources" / "business-v0.1.json"
NUMBER_WORDS = (
    "zero",
    "one",
    "two",
    "three",
    "four",
    "five",
    "six",
    "seven",
    "eight",
    "nine",
    "ten",
)


def normalized_key(value: str) -> str:
    """Normalize a lookup key; the caller retains the original source."""
    if not isinstance(value, str) or len(value) > 500:
        raise ValueError("invalid text")
    return " ".join(value.casefold().split())


def source_tokens(source: str) -> tuple[tuple[str, int, int], ...]:
    """Return tokens with offsets into the unmodified Python Unicode string."""
    if not isinstance(source, str) or len(source) > 500:
        raise ValueError("invalid source")
    return tuple((m.group(), m.start(), m.end()) for m in re.finditer(r"\w+|[^\w\s]", source))


def _plain(value: Any) -> bool:
    return (
        isinstance(value, str) and bool(value.strip()) and len(value) <= 500 and value.isprintable()
    )


def _strings(value: Any) -> tuple[str, ...]:
    if not isinstance(value, list) or not value or not all(_plain(v) for v in value):
        raise ValueError("invalid resource list")
    if len({normalized_key(v) for v in value}) != len(value):
        raise ValueError("duplicate resource item")
    return tuple(value)


@dataclass(frozen=True)
class ResourceSnapshot:
    """Pinned data only; no mutation or activation authority."""

    version: str
    digest: str
    provenance: str
    entries: tuple[tuple[str, tuple[str, ...]], ...]
    definitions: tuple[tuple[str, str], ...]
    number_words: tuple[str, ...]
    cities: tuple[str, ...]
    verbs: tuple[str, ...]
    targets: tuple[str, ...]
    negative_forms: tuple[str, ...]
    reference_json: str

    @classmethod
    def load(cls, path: Path = DEFAULT) -> ResourceSnapshot:
        return cls.parse(path.read_bytes())

    @classmethod
    def parse(cls, raw: bytes) -> ResourceSnapshot:
        """Validate bounded schema and reject ambiguous alias ownership."""
        if not isinstance(raw, bytes) or len(raw) > 100_000:
            raise ValueError("resource size")

        def unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
            result: dict[str, Any] = {}
            for key, value in pairs:
                if key in result:
                    raise ValueError("duplicate JSON key")
                result[key] = value
            return result

        data = json.loads(raw, object_pairs_hook=unique)
        keys = {
            "schema",
            "version",
            "provenance",
            "concepts",
            "number_words",
            "cities",
            "restrictions",
            "reference",
        }
        if (
            not isinstance(data, dict)
            or set(data) != keys
            or type(data["schema"]) is not int
            or data["schema"] != 1
        ):
            raise ValueError("resource schema")
        if (
            not isinstance(data["version"], str)
            or not re.fullmatch(r"\d+\.\d+\.\d+", data["version"])
            or not _plain(data["provenance"])
        ):
            raise ValueError("resource metadata")
        entries = []
        definitions = []
        aliases_seen: set[str] = set()
        ids: set[str] = set()
        if not isinstance(data["concepts"], list) or not data["concepts"]:
            raise ValueError("concept inventory")
        for row in data["concepts"]:
            if not isinstance(row, dict) or set(row) != {"id", "aliases", "definition"}:
                raise ValueError("concept schema")
            key = row["id"]
            if (
                not isinstance(key, str)
                or not re.fullmatch(r"[a-z][a-z0-9_]*", key)
                or key in ids
                or not _plain(row["definition"])
            ):
                raise ValueError("concept identity")
            aliases = _strings(row["aliases"])
            canonical = tuple(normalized_key(a) for a in aliases)
            if aliases_seen.intersection(canonical):
                raise ValueError("ambiguous alias ownership")
            ids.add(key)
            aliases_seen.update(canonical)
            entries.append((key, canonical))
            definitions.append((key, row["definition"]))
        numbers = _strings(data["number_words"])
        # Existing number mechanism uses positional meaning; arbitrary reorder is not safe.
        if numbers != NUMBER_WORDS:
            raise ValueError("unsupported number mapping")
        cities = _strings(data["cities"])
        if not all(re.fullmatch(r"[A-Za-z]+(?: [A-Za-z]+)*", c) for c in cities):
            raise ValueError("city syntax")
        restriction = data["restrictions"]
        if not isinstance(restriction, dict) or set(restriction) != {
            "verbs",
            "targets",
            "negative_forms",
        }:
            raise ValueError("restriction schema")
        verbs, targets, forms = (
            _strings(restriction[k]) for k in ("verbs", "targets", "negative_forms")
        )
        # Only the established semantic restriction contract is currently supported.
        if (
            set(verbs) != {"contact", "call", "email"}
            or set(targets) != {"them", "anyone"}
            or set(forms) != {"do not", "don't"}
        ):
            raise ValueError("unsupported restriction contract")
        reference = data["reference"]
        if not isinstance(reference, dict) or set(reference) != {
            "grammar",
            "relations",
            "morphology",
            "context",
            "expressions",
            "polarity",
            "limitations",
        }:
            raise ValueError("reference schema")
        for k in ("grammar", "relations", "expressions", "polarity", "limitations"):
            _strings(reference[k])
        if not all(_plain(reference[k]) for k in ("morphology", "context")):
            raise ValueError("reference text")
        return cls(
            data["version"],
            sha256(raw).hexdigest(),
            data["provenance"],
            tuple(entries),
            tuple(definitions),
            numbers,
            cities,
            verbs,
            targets,
            forms,
            json.dumps(reference, sort_keys=True),
        )
