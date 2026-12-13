"""Listing endpoints: GeoJSON of asking prices for the viewer (no personal data)."""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, Query
from sqlalchemy import text

from core.api.geo import default_market
from core.db.session import get_engine
from core.listings.records import ASKING_LABEL

router = APIRouter()

LISTINGS_SQL = text(
    """
    SELECT p.id, p.kind, p.status, p.geocode_method, p.geocode_confidence, p.address_norm,
           p.area_built_m2, p.area_land_m2, p.first_seen, p.last_seen,
           ST_X(p.point) AS lon, ST_Y(p.point) AS lat,
           (p.price->'asking'->>'amount')::numeric AS price,
           d.portal, d.url, d.operation, d.municipality, d.barrio, d.estrato, d.rooms, d.baths,
           d.parking, (d.admin_fee->>'amount')::numeric AS admin_fee, d.advertiser_company,
           d.facts, d.matches
    FROM sig.property p JOIN sig.listing_detail d ON d.property_id = p.id
    WHERE p.market = :m AND p.channel = 'listing' AND p.point IS NOT NULL
      AND (:include_closed OR p.status <> 'closed')
      AND (CAST(:kinds AS text[]) IS NULL OR p.kind = ANY(CAST(:kinds AS text[])))
      AND (CAST(:pmin AS numeric) IS NULL
           OR (p.price->'asking'->>'amount')::numeric >= CAST(:pmin AS numeric))
      AND (CAST(:pmax AS numeric) IS NULL
           OR (p.price->'asking'->>'amount')::numeric <= CAST(:pmax AS numeric))
    ORDER BY p.last_seen DESC
    """
)


def _num(v: Any) -> float | None:
    return float(v) if v is not None else None


@router.get("/listings")
def listings(
    market: str | None = None,
    kinds: str | None = Query(None, description="comma-separated canonical kinds"),
    price_min: int | None = Query(None, ge=0),
    price_max: int | None = Query(None, ge=0),
    include_closed: bool = False,
) -> dict[str, Any]:
    """Listing points with asking price, price per m2, price history and match candidates."""
    market = market or default_market()
    params = {
        "m": market,
        "include_closed": include_closed,
        "kinds": kinds.split(",") if kinds else None,
        "pmin": price_min,
        "pmax": price_max,
    }
    with get_engine().connect() as conn:
        rows = [dict(r) for r in conn.execute(LISTINGS_SQL, params).mappings()]
    feats = []
    for r in rows:
        facts = r["facts"] or {}
        area = r["area_built_m2"] or r["area_land_m2"]
        props = {
            k: r[k]
            for k in (
                "kind", "status", "geocode_method", "geocode_confidence", "address_norm",
                "portal", "url", "operation", "municipality", "barrio", "estrato", "rooms",
                "baths", "parking", "advertiser_company", "matches",
            )
        }  # fmt: skip
        props.update(
            id=str(r["id"]),
            price=_num(r["price"]),
            admin_fee=_num(r["admin_fee"]),
            area_built_m2=r["area_built_m2"],
            area_land_m2=r["area_land_m2"],
            price_per_m2=round(float(r["price"]) / area) if r["price"] and area else None,
            price_history=facts.get("price_history") or [],
            last_drop_pct=facts.get("last_drop_pct"),
            issues=facts.get("issues") or [],
            first_seen=r["first_seen"],
            last_seen=r["last_seen"],
            label=ASKING_LABEL,
        )
        feats.append(
            {
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": [r["lon"], r["lat"]]},
                "properties": props,
            }
        )
    return json.loads(
        json.dumps(
            {"type": "FeatureCollection", "features": feats, "label": ASKING_LABEL}, default=str
        )
    )
