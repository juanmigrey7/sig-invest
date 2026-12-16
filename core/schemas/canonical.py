"""Canonical schemas v1 (Pydantic v2), mirrored by ``core/db/models.py`` and migration 0003.

Rules (CLAUDE.md §3.4, §4):
- every ingested record keeps ``source_id``, ``source_ref`` and ``retrieved_at``;
- geometries are GeoJSON dicts in EPSG:4326; areas are computed in a metric CRS;
- values are tagged ``observed`` or ``estimated`` where it matters;
- no personal data (owner names, document numbers) has a field anywhere.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any, Literal
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

SCHEMA_VERSION = 1

GeoJSONGeometry = dict[str, Any]
_GEOMETRY_TYPES = {
    "Point",
    "MultiPoint",
    "LineString",
    "MultiLineString",
    "Polygon",
    "MultiPolygon",
    "GeometryCollection",
}


class Valuation(StrEnum):
    """Whether a value was read from a source or derived by us."""

    OBSERVED = "observed"
    ESTIMATED = "estimated"


class Theme(StrEnum):
    """Kinds of regulatory / reference overlays stored as ``ZoningRule``."""

    ZONING = "zoning"
    LAND_CLASS = "land_class"
    RISK = "risk"
    PROTECTION = "protection"
    ROAD_PLAN = "road_plan"
    BOUNDARY = "boundary"
    VALUE_CAPTURE = "value_capture"
    CONTEXT = "context"  # reference layers used for zone indicators (values, activity, works)


class PriceType(StrEnum):
    """Meaning of a monetary amount."""

    ASKING = "asking"
    APPRAISAL = "appraisal"
    BASE = "base"
    TRANSACTION = "transaction"
    CADASTRAL = "cadastral"


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    schema_version: int = SCHEMA_VERSION


class _Traceable(_Model):
    """Fields every ingested record carries."""

    id: UUID = Field(default_factory=uuid4)
    market: str
    source_id: str
    source_ref: str | None = None
    retrieved_at: datetime
    ingestion_run_id: UUID | None = None
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)


def _check_geometry(value: GeoJSONGeometry | None) -> GeoJSONGeometry | None:
    if value is None:
        return value
    if value.get("type") not in _GEOMETRY_TYPES:
        raise ValueError(f"not a GeoJSON geometry: type={value.get('type')!r}")
    if value["type"] != "GeometryCollection" and "coordinates" not in value:
        raise ValueError("GeoJSON geometry without coordinates")
    return value


class Source(_Model):
    """A data source and how we are allowed to use it."""

    id: str
    name: str
    kind: str
    url: str | None = None
    access_method: str
    terms_status: str = "UNVERIFIED"
    risk: Literal["low", "medium", "high"] = "low"
    enabled: bool = True
    market: str | None = None


class IngestionRun(_Model):
    """Bookkeeping of one pipeline run against one source."""

    id: UUID = Field(default_factory=uuid4)
    source_id: str
    started_at: datetime
    finished_at: datetime | None = None
    status: Literal["running", "ok", "partial", "failed", "blocked"] = "running"
    n_new: int = 0
    n_updated: int = 0
    n_failed: int = 0
    error: str | None = None
    peak_rss_mb: float | None = None
    params: dict[str, Any] = Field(default_factory=dict)


class RawDocument(_Model):
    """A fetched payload stored outside git (``data/raw``)."""

    id: UUID = Field(default_factory=uuid4)
    source_id: str
    url: str
    fetched_at: datetime
    content_hash: str
    mime: str = "application/json"
    storage_path: str
    redacted: bool = False
    ingestion_run_id: UUID | None = None


class Parcel(_Traceable):
    """A cadastral parcel. ``area_m2`` is computed by us in the metric CRS (estimated)."""

    local_id: str | None = None
    npn: str | None = Field(default=None, description="30-digit national parcel number")
    identifiers: dict[str, str] = Field(default_factory=dict)
    geom: GeoJSONGeometry
    area_m2: float | None = Field(default=None, ge=0)
    area_reported_m2: float | None = Field(default=None, ge=0)
    attributes: dict[str, Any] = Field(default_factory=dict)

    _geom = field_validator("geom")(_check_geometry)

    @field_validator("npn")
    @classmethod
    def _npn_digits(cls, v: str | None) -> str | None:
        if v is not None and not v.isdigit():
            raise ValueError("npn must contain digits only")
        return v


class ZoningRule(_Traceable):
    """A regulatory or reference polygon/line (zoning, risk, protection, road plan, ...)."""

    layer_key: str
    theme: Theme
    plan_code: str | None = None
    local_class: str | None = None
    canonical_class: str | None = None
    treatment: str | None = None
    norm_code: str | None = None
    sub_norm_code: str | None = None
    attributes: dict[str, Any] = Field(default_factory=dict)
    geom: GeoJSONGeometry
    legal_act: str | None = None
    valid_from: date | None = None
    valid_to: date | None = None

    _geom = field_validator("geom")(_check_geometry)

    @model_validator(mode="after")
    def _validity_order(self) -> ZoningRule:
        if self.valid_from and self.valid_to and self.valid_to < self.valid_from:
            raise ValueError("valid_to before valid_from")
        return self


class Money(BaseModel):
    """An amount with explicit currency and meaning."""

    model_config = ConfigDict(extra="forbid")
    amount: Decimal = Field(ge=0)
    currency: str = Field(min_length=3, max_length=3)
    price_type: PriceType
    valuation: Valuation = Valuation.OBSERVED


class Property(_Traceable):
    """A real-estate unit offered or tracked (auction, listing, institutional sale)."""

    parcel_id: UUID | None = None
    kind: Literal["house", "apartment", "lot", "commercial", "office", "warehouse", "farm", "other"]
    channel: Literal["auction", "listing", "institutional", "manual"]
    identifiers: dict[str, str] = Field(default_factory=dict)
    address_raw: str | None = None
    address_norm: str | None = None
    point: GeoJSONGeometry | None = None
    geocode_method: str | None = None
    geocode_confidence: float | None = Field(default=None, ge=0, le=1)
    area_built_m2: float | None = Field(default=None, ge=0)
    area_land_m2: float | None = Field(default=None, ge=0)
    price: Money | None = None
    status: Literal["new", "active", "updated", "closed"] = "new"
    first_seen: datetime | None = None
    last_seen: datetime | None = None

    _point = field_validator("point")(_check_geometry)


class PriceObservation(_Model):
    """One observed price of a property at a point in time (history for drops)."""

    id: UUID = Field(default_factory=uuid4)
    property_id: UUID
    observed_at: datetime
    price: Money
    source_id: str
    source_ref: str | None = None


class AuctionDetail(_Model):
    """Judicial auction facts. Must be verified against the court notice and the registry."""

    property_id: UUID
    court: str | None = None
    radicado: str | None = Field(default=None, pattern=r"^\d{23}$")
    process_type: str | None = None
    auction_at: datetime | None = None
    modality: str | None = None
    appraisal: Money | None = None
    base_pct: float | None = Field(default=None, ge=0, le=100)
    base_value: Money | None = None
    deposit_pct: float | None = Field(default=None, ge=0, le=100)
    share_fraction: float | None = Field(default=None, gt=0, le=1)
    notice_url: str | None = None
    verification_warning: Literal[True] = True


class Catalyst(_Traceable):
    """A growth driver (works, licences, regulation changes) with its evidence."""

    type: str
    status: Literal[
        "announced", "tendered", "contracted", "under_construction", "done", "cancelled"
    ]
    title: str
    budget: Money | None = None
    starts_on: date | None = None
    ends_on: date | None = None
    geom: GeoJSONGeometry | None = None
    impact_profile: str | None = None
    evidence_urls: list[str] = Field(default_factory=list)
    review_status: Literal["pending", "accepted", "rejected"] = "pending"

    _geom = field_validator("geom")(_check_geometry)


class MarketTransaction(_Traceable):
    """A transaction, asking price aggregate or index point for a geography and period."""

    geography: str
    period: str
    value: Decimal
    unit: str
    kind: Literal["transaction", "asking", "index"]


class Score(_Model):
    """Explainable, recomputable opportunity score."""

    id: UUID = Field(default_factory=uuid4)
    property_id: UUID
    computed_at: datetime
    total: float
    components: dict[str, float]
    weights_version: str
    zoning_version: str | None = None
    inputs_hash: str
    confidence: float = Field(ge=0, le=1)
    explanation: dict[str, Any] = Field(default_factory=dict)


class Alert(_Model):
    """A notification produced from a score."""

    id: UUID = Field(default_factory=uuid4)
    score_id: UUID
    channel: str
    rule: str
    sent_at: datetime | None = None


class ReviewItem(_Model):
    """Something a human must look at (low confidence, unknown vocabulary, conflicts)."""

    id: UUID = Field(default_factory=uuid4)
    entity: str
    entity_key: str
    reason: str
    payload: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime
    resolved_at: datetime | None = None
    resolved_by: str | None = None
    decision: str | None = None
