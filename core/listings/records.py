"""Canonical listing record and the adapter contract that produces it.

A ``ListingRecord`` carries only property facts: never photos, free-text descriptions or the
name/phone of a private seller. The advertiser is kept only when it is a company.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Any, Protocol, runtime_checkable

from core.schemas.canonical import Source

ASKING_LABEL = "Precio pedido, no precio de venta"


@dataclass
class ListingRecord:
    """One listing as seen on one day."""

    portal: str
    listing_id: str | None
    url: str | None
    seen_on: date
    kind: str
    price: int | None
    currency: str = "COP"
    operation: str = "sale"
    admin_fee: int | None = None
    area_built_m2: float | None = None
    area_land_m2: float | None = None
    rooms: int | None = None
    baths: int | None = None
    parking: int | None = None
    estrato: int | None = None
    barrio: str | None = None
    municipality: str | None = None
    address_raw: str | None = None
    address_norm: str | None = None
    lat: float | None = None
    lon: float | None = None
    advertiser_company: str | None = None
    available: bool = True
    identifiers: dict[str, Any] = field(default_factory=dict)
    issues: list[str] = field(default_factory=list)

    @property
    def dedup_key(self) -> str:
        """Stable key within the source: portal + listing id, else the URL."""
        return f"{self.portal}:{self.listing_id or self.url}"

    @property
    def area_m2(self) -> float | None:
        """Area used for price per m2: built area, else land area."""
        return self.area_built_m2 or self.area_land_m2


@runtime_checkable
class ListingSource(Protocol):
    """A market adapter's provider of listings."""

    source: Source

    def collect(self) -> list[ListingRecord]:
        """Listings currently known to this source."""
        ...
