"""On-demand sampling of raster layers (e.g. hazard maps) inside one parcel.

Some official layers exist only as rasters. Instead of bulk-downloading them, the market's
``RasterSampler`` is asked for the pixel value at a coarse grid of points inside one parcel;
the share of points per class is stored in ``sig.raster_sample`` as an **estimated** value.
"""

from __future__ import annotations

import json
import math
from collections import Counter
from dataclasses import dataclass, field
from typing import Any, Protocol

from sqlalchemy import text
from sqlalchemy.engine import Connection

MAX_POINTS = 20
MIN_SPACING_M = 10.0


@dataclass(frozen=True)
class RasterLayer:
    """A raster layer that can be sampled at points."""

    key: str
    title: str
    canonical: str  # e.g. "landslide_hazard"
    source_ref: str
    value_labels: dict[str, str] = field(default_factory=dict)  # pixel value -> class
    labels_status: str = "UNVERIFIED"


class RasterSampler(Protocol):
    """Market provider: pixel values of its raster layers at WGS84 points."""

    def raster_layers(self) -> list[RasterLayer]:
        """Layers this sampler can read."""
        ...

    def sample_points(self, points: list[tuple[float, float]]) -> list[dict[str, str | None]]:
        """For each (lon, lat), map layer key -> raw pixel value (None if no data)."""
        ...


_GRID = text(
    """
    WITH p AS (SELECT ST_Transform(geom, :srid) AS g FROM sig.parcel WHERE id = :id)
    SELECT ST_X(ST_Transform(c, 4326)) AS lon, ST_Y(ST_Transform(c, 4326)) AS lat
    FROM (SELECT ST_Centroid(s.geom) AS c FROM p, ST_SquareGrid(:size, p.g) s
          WHERE ST_Intersects(s.geom, p.g)) q, p
    WHERE ST_Within(q.c, p.g)
    """
)
_ONE_POINT = text(
    """
    SELECT ST_X(c) AS lon, ST_Y(c) AS lat
    FROM (SELECT ST_PointOnSurface(geom) AS c FROM sig.parcel WHERE id = :id) q
    """
)
_AREA = text("SELECT ST_Area(ST_Transform(geom, :srid)) FROM sig.parcel WHERE id = :id")


def grid_points(
    conn: Connection, parcel_id: Any, srid: int, max_points: int = MAX_POINTS
) -> tuple[list[tuple[float, float]], float]:
    """Grid of at most ``max_points`` points inside the parcel; returns (points, spacing)."""
    area = conn.execute(_AREA, {"id": parcel_id, "srid": srid}).scalar_one() or 0.0
    size = max(MIN_SPACING_M, math.sqrt(area / max_points)) if area else MIN_SPACING_M
    for _ in range(10):
        rows = conn.execute(_GRID, {"id": parcel_id, "srid": srid, "size": size}).all()
        if len(rows) <= max_points:
            break
        size *= 1.15
    if not rows:
        rows = conn.execute(_ONE_POINT, {"id": parcel_id}).all()
    return [(float(r.lon), float(r.lat)) for r in rows], round(size, 1)


_GEOM_GRID = text(
    """
    WITH p AS (SELECT ST_Transform(ST_SetSRID(ST_GeomFromGeoJSON(:g), 4326), :srid) AS g)
    SELECT ST_X(ST_Transform(c, 4326)) AS lon, ST_Y(ST_Transform(c, 4326)) AS lat
    FROM (SELECT ST_Centroid(s.geom) AS c FROM p, ST_SquareGrid(:size, p.g) s
          WHERE ST_Intersects(s.geom, p.g)) q, p
    WHERE ST_Within(q.c, p.g)
    """
)
_GEOM_AREA = text("SELECT ST_Area(ST_Transform(ST_SetSRID(ST_GeomFromGeoJSON(:g), 4326), :srid))")
_GEOM_ONE_POINT = text(
    "SELECT ST_X(c) AS lon, ST_Y(c) AS lat FROM "
    "(SELECT ST_PointOnSurface(ST_SetSRID(ST_GeomFromGeoJSON(:g), 4326)) AS c) q"
)


