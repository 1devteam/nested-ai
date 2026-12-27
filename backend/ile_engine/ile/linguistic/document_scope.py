"""Reciprocal structural mechanism for explicit public document research.

A document locator is not a city; a request for page assertions is not an
inventory quantity. Neither a parsed locator nor a directive grants access.
"""

from dataclasses import dataclass
import re
from urllib.parse import urlsplit

from .language_cooperation_v3 import ScopedUnderstandingV3

PURPOSE = "website services"
DOCUMENT = "public document"
PURPOSES = frozenset((PURPOSE, DOCUMENT))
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


def public_document_url(value):
    """Explicit HTTPS document locator; preserve case-sensitive path bytes.

    Query strings, fragments, credentials, redirects, encoded separators and
    ambiguous path forms are outside this read class.
    """
    if not isinstance(value, str) or len(value) > 170:
        raise ValueError("bounded HTTPS document locator required")
    match = re.fullmatch(r"(https://[A-Za-z0-9.-]+)(/[A-Za-z0-9._~/-]*)?", value, re.I)
    if not match:
        raise ValueError("explicit public HTTPS document path required")
    root = public_origin(match[1].lower())
    path = match[2] or "/"
    if "//" in path or any(part in (".", "..") for part in path.split("/")):
        raise ValueError("ambiguous document path")
    if set(path.casefold().split("/")) & {
        "admin",
        "private",
        "login",
        "logout",
        "delete",
        "unsubscribe",
        "checkout",
        "reset-password",
        "confirm-payment",
        "webhook",
    }:
        raise ValueError("administrative or effect-oriented endpoint is not a public document")
    return root.rstrip("/") + path


def canonical_document(value, purpose):
    if purpose == PURPOSE:
        return public_origin(value)
    if purpose == DOCUMENT:
        return public_document_url(value)
    raise ValueError("unrecognized document purpose")


def document_id(value, purpose):
    url = canonical_document(value, purpose)
    if purpose == PURPOSE:
        return "website:" + (urlsplit(url).hostname or "")
    return "website:document:" + url


@dataclass(frozen=True)
class DocumentUnderstanding(ScopedUnderstandingV3):
    document_scope: tuple[str, str] | None = None


@dataclass(frozen=True)
class DocumentScope:
    def convert(self, value, direction):
        if direction == "produce":
            if not isinstance(value, tuple) or len(value) != 2 or value[1] not in PURPOSES:
                raise ValueError("document scope")
            if value[1] == DOCUMENT:
                return (
                    "Read the public page at "
                    + public_document_url(value[0])
                    + " and report its contents"
                )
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
            value.strip(),
            re.I,
        )
        if not match:
            document = re.fullmatch(
                r"(?:please )?(?:read|review|inspect|research) "
                r"(?:(?:the )?(?:public )?(?:web ?page|page|document) (?:of|at|on) )?"
                r"(https://[^\s]+) and (?:report|summarize|describe|extract) "
                r"(?:its contents|the contents|its content|the content|it|the main points|"
                r"key facts|the key facts)",
                value.strip(),
                re.I,
            )
            if not document:
                raise ValueError("unsupported document research expression")
            return public_document_url(document[1]), DOCUMENT
        origin = public_origin(match[1].lower())
        if match[2]:
            # Explicit named subject must bind the requested homepage, not a
            # different company hidden inside a mixed instruction.
            host = urlsplit(origin).hostname.split(".")
            label = host[1] if host[0] == "www" and len(host) > 2 else host[0]
            if re.sub(r"[^a-z0-9]", "", match[2].casefold()) != re.sub(r"[^a-z0-9]", "", label):
                raise ValueError("website subject does not match locator")
        return origin, PURPOSE
