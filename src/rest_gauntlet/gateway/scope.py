"""Which requests are allowed. Pure checks, with no I/O."""

import re

import httpx2

ALLOWED_PREFIXES = ("/api/part/", "/api/stock/", "/api/order/", "/api/company/")

# Percent-encoding is refused, so what is checked here is what the server sees.
_PATH = re.compile(r"/(?:[A-Za-z0-9_.~-]+/)*[A-Za-z0-9_.~-]*")


class Scope:
    """One origin, GET only, under the four allowed prefixes."""

    def __init__(self, origin: str) -> None:
        url = httpx2.URL(origin)
        if url.scheme not in ("http", "https") or not url.host:
            raise ValueError("origin must be an http or https URL")
        if url.userinfo or url.fragment or url.raw_path not in (b"", b"/"):
            raise ValueError("origin must be a scheme, host and optional port only")
        self.origin = url

    def refusal(self, method: str, path: str) -> str | None:
        """Why a request is not allowed, worded for the agent, or None if it is."""
        if method != "GET":
            return "only GET requests are allowed"
        if not path.startswith("/") or path.startswith("//"):
            return "give a path such as /api/part/, not a full URL"
        if "?" in path or "#" in path:
            return "put query parameters in the query, not in the path"
        if not path.startswith(ALLOWED_PREFIXES):
            return f"the path must start with one of {', '.join(ALLOWED_PREFIXES)}"
        if not _PATH.fullmatch(path) or {".", ".."} & set(path.split("/")):
            return "the path contains characters or segments that are not allowed"
        return None

    def allows_redirect(self, target: httpx2.URL) -> bool:
        here = (self.origin.scheme, self.origin.host, self.origin.port)
        path = target.raw_path.decode("ascii").partition("?")[0]
        return (
            (target.scheme, target.host, target.port) == here
            and not target.userinfo
            and self.refusal("GET", path) is None
        )
