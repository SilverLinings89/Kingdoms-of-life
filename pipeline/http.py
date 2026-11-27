"""Small HTTP layer: a descriptive User-Agent, a disk cache, pacing, and retries.

Every stage talks to the network through `Http`, so tests can swap in a fake
transport and reruns read from the cache instead of hitting the APIs again.
"""

from __future__ import annotations

import hashlib
import json
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Protocol


class HttpError(RuntimeError):
    pass


@dataclass
class Response:
    status: int
    body: bytes
    headers: dict[str, str]

    def json(self) -> Any:
        return json.loads(self.body.decode("utf-8"))


class Transport(Protocol):
    def __call__(self, method: str, url: str, headers: dict[str, str], body: bytes | None,
                 timeout: float) -> Response: ...


def urllib_transport(method: str, url: str, headers: dict[str, str], body: bytes | None,
                     timeout: float) -> Response:
    req = urllib.request.Request(url, data=body, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return Response(resp.status, resp.read(), {k.lower(): v for k, v in resp.headers.items()})
    except urllib.error.HTTPError as err:
        return Response(err.code, err.read() or b"", {k.lower(): v for k, v in err.headers.items()})


class Http:
    def __init__(self, user_agent: str, cache_dir: Path | None, *, transport: Transport = urllib_transport,
                 min_interval: float = 0.25, retries: int = 4, refresh: bool = False,
                 sleep: Callable[[float], None] = time.sleep):
        self.user_agent = user_agent
        self.cache_dir = cache_dir
        self.transport = transport
        self.min_interval = min_interval
        self.retries = retries
        self.refresh = refresh
        self.sleep = sleep
        self._last_call: dict[str, float] = {}

    def get_json(self, url: str, params: dict[str, Any] | None = None, *, cache: bool = True) -> Any:
        if params:
            url = url + ("&" if "?" in url else "?") + urllib.parse.urlencode(params, doseq=True)
        return self._request("GET", url, None, {"Accept": "application/json"}, cache).json()

    def post_form_json(self, url: str, form: dict[str, str], *, accept: str = "application/json",
                       cache: bool = True) -> Any:
        body = urllib.parse.urlencode(form).encode("utf-8")
        headers = {"Accept": accept, "Content-Type": "application/x-www-form-urlencoded"}
        return self._request("POST", url, body, headers, cache).json()

    def post_json(self, url: str, payload: Any, *, headers: dict[str, str] | None = None,
                  cache: bool = False, timeout: float = 60) -> Any:
        body = json.dumps(payload).encode("utf-8")
        h = {"Accept": "application/json", "Content-Type": "application/json", **(headers or {})}
        return self._request("POST", url, body, h, cache, timeout=timeout).json()

    def _cache_path(self, method: str, url: str, body: bytes | None) -> Path | None:
        if self.cache_dir is None:
            return None
        digest = hashlib.sha256(method.encode() + b"\n" + url.encode() + b"\n" + (body or b"")).hexdigest()
        return self.cache_dir / digest[:2] / f"{digest}.json"

    def _request(self, method: str, url: str, body: bytes | None, headers: dict[str, str],
                 cache: bool, timeout: float = 60) -> Response:
        path = self._cache_path(method, url, body) if cache else None
        if path and path.exists() and not self.refresh:
            stored = json.loads(path.read_text("utf-8"))
            return Response(200, stored["body"].encode("utf-8"), {})

        headers = {"User-Agent": self.user_agent, **headers}
        host = urllib.parse.urlsplit(url).netloc
        delay = 2.0
        for attempt in range(self.retries + 1):
            wait = self.min_interval - (time.monotonic() - self._last_call.get(host, 0.0))
            if wait > 0:
                self.sleep(wait)
            self._last_call[host] = time.monotonic()
            try:
                resp = self.transport(method, url, headers, body, timeout)
            except (urllib.error.URLError, TimeoutError, ConnectionError) as err:
                if attempt == self.retries:
                    raise HttpError(f"{method} {url} failed: {err}") from err
                self.sleep(delay)
                delay *= 2
                continue
            if resp.status == 429 or resp.status >= 500:
                if attempt == self.retries:
                    raise HttpError(f"{method} {url} returned {resp.status} after {attempt + 1} tries")
                retry_after = resp.headers.get("retry-after", "")
                self.sleep(float(retry_after) if retry_after.isdigit() else delay)
                delay *= 2
                continue
            if resp.status >= 400:
                snippet = resp.body[:300].decode("utf-8", "replace")
                raise HttpError(f"{method} {url} returned {resp.status}: {snippet}")
            if path:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(json.dumps({"url": url, "body": resp.body.decode("utf-8")}), "utf-8")
            return resp
        raise HttpError(f"{method} {url} failed")  # unreachable
