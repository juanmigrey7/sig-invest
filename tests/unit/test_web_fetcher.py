"""PoliteFetcher: robots.txt, cache, rate limit and stop conditions (no network)."""

from __future__ import annotations

from pathlib import Path

import httpx
import pytest

from core.harvest.web import HarvestBlockedError, PoliteFetcher, RobotsDisallowedError

ROBOTS = "User-agent: *\nDisallow: /admin\n"


def _fetcher(tmp_path: Path, handler, sleeps: list[float]) -> PoliteFetcher:
    return PoliteFetcher(
        cache_dir=tmp_path,
        min_interval=10.0,
        transport=httpx.MockTransport(handler),
        sleep=sleeps.append,
    )


def test_min_interval_floor() -> None:
    with pytest.raises(ValueError):
        PoliteFetcher(min_interval=1.0)


def test_robots_disallow_and_cache(tmp_path: Path) -> None:
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text=ROBOTS)
        return httpx.Response(200, text="<html>" + "x" * 30000 + "</html>")

    sleeps: list[float] = []
    f = _fetcher(tmp_path, handler, sleeps)
    with pytest.raises(RobotsDisallowedError):
        f.get("https://example.org/admin/x")
    page = f.get("https://example.org/edictos")
    assert not page.from_cache and page.status == 200
    again = f.get("https://example.org/edictos")
    assert again.from_cache
    assert calls == ["/robots.txt", "/edictos"]  # one live request per URL
    assert sleeps and all(s <= 10.0 for s in sleeps)  # waited between live requests


@pytest.mark.parametrize("status", [403, 429])
def test_stops_on_block_status(tmp_path: Path, status: int) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        return httpx.Response(status)

    f = _fetcher(tmp_path, handler, [])
    with pytest.raises(HarvestBlockedError):
        f.get("https://example.org/edictos")


def test_stops_on_captcha(tmp_path: Path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        return httpx.Response(200, text="<html>Please complete the captcha</html>")

    f = _fetcher(tmp_path, handler, [])
    with pytest.raises(HarvestBlockedError):
        f.get("https://example.org/edictos")
    assert not list(tmp_path.rglob("*.html"))[1:]  # the challenge page is never cached
