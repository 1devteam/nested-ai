"""Disposable TLS proxy witness for two explicitly independent public URLs.

Never imported by application startup or used on the operator machine. Direct
provider DNS/TLS pinning is qualified separately. No request credentials,
redirects, arbitrary remote endpoints, or fabricated source data.
"""

import os
import ssl
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import httpx
from backend.core.execution.public_source import PublicWebsite, PaperUnavailable

ALLOWED = {"https://www.iana.org/domains/reserved", "https://www.python.org/about/"}


def read(cls, origin):
    if origin not in ALLOWED:
        raise PaperUnavailable("Witness URL not allowed")
    with httpx.Client(
        proxy=os.environ["R10_WITNESS_PROXY"],
        trust_env=False,
        follow_redirects=False,
        verify=ssl.create_default_context(),
        timeout=20,
    ) as client:
        with client.stream(
            "GET", origin, headers={"Accept": "text/html", "Accept-Encoding": "identity"}
        ) as response:
            if response.status_code != 200 or "text/html" not in response.headers.get(
                "content-type", ""
            ):
                raise PaperUnavailable("Actual public witness response unavailable")
            data = bytearray()
            for block in response.iter_bytes():
                data.extend(block)
                if len(data) > cls.max_response:
                    raise PaperUnavailable("Actual public witness response exceeds bound")
            return bytes(data)


PublicWebsite._download = classmethod(read)
from uvicorn.main import main

if __name__ == "__main__":
    main()
