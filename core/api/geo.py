"""Geospatial endpoints: layer list, parcel lookup with overlays, GeoJSON by bbox, MVT tiles."""

from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml
from fastapi import APIRouter, HTTPException, Response
from sqlalchemy import text

from core.db.session import get_engine
from core.geo.raster_sample import cached_samples, sample_parcel
from core.interfaces import ProviderKind
from core.interpret import interpret, load_config
from core.registry import RegistryError, registry

router = APIRouter()

MAX_GEOJSON_FEATURES = 5000
PARCEL_MIN_ZOOM = 14
HEAVY_LAYER_FEATURES = 5000  # layers above this are only tiled from HEAVY_MIN_ZOOM
HEAVY_MIN_ZOOM = 12
_BBOX = re.compile(r"^-?\d+(\.\d+)?(,-?\d+(\.\d+)?){3}$")
_LAYER_KEY = re.compile(r"^[a-z0-9_.]+$")


def metric_srid(market: str) -> int:
    """Metric SRID of a market (from its registered ``MarketInfo``)."""
    try:
        return int(registry.get(market, ProviderKind.MARKET_INFO, "meta").metric_srid)
    except (RegistryError, AttributeError) as exc:
        raise HTTPException(500, f"market {market!r} has no metric CRS configured") from exc


def market_info(market: str) -> Any:
    """Registered ``MarketInfo`` of a market."""
    try:
        return registry.get(market, ProviderKind.MARKET_INFO, "meta")
    except RegistryError as exc:
        raise HTTPException(404, f"unknown market {market!r}") from exc


@lru_cache(maxsize=16)
def _interpretation_config(path: str) -> dict[str, Any]:
    return load_config(Path(path))


@lru_cache(maxsize=16)
def _legend(path: str) -> dict[str, Any]:
    return yaml.safe_load(Path(path).read_text(encoding="utf-8"))


def default_market() -> str:
    """First active market with registered info."""
    markets = registry.markets()
    if not markets:
        raise HTTPException(503, "no market adapter loaded")
    return "co_manizales" if "co_manizales" in markets else markets[0]


def _parse_bbox(bbox: str) -> tuple[float, float, float, float]:
    if not _BBOX.match(bbox):
        raise HTTPException(400, "bbox must be minLon,minLat,maxLon,maxLat")
    x1, y1, x2, y2 = (float(v) for v in bbox.split(","))
    if not (x1 < x2 and y1 < y2) or (x2 - x1) * (y2 - y1) > 0.25:
        raise HTTPException(400, "bbox empty or too large (max ~0.25 square degrees)")
    return x1, y1, x2, y2


@router.get("/layers")
def layers(market: str | None = None) -> list[dict[str, Any]]:
    """Catalogue of layers with counts and traceability."""
    market = market or default_market()
    sql = text(
        """
        SELECT l.key, l.title, l.theme, l.plan_code, l.geometry_type, l.legal_act,
               l.record_count, l.retrieved_at, l.ingested, l.service_url, l.note,
               (SELECT count(*) FROM sig.zoning_rule z WHERE z.layer_key = l.key) AS loaded
        FROM sig.layer l WHERE l.market = :m ORDER BY l.theme, l.key
        """
    )
    with get_engine().connect() as conn:
        rows = [dict(r._mapping) for r in conn.execute(sql, {"m": market})]
    with get_engine().connect() as conn:
        n_parcels = conn.execute(
            text("SELECT count(*) FROM sig.parcel WHERE market = :m"), {"m": market}
        ).scalar_one()
    rows.append(
        {
            "key": "parcels",
            "title": "Predios (catastro)",
            "theme": "parcels",
            "loaded": n_parcels,
            "ingested": n_parcels > 0,
        }
    )
    return rows


_FIND_PARCEL = text(
    """
    SELECT p.id FROM sig.parcel p
    WHERE p.market = :m AND (p.npn = :c OR p.local_id = :c)
    UNION
    SELECT i.parcel_id FROM sig.parcel_identifier i WHERE i.market = :m AND i.value = :c
    LIMIT 5
    """
)

_PARCEL = text(
    """
    SELECT p.id, p.npn, p.local_id, p.area_m2, p.area_reported_m2, p.attributes, p.source_id,
           p.source_ref, p.retrieved_at, ST_AsGeoJSON(p.geom, 7)::json AS geometry,
           ST_X(ST_PointOnSurface(p.geom)) AS lon, ST_Y(ST_PointOnSurface(p.geom)) AS lat,
           (SELECT json_object_agg(i.kind, i.value) FROM sig.parcel_identifier i
             WHERE i.parcel_id = p.id) AS identifiers
    FROM sig.parcel p WHERE p.id = :id
    """
)

