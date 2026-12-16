"""Persistence of sites (drawn / imported areas) and their analyses, with audit entries."""

from __future__ import annotations

import json
import re
from typing import Any

from sqlalchemy import text
from sqlalchemy.engine import Connection

from .inputs import SiteInputError, normalize_geometry

MIN_AREA_M2 = 20.0
MAX_AREA_M2 = 2_000_000.0  # 200 ha: larger areas are not "a lot" and get slow
ORIGINS = ("drawn", "kml", "geojson", "parcels")
_UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")

_GEOM_CHECK = text(
    """
    WITH g AS (SELECT ST_Multi(ST_CollectionExtract(ST_MakeValid(
                 ST_SetSRID(ST_GeomFromGeoJSON(:g), 4326)), 3)) AS g)
    SELECT ST_AsGeoJSON(g, 7) AS geojson, ST_Area(ST_Transform(g, :srid)) AS area_m2,
           ST_X(ST_PointOnSurface(g)) AS lon, ST_Y(ST_PointOnSurface(g)) AS lat
    FROM g
    """
)

_PARCELS_UNION = text(
    """
    SELECT ST_AsGeoJSON(ST_Multi(ST_CollectionExtract(ST_MakeValid(ST_Union(geom)), 3)), 7)
    FROM sig.parcel WHERE id = ANY(CAST(:ids AS uuid[]))
    """
)

_INSERT = text(
    """
    INSERT INTO sig.site (market, name, origin, source_ref, parcel_codes, geom, area_m2)
    VALUES (:m, :n, :o, :src, CAST(:codes AS text[]),
            ST_SetSRID(ST_GeomFromGeoJSON(:g), 4326), :a)
    RETURNING id
    """
)

_SITE = text(
    """
    SELECT id, market, name, origin, source_ref, parcel_codes, area_m2, created_at,
           ST_AsGeoJSON(geom, 7)::json AS geometry,
           (SELECT max(created_at) FROM sig.site_analysis a WHERE a.site_id = s.id)
             AS analyzed_at
    FROM sig.site s WHERE id = CAST(:id AS uuid)
    """
)

_LIST = text(
    """
    SELECT s.id, s.name, s.origin, s.area_m2, s.created_at,
           ST_X(ST_PointOnSurface(s.geom)) AS lon, ST_Y(ST_PointOnSurface(s.geom)) AS lat,
           a.summary, a.created_at AS analyzed_at
    FROM sig.site s
    LEFT JOIN LATERAL (SELECT summary, created_at FROM sig.site_analysis
                       WHERE site_id = s.id ORDER BY created_at DESC LIMIT 1) a ON true
    WHERE s.market = :m AND NOT s.archived
    ORDER BY s.created_at DESC LIMIT :lim
    """
)


def _audit(conn: Connection, entity: str, entity_id: str, new: dict[str, Any], reason: str) -> None:
    conn.execute(
        text(
            "INSERT INTO sig.audit_log (actor, entity, entity_id, new_value, reason) "
            "VALUES ('site_analysis', :e, :i, CAST(:n AS jsonb), :r)"
        ),
        {"e": entity, "i": entity_id, "n": json.dumps(new, default=str), "r": reason},
    )


def check_site_id(site_id: str) -> str:
    """Validate a site id (UUID text)."""
    if not _UUID.match(site_id or ""):
        raise SiteInputError("identificador de área inválido")
    return site_id


def clean_geometry(conn: Connection, geometry: dict[str, Any], srid: int) -> dict[str, Any]:
    """Validate, repair (``ST_MakeValid``) and measure a GeoJSON polygon."""
    geom = normalize_geometry(geometry)
    row = conn.execute(_GEOM_CHECK, {"g": json.dumps(geom), "srid": srid}).one()
    if row.geojson is None or not row.area_m2:
        raise SiteInputError("el polígono no tiene área (¿vértices repetidos o en línea?)")
    if row.area_m2 < MIN_AREA_M2:
        raise SiteInputError(f"área demasiado pequeña ({row.area_m2:.0f} m²)")
    if row.area_m2 > MAX_AREA_M2:
        raise SiteInputError(f"área demasiado grande ({row.area_m2 / 10_000:.0f} ha; máx. 200 ha)")
    return {
        "geometry": json.loads(row.geojson),
        "area_m2": float(row.area_m2),
        "point": (float(row.lon), float(row.lat)),
    }


