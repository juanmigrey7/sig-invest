"""Auction endpoints: GeoJSON of auction records (no personal data) for the viewer."""

from __future__ import annotations

import json
from datetime import date
from typing import Any

from fastapi import APIRouter, Query
from sqlalchemy import text

from core.api.geo import default_market
from core.auctions.records import VERIFY_WARNING
from core.db.session import get_engine

router = APIRouter()

AUCTIONS_SQL = text(
    """
    SELECT p.id, p.kind, p.status, p.geocode_method, p.geocode_confidence, p.address_norm,
           p.parcel_id, p.identifiers, p.first_seen, p.last_seen,
           ST_X(p.point) AS lon, ST_Y(p.point) AS lat,
           d.court, d.radicado, d.process_type, d.auction_at, d.modality,
           (d.appraisal->>'amount')::numeric AS appraisal,
           d.base_pct, (d.base_value->>'amount')::numeric AS base_value,
           d.base_value->>'valuation' AS base_valuation, d.deposit_pct, d.share_fraction,
           d.notice_url, d.published_on, d.details
    FROM sig.property p JOIN sig.auction_detail d ON d.property_id = p.id
    WHERE p.market = :m AND p.channel = 'auction' AND p.point IS NOT NULL
      AND (:include_closed OR p.status <> 'closed')
      AND (CAST(:date_from AS date) IS NULL OR d.auction_at >= CAST(:date_from AS date))
      AND (CAST(:date_to AS date) IS NULL OR d.auction_at < CAST(:date_to AS date) + 1)
    ORDER BY d.auction_at NULLS LAST
    """
)


def _band(row: dict[str, Any], lo: int, hi: int) -> bool:
    return any(v is not None and lo <= v <= hi for v in (row["appraisal"], row["base_value"]))


def _feature(row: dict[str, Any], lo: int, hi: int) -> dict[str, Any]:
    details = row["details"] or {}
    props = {
        "id": str(row["id"]),
        "kind": row["kind"],
        "status": row["status"],
        "municipality": details.get("municipality"),
        "court": row["court"],
        "radicado": row["radicado"],
        "process_type": row["process_type"],
        "auction_at": row["auction_at"].isoformat() if row["auction_at"] else None,
        "modality": row["modality"],
        "appraisal": float(row["appraisal"]) if row["appraisal"] is not None else None,
        "base_pct": row["base_pct"],
        "base_value": float(row["base_value"]) if row["base_value"] is not None else None,
        "base_valuation": row["base_valuation"],
        "deposit_pct": row["deposit_pct"],
        "share_pct": round(row["share_fraction"] * 100, 2) if row["share_fraction"] else None,
        "matriculas": (row["identifiers"] or {}).get("matriculas"),
        "address_norm": row["address_norm"],
        "parcel_id": str(row["parcel_id"]) if row["parcel_id"] else None,
        "geocode_method": row["geocode_method"],
        "geocode_confidence": row["geocode_confidence"],
        "notice_url": row["notice_url"],
        "notice_code": details.get("notice_code"),
        "published_on": row["published_on"].isoformat() if row["published_on"] else None,
        "issues": details.get("issues") or [],
        "times_published": len(details.get("history") or []),
        "assets": details.get("assets"),
        "in_band": _band(row, lo, hi),
        "warning": VERIFY_WARNING,
    }
    return {
        "type": "Feature",
        "geometry": {"type": "Point", "coordinates": [row["lon"], row["lat"]]},
        "properties": props,
    }


@router.get("/auctions")
def auctions(
    market: str | None = None,
    band_min: int = Query(300_000_000, ge=0),
    band_max: int = Query(350_000_000, ge=0),
    date_from: date | None = None,
    date_to: date | None = None,
    include_closed: bool = False,
    only_band: bool = False,
) -> dict[str, Any]:
    """Auction points with their facts; ``in_band`` marks appraisal or base in the price band."""
    market = market or default_market()
    with get_engine().connect() as conn:
        rows = conn.execute(
            AUCTIONS_SQL,
            {
                "m": market,
                "include_closed": include_closed,
                "date_from": date_from,
                "date_to": date_to,
            },
        ).mappings()
        feats = [_feature(dict(r), band_min, band_max) for r in rows]
    if only_band:
        feats = [f for f in feats if f["properties"]["in_band"]]
    return json.loads(
        json.dumps(
            {"type": "FeatureCollection", "features": feats, "warning": VERIFY_WARNING},
            default=str,
        )
    )
