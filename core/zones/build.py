"""Build a zone run: hexagonal grid, raw indicators (PostGIS), scores, audit log.

Everything market-specific (which layers, which attribute values are good) comes from the
adapter's ``zones.yaml``; this module only knows the generic indicator kinds of
``core.zones.config``. Distances and areas are computed in the market's metric CRS.
"""

from __future__ import annotations

import json
import logging
import uuid
from collections import defaultdict
from collections.abc import Callable
from typing import Any

from sqlalchemy import text
from sqlalchemy.engine import Connection, Engine

from .config import Indicator, ZoneConfig
from .scoring import VALUATION_CONFIDENCE, score_cells

logger = logging.getLogger(__name__)

AUDIT_MIN_CHANGE = 10.0  # IOZ points (default profile) that make a cell change worth logging

Raw = dict[str, dict[str, dict[str, Any]]]  # cell -> indicator -> {"value": ..., extras}
SampleFn = Callable[[list[tuple[float, float]]], list[dict[str, str | None]]]


class ZoneBuildError(RuntimeError):
    """The zone run cannot be computed (e.g. no study area loaded)."""


# --------------------------------------------------------------------------------------------
# Grid
# --------------------------------------------------------------------------------------------
_CELLS = """
CREATE TEMP TABLE _zc ON COMMIT DROP AS
WITH area AS (
    SELECT ST_CollectionExtract(ST_UnaryUnion(ST_Collect(
               ST_MakeValid(ST_Transform(geom, :srid)))), 3) AS g
    FROM sig.zoning_rule WHERE market = :m AND layer_key = ANY(:layers)
), hex AS (
    SELECT h.i, h.j, h.geom FROM area, ST_HexagonGrid(:edge, area.g) h
    WHERE ST_Intersects(h.geom, area.g)
)
SELECT hex.i || '_' || hex.j AS key, hex.geom AS g,
       ST_CollectionExtract(ST_Intersection(hex.geom, area.g), 3) AS land
FROM hex, area
"""


def create_cells(conn: Connection, cfg: ZoneConfig, market: str, srid: int) -> int:
    """Temp table ``_zc(key, g, land, c)`` with the cells kept for this run."""
    n_area = conn.execute(
        text(
            "SELECT count(*) FROM sig.zoning_rule WHERE market = :m AND layer_key = ANY(:l) "
            "AND GeometryType(geom) IN ('POLYGON', 'MULTIPOLYGON')"
        ),
        {"m": market, "l": cfg.grid.study_area_layers},
    ).scalar_one()
    if not n_area:
        raise ZoneBuildError(
            f"study area layers {cfg.grid.study_area_layers} have no polygons loaded"
        )
    conn.execute(
        text(_CELLS),
        {
            "srid": srid,
            "m": market,
            "layers": cfg.grid.study_area_layers,
            "edge": cfg.grid.cell_edge_m,
        },
    )
    conn.execute(
        text("DELETE FROM _zc WHERE ST_IsEmpty(land) OR ST_Area(land) < :s * ST_Area(g)"),
        {"s": cfg.grid.min_land_share},
    )
    conn.execute(text("ALTER TABLE _zc ADD COLUMN c geometry"))
    conn.execute(text("UPDATE _zc SET c = ST_PointOnSurface(land)"))
    conn.execute(text("CREATE INDEX ON _zc USING gist (land)"))
    conn.execute(text("CREATE INDEX ON _zc USING gist (c)"))
    return int(conn.execute(text("SELECT count(*) FROM _zc")).scalar_one())


# --------------------------------------------------------------------------------------------
# Indicators
# --------------------------------------------------------------------------------------------
def _load_layer(conn: Connection, ind: Indicator, market: str, srid: int) -> int:
    """Temp table ``_l(v, v2, gm)`` with the features of the indicator's layers."""
    conn.execute(text("DROP TABLE IF EXISTS _l"))
    v = ind.attribute_sql() if ind.attribute else "NULL"
    v2 = ind.attribute_sql(ind.attribute_from) if ind.attribute_from else "NULL"
    conn.execute(
        text(
            f"CREATE TEMP TABLE _l ON COMMIT DROP AS "  # noqa: S608 - names validated
            f"SELECT ({v})::text AS v, ({v2})::text AS v2, "
            f"ST_MakeValid(ST_Transform(z.geom, :srid)) AS gm "
            f"FROM sig.zoning_rule z WHERE z.market = :m AND z.layer_key = ANY(:layers)"
        ),
        {"srid": srid, "m": market, "layers": ind.layers},
    )
    conn.execute(text("CREATE INDEX ON _l USING gist (gm)"))
    return int(conn.execute(text("SELECT count(*) FROM _l")).scalar_one())


