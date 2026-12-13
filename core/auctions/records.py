"""Canonical auction record and the adapter contracts that produce and locate it.

An ``AuctionRecord`` never carries personal data: adapters must drop names and ID numbers
of natural persons and keep only redacted notice text (see the adapter's extractor).
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any, Protocol, runtime_checkable

from sqlalchemy import Connection

from core.interfaces import GeocodeResult

VERIFY_WARNING = (
    "Datos extraídos automáticamente de un aviso de prensa. Verifique avalúo, base, fecha y "
    "situación jurídica contra el aviso original del juzgado y el certificado de tradición "
    "antes de cualquier decisión."
)


@dataclass
class AuctionRecord:
    """One auction notice, extracted and redacted (no personal data)."""

    dedup_key: str
    notice_code: str
    notice_url: str
    published_on: date
    is_real_estate: bool
    kind: str | None = None
    court: str | None = None
    radicado: str | None = None
    process_type: str | None = None
    auction_at: datetime | None = None
    modality: str | None = None
    link: str | None = None
    appraisal: int | None = None
    base_pct: float | None = None
    base_value: int | None = None
    base_value_valuation: str | None = None  # observed | estimated
    deposit_pct: float | None = None
    share_pct: float | None = None
    municipality: str | None = None
    address_raw: str | None = None
    address_norm: str | None = None
    identifiers: dict[str, Any] = field(default_factory=dict)
    details: dict[str, Any] = field(default_factory=dict)
    issues: list[str] = field(default_factory=list)
    notice_text_redacted: str = ""
    currency: str = "COP"

    @property
    def needs_review(self) -> bool:
        """True when a required field is missing or doubtful."""
        return bool(self.issues)


@dataclass
class LocatedRecord:
    """Geocoding outcome for one record."""

    result: GeocodeResult
    parcel_id: uuid.UUID | None = None


@runtime_checkable
class AuctionSource(Protocol):
    """Yields extracted auction records of one market."""

    source_id: str

    def collect(self, since: date) -> list[AuctionRecord]: ...


@runtime_checkable
class Locator(Protocol):
    """Places an auction record: registry number / cadastral code / address / area centroid."""

    def locate(self, conn: Connection, record: AuctionRecord) -> LocatedRecord: ...
