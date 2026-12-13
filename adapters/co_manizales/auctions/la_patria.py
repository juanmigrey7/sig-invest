"""La Patria (Manizales newspaper) legal notices: judicial auction notices ("remates").

Route (verified 2026-12-13): the index https://www.lapatria.com/edictos lists one page per
publication day (``/edictos/informacion-legal-{id}``); courts publish auction notices mostly
on Sundays, under the heading REMATES. robots.txt allows these paths. Each notice ends with
a publication code such as ``13-XII-26-H133914``.

Politeness: one request every >= 10 s (``PoliteFetcher``), robots.txt respected, every page
cached under ``data/raw/web/`` (gitignored), stop on 403/429/captcha.
"""

from __future__ import annotations

import html
import re
import unicodedata
from dataclasses import dataclass
from datetime import UTC, date, datetime

from core.harvest.web import PoliteFetcher, WebPage
from core.schemas.canonical import Source

BASE = "https://www.lapatria.com"
INDEX = f"{BASE}/edictos"
MONTHS = {
    "ENERO": 1,
    "FEBRERO": 2,
    "MARZO": 3,
    "ABRIL": 4,
    "MAYO": 5,
    "JUNIO": 6,
    "JULIO": 7,
    "AGOSTO": 8,
    "SEPTIEMBRE": 9,
    "SETIEMBRE": 9,
    "OCTUBRE": 10,
    "NOVIEMBRE": 11,
    "DICIEMBRE": 12,
}
_ITEM = re.compile(
    r'href="/edictos/informacion-legal-(\d+)"[^>]*lp-edictos-item__title[^>]*>([^<]*)'
)
_CODE = re.compile(r"\b(\d{1,2}-[IVXL]{1,4}-\d{2}-[A-Z]{1,2}\d{4,})\b")
_AUCTION = re.compile(
    r"(CARTEL|AVISO|LISTADO|EDICTO)\s+(DE\s+)?REMATE|DILIGENCIA\s+DE\s+REMATE|"
    r"AUDIENCIA\s+DE\s+REMATE|SUBASTA\s+P[UÚ]BLICA",
    re.I,
)


def _ascii_upper(text: str) -> str:
    text = unicodedata.normalize("NFKD", text)
    return "".join(c for c in text if not unicodedata.combining(c)).upper()


def parse_title_date(title: str) -> date | None:
    """Date of an index title ('EDICTOS 13 DE DICIEMBRE DE 2026', 'Edictos julio 31 2026')."""
    t = _ascii_upper(title)
    months = "|".join(MONTHS)
    m = re.search(rf"(\d{{1,2}})\s*DE\s*({months})\s*DE\s*(\d{{4}})", t)
    if m:
        return date(int(m[3]), MONTHS[m[2]], int(m[1]))
    m = re.search(rf"({months})\s+(\d{{1,2}})\s*(?:DE\s*)?(\d{{4}})", t)
    if m:
        return date(int(m[3]), MONTHS[m[1]], int(m[2]))
    return None


@dataclass(frozen=True)
class Issue:
    """One publication day of legal notices."""

    page_id: str
    title: str
    published_on: date | None

    @property
    def url(self) -> str:
        """Public URL of the issue page."""
        return f"{BASE}/edictos/informacion-legal-{self.page_id}"


@dataclass(frozen=True)
class RawNotice:
    """One notice cut from an issue page (raw text, still with personal data: never persist)."""

    code: str
    text: str
    issue: Issue
    position: int


def page_text(html_text: str) -> str:
    """Visible text of an issue page, one block per line."""
    t = re.sub(r"<script.*?</script>|<style.*?</style>", " ", html_text, flags=re.S | re.I)
    t = html.unescape(re.sub(r"<[^>]+>", "\n", t))
    lines = [re.sub(r"[ \t\xa0]+", " ", line).strip() for line in t.split("\n")]
    return "\n".join(line for line in lines if line)


class LaPatriaEdictos:
    """Auction source over La Patria's legal-notice pages."""

    source_id = "lp_edictos"
    source = Source(
        id=source_id,
        name="La Patria - edictos (remates judiciales)",
        kind="auction_notices",
        url=INDEX,
        access_method="html (robots-checked, >= 10 s between requests, cached)",
        terms_status=(
            "robots.txt allows /edictos (checked 2026-12-13); footer reserves reproduction "
            "rights: only facts are extracted, pages cached privately, never republished"
        ),
        risk="medium",
        market="co_manizales",
    )

    def __init__(self, fetcher: PoliteFetcher | None = None) -> None:
        self.fetcher = fetcher or PoliteFetcher(min_interval=10.0)

    # -- discovery -----------------------------------------------------------------------
    def list_issues(self, pages: int = 2, *, refresh: bool = False) -> list[Issue]:
        """Issues listed on the first ``pages`` index pages (newest first)."""
        out: list[Issue] = []
        for n in range(pages):
            url = INDEX if n == 0 else f"{INDEX}?page={n}"
            page = self.fetcher.get(url, use_cache=not refresh)
            for pid, title in _ITEM.findall(page.text):
                title = html.unescape(title).strip()
                out.append(Issue(pid, title, parse_title_date(title)))
        return out

    def sunday_issues(self, since: date, pages: int = 2, *, refresh: bool = False) -> list[Issue]:
        """Sunday issues published on or after ``since``."""
        return [
            i
            for i in self.list_issues(pages, refresh=refresh)
            if i.published_on and i.published_on >= since and i.published_on.weekday() == 6
        ]

    def fetch_issue(self, issue: Issue) -> WebPage:
        """Issue page (cached after the first fetch)."""
        return self.fetcher.get(issue.url)

    # -- segmentation --------------------------------------------------------------------
    @staticmethod
    def segment(issue: Issue, html_text: str) -> list[RawNotice]:
        """Auction notices of one issue page: text between publication codes."""
        text = page_text(html_text)
        end = text.find("Ver todos los edictos")
        if end > 0:
            text = text[:end]
        start = text.find("\nEMPLAZAMIENTOS\n")
        if start < 0:
            start = text.find(issue.title) if issue.title in text else 0
        text = text[start:]
        parts = _CODE.split(text)
        notices: list[RawNotice] = []
        for k in range(0, len(parts) - 1, 2):
            body = re.sub(r"\s+", " ", parts[k]).strip()
            if body.upper().startswith("REMATES "):
                body = body[8:]
            if _AUCTION.search(body):
                notices.append(RawNotice(parts[k + 1], body, issue, len(notices)))
        return notices

    def retrieved_now(self) -> datetime:
        """Timestamp for records built now."""
        return datetime.now(UTC)