def grid_points_for_geometry(
    conn: Connection, geojson: str, srid: int, max_points: int = MAX_POINTS
) -> tuple[list[tuple[float, float]], float]:
    """Like :func:`grid_points` for any GeoJSON polygon (EPSG:4326) instead of a parcel."""
    area = conn.execute(_GEOM_AREA, {"g": geojson, "srid": srid}).scalar_one() or 0.0
    size = max(MIN_SPACING_M, math.sqrt(area / max_points)) if area else MIN_SPACING_M
    rows: list[Any] = []
    for _ in range(12):
        rows = conn.execute(_GEOM_GRID, {"g": geojson, "srid": srid, "size": size}).all()
        if len(rows) <= max_points:
            break
        size *= 1.15
    if not rows:
        rows = conn.execute(_GEOM_ONE_POINT, {"g": geojson}).all()
    return [(float(r.lon), float(r.lat)) for r in rows], round(size, 1)


def class_label(layer: RasterLayer, value: str) -> str:
    """Class label of a raw value: the layer mapping, the value itself when it is already a
    label (e.g. a slope range such as ``15-30``), else ``value_<n>``."""
    value = str(value)
    if value in layer.value_labels:
        return layer.value_labels[value]
    if not layer.value_labels and not value.replace(".", "", 1).isdigit():
        return value
    return f"value_{value}"


def summarize(layer: RasterLayer, values: list[str | None]) -> dict[str, Any]:
    """Counts per raw value and share (%) per class label among points with data."""
    counts = Counter(v for v in values if v not in (None, "", "NoData"))
    total = sum(counts.values())
    dist: Counter[str] = Counter()
    for value, n in counts.items():
        dist[class_label(layer, value)] += n
    share = {k: round(100 * n / total, 1) for k, n in dist.items()} if total else {}
    return {"counts": dict(counts), "distribution": share, "n_with_data": total}


_UPSERT = text(
    """
    INSERT INTO sig.raster_sample (parcel_id, layer_key, market, n_points, spacing_m, counts,
        distribution, labels_status, method, source_ref)
    VALUES (:pid, :k, :m, :n, :sp, CAST(:c AS jsonb), CAST(:d AS jsonb), :ls, :meth, :src)
    ON CONFLICT (parcel_id, layer_key) DO UPDATE SET sampled_at = now(),
        n_points = EXCLUDED.n_points, spacing_m = EXCLUDED.spacing_m, counts = EXCLUDED.counts,
        distribution = EXCLUDED.distribution, labels_status = EXCLUDED.labels_status,
        method = EXCLUDED.method, source_ref = EXCLUDED.source_ref
    """
)

_CACHED = text(
    """
    SELECT layer_key, sampled_at, n_points, spacing_m, counts, distribution, labels_status,
           method, source_ref, valuation
    FROM sig.raster_sample WHERE parcel_id = :pid ORDER BY layer_key
    """
)


def cached_samples(conn: Connection, parcel_id: Any) -> list[dict[str, Any]]:
    """Stored samples of a parcel (empty when never sampled)."""
    return [dict(r._mapping) for r in conn.execute(_CACHED, {"pid": parcel_id})]


def sample_parcel(
    conn: Connection, sampler: RasterSampler, parcel_id: Any, market: str, srid: int
) -> list[dict[str, Any]]:
    """Sample every raster layer of ``sampler`` inside the parcel, store and audit the result."""
    points, spacing = grid_points(conn, parcel_id, srid)
    per_point = sampler.sample_points(points)
    for layer in sampler.raster_layers():
        s = summarize(layer, [p.get(layer.key) for p in per_point])
        method = f"identify at {len(points)} grid points (spacing ~{spacing} m)"
        conn.execute(
            _UPSERT,
            {
                "pid": parcel_id,
                "k": layer.key,
                "m": market,
                "n": len(points),
                "sp": spacing,
                "c": json.dumps(s["counts"]),
                "d": json.dumps(s["distribution"]),
                "ls": layer.labels_status,
                "meth": method,
                "src": layer.source_ref,
            },
        )
        conn.execute(
            text(
                "INSERT INTO sig.audit_log (actor, entity, entity_id, new_value, reason) "
                "VALUES ('raster_sampler', 'raster_sample', :i, CAST(:n AS jsonb), :r)"
            ),
            {
                "i": f"{parcel_id}:{layer.key}",
                "r": method,
                "n": json.dumps({"distribution": s["distribution"], "source": layer.source_ref}),
            },
        )
    return cached_samples(conn, parcel_id)
