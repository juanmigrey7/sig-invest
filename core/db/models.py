"""SQLAlchemy / GeoAlchemy2 models mirroring migration 0003 (schema ``sig``).

The migration is the source of truth for DDL; ``tests/integration/test_schema.py`` checks
that every column declared here exists in the migrated database.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from geoalchemy2 import Geometry
from sqlalchemy import (
    ARRAY,
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    Numeric,
    SmallInteger,
    String,
    Text,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from core.db.base import Base

SCHEMA = "sig"
_UUID_PK = {"primary_key": True, "server_default": text("gen_random_uuid()")}


def _uuid_pk() -> Mapped[uuid.UUID]:
    return mapped_column(UUID(as_uuid=True), **_UUID_PK)


def _jsonb() -> Mapped[dict[str, Any]]:
    return mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))


class _Traced:
    """Columns shared by ingested records."""

    source_id: Mapped[str] = mapped_column(Text, ForeignKey(f"{SCHEMA}.source.id"))
    source_ref: Mapped[str | None] = mapped_column(Text)
    retrieved_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    ingestion_run_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey(f"{SCHEMA}.ingestion_run.id")
    )
    confidence: Mapped[float] = mapped_column(Float, server_default=text("1"))
    schema_version: Mapped[int] = mapped_column(SmallInteger, server_default=text("1"))


class SourceRow(Base):
    __tablename__ = "source"
    __table_args__ = {"schema": SCHEMA}  # noqa: RUF012
    id: Mapped[str] = mapped_column(Text, primary_key=True)
    name: Mapped[str] = mapped_column(Text)
    kind: Mapped[str] = mapped_column(Text)
    url: Mapped[str | None] = mapped_column(Text)
    access_method: Mapped[str] = mapped_column(Text)
    terms_status: Mapped[str] = mapped_column(Text, server_default="UNVERIFIED")
    risk: Mapped[str] = mapped_column(Text, server_default="low")
    enabled: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))
    market: Mapped[str | None] = mapped_column(Text)
    schema_version: Mapped[int] = mapped_column(SmallInteger, server_default=text("1"))


class IngestionRunRow(Base):
    __tablename__ = "ingestion_run"
    __table_args__ = {"schema": SCHEMA}  # noqa: RUF012
    id: Mapped[uuid.UUID] = _uuid_pk()
    source_id: Mapped[str] = mapped_column(Text, ForeignKey(f"{SCHEMA}.source.id"))
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(Text)
    n_new: Mapped[int] = mapped_column(Integer)
    n_updated: Mapped[int] = mapped_column(Integer)
    n_failed: Mapped[int] = mapped_column(Integer)
    error: Mapped[str | None] = mapped_column(Text)
    peak_rss_mb: Mapped[float | None] = mapped_column(Float)
    params: Mapped[dict[str, Any]] = _jsonb()


class RawDocumentRow(Base):
    __tablename__ = "raw_document"
    __table_args__ = {"schema": SCHEMA}  # noqa: RUF012
    id: Mapped[uuid.UUID] = _uuid_pk()
    source_id: Mapped[str] = mapped_column(Text, ForeignKey(f"{SCHEMA}.source.id"))
    url: Mapped[str] = mapped_column(Text)
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    content_hash: Mapped[str] = mapped_column(Text)
    mime: Mapped[str] = mapped_column(Text)
    storage_path: Mapped[str] = mapped_column(Text)
    redacted: Mapped[bool] = mapped_column(Boolean)
    ingestion_run_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey(f"{SCHEMA}.ingestion_run.id")
    )


class LayerRow(Base):
    __tablename__ = "layer"
    __table_args__ = {"schema": SCHEMA}  # noqa: RUF012
    key: Mapped[str] = mapped_column(Text, primary_key=True)
    market: Mapped[str] = mapped_column(Text)
    source_id: Mapped[str] = mapped_column(Text, ForeignKey(f"{SCHEMA}.source.id"))
    service_url: Mapped[str] = mapped_column(Text)
    layer_id: Mapped[int] = mapped_column(Integer)
    title: Mapped[str] = mapped_column(Text)
    theme: Mapped[str] = mapped_column(Text)
    plan_code: Mapped[str | None] = mapped_column(Text)
    geometry_type: Mapped[str | None] = mapped_column(Text)
    legal_act: Mapped[str | None] = mapped_column(Text)
    record_count: Mapped[int | None] = mapped_column(Integer)
    retrieved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ingested: Mapped[bool] = mapped_column(Boolean)
    note: Mapped[str | None] = mapped_column(Text)


class ZoningRuleRow(_Traced, Base):
    __tablename__ = "zoning_rule"
    __table_args__ = {"schema": SCHEMA}  # noqa: RUF012
    id: Mapped[uuid.UUID] = _uuid_pk()
    market: Mapped[str] = mapped_column(Text)
    layer_key: Mapped[str] = mapped_column(Text, ForeignKey(f"{SCHEMA}.layer.key"))
    src_objectid: Mapped[int] = mapped_column(Integer)
    theme: Mapped[str] = mapped_column(Text)
    plan_code: Mapped[str | None] = mapped_column(Text)
    local_class: Mapped[str | None] = mapped_column(Text)
    canonical_class: Mapped[str | None] = mapped_column(Text)
    treatment: Mapped[str | None] = mapped_column(Text)
    norm_code: Mapped[str | None] = mapped_column(Text)
    sub_norm_code: Mapped[str | None] = mapped_column(Text)
    attributes: Mapped[dict[str, Any]] = _jsonb()
    geom: Mapped[Any] = mapped_column(Geometry("GEOMETRY", srid=4326, spatial_index=False))
    area_m2: Mapped[float | None] = mapped_column(Float)
    legal_act: Mapped[str | None] = mapped_column(Text)
    valid_from: Mapped[date | None] = mapped_column(Date)
    valid_to: Mapped[date | None] = mapped_column(Date)


class ParcelRow(_Traced, Base):
    __tablename__ = "parcel"
    __table_args__ = {"schema": SCHEMA}  # noqa: RUF012
    id: Mapped[uuid.UUID] = _uuid_pk()
    market: Mapped[str] = mapped_column(Text)
    local_id: Mapped[str | None] = mapped_column(Text)
    npn: Mapped[str | None] = mapped_column(Text)
    geom: Mapped[Any] = mapped_column(Geometry("MULTIPOLYGON", srid=4326, spatial_index=False))
    area_m2: Mapped[float | None] = mapped_column(Float)
    area_reported_m2: Mapped[float | None] = mapped_column(Float)
    attributes: Mapped[dict[str, Any]] = _jsonb()


class ParcelIdentifierRow(Base):
    __tablename__ = "parcel_identifier"
    __table_args__ = {"schema": SCHEMA}  # noqa: RUF012
    parcel_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey(f"{SCHEMA}.parcel.id"), primary_key=True
    )
    market: Mapped[str] = mapped_column(Text, primary_key=True)
    kind: Mapped[str] = mapped_column(Text, primary_key=True)
    value: Mapped[str] = mapped_column(Text, primary_key=True)
    source_id: Mapped[str] = mapped_column(Text)
    confidence: Mapped[float] = mapped_column(Float)


class PropertyRow(_Traced, Base):
    __tablename__ = "property"
    __table_args__ = {"schema": SCHEMA}  # noqa: RUF012
    id: Mapped[uuid.UUID] = _uuid_pk()
    market: Mapped[str] = mapped_column(Text)
    parcel_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey(f"{SCHEMA}.parcel.id")
    )
    kind: Mapped[str] = mapped_column(Text)
    channel: Mapped[str] = mapped_column(Text)
    identifiers: Mapped[dict[str, Any]] = _jsonb()
    address_raw: Mapped[str | None] = mapped_column(Text)
    address_norm: Mapped[str | None] = mapped_column(Text)
    point: Mapped[Any] = mapped_column(Geometry("POINT", srid=4326, spatial_index=False))
    geocode_method: Mapped[str | None] = mapped_column(Text)
    geocode_confidence: Mapped[float | None] = mapped_column(Float)
    area_built_m2: Mapped[float | None] = mapped_column(Float)
    area_land_m2: Mapped[float | None] = mapped_column(Float)
    price: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    status: Mapped[str] = mapped_column(Text)
    dedup_key: Mapped[str | None] = mapped_column(Text)
    first_seen: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_seen: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class PriceObservationRow(Base):
    __tablename__ = "price_observation"
    __table_args__ = {"schema": SCHEMA}  # noqa: RUF012
    id: Mapped[uuid.UUID] = _uuid_pk()
    property_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey(f"{SCHEMA}.property.id")
    )
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    amount: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    currency: Mapped[str] = mapped_column(String(3))
    price_type: Mapped[str] = mapped_column(Text)
    valuation: Mapped[str] = mapped_column(Text)
    source_id: Mapped[str] = mapped_column(Text, ForeignKey(f"{SCHEMA}.source.id"))
    source_ref: Mapped[str | None] = mapped_column(Text)


class AuctionDetailRow(Base):
    __tablename__ = "auction_detail"
    __table_args__ = {"schema": SCHEMA}  # noqa: RUF012
    property_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey(f"{SCHEMA}.property.id"), primary_key=True
    )
    court: Mapped[str | None] = mapped_column(Text)
    radicado: Mapped[str | None] = mapped_column(Text)
    process_type: Mapped[str | None] = mapped_column(Text)
    auction_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    modality: Mapped[str | None] = mapped_column(Text)
    appraisal: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    base_pct: Mapped[float | None] = mapped_column(Float)
    base_value: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    deposit_pct: Mapped[float | None] = mapped_column(Float)
    share_fraction: Mapped[float | None] = mapped_column(Float)
    notice_url: Mapped[str | None] = mapped_column(Text)
    verification_warning: Mapped[bool] = mapped_column(Boolean)
    published_on: Mapped[date | None] = mapped_column(Date)
    details: Mapped[dict[str, Any]] = _jsonb()
    notice_text_redacted: Mapped[str | None] = mapped_column(Text)


class ListingDetailRow(Base):
    __tablename__ = "listing_detail"
    __table_args__ = {"schema": SCHEMA}  # noqa: RUF012
    property_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey(f"{SCHEMA}.property.id"), primary_key=True
    )
    portal: Mapped[str] = mapped_column(Text)
    listing_id: Mapped[str | None] = mapped_column(Text)
    url: Mapped[str | None] = mapped_column(Text)
    operation: Mapped[str] = mapped_column(Text)
    municipality: Mapped[str | None] = mapped_column(Text)
    barrio: Mapped[str | None] = mapped_column(Text)
    estrato: Mapped[int | None] = mapped_column(SmallInteger)
    rooms: Mapped[int | None] = mapped_column(SmallInteger)
    baths: Mapped[int | None] = mapped_column(SmallInteger)
    parking: Mapped[int | None] = mapped_column(SmallInteger)
    admin_fee: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    advertiser_company: Mapped[str | None] = mapped_column(Text)
    facts: Mapped[dict[str, Any]] = _jsonb()
    matches: Mapped[list[Any]] = mapped_column(JSONB)


class CatalystRow(_Traced, Base):
    __tablename__ = "catalyst"
    __table_args__ = {"schema": SCHEMA}  # noqa: RUF012
    id: Mapped[uuid.UUID] = _uuid_pk()
    market: Mapped[str] = mapped_column(Text)
    type: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text)
    title: Mapped[str] = mapped_column(Text)
    budget: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    starts_on: Mapped[date | None] = mapped_column(Date)
    ends_on: Mapped[date | None] = mapped_column(Date)
    geom: Mapped[Any] = mapped_column(Geometry("GEOMETRY", srid=4326, spatial_index=False))
    impact_profile: Mapped[str | None] = mapped_column(Text)
    evidence_urls: Mapped[list[str]] = mapped_column(ARRAY(Text))
    review_status: Mapped[str] = mapped_column(Text)


class MarketTransactionRow(_Traced, Base):
    __tablename__ = "market_transaction"
    __table_args__ = {"schema": SCHEMA}  # noqa: RUF012
    id: Mapped[uuid.UUID] = _uuid_pk()
    market: Mapped[str] = mapped_column(Text)
    geography: Mapped[str] = mapped_column(Text)
    period: Mapped[str] = mapped_column(Text)
    value: Mapped[Decimal] = mapped_column(Numeric)
    unit: Mapped[str] = mapped_column(Text)
    kind: Mapped[str] = mapped_column(Text)


class ScoreRow(Base):
    __tablename__ = "score"
    __table_args__ = {"schema": SCHEMA}  # noqa: RUF012
    id: Mapped[uuid.UUID] = _uuid_pk()
    property_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey(f"{SCHEMA}.property.id")
    )
    computed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    total: Mapped[float] = mapped_column(Float)
    components: Mapped[dict[str, Any]] = mapped_column(JSONB)
    weights_version: Mapped[str] = mapped_column(Text)
    zoning_version: Mapped[str | None] = mapped_column(Text)
    inputs_hash: Mapped[str] = mapped_column(Text)
    confidence: Mapped[float] = mapped_column(Float)
    explanation: Mapped[dict[str, Any]] = _jsonb()


class AlertRow(Base):
    __tablename__ = "alert"
    __table_args__ = {"schema": SCHEMA}  # noqa: RUF012
    id: Mapped[uuid.UUID] = _uuid_pk()
    score_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey(f"{SCHEMA}.score.id")
    )
    channel: Mapped[str] = mapped_column(Text)
    rule: Mapped[str] = mapped_column(Text)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ReviewItemRow(Base):
    __tablename__ = "review_item"
    __table_args__ = {"schema": SCHEMA}  # noqa: RUF012
    id: Mapped[uuid.UUID] = _uuid_pk()
    entity: Mapped[str] = mapped_column(Text)
    entity_key: Mapped[str] = mapped_column(Text)
    reason: Mapped[str] = mapped_column(Text)
    payload: Mapped[dict[str, Any]] = _jsonb()
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    resolved_by: Mapped[str | None] = mapped_column(Text)
    decision: Mapped[str | None] = mapped_column(Text)


class RasterSampleRow(Base):
    """Cached per-parcel raster sample (migration 0005)."""

    __tablename__ = "raster_sample"
    __table_args__ = {"schema": SCHEMA}  # noqa: RUF012
    parcel_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey(f"{SCHEMA}.parcel.id"), primary_key=True
    )
    layer_key: Mapped[str] = mapped_column(Text, primary_key=True)
    market: Mapped[str] = mapped_column(Text)
    sampled_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    n_points: Mapped[int] = mapped_column(Integer)
    spacing_m: Mapped[float | None] = mapped_column(Float)
    counts: Mapped[dict[str, Any]] = _jsonb()
    distribution: Mapped[dict[str, Any]] = _jsonb()
    labels_status: Mapped[str] = mapped_column(Text)
    method: Mapped[str] = mapped_column(Text)
    source_ref: Mapped[str] = mapped_column(Text)
    valuation: Mapped[str] = mapped_column(Text)
