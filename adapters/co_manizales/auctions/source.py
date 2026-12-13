"""La Patria auction notices -> canonical ``AuctionRecord`` (extracted and redacted)."""

from __future__ import annotations

import logging
from datetime import date

from core.auctions.records import AuctionRecord

from .extract import ExtractedNotice, extract, redact
from .la_patria import LaPatriaEdictos, RawNotice

logger = logging.getLogger(__name__)


def dedup_key(n: ExtractedNotice, raw: RawNotice) -> str:
    """Stable identity of an auctioned property across notices.

    radicado + first registry number when the radicado is known (same process, same
    property); otherwise municipality + registry number / address / appraisal; as a last
    resort the notice itself (publication date + code + position).
    """
    mat = sorted(n.matriculas)[0] if n.matriculas else None
    if n.radicado:
        return f"rad:{n.radicado}|{mat or n.address_norm or n.cadastral_code or '-'}"
    place = mat or n.cadastral_code or n.address_norm
    if place:
        return f"loc:{n.municipality or '-'}|{place}"
    return f"notice:{raw.issue.published_on}|{raw.code}|{raw.position}"


def to_record(raw: RawNotice, n: ExtractedNotice) -> AuctionRecord:
    """Build the canonical record (no personal data: entities only, redacted text)."""
    identifiers: dict[str, object] = {}
    if n.radicado:
        identifiers["radicado"] = n.radicado
    if n.matriculas:
        identifiers["matriculas"] = n.matriculas
    if n.cadastral_code:
        identifiers["cadastral_code"] = n.cadastral_code
    details = {
        k: v
        for k, v in {
            "court_municipality": n.court_municipality,
            "vereda": n.vereda,
            "secuestre_entity": n.secuestre_entity,
            "plaintiff_entity": n.plaintiff_entity,
            "assets": n.assets or None,
            "issue_page_id": raw.issue.page_id,
            "position_in_issue": raw.position,
            "extractor": "co_manizales.auctions.extract (rule-based v1)",
        }.items()
        if v is not None
    }
    return AuctionRecord(
        dedup_key=dedup_key(n, raw),
        notice_code=raw.code,
        notice_url=raw.issue.url,
        published_on=raw.issue.published_on or date.today(),
        is_real_estate=n.is_real_estate,
        kind=n.property_kind,
        court=n.court,
        radicado=n.radicado,
        process_type=n.process_type,
        auction_at=n.auction_at,
        modality=n.modality,
        link=n.link,
        appraisal=n.appraisal,
        base_pct=n.base_pct,
        base_value=n.base_value,
        base_value_valuation=n.base_value_valuation,
        deposit_pct=n.deposit_pct,
        share_pct=n.share_pct,
        municipality=n.municipality,
        address_raw=n.address_raw,
        address_norm=n.address_norm,
        identifiers=identifiers,
        details=details,
        issues=list(n.issues),
        notice_text_redacted=redact(raw.text),
    )


class LaPatriaAuctionSource:
    """``AuctionSource`` over La Patria's Sunday legal-notice pages."""

    source_id = LaPatriaEdictos.source_id
    enabled = True

    def __init__(self, edictos: LaPatriaEdictos | None = None, index_pages: int = 2) -> None:
        self.edictos = edictos or LaPatriaEdictos()
        self.index_pages = index_pages
        self.source = self.edictos.source

    def raw_notices(self, since: date, *, refresh_index: bool = True) -> list[RawNotice]:
        """Auction notices of every Sunday issue published since ``since`` (sequential)."""
        out: list[RawNotice] = []
        for issue in self.edictos.sunday_issues(since, self.index_pages, refresh=refresh_index):
            page = self.edictos.fetch_issue(issue)
            notices = self.edictos.segment(issue, page.text)
            logger.info(
                "issue %s (%s): %d auction notices", issue.page_id, issue.published_on, len(notices)
            )
            out.extend(notices)
        return out

    def collect(self, since: date, *, refresh_index: bool = True) -> list[AuctionRecord]:
        """Extracted, redacted records of the auction notices since ``since``."""
        return [
            to_record(raw, extract(raw.text, raw.issue.published_on))
            for raw in self.raw_notices(since, refresh_index=refresh_index)
        ]