def _num(v: Any) -> float | None:
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x


def _area_rows(conn: Connection) -> list[Any]:
    return conn.execute(
        text(
            "SELECT c.key, l.v, l.v2, ST_Area(ST_Intersection(c.land, l.gm)) AS a, "
            "ST_Area(c.land) AS land FROM _zc c JOIN _l l ON ST_Intersects(c.land, l.gm)"
        )
    ).all()


def _zoning_score(conn: Connection, ind: Indicator) -> dict[str, dict[str, Any]]:
    acc: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    land: dict[str, float] = {}
    for r in _area_rows(conn):
        land[r.key] = r.land
        acc[r.key][r.v or ""] += r.a or 0.0
    out: dict[str, dict[str, Any]] = {}
    for key, by_value in acc.items():
        mapped = {v: a for v, a in by_value.items() if v in ind.scores and a > 0}
        dominant = max(by_value.items(), key=lambda kv: kv[1])[0] or None
        total = sum(mapped.values())
        value = sum(ind.scores[v] * a for v, a in mapped.items()) / total if total else None
        out[key] = {
            "value": round(value, 1) if value is not None else None,
            "dominant": dominant,
            "coverage": round(total / land[key], 2) if land.get(key) else 0.0,
        }
    return out


def _attr_mean(conn: Connection, ind: Indicator, growth: bool) -> dict[str, dict[str, Any]]:
    num: dict[str, float] = defaultdict(float)
    den: dict[str, float] = defaultdict(float)
    # Point layers (e.g. one centroid per parcel carrying a zone value) have no area: each
    # point then weighs 1, so the cell value is the plain mean of the points inside it.
    points = bool(
        conn.execute(
            text("SELECT COALESCE(bool_and(ST_Dimension(gm) = 0), false) FROM _l")
        ).scalar_one()
    )
    for r in _area_rows(conn):
        a = 1.0 if points else (r.a or 0.0)
        cur = _num(r.v)
        if growth:
            old = _num(r.v2)
            if cur is None or old is None or cur <= 0 or old <= 0 or a <= 0:
                continue
            x = cur / old - 1.0
        else:
            if cur is None or a <= 0:
                continue
            x = cur
        num[r.key] += x * a
        den[r.key] += a
    digits = 4 if growth else 0
    return {k: {"value": round(num[k] / den[k], digits)} for k in den if den[k] > 0}


def _cover_share(conn: Connection) -> dict[str, dict[str, Any]]:
    rows = conn.execute(
        text(
            """
            SELECT c.key,
                   COALESCE(ST_Area(ST_UnaryUnion(ST_Collect(ST_CollectionExtract(
                       ST_Intersection(c.land, l.gm), 3)))), 0) / ST_Area(c.land) AS share
            FROM _zc c LEFT JOIN _l l ON ST_Intersects(c.land, l.gm)
            GROUP BY c.key, c.land
            """
        )
    ).all()
    return {r.key: {"value": round(min(1.0, float(r.share or 0.0)), 3)} for r in rows}


def _count_within(conn: Connection, ind: Indicator) -> dict[str, dict[str, Any]]:
    rows = conn.execute(
        text(
            "SELECT c.key, count(l.gm) AS n FROM _zc c "
            "LEFT JOIN _l l ON ST_DWithin(c.c, l.gm, :d) GROUP BY c.key"
        ),
        {"d": ind.distance_m},
    ).all()
    return {r.key: {"value": float(r.n)} for r in rows}


def _distance(conn: Connection, ind: Indicator) -> dict[str, dict[str, Any]]:
    cap = ind.max_m or 5000.0
    rows = conn.execute(
        text(
            "SELECT c.key, (SELECT min(ST_Distance(c.c, l.gm)) FROM _l l "
            "WHERE ST_DWithin(c.c, l.gm, :cap)) AS d FROM _zc c"
        ),
        {"cap": cap},
    ).all()
    return {
        r.key: {"value": round(float(r.d), 0) if r.d is not None else cap, "capped": r.d is None}
        for r in rows
    }


