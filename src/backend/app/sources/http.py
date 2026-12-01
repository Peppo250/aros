"""Shared HTTP helpers for data sources: timeouts, retries with backoff, polite throttling."""
from __future__ import annotations

import logging
import threading
import time

import httpx

from app.core.config import get_settings

log = logging.getLogger("aros.sources")

USER_AGENT = "AROS-research-agent/1.0 (+https://github.com/Peppo250/aros)"
RETRY_STATUS = {429, 500, 502, 503, 504}


class SourceError(RuntimeError):
    pass


class Throttle:
    """Minimum spacing between calls to one host (e.g. arXiv asks for >= 3 s)."""

    def __init__(self, min_interval_s: float):
        self.min_interval_s = min_interval_s
        self._lock = threading.Lock()
        self._last = 0.0

    def wait(self) -> None:
        with self._lock:
            delay = self._last + self.min_interval_s - time.monotonic()
            if delay > 0:
                time.sleep(delay)
            self._last = time.monotonic()


ARXIV_THROTTLE = Throttle(3.0)


def with_api_keys(url: str, params: dict | None) -> dict | None:
    """Attach optional per-service API keys. OpenAlex's keyless access shares one small daily
    budget per IP; a free key (OPENALEX_API_KEY) gets its own."""
    import os
    key = os.getenv("OPENALEX_API_KEY")
    if key and "api.openalex.org" in url:
        return {**(params or {}), "api_key": key}
    return params


def request(method: str, url: str, *, params=None, json=None, headers=None,
            retries: int = 2, timeout: float | None = None, throttle: Throttle | None = None,
            ok_status: tuple = (200,)) -> httpx.Response:
    timeout = timeout or get_settings().http_timeout_s
    hdrs = {"User-Agent": USER_AGENT, **(headers or {})}
    params = with_api_keys(url, params)
    last: Exception | None = None
    for attempt in range(retries + 1):
        if throttle:
            throttle.wait()
        try:
            resp = httpx.request(method, url, params=params, json=json, headers=hdrs,
                                 timeout=timeout, follow_redirects=True)
            if resp.status_code in ok_status:
                return resp
            if resp.status_code in RETRY_STATUS and attempt < retries:
                wait = float(resp.headers.get("Retry-After", 0) or 0) or 2 ** attempt * 1.5
                time.sleep(min(wait, 20))
                continue
            raise SourceError(f"{url} -> HTTP {resp.status_code}: {resp.text[:200]}")
        except httpx.HTTPError as e:
            last = e
            if attempt < retries:
                time.sleep(2 ** attempt)
                continue
    raise SourceError(f"{url} failed after {retries + 1} attempts: {last}")


def get_json(url: str, **kw):
    return request("GET", url, **kw).json()