RESTRICTION_THEMES = ("risk", "protection")

_RESTRICTIONS = text(
    """
    WITH p AS (SELECT geom, ST_Transform(geom, :srid) AS g FROM sig.parcel WHERE id = :id),
    u AS (
      SELECT ST_Union(ST_Intersection(p.g, ST_Transform(z.geom, :srid))) AS g,
             array_agg(DISTINCT z.layer_key ORDER BY z.layer_key) AS layers
      FROM p JOIN sig.zoning_rule z
        ON ST_Dimension(z.geom) = 2 AND ST_Intersects(z.geom, p.geom)
      WHERE z.theme = ANY(:themes) AND (z.valid_to IS NULL OR z.valid_to >= current_date)
    )
    SELECT ST_Area(p.g) AS parcel_m2, COALESCE(ST_Area(u.g), 0) AS union_m2, u.layers
    FROM p, u
    """
)

_OVERLAYS = text(
    """
    WITH p AS (SELECT geom, ST_Transform(geom, :srid) AS g FROM sig.parcel WHERE id = :id)
    SELECT z.layer_key, l.title, z.theme, z.plan_code, z.local_class, z.canonical_class,
           z.treatment, z.norm_code, z.sub_norm_code, z.legal_act, z.source_ref,
           z.retrieved_at, z.attributes,
           CASE WHEN ST_Dimension(z.geom) = 2
                THEN ST_Area(ST_Intersection(p.g, ST_Transform(z.geom, :srid))) END AS overlap_m2,
           CASE WHEN ST_Dimension(z.geom) = 1
                THEN ST_Distance(p.g, ST_Transform(z.geom, :srid)) END AS distance_m
    FROM p JOIN sig.zoning_rule z
      ON (ST_Dimension(z.geom) = 2 AND ST_Intersects(z.geom, p.geom))
      OR (ST_Dimension(z.geom) = 1 AND ST_DWithin(z.geom, p.geom, 0.0005))
    JOIN sig.layer l ON l.key = z.layer_key
    WHERE z.valid_to IS NULL OR z.valid_to >= current_date
    ORDER BY z.theme, z.layer_key
    """
)


def _overlay(row: dict[str, Any], parcel_area: float | None) -> dict[str, Any] | None:
    overlap = row.pop("overlap_m2")
    distance = row.pop("distance_m")
    attrs = row.pop("attributes") or {}
    if overlap is not None:
        if overlap < 0.5:  # touching edges only
            return None
        row["overlap_m2"] = round(overlap, 1)
        row["overlap_pct"] = round(100 * overlap / parcel_area, 1) if parcel_area else None
    if distance is not None:
        row["distance_m"] = round(distance, 1)
    if attrs.get("treatment_local"):
        row["treatment_local"] = attrs["treatment_local"]
    # Allow-listed (non-personal) source attributes, as published by the source.
    row["source_attributes"] = {
        k: v for k, v in attrs.items() if k != "src_objectid" and v not in (None, "", 0)
    }
    if attrs.get("No_ATG"):
        row["label"] = f"ATG {attrs['No_ATG']}"
    row["values"] = {
        "class": "observed",
        "overlap_m2": "estimated",  # computed by us in the metric CRS
    }
    return row


