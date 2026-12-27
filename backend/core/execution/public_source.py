"""Fixed, read-only City of Austin open-data transport.
No arbitrary URLs or query language from callers, no contact or account writes.
The separately configured paper gateway remains the receipt/economic owner.
"""

from datetime import datetime, timezone, timedelta
from copy import deepcopy
from urllib.parse import urlencode
import re
import ssl
import threading
import time
import json
import hashlib
import logging
import httpx
from .paper_gateway import PaperUnavailable, loopback_origin

MODE = "austin_issued_permits"
DATASET = "3syk-w9eu"
URL = "https://data.austintexas.gov/resource/" + DATASET + ".json"
FIELDS = (
    "permit_number",
    "permittype",
    "contractor_trade",
    "contractor_company_name",
    "contractor_city",
    "issue_date",
    "work_class",
)
TRADE = {
    "hvac companies": ("MP", "Mechanical Contractor", " AND upper(description) like '%HVAC%'"),
    "plumbing companies": ("PP", "Plumbing Contractor", ""),
}
CODE = {v[0]: k for k, v in TRADE.items()}
logger = logging.getLogger(__name__)


class AustinPermits:
    """Company assertions from issued permits, not a license or quality claim."""

    mode = MODE
    max_response = 250_000
    # Independent readback is always separate from discovery. Repeated proof
    # traversals may reuse a recent readback, not the discovery response.
    readback_ttl = 90

    def __init__(self, proxy=""):
        self.client = httpx.Client(
            timeout=httpx.Timeout(20, connect=8),
            trust_env=False,
            follow_redirects=False,
            verify=ssl.create_default_context(),
            proxy=loopback_origin(proxy) if proxy else None,
        )
        self._cache = {}
        self._lock = threading.Lock()
        self._status = {"status": "not_checked"}
        self._stats = {
            "discovery_requests": 0,
            "readback_requests": 0,
            "cache_hits": 0,
            "failed_requests": 0,
        }

    @staticmethod
    def supports(criteria):
        return (
            isinstance(criteria, dict)
            and criteria.get("category") in TRADE
            and criteria.get("city") == "Austin"
            and criteria.get("capability") == "researcher"
            and type(criteria.get("quantity")) is int
            and 1 <= criteria["quantity"] <= 10
        )

    @staticmethod
    def _predicate(category):
        code, trade, extra = TRADE[category]
        return (
            f"permittype='{code}' AND contractor_trade='{trade}' AND "
            f"upper(contractor_city)='AUSTIN' AND contractor_company_name IS NOT NULL" + extra
        )

    def _get(self, where, limit, *, order=False):
        params = {"$select": ",".join(FIELDS), "$where": where, "$limit": limit}
        if order:
            params["$order"] = "issue_date DESC,permit_number ASC"
        with self._lock:
            self._stats["discovery_requests" if order else "readback_requests"] += 1
        try:
            with self.client.stream(
                "GET", URL, params=params, headers={"Accept": "application/json"}
            ) as r:
                r.raise_for_status()
                if "application/json" not in r.headers.get("content-type", "").casefold():
                    raise ValueError
                data = bytearray()
                for chunk in r.iter_bytes():
                    data.extend(chunk)
                    if len(data) > self.max_response:
                        raise ValueError
            rows = json.loads(data)
            if (
                not isinstance(rows, list)
                or len(rows) > limit
                or any(not isinstance(x, dict) or set(x) - set(FIELDS) for x in rows)
            ):
                raise ValueError
            status = {
                "status": "observed",
                "at": datetime.now(timezone.utc).isoformat(),
                "rows": len(rows),
                "response_sha256": hashlib.sha256(data).hexdigest(),
                "query_sha256": hashlib.sha256(
                    json.dumps(params, sort_keys=True).encode()
                ).hexdigest(),
            }
            with self._lock:
                self._status = status
            logger.info("Public source read: %s", json.dumps(status, sort_keys=True))
            return rows
        except (httpx.HTTPError, ValueError, TypeError):
            with self._lock:
                self._status = {
                    "status": "unavailable",
                    "at": datetime.now(timezone.utc).isoformat(),
                }
                self._stats["failed_requests"] += 1
            logger.warning("Public source read unavailable")
            raise PaperUnavailable("Austin public permit source unavailable or malformed") from None

    @staticmethod
    def _project(row, category):
        number = row.get("permit_number", "")
        code, trade, _ = TRADE[category]
        name = row.get("contractor_company_name")
        day = row.get("issue_date")
        city = row.get("contractor_city")
        work = row.get("work_class", "")
        if (
            not isinstance(number, str)
            or not re.fullmatch(r"\d{4}-\d{6} " + code, number)
            or row.get("permittype") != code
            or row.get("contractor_trade") != trade
            or not isinstance(city, str)
            or city.upper() != "AUSTIN"
            or not isinstance(name, str)
            or not 1 <= len(name.strip()) <= 120
            or not name.isprintable()
            or not isinstance(day, str)
            or not re.fullmatch(r"\d{4}-\d\d-\d\dT00:00:00(?:\.\d{3})?", day)
            or not isinstance(work, str)
            or len(work) > 120
            or (work and not work.isprintable())
        ):
            return None
        try:
            issued = datetime.fromisoformat(day).date()
        except ValueError:
            return None
        if issued > datetime.now(timezone.utc).date():
            return None
        evidence = URL + "?" + urlencode({"permit_number": number})
        # The fixed query predicate is independently replayed on readback;
        # do not request the unstructured permit description itself.
        return {
            "id": "austin-permit:" + number,
            "name": name.strip(),
            "category": category,
            "city": "Austin",
            "evidence": evidence,
            "source_assertion": {
                "provider": "City of Austin",
                "dataset": DATASET,
                "permit_number": number,
                "permit_type": code,
                "contractor_trade": trade,
                "contractor_city": city,
                "issue_date": issued.isoformat(),
                "work_class": work,
                "basis": (
                    "issued mechanical permit mentioning HVAC"
                    if code == "MP"
                    else "issued plumbing permit"
                ),
                "assertion": "provider-listed contractor company and locality; "
                "not license, quality, or contact verification",
            },
        }

    def discover(self, tenant, criteria, limit=10):
        if not self.supports(criteria) or type(limit) is not int or not 1 <= limit <= 10:
            raise PaperUnavailable("Scope outside authorized Austin permit provider")
        category = criteria["category"]
        now = datetime.now(timezone.utc).date()
        where = (
            self._predicate(category)
            + f" AND issue_date >= '{(now-timedelta(days=90)).isoformat()}T00:00:00' AND "
            f"issue_date <= '{now.isoformat()}T23:59:59'"
        )
        raw = self._get(where, 100, order=True)
        observed_at = datetime.now(timezone.utc).isoformat()
        seen = set()
        ids = {}
        selected = []
        for x in raw:
            row = self._project(x, category)
            if (
                row is None
                or row["source_assertion"]["issue_date"] < (now - timedelta(days=90)).isoformat()
            ):
                continue
            rid = row["id"]
            if rid in ids and ids[rid] != row:
                raise PaperUnavailable("Conflicting public permit identity")
            ids[rid] = row
            key = " ".join(row["name"].casefold().split())
            if key in seen:
                continue
            seen.add(key)
            selected.append(row)
        selected = selected[:limit]
        for row in selected:
            row["source_observed_at"] = observed_at
        # Do not let an earlier readback serve as the independent check for a
        # fresh discovery; discard any cache entry for just the newly read IDs.
        with self._lock:
            for row in selected:
                self._cache.pop((tenant, row["id"]), None)
        return selected

    def record(self, tenant, rid):
        if not isinstance(rid, str) or not re.fullmatch(r"austin-permit:\d{4}-\d{6} (MP|PP)", rid):
            return None
        number = rid.removeprefix("austin-permit:")
        category = CODE[number[-2:]]
        key = (tenant, rid)
        with self._lock:
            found = self._cache.get(key)
            if found and found[0] > time.monotonic():
                self._stats["cache_hits"] += 1
                return deepcopy(found[1])
        rows = self._get(self._predicate(category) + f" AND permit_number='{number}'", 2)
        if not rows:
            return None
        if len(rows) != 1:
            raise PaperUnavailable("Public permit identity not unique")
        result = self._project(rows[0], category)
        if not result or result["id"] != rid:
            raise PaperUnavailable("Public permit readback mismatch")
        with self._lock:
            now = time.monotonic()
            if len(self._cache) >= 256:
                self._cache = {k: v for k, v in self._cache.items() if v[0] > now}
            if len(self._cache) < 256:
                self._cache[key] = (now + self.readback_ttl, deepcopy(result))
        return result

    def status(self):
        with self._lock:
            return {**self._status, **self._stats}

    def close(self):
        self.client.close()


