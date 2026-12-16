"""Auction notices the owner downloaded by hand (``data/avisos_manual/``).

The Oficina de Ejecucion Civil Municipal de Manizales publishes its notices on OneDrive,
whose robots.txt disallows bots, so ``rama_judicial`` only lists them (manual queue with
radicado, date and ``save_as`` name). The owner opens each link in a browser and saves the
PDF here, ideally as ``MMDD-<23-digit radicado>.pdf`` (the office's own naming). This source
reads every PDF in the folder with the same extractor and redaction as ``rama_judicial``;
``on_stored`` moves the files to ``procesados/`` only after the records were saved.
"""

from __future__ import annotations

import json
import logging
import re
import shutil
from dataclasses import dataclass, field, replace
from datetime import date, datetime
from pathlib import Path

from core.auctions.records import AuctionRecord
from core.extract.pdf import is_pdf, pdf_text
from core.schemas.canonical import Source

from .rama_judicial import (
    MANUAL_DIR,
    OECM_DESPACHO,
    IndexRow,
    Publication,
    Unreadable,
    is_notice,
    to_record,
)

logger = logging.getLogger(__name__)

_NAME = re.compile(r"^(\d{2})(\d{2})-(\d{23})$")
OECM_NAME = "OFICINA DE EJECUCION CIVIL MUNICIPAL DE MANIZALES"
QUEUE_GLOB = "unreadable_rj_pubproc_*.json"
ROOT = Path(__file__).resolve().parents[3]


def row_from_name(stem: str, queue: dict[str, IndexRow], today: date) -> IndexRow | None:
    """Index row (auction date + radicado) for a file named ``MMDD-<radicado>``.

    The year comes from the manual queue written by ``rama_judicial`` when the radicado is
    there; otherwise it is the first year that puts the date no earlier than 6 months ago.
    """
    m = _NAME.match(stem)
    if not m:
        return None
    month, day, rad = int(m[1]), int(m[2]), m[3]
    known = queue.get(rad)
    if known is not None and (known.auction_on.month, known.auction_on.day) == (month, day):
        return known
    for year in (today.year - 1, today.year, today.year + 1):
        try:
            d = date(year, month, day)
        except ValueError:
            return None
        if (d - today).days >= -183:
            return IndexRow(d, rad)
    return None


def load_queue(inbox: Path) -> tuple[dict[str, IndexRow], dict[str, str]]:
    """Radicado -> index row and radicado -> OneDrive link, from the latest manual queue."""
    files = sorted(inbox.glob(QUEUE_GLOB))
    rows: dict[str, IndexRow] = {}
    links: dict[str, str] = {}
    if not files:
        return rows, links
    for item in json.loads(files[-1].read_text(encoding="utf-8")):
        rad, on = item.get("radicado"), item.get("auction_on")
        if rad and on:
            rows[rad] = IndexRow(date.fromisoformat(on), rad)
            if "sharepoint" in (item.get("url") or ""):
                links[rad] = item["url"]
    return rows, links


@dataclass
class ManualNoticesSource:
    """``AuctionSource`` over PDFs dropped in ``data/avisos_manual/``."""

    folder: Path = ROOT / MANUAL_DIR
    inbox: Path = ROOT / "inbox" / "auctions"
    today: date = field(default_factory=date.today)
    unreadable: list[Unreadable] = field(default_factory=list)
    skipped_not_notice: int = 0
    _done: list[Path] = field(default_factory=list, init=False, repr=False)

    source_id = "rj_avisos_manual"
    enabled = True
    source = Source(
        id="rj_avisos_manual",
        name="Rama Judicial - avisos de remate descargados manualmente (OneDrive OECM)",
        kind="auction_notices",
        url="https://etbcsj-my.sharepoint.com/",
        access_method=(
            "owner downloads each notice in a browser into data/avisos_manual/; "
            "local PDF parsing only"
        ),
        terms_status=(
            "official public notices; no automated access to OneDrive (robots.txt "
            "disallows all, checked 2026-12-14); personal data dropped at parse time"
        ),
        risk="low",
        market="co_manizales",
    )

    def collect(self, since: date | None = None) -> list[AuctionRecord]:
        """Records of every PDF in the drop folder (``since`` is ignored: files are new)."""
        self.unreadable, self._done, self.skipped_not_notice = [], [], 0
        if not self.folder.exists():
            self.folder.mkdir(parents=True, exist_ok=True)
            return []
        queue, links = load_queue(self.inbox)
        records: list[AuctionRecord] = []
        for path in sorted(self.folder.glob("*.pdf")):
            content = path.read_bytes()
            if not is_pdf(content):
                self._unreadable(path, "not a PDF")
                continue
            pt = pdf_text(content)
            if pt.error or pt.is_scanned:
                self._unreadable(path, pt.error or "scanned PDF: needs OCR or manual reading")
                continue
            row = row_from_name(path.stem, queue, self.today)
            received = datetime.fromtimestamp(path.stat().st_mtime).date()
            pub = Publication(
                article_id="manual",
                title=path.name,
                published_on=received,
                despacho_code=OECM_DESPACHO,
                despacho=OECM_NAME,
                municipality="MANIZALES",
            )
            link = links.get(row.radicado) if row else None
            rec = to_record(pt.text, pub, path.name, link or path.name, index_row=row)
            rec = replace(rec, notice_url=link or f"{MANUAL_DIR}/{path.name}")
            if row is None:
                rec.issues.append("manual_file_not_named_MMDD-radicado")
            self._done.append(path)
            if is_notice(pt.text, rec):
                records.append(rec)
            else:
                self.skipped_not_notice += 1
        logger.info(
            "manual notices records=%s unreadable=%s skipped_not_notice=%s",
            len(records),
            len(self.unreadable),
            self.skipped_not_notice,
        )
        return records

    def _unreadable(self, path: Path, reason: str) -> None:
        self.unreadable.append(Unreadable("manual", path.name, str(path), reason))

    def on_stored(self) -> list[Path]:
        """Move the files read by the last ``collect`` to ``procesados/`` (after storage)."""
        dest = self.folder / "procesados"
        dest.mkdir(parents=True, exist_ok=True)
        moved = []
        for path in self._done:
            target = dest / path.name
            if target.exists():
                target = dest / f"{path.stem}_{datetime.now():%Y%m%d%H%M%S}{path.suffix}"
            shutil.move(str(path), target)
            moved.append(target)
        self._done = []
        return moved