def _dedupe_lines(overlays: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Keep only the nearest segment per (layer, class) for line layers such as the road plan."""
    out: list[dict[str, Any]] = []
    nearest: dict[tuple[str, str | None], dict[str, Any]] = {}
    for o in overlays:
        if "distance_m" not in o:
            out.append(o)
            continue
        key = (o["layer_key"], o.get("local_class"))
        if key not in nearest or o["distance_m"] < nearest[key]["distance_m"]:
            nearest[key] = o
    return out + sorted(nearest.values(), key=lambda o: o["distance_m"])


@router.get("/legend")
def legend(market: str | None = None) -> dict[str, Any]:
    """Map legend of the market (colours and plain-language meaning of each layer group)."""
    info = market_info(market or default_market())
    path = getattr(info, "legend_file", None)
    if not path or not Path(path).is_file():
        raise HTTPException(404, "this market has no legend")
    return _legend(str(path))


@router.get("/parcels/{code}/interpretation")
def parcel_interpretation(code: str, market: str | None = None) -> dict[str, Any]:
    """Rule-based plain-language interpretation of a parcel (no LLM)."""
    market = market or default_market()
    path = getattr(market_info(market), "interpretation_file", None)
    if not path or not Path(path).is_file():
        raise HTTPException(404, "this market has no interpretation rules")
    feature = parcel(code, market)
    result = interpret(feature["properties"], _interpretation_config(str(path)))
    return {"npn": feature["properties"]["npn"], "market": market, **result}


def _jsonable(row: dict[str, Any]) -> dict[str, Any]:
    return {k: (v.isoformat() if hasattr(v, "isoformat") else v) for k, v in row.items()}


def _resolve_parcel_id(conn: Any, market: str, code: str) -> Any:
    code = code.strip()
    if not re.fullmatch(r"[0-9A-Za-z\-]{3,40}", code):
        raise HTTPException(400, "invalid code")
    ids = [r[0] for r in conn.execute(_FIND_PARCEL, {"m": market, "c": code})]
    if not ids:
        raise HTTPException(404, f"no parcel found for {code!r}")
    if len(ids) > 1:
        raise HTTPException(409, f"{len(ids)} parcels match {code!r}; use the NPN")
    return ids[0]


@lru_cache(maxsize=8)
def _raster_sampler(market: str) -> Any:
    try:
        return registry.get(market, ProviderKind.RASTER_SAMPLER, "landslide")()
    except RegistryError as exc:
        raise HTTPException(404, "this market has no raster sampler") from exc


@router.get("/parcels/{code}/raster-samples")
def parcel_raster_samples(
    code: str, market: str | None = None, refresh: bool = False
) -> list[dict[str, Any]]:
    """Share of the parcel in each class of raster-only layers (e.g. landslide hazard U-4/U-5).

    Sampled on demand (about one server request per grid point, ~20 points) and cached;
    later calls return the stored result unless ``refresh=true``. Values are estimated.
    """
    market = market or default_market()
    srid = metric_srid(market)
    with get_engine().begin() as conn:
        pid = _resolve_parcel_id(conn, market, code)
        rows = cached_samples(conn, pid)
        if not rows or refresh:
            rows = sample_parcel(conn, _raster_sampler(market), pid, market, srid)
    return [_jsonable(r) for r in rows]


@router.get("/parcels/{code}")
def parcel(code: str, market: str | None = None) -> dict[str, Any]:
    """Parcel by NPN, cadastral code, ficha or matrícula, with zoning and risk overlaps."""
    market = market or default_market()
    srid = metric_srid(market)
    with get_engine().connect() as conn:
        ids = [_resolve_parcel_id(conn, market, code)]
        p = dict(conn.execute(_PARCEL, {"id": ids[0]}).one()._mapping)
        samples = cached_samples(conn, ids[0])
        rows = [dict(r._mapping) for r in conn.execute(_OVERLAYS, {"id": ids[0], "srid": srid})]
        restr = conn.execute(
            _RESTRICTIONS, {"id": ids[0], "srid": srid, "themes": list(RESTRICTION_THEMES)}
        ).one()
    overlays = _dedupe_lines([o for o in (_overlay(r, p["area_m2"]) for r in rows) if o])
    geometry = p.pop("geometry")
    return {
        "type": "Feature",
        "id": str(p.pop("id")),
        "geometry": geometry,
        "properties": {
            **p,
            "market": market,
            "area_m2_valuation": "estimated",
            "area_reported_m2_valuation": "observed",
            "overlays": overlays,
            "raster_samples": [_jsonable(x) for x in samples],
            "restrictions": {
                # Union of all overlapping risk/protection polygons, so overlaps count once.
                "union_m2": round(restr.union_m2, 1),
                "free_m2": round(restr.parcel_m2 - restr.union_m2, 1),
                "union_pct": round(100 * restr.union_m2 / restr.parcel_m2, 1)
                if restr.parcel_m2
                else None,
                "themes": list(RESTRICTION_THEMES),
                "layers": [k for k in (restr.layers or []) if k],
                "valuation": "estimated",
                "note": (
                    "Solo restricciones poligonales cargadas (riesgo y protección). No incluye "
                    "amenaza por deslizamiento urbana (U-4/U-5, raster), retiros viales ni "
                    "aislamientos de la norma."
                ),
            },
            "warning": (
                "Información de referencia. Verifique la norma vigente con la Secretaría de "
                "Planeación y el certificado de tradición antes de decidir."
            ),
        },
    }


_GEOJSON_PARCELS = """
    SELECT json_build_object('type', 'FeatureCollection', 'features',
           COALESCE(json_agg(f), '[]'::json))
    FROM (SELECT json_build_object('type', 'Feature', 'id', npn,
                 'geometry', ST_AsGeoJSON(geom, 6)::json,
                 'properties', json_build_object('npn', npn,
                                                 'area_m2', round(area_m2::numeric, 1))) AS f
          FROM sig.parcel
          WHERE market = :m AND geom && ST_MakeEnvelope(:x1, :y1, :x2, :y2, 4326)
          LIMIT :lim) s
"""

_GEOJSON_OVERLAY = """
    SELECT json_build_object('type', 'FeatureCollection', 'features',
           COALESCE(json_agg(f), '[]'::json))
    FROM (SELECT json_build_object('type', 'Feature', 'id', src_objectid,
                 'geometry', ST_AsGeoJSON(geom, 6)::json,
                 'properties', json_build_object('local_class', local_class,
                     'canonical_class', canonical_class, 'treatment', treatment,
                     'norm_code', norm_code, 'sub_norm_code', sub_norm_code,
                     'plan_code', plan_code)) AS f
          FROM sig.zoning_rule
          WHERE market = :m AND layer_key = :k
            AND geom && ST_MakeEnvelope(:x1, :y1, :x2, :y2, 4326)
          LIMIT :lim) s
"""


@router.get("/geojson/{layer}")
def geojson(layer: str, bbox: str, market: str | None = None) -> Response:
    """Features of one layer (or ``parcels``) inside ``bbox`` as GeoJSON (EPSG:4326)."""
    market = market or default_market()
    if not _LAYER_KEY.match(layer):
        raise HTTPException(400, "invalid layer key")
    x1, y1, x2, y2 = _parse_bbox(bbox)
    params = {
        "m": market,
        "k": layer,
        "x1": x1,
        "y1": y1,
        "x2": x2,
        "y2": y2,
        "lim": MAX_GEOJSON_FEATURES,
    }
    sql = _GEOJSON_PARCELS if layer == "parcels" else _GEOJSON_OVERLAY
    with get_engine().connect() as conn:
        body = conn.execute(text(sql), params).scalar_one()
    return Response(json.dumps(body), media_type="application/geo+json")


_TILE_SQL = {
    "parcels": """
        SELECT ST_AsMVT(t, 'parcels', 4096, 'geom') FROM (
          SELECT npn, round(area_m2::numeric, 0) AS area_m2,
                 ST_AsMVTGeom(geom_3857, ST_TileEnvelope(:z, :x, :y), 4096, 64, true) AS geom
          FROM sig.parcel
          WHERE market = :m AND geom_3857 && ST_TileEnvelope(:z, :x, :y)
        ) t WHERE geom IS NOT NULL
    """,
    "overlay": """
        SELECT ST_AsMVT(t, :k, 4096, 'geom') FROM (
          SELECT src_objectid AS id, theme, local_class, canonical_class, treatment, norm_code,
                 sub_norm_code,
                 ST_AsMVTGeom(ST_Simplify(geom_3857, :tol, true),
                              ST_TileEnvelope(:z, :x, :y), 4096, 64, true) AS geom
          FROM sig.zoning_rule
          WHERE market = :m AND layer_key = :k
            AND geom_3857 && ST_TileEnvelope(:z, :x, :y)
            AND (:z >= 15 OR ST_Dimension(geom) < 2 OR area_m2 IS NULL OR area_m2 > :min_area)
        ) t WHERE geom IS NOT NULL
    """,
}

WORLD_M = 40075016.686


@lru_cache(maxsize=256)
def _layer_size(market: str, layer: str) -> int:
    with get_engine().connect() as conn:
        return conn.execute(
            text("SELECT count(*) FROM sig.zoning_rule WHERE market = :m AND layer_key = :k"),
            {"m": market, "k": layer},
        ).scalar_one()


@router.get("/tiles/{layer}/{z}/{x}/{y}.pbf")
def tile(layer: str, z: int, x: int, y: int, market: str | None = None) -> Response:
    """Mapbox Vector Tile of one layer (``parcels`` from zoom 14)."""
    market = market or default_market()
    if not _LAYER_KEY.match(layer) or not (0 <= z <= 22):
        raise HTTPException(400, "invalid tile request")
    if (layer == "parcels" and z < PARCEL_MIN_ZOOM) or (
        layer != "parcels"
        and z < HEAVY_MIN_ZOOM
        and _layer_size(market, layer) > HEAVY_LAYER_FEATURES
    ):
        return Response(b"", media_type="application/vnd.mapbox-vector-tile")
    sql = _TILE_SQL["parcels" if layer == "parcels" else "overlay"]
    pixel_m = WORLD_M / (2**z) / 4096  # size of one tile pixel in metres
    params = {
        "z": z,
        "x": x,
        "y": y,
        "m": market,
        "k": layer,
        "tol": 0.0 if z >= 16 else pixel_m,
        "min_area": (pixel_m * 2) ** 2,  # drop polygons smaller than ~2x2 pixels
    }
    with get_engine().connect() as conn:
        data = conn.execute(text(sql), params).scalar_one()
    return Response(
        bytes(data or b""),
        media_type="application/vnd.mapbox-vector-tile",
        headers={"Cache-Control": "public, max-age=3600"},
    )
