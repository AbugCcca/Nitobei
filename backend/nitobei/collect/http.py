"""Polite HTTP shared by every source.

Each host gets one rate limiter, shared by every client in the process. A limiter
admits one request at a time and spaces requests from the *end* of the previous
one, so a slow response never lets the next request start early. arXiv's terms
ask for at most one request every 3 seconds over a single connection:
https://info.arxiv.org/help/api/tou.html
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any

import httpx

from nitobei import __version__

USER_AGENT = f"Nitobei/{__version__} (+https://github.com/AbugCcca/Nitobei)"
DEFAULT_INTERVAL = 1.0
HOST_INTERVALS = {"export.arxiv.org": 3.0}
RETRY_STATUSES = frozenset({429, 500, 502, 503, 504})

Clock = Callable[[], float]
Sleep = Callable[[float], None]


class RateLimiter:
    """Admit one request at a time, at least `interval` seconds after the last one ended."""

    def __init__(self, interval: float, clock: Clock = time.monotonic, sleep: Sleep = time.sleep):
        if interval < 0:
            raise ValueError("interval must not be negative")
        self.interval = interval
        self._clock = clock
        self._sleep = sleep
        self._lock = threading.Lock()
        self._ready_at: float | None = None

    @contextmanager
    def slot(self) -> Iterator[None]:
        # Holding the lock for the whole request keeps one request in flight per host.
        with self._lock:
            if self._ready_at is not None:
                delay = self._ready_at - self._clock()
                if delay > 0:
                    self._sleep(delay)
            try:
                yield
            finally:
                self._ready_at = self._clock() + self.interval


_limiters: dict[str, RateLimiter] = {}
_limiters_lock = threading.Lock()


def limiter_for(host: str) -> RateLimiter:
    """The process-wide limiter for `host`, created on first use."""
    with _limiters_lock:
        limiter = _limiters.get(host)
        if limiter is None:
            limiter = RateLimiter(HOST_INTERVALS.get(host, DEFAULT_INTERVAL))
            _limiters[host] = limiter
        return limiter


class FetchError(Exception):
    """A request that still failed after retries."""


class PoliteClient:
    """httpx client that waits for the host's limiter and retries transient failures.

    Retries cover connection errors, timeouts, 429 and 5xx responses. Each retry
    waits for the limiter again, plus a growing back-off.
    """

    def __init__(
        self,
        client: httpx.Client | None = None,
        *,
        retries: int = 3,
        backoff: float = 5.0,
        limiter_lookup: Callable[[str], RateLimiter] = limiter_for,
        sleep: Sleep = time.sleep,
    ):
        self._client = client or httpx.Client(
            headers={"User-Agent": USER_AGENT},
            timeout=httpx.Timeout(30.0, connect=10.0),
            limits=httpx.Limits(max_connections=1, max_keepalive_connections=1),
            follow_redirects=True,
        )
        self._retries = retries
        self._backoff = backoff
        self._limiter_lookup = limiter_lookup
        self._sleep = sleep

    def get(self, url: str, **kwargs: Any) -> httpx.Response:
        """GET `url`; returns any final response, including 4xx, for the caller to judge."""
        host = httpx.URL(url).host
        last_problem = ""
        for attempt in range(self._retries + 1):
            if attempt:
                self._sleep(self._backoff * attempt)
            try:
                with self._limiter_lookup(host).slot():
                    response = self._client.get(url, **kwargs)
            except httpx.TransportError as error:
                last_problem = type(error).__name__
                continue
            if response.status_code not in RETRY_STATUSES:
                return response
            last_problem = f"HTTP {response.status_code}"
        raise FetchError(f"{host}: {last_problem} after {self._retries + 1} attempts")

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> PoliteClient:
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()
