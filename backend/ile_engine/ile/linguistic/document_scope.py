"""Reciprocal structural mechanism for explicit public homepage research.

A document locator is not a city; a request for page assertions is not an
inventory quantity. Neither a parsed locator nor a directive grants access.
"""

from dataclasses import dataclass
import re
from urllib.parse import urlsplit

from .language_cooperation_v3 import ScopedUnderstandingV3

PURPOSE = "website services"
MODE = "public_website"


def public_origin(value):
    """Canonical HTTPS homepage only. Network address validation is a provider duty."""
    if not isinstance(value, str) or not re.fullmatch(r"https://[A-Za-z0-9.-]+/?", value):
        raise ValueError("explicit HTTPS homepage required")
    parsed = urlsplit(value)
    host = parsed.hostname or ""
    if len(host) > 65 or not re.fullmatch(
        r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]{1,62}", host
    ):
        raise ValueError("public DNS hostname required")
    if host.endswith(
        (".local", ".internal", ".localhost", ".test", ".example", ".invalid", ".onion")
    ):
        raise ValueError("nonpublic hostname")
    return "https://" + host + "/"


@dataclass(frozen=True)
class DocumentUnderstanding(ScopedUnderstandingV3):
    document_scope: tuple[str, str] | None = None


@dataclass(frozen=True)
class DocumentScope:
    def convert(self, value, direction):
        if direction == "produce":
            if not isinstance(value, tuple) or len(value) != 2 or value[1] != PURPOSE:
                raise ValueError("document scope")
            return (
                "Read the public homepage of "
                + public_origin(value[0])
                + " and report its services"
            )
        if direction != "interpret" or not isinstance(value, str):
            raise ValueError("document expression")
        match = re.fullmatch(
            "(?:please )?(?:read|review|inspect|research) (?:the )?(?:public "
            ")?(?:homepage|home page) "
            r"(?:of|at|on) (https://[^\s]+) and (?:report|summarize|identify|describe) "
            r"(?:its services|the services offered|what services ([a-z0-9 &.-]{1,80}) offers)",
            value.strip().casefold(),
        )
        if not match:
            raise ValueError("unsupported document research expression")
        origin = public_origin(match[1])
        if match[2]:
            # Explicit named subject must bind the requested homepage, not a
            # different company hidden inside a mixed instruction.
            host = urlsplit(origin).hostname.split(".")
            label = host[1] if host[0] == "www" and len(host) > 2 else host[0]
            if re.sub(r"[^a-z0-9]", "", match[2]) != re.sub(r"[^a-z0-9]", "", label):
                raise ValueError("website subject does not match locator")
        return origin, PURPOSE
