"""Zone endpoints for the "Explorar zonas" tab: config, cells (GeoJSON) and one cell's card."""

from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException
from sqlalchemy import text

from core.api.geo import default_market, market_info
from core.db.session import get_engine
from core.zones.config import ZoneConfig, load_zone_config
from core.zones.scoring import explain

router = APIRouter()
_CELL_KEY = re.compile(r"^-?\d+_-?\d+$")


@lru_cache(maxsize=8)
def _config(path: str, mtime: float) -> ZoneConfig:
    return load_zone_config(Path(path))


def zone_config(market: str) -> ZoneConfig:
    """Zone configuration of ``market`` (reloaded when the YAML changes)."""
    path = getattr(market_info(market), "zones_file", None)
    if not path or not Path(path).is_file():
        raise HTTPException(404, f"market {market!r} has no zone configuration")
    return _config(str(path), Path(path).stat().st_mtime)


def _latest_run(market: str) -> dict[str, Any] | None:
    with get_engine().connect() as conn:
        row = conn.execute(
            text(
                "SELECT id, finished_at, status, n_cells, config_version, config_hash, grid, "
                "notes FROM sig.zone_run WHERE market = :m AND status IN ('ok', 'partial') "
                "ORDER BY finished_at DESC LIMIT 1"
            ),
            {"m": market},
        ).first()
    return dict(row._mapping) if row else None


@router.get("/zones/config")
def zones_config(market: str | None = None) -> dict[str, Any]:
    """Pillars, indicators, profiles and thresholds, plus the run being served."""
    market = market or default_market()
    cfg = zone_config(market)
    run = _latest_run(market)
    return {
        "market": market,
        "version": cfg.version,
        "pillars": {k: v.model_dump() for k, v in cfg.pillars.items()},
        "indicators": [
            {
                k: getattr(i, k)
                for k in (
                    "key",
                    "pillar",
                    "label",
                    "explain",
                    "unit",
                    "weight",
                    "direction",
                    "valuation",
                )
            }
            for i in cfg.indicators
        ],
        "profiles": {k: v.model_dump() for k, v in cfg.profiles.items()},
        "default_profile": cfg.default_profile,
        "classes": cfg.classes.model_dump(),
        "notes": cfg.notes,
        "to_verify": cfg.to_verify,
        "run": None
        if run is None
        else {
            "id": str(run["id"]),
            "computed_at": run["finished_at"].isoformat() if run["finished_at"] else None,
            "status": run["status"],
            "cells": run["n_cells"],
            "config_hash": run["config_hash"],
            "stale_config": run["config_hash"] != cfg.config_hash,
            "grid": run["grid"],
            "notes": run["notes"],
        },
    }


@router.get("/zones")
def zones(market: str | None = None) -> dict[str, Any]:
    """All cells of the latest run, with pillar scores (the browser combines them)."""
    market = market or default_market()
    run = _latest_run(market)
    if run is None:
        return {"type": "FeatureCollection", "features": [], "run": None}
    with get_engine().connect() as conn:
        rows = conn.execute(
            text(
                "SELECT cell_key, ST_AsGeoJSON(geom, 6)::json AS g, land_area_m2, pillars, "
                "indicators FROM sig.zone_cell WHERE run_id = :r"
            ),
            {"r": run["id"]},
        ).all()
    features = []
    for r in rows:
        ind = r.indicators or {}
        features.append(
            {
                "type": "Feature",
                "geometry": r.g,
                "properties": {
                    "key": r.cell_key,
                    "land_area_m2": round(r.land_area_m2),
                    "pillars": r.pillars,
                    # a few raw facts used by the viewer's filters
                    "large_vacant_lots": (ind.get("large_vacant_lots") or {}).get("value"),
                    "offers": (ind.get("offers_in_cell") or {}).get("value"),
                    "treatment": (ind.get("treatment_score") or {}).get("dominant"),
                },
            }
        )
    return {"type": "FeatureCollection", "features": features, "run": str(run["id"])}