class PublicWebsite:
    """Bounded actual public HTTPS document retrieval, independently re-read.

    Resolve and pin a global IP, preserve hostname TLS verification, and never
    follow redirects, send credentials, execute scripts, submit forms or load
    subordinate resources. This is a source adapter, not an authority.
    """

    mode = "public_website"
    readback_ttl = 90
    max_response = 500_000

    def __init__(self, *, allow_documents=False):
        self.allow_documents = bool(allow_documents)
        self._lock = threading.Lock()
        self._cache = {}
        self._stats = {
            "discovery_requests": 0,
            "readback_requests": 0,
            "cache_hits": 0,
            "failed_requests": 0,
        }
        self._status = {"status": "not_checked"}

    @staticmethod
    def supports(criteria):
        from backend.ile_engine.ile.linguistic.document_scope import canonical_document

        try:
            return (
                set(criteria) == {"website", "category", "quantity", "capability"}
                and canonical_document(criteria["website"], criteria["category"])
                == criteria["website"]
                and type(criteria["quantity"]) is int
                and criteria["quantity"] == 1
                and criteria["capability"] == "researcher"
            )
        except (TypeError, ValueError, KeyError):
            return False

    def allows(self, criteria):
        from backend.ile_engine.ile.linguistic.document_scope import DOCUMENT

        return self.supports(criteria) and (
            criteria["category"] != DOCUMENT or self.allow_documents
        )

    @staticmethod
    def addresses(host):
        import ipaddress
        import socket

        addresses = {
            ipaddress.ip_address(row[4][0])
            for row in socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
        }
        if not addresses or any(
            not address.is_global
            or address.is_multicast
            or address.is_reserved
            or address.is_unspecified
            for address in addresses
        ):
            raise PaperUnavailable("Public homepage resolves outside global unicast address space")
        return sorted(addresses, key=lambda address: (address.version, int(address)))[:4]

    @classmethod
    def _download(cls, origin):
        from urllib.parse import urlsplit
        import urllib3
        from backend.ile_engine.ile.linguistic.document_scope import public_document_url

        parsed = urlsplit(public_document_url(origin))
        host = parsed.hostname
        # Use a literal validated address as the connection target, and the
        # requested hostname for TLS SNI and certificate identity. No DNS
        # lookup of the hostname occurs after the global-address check.
        for address in cls.addresses(host):
            pool = urllib3.HTTPSConnectionPool(
                str(address),
                port=443,
                server_hostname=host,
                assert_hostname=host,
                ssl_context=ssl.create_default_context(),
                timeout=urllib3.Timeout(connect=5, read=8, total=12),
                retries=False,
            )
            try:
                response = pool.urlopen(
                    "GET",
                    parsed.path,
                    redirect=False,
                    preload_content=False,
                    headers={
                        "Host": host,
                        "Accept": "text/html",
                        "Accept-Encoding": "identity",
                        "User-Agent": "NestedPublicResearch/1.0",
                    },
                )
                try:
                    if (
                        response.status != 200
                        or "text/html" not in response.headers.get("Content-Type", "").lower()
                    ):
                        raise PaperUnavailable(
                            "Homepage unavailable; redirects and non-HTML responses are held"
                        )
                    if response.headers.get("Content-Encoding", "identity").lower() not in (
                        "identity",
                        "",
                    ):
                        raise PaperUnavailable("Unexpected homepage encoding")
                    data = response.read(cls.max_response + 1, decode_content=False)
                    if len(data) > cls.max_response:
                        raise PaperUnavailable("Homepage exceeds bounded response")
                    return data
                finally:
                    response.close()
            except urllib3.exceptions.HTTPError:
                continue
            finally:
                pool.close()
        raise PaperUnavailable("Public HTTPS homepage unavailable")

    @staticmethod
    def _project(origin, raw, purpose="website services"):
        from html.parser import HTMLParser
        from backend.ile_engine.ile.linguistic.document_scope import DOCUMENT, document_id
        from .identity import fingerprint

        class Extract(HTMLParser):
            def __init__(self):
                super().__init__(convert_charrefs=True)
                self.main = 0
                self.section = 0
                self.skip = 0
                self.parts = []
                self.current = None
                self.blocks = []
                self.title = []
                self.in_title = False
                self.document = purpose == DOCUMENT
                self.regions = []
                self.visible = []
                self.primary = []
                self.body = 0
                self.article = 0
                self.semantic_stack = []
                self.semantic_main = 0

            def handle_starttag(self, tag, attrs):
                if self.document:
                    attrs = dict(attrs)
                    # No rendering, action, navigation or hidden form content.
                    suppressed = (
                        tag
                        in (
                            "script",
                            "style",
                            "noscript",
                            "template",
                            "form",
                            "nav",
                            "header",
                            "footer",
                            "aside",
                            "svg",
                            "iframe",
                        )
                        or "hidden" in attrs
                        or attrs.get("aria-hidden") == "true"
                        or "display:none" in (attrs.get("style") or "").replace(" ", "").lower()
                        or "visibility:hidden"
                        in (attrs.get("style") or "").replace(" ", "").lower()
                    )
                    if self.regions or suppressed:
                        if tag not in (
                            "area",
                            "base",
                            "br",
                            "col",
                            "embed",
                            "hr",
                            "img",
                            "input",
                            "link",
                            "meta",
                            "param",
                            "source",
                            "track",
                            "wbr",
                        ):
                            self.regions.append(tag)
                        return
                    if tag not in (
                        "area",
                        "base",
                        "br",
                        "col",
                        "embed",
                        "hr",
                        "img",
                        "input",
                        "link",
                        "meta",
                        "param",
                        "source",
                        "track",
                        "wbr",
                    ):
                        semantic = (attrs.get("role") or "").casefold() in ("main", "article")
                        self.semantic_stack.append((tag, semantic))
                        self.semantic_main += int(semantic)
                    if tag == "body":
                        self.body += 1
                    if tag == "article":
                        self.article += 1
                else:
                    if tag in ("script", "style", "noscript", "template", "form", "pre", "code"):
                        self.skip += 1
                    if self.skip:
                        return
                if tag == "title":
                    self.in_title = True
                if tag == "main":
                    self.main += 1
                if self.main and tag == "section":
                    if self.section == 0:
                        self.parts = []
                    self.section += 1
                if (
                    (
                        self.document
                        and (self.body or self.main or self.article or self.semantic_main)
                    )
                    or (not self.document and self.main and self.section)
                ) and tag in ("h1", "h2", "h3", "h4", "p", "li"):
                    self.current = [tag, []]

            def handle_endtag(self, tag):
                if self.document:
                    if self.regions:
                        if tag in self.regions:
                            index = len(self.regions) - 1 - self.regions[::-1].index(tag)
                            del self.regions[index:]
                        return
                    for index in range(len(self.semantic_stack) - 1, -1, -1):
                        if self.semantic_stack[index][0] == tag:
                            self.semantic_main -= sum(
                                flag for _, flag in self.semantic_stack[index:]
                            )
                            del self.semantic_stack[index:]
                            break
                    if tag == "body":
                        self.body = max(0, self.body - 1)
                    if tag == "article":
                        self.article = max(0, self.article - 1)
                else:
                    if tag in ("script", "style", "noscript", "template", "form", "pre", "code"):
                        self.skip = max(0, self.skip - 1)
                        return
                    if self.skip:
                        return
                if tag == "title":
                    self.in_title = False
                if self.current and tag == self.current[0]:
                    text = " ".join(" ".join(self.current[1]).split())
                    if text and text.isprintable():
                        self.parts.append((tag, text[:480]))
                        if self.document:
                            item = (tag, text[:480])
                            if len(self.visible) < 30:
                                self.visible.append(item)
                            if (self.main or self.article or self.semantic_main) and len(
                                self.primary
                            ) < 30:
                                self.primary.append(item)
                    self.current = None
                if tag == "section" and self.section:
                    self.section -= 1
                    if not self.section:
                        self.blocks.append(tuple(self.parts))
                if tag == "main":
                    self.main = max(0, self.main - 1)

            def handle_data(self, text):
                if self.skip or self.regions:
                    return
                if self.in_title:
                    self.title.append(text)
                if self.current:
                    self.current[1].append(text)

        parser = Extract()
        parser.feed(raw.decode("utf-8", errors="strict"))
        title = " ".join(" ".join(parser.title).split())[:180]
        groups = []
        for block in parser.blocks:
            # Objective-specific selection of actual visible headings/paragraphs.
            # Do not infer service offerings from a product or a navigation link.
            lead = " ".join(text for _, text in block[:3]).casefold()
            if re.search(
                "\\b(?:services|what we do|what we offer|development "
                "scope|capabilities|solutions)\\b",
                lead,
            ):
                groups.append([{"kind": tag, "text": text} for tag, text in block[:15]])
        if purpose == DOCUMENT:
            selected = parser.primary or parser.visible
            if not title or not any(tag in ("p", "li") for tag, _ in selected):
                raise PaperUnavailable("No substantive public document text established")
            groups = [[{"kind": tag, "text": text} for tag, text in selected]]
        if not title or not groups:
            raise PaperUnavailable("No service-related homepage section could be established")
        sections = groups[:2]
        assertion = {
            "provider": "public website",
            "url": origin,
            "title": title,
            "sections": sections,
            "assertion": "Extracted service-related public page text; website self-description, "
            "not independent validation of the provider's business claims",
        }
        if purpose == DOCUMENT:
            assertion["assertion"] = (
                "Selected public HTML heading and paragraph text; not an exhaustive summary "
                "or independent validation of the page's claims"
            )
            assertion["selection"] = "main/article" if parser.primary else "body"
        assertion["content_digest"] = fingerprint(assertion)
        return {
            "id": document_id(origin, purpose),
            "name": title,
            "category": purpose,
            "website": origin,
            "evidence": origin,
            "source_assertion": assertion,
        }

    def _read(self, origin, *, discovery, purpose="website services"):
        from backend.ile_engine.ile.linguistic.document_scope import canonical_document

        with self._lock:
            self._stats["discovery_requests" if discovery else "readback_requests"] += 1
        try:
            origin = canonical_document(origin, purpose)
            data = self._download(origin)
            row = self._project(origin, data, purpose)
            observed = datetime.now(timezone.utc).isoformat()
            with self._lock:
                self._status = {
                    "status": "observed",
                    "at": observed,
                    "url": origin,
                    "response_sha256": hashlib.sha256(data).hexdigest(),
                }
            row["source_observed_at"] = observed
            return row
        except (OSError, ValueError, TypeError, PaperUnavailable):
            with self._lock:
                self._stats["failed_requests"] += 1
                self._status = {
                    "status": "unavailable",
                    "at": datetime.now(timezone.utc).isoformat(),
                }
            raise PaperUnavailable("Public website source unavailable or unsupported") from None

    def discover(self, tenant, criteria, limit):
        if not self.allows(criteria) or type(limit) is not int or limit < 1:
            raise PaperUnavailable("Unresolved public website scope")
        row = self._read(criteria["website"], discovery=True, purpose=criteria["category"])
        with self._lock:
            self._cache.pop((tenant, row["id"]), None)
        return [row]

    def record(self, tenant, rid):
        if not isinstance(rid, str) or not rid.startswith("website:"):
            return None
        from backend.ile_engine.ile.linguistic.document_scope import DOCUMENT, PURPOSE, document_id

        if rid.startswith("website:document:"):
            if not self.allow_documents:
                return None
            origin, purpose = rid.removeprefix("website:document:"), DOCUMENT
        else:
            origin, purpose = "https://" + rid.removeprefix("website:") + "/", PURPOSE
        try:
            if document_id(origin, purpose) != rid:
                return None
        except ValueError:
            return None
        key = tenant, rid
        with self._lock:
            cached = self._cache.get(key)
            if cached and cached[0] > time.monotonic():
                self._stats["cache_hits"] += 1
                return deepcopy(cached[1])
        row = self._read(origin, discovery=False, purpose=purpose)
        if row["id"] != rid:
            raise PaperUnavailable("Document identity mismatch")
        with self._lock:
            now = time.monotonic()
            self._cache = {k: v for k, v in self._cache.items() if v[0] > now}
            if len(self._cache) < 256:
                self._cache[key] = now + self.readback_ttl, deepcopy(row)
        return row

    def status(self):
        with self._lock:
            return {**self._status, **self._stats, "documents_enabled": self.allow_documents}

    def close(self):
        pass
