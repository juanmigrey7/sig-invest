"""Adapter interfaces implemented by each market (see docs/ARCHITECTURE.md §1.2).

They are structural ``Protocol``s: an adapter class satisfies one by having the
right attributes and methods, without inheriting from the core.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from typing import Any, Protocol, runtime_checkable


class ProviderKind(StrEnum):
    """Kinds of providers a market adapter can register."""

    ZONING = "zoning"
    IDENTIFIER_RESOLVER = "identifier_resolver"
    PARCEL_SOURCE = "parcel_source"
    MARKET_INFO = "market_info"
    RASTER_SAMPLER = "raster_sampler"
    GEOCODER = "geocoder"
    AUCTION_SOURCE = "auction_source"
    LISTING_SOURCE = "listing_source"
    MARKET_DATA_SOURCE = "market_data_source"
    SITE_CONTEXT = "site_context"
    CATALYST_SOURCE = "catalyst_source"
    EXTRACTOR = "extractor"
    NOTIFIER = "notifier"


@dataclass(frozen=True)
class RawDocument:
    """A fetched document before extraction. Content is stored outside git."""

    source_id: str
    url: str
    fetched_at: datetime
    mime: str
    content: bytes
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class GeocodeResult:
    """Outcome of a geocoding attempt; ``confidence`` is in [0, 1]."""

    lon: float | None
    lat: float | None
    normalized_address: str | None
    method: str
    confidence: float


@runtime_checkable
class Connector(Protocol):
    """Common contract of every switchable data connector."""

    source_id: str
    enabled: bool


@runtime_checkable
class ZoningProvider(Connector, Protocol):
    """Fetches zoning layers and maps local vocabulary to canonical classes."""

    def list_layers(self) -> list[str]: ...

    def fetch(
        self, layer: str, bbox: tuple[float, float, float, float] | None = None
    ) -> Iterable[Any]: ...


@runtime_checkable
class ParcelSource(Connector, Protocol):
    """Yields canonical parcels (``core.schemas.canonical.Parcel``) without personal data."""

    def fetch_parcels(self, where: str = "1=1") -> Iterable[Any]: ...


@runtime_checkable
class IdentifierResolver(Protocol):
    """Resolves cadastral code / registry number / address to a parcel."""

    def resolve(self, identifiers: dict[str, str]) -> dict[str, Any] | None: ...


@runtime_checkable
class Geocoder(Protocol):
    """Turns a free-text address into a point."""

    def geocode(self, text: str, municipality: str) -> GeocodeResult: ...


@runtime_checkable
class DocumentSource(Connector, Protocol):
    """Shared shape of auction, listing and catalyst sources."""

    def fetch_new(self, since: datetime | None) -> Iterable[RawDocument]: ...


@runtime_checkable
class MarketDataSource(Connector, Protocol):
    """Indices, transactions and comparables."""

    def fetch(self, period: str) -> Iterable[dict[str, Any]]: ...


@runtime_checkable
class Extractor(Protocol):
    """Turns a raw document into canonical records."""

    def extract(self, doc: RawDocument) -> dict[str, Any]: ...


@runtime_checkable
class Notifier(Protocol):
    """Delivers an alert through one channel."""

    def send(self, alert: dict[str, Any]) -> None: ...


@runtime_checkable
class SiteContextProvider(Protocol):
    """Live, point-in-time facts about an arbitrary area (land value zone, nearby works...).

    ``geometry`` is a GeoJSON (Multi)Polygon in EPSG:4326, already simplified by the core.
    Each returned item is a dict with ``key``, ``title``, ``value``, ``valuation``
    (observed/estimated), ``source_ref``, ``status`` (``ok`` or an error text) and ``note``.
    A failing query must be reported as an item with an error status, never raised.
    """

    def context(self, geometry: dict[str, Any]) -> list[dict[str, Any]]: ...