_OFFERS = text(
    """
    SELECT pr.id, pr.channel, pr.kind, pr.status, pr.address_norm,
           pr.price, ST_X(pr.point) AS lon, ST_Y(pr.point) AS lat,
           ad.auction_at, ad.notice_url, ld.url AS listing_url
    FROM sig.zone_cell z
    JOIN sig.property pr ON pr.market = z.market AND pr.point IS NOT NULL
         AND ST_Within(pr.point, z.geom) AND pr.status <> 'closed'
    LEFT JOIN sig.auction_detail ad ON ad.property_id = pr.id
    LEFT JOIN sig.listing_detail ld ON ld.property_id = pr.id
    WHERE z.run_id = :r AND z.cell_key = :k
    ORDER BY pr.channel, pr.last_seen DESC NULLS LAST
    LIMIT 50
    """
)

_LAYER_SOURCES = text(
    "SELECT key, title, service_url, retrieved_at FROM sig.layer WHERE key = ANY(:keys)"
)


@router.get("/zones/{cell_key}")
def zone_detail(cell_key: str, market: str | None = None) -> dict[str, Any]:
    """Card of one cell: pillars, every indicator with its source, pros/cons, offers inside."""
    if not _CELL_KEY.match(cell_key):
        raise HTTPException(400, "bad cell key")
    market = market or default_market()
    cfg = zone_config(market)
    run = _latest_run(market)
    if run is None:
        raise HTTPException(404, "no zone run yet: python -m core.zones.cli build")
    with get_engine().connect() as conn:
        row = conn.execute(
            text(
                "SELECT cell_key, ST_AsGeoJSON(geom, 6)::json AS g, land_area_m2, indicators, "
                "scores, pillars, ioz, ST_X(ST_Centroid(geom)) AS lon, "
                "ST_Y(ST_Centroid(geom)) AS lat FROM sig.zone_cell "
                "WHERE run_id = :r AND cell_key = :k"
            ),
            {"r": run["id"], "k": cell_key},
        ).first()
        if row is None:
            raise HTTPException(404, f"cell {cell_key} not in the latest run")
        offers = [dict(o._mapping) for o in conn.execute(_OFFERS, {"r": run["id"], "k": cell_key})]
        layer_keys = sorted({k for i in cfg.indicators for k in i.layers})
        sources = {
            s.key: {
                "title": s.title,
                "url": s.service_url,
                "retrieved_at": s.retrieved_at.isoformat() if s.retrieved_at else None,
            }
            for s in conn.execute(_LAYER_SOURCES, {"keys": layer_keys})
        }
    indicators = []
    for ind in cfg.indicators:
        v = (row.indicators or {}).get(ind.key)
        indicators.append(
            {
                "key": ind.key,
                "pillar": ind.pillar,
                "label": ind.label,
                "explain": ind.explain,
                "unit": ind.unit,
                "weight": ind.weight,
                "value": None if v is None else v.get("value"),
                "detail": {k: x for k, x in (v or {}).items() if k != "value"},
                "score": (row.scores or {}).get(ind.key),
                "valuation": ind.valuation,
                "sources": [sources.get(k, {"title": k}) for k in ind.layers]
                or [{"title": "Catastro / remates / anuncios (base local)"}],
            }
        )
    for o in offers:
        o["id"] = str(o["id"])
        if o.get("auction_at"):
            o["auction_at"] = o["auction_at"].isoformat()
    return {
        "key": row.cell_key,
        "geometry": row.g,
        "center": [row.lon, row.lat],
        "land_area_m2": round(row.land_area_m2),
        "pillars": row.pillars,
        "ioz": row.ioz,
        "indicators": indicators,
        "explain": explain(cfg, row.scores or {}, row.indicators or {}),
        "offers": json.loads(json.dumps(offers, default=str)),
        "to_verify": cfg.to_verify,
        "run": {
            "id": str(run["id"]),
            "computed_at": run["finished_at"].isoformat() if run["finished_at"] else None,
        },
        "warning": "Calificación de referencia hecha con datos públicos y supuestos editables. "
        "No reemplaza el concepto de norma, el certificado de tradición ni un avalúo.",
    }
