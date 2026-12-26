"""Small standard-library Messenger v1 client; no token in URLs or redirects."""
import json
import os
from getpass import getpass
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener


class ApiError(RuntimeError):
    def __init__(self, status: int):
        super().__init__(f"Messenger returned HTTP {status}")
        self.status = status


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        # Do not silently send a bearer credential to a redirect destination.
        return None


def api_base(value: str) -> str:
    url = urlsplit(value.strip())
    if not url.hostname or url.username or url.password or url.query or url.fragment:
        raise ValueError("Use the plain Messenger origin, without credentials or query parameters")
    if url.scheme != "https" and not (
        url.scheme == "http" and url.hostname in ("localhost", "127.0.0.1", "::1")
    ):
        raise ValueError("Use HTTPS, except for a local loopback test installation")
    if url.path.rstrip("/") not in ("", "/api/v1"):
        raise ValueError("Use the Messenger origin or its /api/v1 base")
    return value.strip().rstrip("/") if url.path.rstrip("/") == "/api/v1" else value.strip().rstrip("/") + "/api/v1"


class ApiClient:
    def __init__(self, url: str, token: str | None = None):
        self.base = api_base(url)
        self.token = token
        self.opener = build_opener(NoRedirect)

    def request(self, path: str, method: str = "GET", data: dict | None = None):
        if not path.startswith("/") or path.startswith("//") or "://" in path:
            raise ValueError("Use a relative API path")
        headers = {"Accept":"application/json"}
        if self.token:
            headers["Authorization"] = "Bearer " + self.token
        payload = None
        if data is not None:
            payload = json.dumps(data).encode("utf-8")
            headers["Content-Type"] = "application/json"
        request = Request(self.base + path, data=payload, headers=headers, method=method)
        try:
            with self.opener.open(request,timeout=15) as response:
                raw = response.read(4*1024*1024+1)
        except HTTPError as error:
            error.close()
            raise ApiError(error.code) from None
        if len(raw) > 4*1024*1024:
            raise RuntimeError("The response is unexpectedly large")
        return json.loads(raw) if raw else None


def server_url() -> str:
    return os.environ.get("MESSENGER_URL","http://127.0.0.1:8080")


def secret(variable: str, prompt: str) -> str:
    value = os.environ.get(variable) or getpass(prompt)
    if not value:
        raise ValueError("A credential is required")
    return value
