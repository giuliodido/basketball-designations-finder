"""Transport policy: identification, retry, rate limiting and optional disk cache."""
from __future__ import annotations

import hashlib
import os
import tempfile
import threading
import time
from pathlib import Path
from typing import Callable
from urllib.parse import urljoin, urlsplit

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

USER_AGENT = os.environ.get(
    "DESIGNATIONS_USER_AGENT",
    "basketball-designations-finder/6.0 (+https://github.com/giuliodido/basketball-designations-finder; desktop client)",
)


MAX_RESPONSE_BYTES = 8_000_000
MAX_DOWNLOAD_SECONDS = 60.0


class UnsafeResponse(requests.RequestException):
    """Response that is too large, too slow or redirects off the source site."""


def guard_response(response: requests.Response, *args, **kwargs) -> requests.Response:
    """Response hook: bound body size and transfer time, pin redirects to HTTPS on the source."""
    if response.is_redirect:
        target = urlsplit(urljoin(response.url, response.headers["location"]))
        host = target.hostname or ""
        if target.scheme != "https" or not (host == "fip.it" or host.endswith(".fip.it")):
            response.close()
            raise UnsafeResponse("redirect outside the source site refused")
    # The socket timeout applies per read, so a trickling server needs an overall deadline.
    deadline = time.monotonic() + MAX_DOWNLOAD_SECONDS
    body = bytearray()
    for chunk in response.iter_content(65536):
        body += chunk
        if len(body) > MAX_RESPONSE_BYTES or time.monotonic() > deadline:
            response.close()
            raise UnsafeResponse("response exceeds the size or time limit")
    response._content = bytes(body)
    return response


class RateLimiter:
    """Enforces a minimum interval between consecutive requests, across threads."""

    def __init__(self, min_interval: float, clock: Callable[[], float] = time.monotonic,
                 sleep: Callable[[float], None] = time.sleep):
        self.min_interval = max(0.0, float(min_interval))
        self._clock = clock
        self._sleep = sleep
        self._next = 0.0
        self._lock = threading.Lock()

    def wait(self) -> None:
        """Block until the minimum interval has elapsed."""
        with self._lock:
            delay = self._next - self._clock()
            if delay > 0:
                self._sleep(delay)
            self._next = self._clock() + self.min_interval


class ResponseCache:
    """TTL cache of response bodies. File names are hashes, never derived from input text."""

    def __init__(self, directory: Path, ttl_seconds: float):
        self.directory = Path(directory)
        self.ttl_seconds = float(ttl_seconds)

    def _path(self, url: str) -> Path:
        return self.directory / (hashlib.sha256(url.encode("utf-8")).hexdigest() + ".html")

    def get(self, url: str) -> str | None:
        """Return a cached body that is still within its TTL."""
        path = self._path(url)
        try:
            if time.time() - path.stat().st_mtime > self.ttl_seconds:
                return None
            return path.read_text(encoding="utf-8")
        except OSError:
            return None

    def put(self, url: str, body: str) -> None:
        """Write a body atomically; disk errors are ignored."""
        try:
            self.directory.mkdir(parents=True, exist_ok=True)
            fd, name = tempfile.mkstemp(dir=self.directory, suffix=".tmp")
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(body)
            os.replace(name, self._path(url))
        except OSError:
            pass


def build_session(retries: int = 3, backoff_factor: float = 1.0) -> requests.Session:
    """Build a session that retries 429 and 5xx with backoff."""
    session = requests.Session()
    retry = Retry(
        total=retries,
        connect=retries,
        read=retries,
        backoff_factor=backoff_factor,
        status_forcelist=[429, 500, 502, 503, 504],
        allowed_methods=["GET"],
        respect_retry_after_header=True,
    )
    session.mount("https://", HTTPAdapter(max_retries=retry))
    session.hooks["response"].append(guard_response)
    session.headers.update({
        "User-Agent": USER_AGENT,
        "Accept": "text/html,application/xhtml+xml",
        "Accept-Language": "it-IT,it;q=0.9",
    })
    return session
