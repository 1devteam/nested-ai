"""Pinned English spelling/inflection support, without semantic authority.

The installed Hunspell shared library is a runtime dependency. No native
mutation API is exposed. Results are advisory; never silently rewrite input.
"""

from __future__ import annotations

import ctypes as C
from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path
from threading import RLock
import unicodedata

from .linguistic_resources import ResourceSnapshot, source_tokens
from .resource_consumers import ResourceCooperation

ROOT = Path(__file__).parent / "resources" / "english"
MANIFEST_DIGEST = "ea81272f258dde0b0e9f0b33eb8a37d535dfc248f9ee821f05ee89749d53fd3a"


@dataclass(frozen=True)
class WordObservation:
    """Spelling observation retaining the exact original source span."""

    text: str
    start: int
    end: int
    recognized: bool
    suggestions: tuple[str, ...]


class EnglishSupport:
    """Read-only, bounded native dictionary adapter with explicit lifetime."""

    def __init__(self, root: Path = ROOT) -> None:
        raw = (root / "manifest.json").read_bytes()
        if sha256(raw).hexdigest() != MANIFEST_DIGEST:
            raise ValueError("unrecognized manifest")
        manifest = json.loads(raw)
        for name, digest in manifest["files"].items():
            if sha256((root / name).read_bytes()).hexdigest() != digest:
                raise ValueError("resource digest mismatch: " + name)
        self._lock = RLock()
        self._lib = C.CDLL(manifest["library_abi"])
        self._lib.Hunspell_create.argtypes = [C.c_char_p, C.c_char_p]
        self._lib.Hunspell_create.restype = C.c_void_p
        self._lib.Hunspell_destroy.argtypes = [C.c_void_p]
        self._lib.Hunspell_destroy.restype = None
        self._lib.Hunspell_spell.argtypes = [C.c_void_p, C.c_char_p]
        self._lib.Hunspell_spell.restype = C.c_int
        self._lib.Hunspell_free_list.argtypes = [
            C.c_void_p,
            C.POINTER(C.POINTER(C.c_char_p)),
            C.c_int,
        ]
        self._lib.Hunspell_free_list.restype = None
        for operation in ("stem", "suggest"):
            fn = getattr(self._lib, "Hunspell_" + operation)
            fn.argtypes = [C.c_void_p, C.POINTER(C.POINTER(C.c_char_p)), C.c_char_p]
            fn.restype = C.c_int
        self._handle = self._lib.Hunspell_create(
            str(root / "en_US.aff").encode(), str(root / "en_US.dic").encode()
        )
        if not self._handle:
            raise RuntimeError("dictionary load failed")

    def __enter__(self) -> EnglishSupport:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def close(self) -> None:
        """Release the native resource exactly once."""
        with self._lock:
            if self._handle:
                self._lib.Hunspell_destroy(self._handle)
                self._handle = None

    @staticmethod
    def _word(value: str) -> bytes:
        if (
            not isinstance(value, str)
            or not 1 <= len(value) <= 128
            or any(c.isspace() or unicodedata.category(c).startswith("C") for c in value)
        ):
            raise ValueError("invalid word")
        return value.encode("utf-8")

    def _require_open(self) -> None:
        if not self._handle:
            raise RuntimeError("dictionary closed")

    def spell(self, word: str) -> bool:
        """Check orthographic recognition, not meaning or business validity."""
        raw = self._word(word)
        with self._lock:
            self._require_open()
            return bool(self._lib.Hunspell_spell(self._handle, raw))

    def _list(self, operation: str, word: str) -> tuple[str, ...]:
        raw = self._word(word)
        with self._lock:
            self._require_open()
            output = C.POINTER(C.c_char_p)()
            count = getattr(self._lib, "Hunspell_" + operation)(self._handle, C.byref(output), raw)
            if count < 0:
                raise RuntimeError("native dictionary failure")
            try:
                return tuple(output[i].decode("utf-8") for i in range(min(count, 64)))
            finally:
                if output:
                    self._lib.Hunspell_free_list(self._handle, C.byref(output), count)

    def stems(self, word: str) -> tuple[str, ...]:
        """Return possible morphological roots, not a resolved word sense."""
        return self._list("stem", word)

    def suggestions(self, word: str) -> tuple[str, ...]:
        """Return possible repairs; no correction is selected or applied."""
        return self._list("suggest", word)

    def observe(self, source: str) -> tuple[WordObservation, ...]:
        """Preserve spans; cap expensive suggestions to eight unknown tokens."""
        result = []
        budget = 8
        for word, start, end in source_tokens(source):
            if not word.isalpha() or len(word) > 128:
                continue
            known = self.spell(word)
            suggestions: tuple[str, ...] = ()
            if not known and budget:
                suggestions = self.suggestions(word)
                budget -= 1
            result.append(WordObservation(word, start, end, known, suggestions))
        return tuple(result)


class SupportedCooperation(ResourceCooperation):
    """Existing composition with shared advisory support at both boundaries.

    This candidate does not alter semantic interpretation or automatically
    repair text. The caller owns the lifetime of the injected support instance.
    """

    def __init__(self, snapshot: ResourceSnapshot, support: EnglishSupport | None) -> None:
        super().__init__(snapshot)
        self.support = support
        self.support_trace: list[dict] = []

    def inspect_text(self, text: str, consumer: str) -> tuple[WordObservation, ...]:
        from dataclasses import asdict

        if self.support is None:
            self.support_trace.append({"consumer": consumer, "status": "unavailable"})
            return ()
        observations = self.support.observe(text)
        self.support_trace.append(
            {
                "consumer": consumer,
                "instance": id(self.support),
                "source": text,
                "observations": [asdict(x) for x in observations],
            }
        )
        return observations

    def interpret(self, source):
        if isinstance(source, str) and len(source) <= 500:
            self.inspect_text(source, "digest")
        return super().interpret(source)

    def produce(self, meaning, consumer="work"):
        output = super().produce(meaning, consumer)
        if output and len(output) <= 500:
            self.inspect_text(output, consumer)
        return output