def _load_parcels(conn: Connection, cfg: ZoneConfig, market: str, srid: int) -> int:
    pr = cfg.parcels
    for name in (pr.built_area_attr, pr.lot_area_attr, pr.use_attr):
        if not name.replace("_", "").isalnum():
            raise ZoneBuildError(f"bad parcel attribute name {name!r}")
    conn.execute(text("DROP TABLE IF EXISTS _p"))
    conn.execute(
        text(
            f"""
            CREATE TEMP TABLE _p ON COMMIT DROP AS
            SELECT ST_Transform(ST_PointOnSurface(p.geom), :srid) AS pt,
                   COALESCE(p.area_m2, p.area_reported_m2) AS area,
                   NULLIF(p.attributes->>'{pr.built_area_attr}', '')::double precision AS built,
                   NULLIF(p.attributes->>'{pr.lot_area_attr}', '')::double precision AS lot,
                   regexp_replace(p.attributes->>'{pr.use_attr}', '\\.0+$', '') AS use
            FROM sig.parcel p WHERE p.market = :m
            """  # noqa: S608 - attribute names validated above
        ),
        {"srid": srid, "m": market},
    )
    conn.execute(text("CREATE INDEX ON _p USING gist (pt)"))
    return int(conn.execute(text("SELECT count(*) FROM _p")).scalar_one())


def _parcel_condition(cfg: ZoneConfig, filt: str) -> str:
    keep = "NOT (COALESCE(p.use, '') = ANY(:excluded))"
    vacant = (
        f"({keep} AND (COALESCE(p.built, 0) = 0 OR COALESCE(p.use, '') = ANY(:codes)"
        " OR COALESCE(p.use, '') ILIKE ANY(:patterns)))"
    )
    if filt == "vacant":
        return vacant
    if filt == "underused":
        return (
            f"({keep} AND NOT {vacant} AND p.built / NULLIF(COALESCE(p.lot, p.area), 0) < :ratio)"
        )
    return "TRUE"


def _parcels(conn: Connection, cfg: ZoneConfig, ind: Indicator) -> dict[str, dict[str, Any]]:
    cond = _parcel_condition(cfg, ind.filter)
    rows = conn.execute(
        text(
            f"""
            SELECT c.key,
                   sum(p.area) FILTER (WHERE {cond}) AS a_match,
                   sum(p.area) AS a_all,
                   count(*) FILTER (WHERE {cond} AND p.area >= :min_area) AS n_match
            FROM _zc c JOIN _p p ON ST_Within(p.pt, c.land)
            GROUP BY c.key
            """  # noqa: S608 - condition built from fixed fragments
        ),
        {
            "patterns": [f"%{s}%" for s in cfg.parcels.vacant_use_patterns] or ["\x00"],
            "codes": [str(c) for c in cfg.parcels.vacant_use_codes] or ["\x00"],
            "excluded": [str(c) for c in cfg.parcels.excluded_use_codes] or ["\x00"],
            "ratio": cfg.parcels.underused_ratio,
            "min_area": ind.min_area_m2,
        },
    ).all()
    out: dict[str, dict[str, Any]] = {}
    for r in rows:
        if ind.kind == "parcel_share":
            if r.a_all:
                out[r.key] = {"value": round(float(r.a_match or 0) / float(r.a_all), 3)}
        else:
            out[r.key] = {"value": float(r.n_match or 0)}
    if ind.kind == "parcel_count":  # cells with no parcel at all have zero matches
        for (key,) in conn.execute(text("SELECT key FROM _zc")).all():
            out.setdefault(key, {"value": 0.0})
    return out


def _properties(
    conn: Connection, ind: Indicator, market: str, srid: int
) -> dict[str, dict[str, Any]]:
    rows = conn.execute(
        text(
            """
            SELECT c.key, count(pr.id) AS n FROM _zc c
            LEFT JOIN sig.property pr ON pr.market = :m AND pr.channel = ANY(:ch)
                 AND pr.status <> 'closed' AND pr.point IS NOT NULL
                 AND ST_Within(ST_Transform(pr.point, :srid), c.land)
            GROUP BY c.key
            """
        ),
        {"m": market, "ch": ind.channels or ["auction", "listing"], "srid": srid},
    ).all()
    return {r.key: {"value": float(r.n)} for r in rows}