def parcels_geometry(conn: Connection, parcel_ids: list[Any]) -> dict[str, Any]:
    """Union of cadastral parcels (for an assembly / "englobe")."""
    g = conn.execute(_PARCELS_UNION, {"ids": [str(i) for i in parcel_ids]}).scalar_one()
    if g is None:
        raise SiteInputError("no se encontraron los predios")
    return json.loads(g)


def create_site(
    conn: Connection,
    *,
    market: str,
    name: str,
    origin: str,
    geometry: dict[str, Any],
    srid: int,
    bbox: tuple[float, float, float, float] | None = None,
    source_ref: str | None = None,
    parcel_codes: list[str] | None = None,
) -> str:
    """Store a site after validating its geometry; returns its id."""
    if origin not in ORIGINS:
        raise SiteInputError(f"origen desconocido: {origin}")
    name = (name or "").strip()[:120] or "Área sin nombre"
    clean = clean_geometry(conn, geometry, srid)
    if bbox:
        lon, lat = clean["point"]
        if not (bbox[0] <= lon <= bbox[2] and bbox[1] <= lat <= bbox[3]):
            raise SiteInputError("el área está fuera del mercado cargado (Manizales)")
    site_id = str(
        conn.execute(
            _INSERT,
            {
                "m": market,
                "n": name,
                "o": origin,
                "src": (source_ref or "")[:300] or None,
                "codes": parcel_codes or [],
                "g": json.dumps(clean["geometry"]),
                "a": clean["area_m2"],
            },
        ).scalar_one()
    )
    _audit(
        conn,
        "site",
        site_id,
        {
            "name": name,
            "origin": origin,
            "area_m2": round(clean["area_m2"], 1),
            "parcel_codes": parcel_codes or [],
        },
        f"area created by the owner ({origin})",
    )
    return site_id


def get_site(conn: Connection, site_id: str) -> dict[str, Any] | None:
    """Site row with its GeoJSON geometry, or None."""
    row = conn.execute(_SITE, {"id": check_site_id(site_id)}).first()
    return dict(row._mapping) if row else None


def list_sites(conn: Connection, market: str, limit: int = 100) -> list[dict[str, Any]]:
    """Most recent sites with the summary of their latest analysis."""
    return [dict(r._mapping) for r in conn.execute(_LIST, {"m": market, "lim": limit})]


def archive_site(conn: Connection, site_id: str) -> bool:
    """Hide a site from the list (kept in the database and the audit log)."""
    n = conn.execute(
        text("UPDATE sig.site SET archived = true WHERE id = CAST(:id AS uuid) AND NOT archived"),
        {"id": check_site_id(site_id)},
    ).rowcount
    if n:
        _audit(conn, "site", site_id, {"archived": True}, "archived by the owner")
    return bool(n)


def save_analysis(
    conn: Connection, site_id: str, report: dict[str, Any], options: dict[str, Any]
) -> str:
    """Store one analysis (full report + short summary) and audit it."""
    summary = report.get("summary") or {}
    aid = str(
        conn.execute(
            text(
                "INSERT INTO sig.site_analysis (site_id, options, summary, report, method) "
                "VALUES (CAST(:s AS uuid), CAST(:o AS jsonb), CAST(:sm AS jsonb), "
                "CAST(:r AS jsonb), :meth) RETURNING id"
            ),
            {
                "s": site_id,
                "o": json.dumps(options),
                "sm": json.dumps(summary, default=str),
                "r": json.dumps(report, default=str),
                "meth": report.get("method", "rule-based"),
            },
        ).scalar_one()
    )
    _audit(
        conn,
        "site_analysis",
        aid,
        {"site_id": site_id, **summary},
        "automatic area analysis (rules + public layers)",
    )
    return aid


def latest_analysis(conn: Connection, site_id: str) -> dict[str, Any] | None:
    """Most recent stored report of a site."""
    row = conn.execute(
        text(
            "SELECT id, created_at, report FROM sig.site_analysis WHERE site_id = CAST(:s AS uuid) "
            "ORDER BY created_at DESC LIMIT 1"
        ),
        {"s": check_site_id(site_id)},
    ).first()
    if not row:
        return None
    return {"analysis_id": str(row.id), "created_at": row.created_at.isoformat(), **row.report}
