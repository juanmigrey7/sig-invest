"""Polite HTML fetcher for public web pages (news sites, notice boards).

Rules enforced here, for every source that uses it:
- ``robots.txt`` is read first and respected (a disallowed URL raises ``RobotsDisallowedError``);
- at least ``min_interval`` seconds between live requests (never below 5 s);
- honest User-Agent; every response cached on disk (``data/raw/web/<host>/``), so re-runs and
  parser changes cost no requests;
- 403/429 or a captcha/challenge page stop the run (``HarvestBlockedError``); no evasion.
"""

from __future__ import annotations

import hashlib
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit
from urllib.robotparser import RobotFileParser

import httpx

from core.harvest.arcgis import DEFAULT_USER_AGENT, HarvestBlockedError, HarvestError, ssl_context

logger = logging.getLogger(__name__)

CHALLENGE_MARKERS = ("captcha", "cf-challenge", "challenge-platform", "are you a robot")


class RobotsDisallowedError(HarvestError):
    """robots.txt does not allow this URL for our user agent."""


@dataclass
class WebPage:
    """A fetched page."""

    url: str
    status: int
    text: str
    cache_path: Path
    from_cache: bool
    sha256: str


def _robots_lines(text: str) -> list[str]:
    """robots.txt lines without blank ones.

    A blank line ends a record in ``RobotFileParser``, so a stray one between
    ``User-agent`` and ``Disallow`` (e.g. a cache written with doubled line breaks)
    would silently drop the rules and allow everything. Dropping blank lines is safe:
    a ``User-agent`` line after rules still starts a new record.
    """
    return [line for line in text.splitlines() if line.strip()]


@dataclass
class WebFile:
    """A fetched binary file (PDF, image...)."""

    url: str
    content: bytes
    content_type: str
    cache_path: Path
    from_cache: bool
    sha256: str