def compute_indicators(
    conn: Connection,
    cfg: ZoneConfig,
    market: str,
    srid: int,
    sample: SampleFn | None = None,
    raster_labels: dict[str, dict[str, str]] | None = None,
) -> tuple[Raw, list[str]]:
    """Raw value of every indicator for every cell in ``_zc``; also returns run notes."""
    raw: Raw = defaultdict(dict)
    notes: list[str] = []
    cells = [r.key for r in conn.execute(text("SELECT key FROM _zc")).all()]
    parcels_loaded: int | None = None
    raster_inds = [i for i in cfg.indicators if i.kind == "raster_sample"]
    for ind in cfg.indicators:
        values: dict[str, dict[str, Any]] = {}
        if ind.kind == "raster_sample":
            continue
        if ind.kind in ("parcel_share", "parcel_count"):
            if parcels_loaded is None:
                parcels_loaded = _load_parcels(conn, cfg, market, srid)
            if not parcels_loaded:
                notes.append(f"{ind.key}: no parcels loaded")
                continue
            values = _parcels(conn, cfg, ind)
        elif ind.kind == "property_count":
            values = _properties(conn, ind, market, srid)
        else:
            n = _load_layer(conn, ind, market, srid)
            if not n:
                notes.append(f"{ind.key}: layer(s) {', '.join(ind.layers)} not loaded")
                continue
            if ind.kind == "zoning_attribute_score":
                values = _zoning_score(conn, ind)
            elif ind.kind == "polygon_attribute_mean":
                values = _attr_mean(conn, ind, growth=False)
            elif ind.kind == "polygon_attribute_growth":
                values = _attr_mean(conn, ind, growth=True)
            elif ind.kind == "layer_cover_share":
                values = _cover_share(conn)
            elif ind.kind == "feature_count_within":
                values = _count_within(conn, ind)
            elif ind.kind == "distance_to_nearest":
                values = _distance(conn, ind)
        for key, v in values.items():
            raw[key][ind.key] = v
        logger.info("zone indicator %s: %d/%d cells with a value", ind.key, len(values), len(cells))
    if raster_inds:
        if sample is None:
            notes.append("raster indicators skipped (no sampler or --skip-rasters)")
        else:
            _rasters(conn, raster_inds, sample, raster_labels or {}, raw, notes)
    for key in cells:
        raw.setdefault(key, {})
    return dict(raw), notes


def _rasters(
    conn: Connection,
    inds: list[Indicator],
    sample: SampleFn,
    labels: dict[str, dict[str, str]],
    raw: Raw,
    notes: list[str],
) -> None:
    rows = conn.execute(
        text(
            "SELECT key, ST_X(ST_Transform(c, 4326)) AS x, ST_Y(ST_Transform(c, 4326)) AS y "
            "FROM _zc ORDER BY key"
        )
    ).all()
    try:
        values = sample([(float(r.x), float(r.y)) for r in rows])
    except Exception as exc:  # network trouble must not lose the vector indicators
        notes.append(f"raster sampling failed: {type(exc).__name__}: {exc}")
        logger.error("raster sampling failed: %s", exc)
        return
    for ind in inds:
        layer = ind.layers[0]
        layer_labels = labels.get(layer, {})
        for r, v in zip(rows, values, strict=True):
            pix = v.get(layer)
            label = layer_labels.get(str(pix)) if pix not in (None, "", "NoData") else None
            if label is None or label not in ind.severity:
                continue
            raw[r.key][ind.key] = {"value": ind.severity[label], "class": label, "pixel": pix}


# --------------------------------------------------------------------------------------------
# Run
# --------------------------------------------------------------------------------------------
_INSERT_CELL = text(
    """
    INSERT INTO sig.zone_cell (run_id, cell_key, market, geom, land_area_m2, indicators,
                               scores, pillars, ioz)
    SELECT :run, c.key, :m, ST_Transform(c.g, 4326), ST_Area(c.land), CAST(:ind AS jsonb),
           CAST(:sc AS jsonb), CAST(:pi AS jsonb), CAST(:ioz AS jsonb)
    FROM _zc c WHERE c.key = :key
    """
)


def _previous_ioz(conn: Connection, market: str, profile: str) -> dict[str, float | None]:
    run = conn.execute(
        text(
            "SELECT id FROM sig.zone_run WHERE market = :m AND status IN ('ok', 'partial') "
            "ORDER BY finished_at DESC LIMIT 1"
        ),
        {"m": market},
    ).scalar_one_or_none()
    if run is None:
        return {}
    rows = conn.execute(
        text(
            "SELECT cell_key, (ioz->:p->>'score')::float AS s FROM sig.zone_cell WHERE run_id = :r"
        ),
        {"r": run, "p": profile},
    ).all()
    return {r.cell_key: r.s for r in rows}


