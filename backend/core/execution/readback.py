"""One bounded current verification read session, never an authority/cache of conclusions."""

from copy import deepcopy
from dataclasses import is_dataclass, asdict
import json


class Readback:
    """Reuse exact successful readback values only within a single verifier call.

    No independent effect, credential, mutable commercial state, health or
    inventory is cached. Public/provider source record reads remain fresh.
    """

    MAX_ENTRIES = 256
    MAX_BYTES = 2_000_000

    def __init__(self, reader):
        self.reader = reader
        self._values = {}
        self._bytes = 0

    def __getattr__(self, name):
        return getattr(self.reader, name)

    def _read(self, method, tenant, identity):
        key = (method, tenant, identity)
        if key in self._values:
            return deepcopy(self._values[key])
        result = getattr(self.reader, method)(tenant, identity)
        if result is not None and len(self._values) < self.MAX_ENTRIES:
            try:
                size = len(
                    json.dumps(
                        asdict(result) if is_dataclass(result) else result,
                        sort_keys=True,
                        separators=(",", ":"),
                        allow_nan=False,
                    ).encode()
                )
            except (TypeError, ValueError, OverflowError):
                return result
            if self._bytes + size <= self.MAX_BYTES:
                self._values[key] = deepcopy(result)
                self._bytes += size
        return result

    def read(self, tenant, identity):
        return self._read("read", tenant, identity)

    def artifact(self, tenant, identity):
        return self._read("artifact", tenant, identity)

    def record(self, tenant, identity):
        if getattr(self.reader, "source_mode", "fixture") != "fixture" or (
            getattr(self.reader, "website_source", None) and identity.startswith("website:")
        ):
            return self.reader.record(tenant, identity)
        return self._read("record", tenant, identity)


def readback(reader):
    """Call at the entry of an existing pure verification; nested calls share it."""
    if isinstance(reader, Readback) or getattr(reader, "profile", None) != "configured-paper":
        return reader
    return Readback(reader)