@dataclass
class PoliteFetcher:
    """Sequential, cached, robots-aware GET client for one or more hosts."""

    cache_dir: Path = Path("data/raw/web")
    min_interval: float = 10.0
    timeout: float = 60.0
    max_retries: int = 2
    user_agent: str = DEFAULT_USER_AGENT
    transport: httpx.BaseTransport | None = None
    sleep: Callable[[float], None] = time.sleep
    _last: float = field(default=0.0, init=False, repr=False)
    _robots: dict[str, RobotFileParser] = field(default_factory=dict, init=False, repr=False)
    _client: httpx.Client | None = field(default=None, init=False, repr=False)

    def __post_init__(self) -> None:
        if self.min_interval < 5.0:
            raise ValueError("min_interval below 5 s is not allowed for web pages")

    def _http(self) -> httpx.Client:
        if self._client is None:
            kwargs: dict[str, Any] = {
                "timeout": self.timeout,
                "headers": {"User-Agent": self.user_agent, "Accept-Language": "es-CO,es"},
                "follow_redirects": True,
            }
            if self.transport is not None:
                kwargs["transport"] = self.transport
            else:
                kwargs["verify"] = ssl_context()
            self._client = httpx.Client(**kwargs)
        return self._client

    def _cache_path(self, url: str) -> Path:
        host = urlsplit(url).netloc.replace(":", "_")
        return self.cache_dir / host / f"{hashlib.sha256(url.encode()).hexdigest()[:40]}.html"

    def _throttle(self) -> None:
        wait = self.min_interval - (time.monotonic() - self._last)
        if wait > 0:
            self.sleep(wait)
        self._last = time.monotonic()

    def _live_get(self, url: str) -> httpx.Response:
        for attempt in range(self.max_retries + 1):
            self._throttle()
            try:
                resp = self._http().get(url)
            except httpx.TransportError as exc:
                if attempt == self.max_retries:
                    raise HarvestError(f"network error for {url}: {exc}") from exc
                logger.warning("network error, retrying url=%s err=%s", url, exc)
                continue
            if resp.status_code in (403, 429):
                raise HarvestBlockedError(f"{resp.status_code} from {url}: stopping")
            if resp.status_code >= 500 and attempt < self.max_retries:
                logger.warning("server error %s, retrying url=%s", resp.status_code, url)
                continue
            return resp
        raise HarvestError(f"unreachable: {url}")  # pragma: no cover

    def robots(self, url: str) -> RobotFileParser:
        """Parsed robots.txt of the URL's host (fetched once, cached on disk)."""
        parts = urlsplit(url)
        root = f"{parts.scheme}://{parts.netloc}"
        if root not in self._robots:
            page = self.get(f"{root}/robots.txt", check_robots=False, allow_404=True)
            rp = RobotFileParser()
            rp.parse(_robots_lines(page.text) if page.status == 200 else [])
            self._robots[root] = rp
        return self._robots[root]

    def allowed(self, url: str) -> bool:
        """True when robots.txt allows ``url`` for our user agent."""
        return self.robots(url).can_fetch(self.user_agent, url)

    def get(
        self,
        url: str,
        *,
        use_cache: bool = True,
        check_robots: bool = True,
        allow_404: bool = False,
    ) -> WebPage:
        """Fetch ``url`` (from cache when possible)."""
        path = self._cache_path(url)
        if use_cache and path.exists():
            body = path.read_bytes().decode("utf-8")  # byte-exact, no newline translation
            status = 404 if body.startswith("<!--sig-404-->") else 200
            return WebPage(url, status, body, path, True, hashlib.sha256(body.encode()).hexdigest())
        if check_robots and not self.allowed(url):
            raise RobotsDisallowedError(f"robots.txt disallows {url}")
        resp = self._live_get(url)
        if resp.status_code == 404 and allow_404:
            body = "<!--sig-404-->"
        elif resp.status_code != 200:
            raise HarvestError(f"HTTP {resp.status_code} for {url}")
        else:
            body = resp.text
            low = body[:20000].lower()
            if any(m in low for m in CHALLENGE_MARKERS) and len(body) < 20000:
                raise HarvestBlockedError(f"challenge/captcha page at {url}: stopping")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(body.encode("utf-8"))  # write_text turns \r\n into \r\r\n on Windows
        status = 404 if body.startswith("<!--sig-404-->") else 200
        logger.info("fetched url=%s status=%s bytes=%s", url, status, len(body))
        return WebPage(url, status, body, path, False, hashlib.sha256(body.encode()).hexdigest())

    def get_bytes(self, url: str, *, use_cache: bool = True, check_robots: bool = True) -> WebFile:
        """Fetch a binary file (cached as ``.bin`` next to the HTML cache).

        Same rules as ``get``: robots.txt, rate limit, stop on 403/429 or a challenge page.
        """
        base = self._cache_path(url).with_suffix("")
        path, meta = base.with_suffix(".bin"), base.with_suffix(".type")
        if use_cache and path.exists():
            body = path.read_bytes()
            ctype = meta.read_text(encoding="utf-8") if meta.exists() else ""
            return WebFile(url, body, ctype, path, True, hashlib.sha256(body).hexdigest())
        if check_robots and not self.allowed(url):
            raise RobotsDisallowedError(f"robots.txt disallows {url}")
        resp = self._live_get(url)
        if resp.status_code != 200:
            raise HarvestError(f"HTTP {resp.status_code} for {url}")
        ctype = resp.headers.get("content-type", "")
        body = resp.content
        if "html" in ctype.lower():
            low = body[:20000].decode("utf-8", "replace").lower()
            if any(m in low for m in CHALLENGE_MARKERS) and len(body) < 20000:
                raise HarvestBlockedError(f"challenge/captcha page at {url}: stopping")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(body)
        meta.write_text(ctype, encoding="utf-8")
        logger.info("fetched file url=%s type=%s bytes=%s", url, ctype, len(body))
        return WebFile(url, body, ctype, path, False, hashlib.sha256(body).hexdigest())

    def close(self) -> None:
        """Close the HTTP client."""
        if self._client is not None:
            self._client.close()
            self._client = None