def _audit(
    conn: Connection,
    entity_id: str,
    field: str | None,
    old: Any,
    new: Any,
    reason: str,
    confidence: float | None = None,
) -> None:
    conn.execute(
        text(
            "INSERT INTO sig.audit_log (actor, entity, entity_id, field, old_value, new_value, "
            "reason, confidence) VALUES ('zone_builder', 'zone_cell', :i, :f, "
            "CAST(:o AS jsonb), CAST(:n AS jsonb), :r, :c)"
        ),
        {
            "i": entity_id,
            "f": field,
            "o": json.dumps(old),
            "n": json.dumps(new),
            "r": reason,
            "c": confidence,
        },
    )


def build_zones(
    engine: Engine,
    cfg: ZoneConfig,
    market: str,
    srid: int,
    sample: SampleFn | None = None,
    raster_labels: dict[str, dict[str, str]] | None = None,
) -> dict[str, Any]:
    """Compute and store a new zone run; returns a short summary."""
    run_id = uuid.uuid4()
    grid = {
        "cell_edge_m": cfg.grid.cell_edge_m,
        "srid": srid,
        "kind": "ST_HexagonGrid",
        "study_area_layers": cfg.grid.study_area_layers,
    }
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO sig.zone_run (id, market, config_version, config_hash, grid) "
                "VALUES (:id, :m, :v, :h, CAST(:g AS jsonb))"
            ),
            {
                "id": run_id,
                "m": market,
                "v": str(cfg.version),
                "h": cfg.config_hash,
                "g": json.dumps(grid),
            },
        )
    try:
        with engine.begin() as conn:
            n = create_cells(conn, cfg, market, srid)
            raw, notes = compute_indicators(conn, cfg, market, srid, sample, raster_labels)
            for cell in raw.values():  # stamp how each value was obtained
                for key, v in cell.items():
                    ind = next(i for i in cfg.indicators if i.key == key)
                    v.setdefault("valuation", ind.valuation)
                    v.setdefault("confidence", VALUATION_CONFIDENCE[ind.valuation])
            scored = score_cells(cfg, raw)
            previous = _previous_ioz(conn, market, cfg.default_profile)
            changed = 0
            for key, s in scored.items():
                conn.execute(
                    _INSERT_CELL,
                    {
                        "run": run_id,
                        "m": market,
                        "key": key,
                        "ind": json.dumps(raw[key]),
                        "sc": json.dumps(s["scores"]),
                        "pi": json.dumps(s["pillars"]),
                        "ioz": json.dumps(s["ioz"]),
                    },
                )
                new = s["ioz"][cfg.default_profile]
                old = previous.get(key)
                if previous and (
                    (old is None) != (new["score"] is None)
                    or (
                        old is not None
                        and new["score"] is not None
                        and abs(new["score"] - old) >= AUDIT_MIN_CHANGE
                    )
                ):
                    changed += 1
                    _audit(
                        conn,
                        f"{market}:{key}",
                        f"ioz.{cfg.default_profile}",
                        old,
                        new["score"],
                        f"zone run {run_id}: indicators recomputed",
                        new["confidence"],
                    )
            _audit(
                conn,
                f"{market}:run:{run_id}",
                None,
                None,
                {"cells": n, "changed": changed, "notes": notes},
                f"zone run {run_id} (config v{cfg.version} {cfg.config_hash})",
            )
            conn.execute(
                text(
                    "UPDATE sig.zone_run SET status = :s, finished_at = clock_timestamp(), "
                    "n_cells = :n, notes = CAST(:notes AS jsonb) WHERE id = :id"
                ),
                {
                    "s": "partial" if notes else "ok",
                    "n": n,
                    "notes": json.dumps(notes),
                    "id": run_id,
                },
            )
    except Exception as exc:
        with engine.begin() as conn:
            conn.execute(
                text(
                    "UPDATE sig.zone_run SET status = 'failed', finished_at = clock_timestamp(), "
                    "error = :e WHERE id = :id"
                ),
                {"e": f"{type(exc).__name__}: {exc}"[:2000], "id": run_id},
            )
        raise
    logger.info("zone run %s: %d cells, %d changed, notes=%s", run_id, n, changed, notes)
    return {"run_id": str(run_id), "cells": n, "changed": changed, "notes": notes}
