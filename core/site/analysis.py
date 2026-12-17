"""Full analysis of an arbitrary area (drawn on the map or imported from Google Earth).

It repeats, automatically and for any polygon, the playbook first done by hand for the
validation lot (``lotes/METODO_ANALISIS_LOTE.md``):

1. geometry: area, perimeter, vertices;
2. cadastral parcels inside the area (assembly / "englobe" composition) and the share of the
   area that is not private land (roads, public space);
3. zoning and every loaded overlay, with the m2 and % of the area;
4. restriction union (risk + protection polygons, overlaps counted once) and the FREE area,
   also intersected with private land (lesson: a "free" strip can be the road itself);
5. terrain from raster-only layers (slope, landslide hazard/risk) sampled on a grid, for the
   whole area and for its free part (live, optional);
6. live context from the market adapter (cadastral land value zone, value capture, works,
   licensing activity, utilities) (optional);
7. nearby listings and auctions, price per m2 and a check for "is this very lot advertised?";
8. quick residual land value in three scenarios with an IC x cost sensitivity grid;
9. rule-based interpretation (traffic light, pros/cons, what to verify, next steps).

Every number carries whether it is observed or estimated and where it comes from.
"""

from __future__ import annotations

import json
import logging
import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, datetime
from statistics import median
from typing import Any

from sqlalchemy import text
from sqlalchemy.engine import Connection

from core.geo.raster_sample import RasterSampler, grid_points_for_geometry, summarize
from core.interpret.engine import Fact, interpret

from .valuation import ValuationConfig, value_site

logger = logging.getLogger(__name__)

RESTRICTION_THEMES = ("risk", "protection")
DEFAULT_MAX_POINTS = 60
METHOD = "rule-based (no LLM): PostGIS overlays + adapter rules; optional live sampling"


@dataclass
class SiteAnalyzer:
    """Dependencies of an analysis (all optional except the market and its metric CRS)."""

    market: str
    srid: int
    currency: str = "COP"
    interpretation: dict[str, Any] | None = None
    valuation: ValuationConfig | None = None
    comparables: dict[str, Any] = field(default_factory=dict)
    raster_sampler: RasterSampler | None = None
    context_provider: Any = None  # core.interfaces.SiteContextProvider

    def _exempt_classes(self) -> list[str]:
        """``layer_key|class`` pairs the adapter says are not restrictions (e.g. low hazard).

        Read from ``restriction_exempt_classes`` in the interpretation config:
        ``{layer_key: [class, ...]}``. Those polygons are still listed as overlays.
        """
        cfg = (self.interpretation or {}).get("restriction_exempt_classes") or {}
        return [f"{k}|{c}" for k, classes in cfg.items() for c in classes or []]

    # ------------------------------------------------------------------ main entry point
    def analyze(
        self,
        conn: Connection,
        site: dict[str, Any],
        *,
        live: bool = False,
        max_points: int = DEFAULT_MAX_POINTS,
    ) -> dict[str, Any]:
        """Build the report of one stored site (``store.get_site`` row)."""
        sid = str(site["id"])
        warnings: list[str] = []
        geom = self._geometry(conn, sid)
        parcels = self._parcels(conn, sid)
        areas = self._areas(conn, sid)
        overlays = self._overlays(conn, sid, areas["site_m2"])

        terrain: dict[str, Any] = {"status": "not_requested"}
        context: dict[str, Any] = {"status": "not_requested", "items": []}
        if live:
            terrain = self._terrain(conn, site, areas, max_points, warnings)
            context = self._context(conn, sid, warnings)

        comps = self._comparables(conn, sid, areas, parcels)
        valuation = None
        if self.valuation is not None:
            prices = [
                c["price_per_m2"]
                for c in comps["items"]
                if c["kind"] == "apartment" and c["channel"] == "listing" and c.get("price_per_m2")
            ]
            valuation = value_site(
                self.valuation, areas["buildable_m2"], areas["gross_private_m2"], prices
            )

        report: dict[str, Any] = {
            "site": {
                "id": sid,
                "name": site["name"],
                "origin": site["origin"],
                "source_ref": site.get("source_ref"),
                "parcel_codes": site.get("parcel_codes") or [],
                "market": self.market,
                **geom,
            },
            "parcels": parcels,
            "areas": areas,
            "overlays": overlays,
            "terrain": terrain,
            "context": context,
            "comparables": comps,
            "valuation": valuation,
        }
        report["interpretation"] = self._interpret(report)
        report["summary"] = self._summary(report)
        report["warnings"] = [*warnings, *self._standing_warnings(report)]
        report["generated_at"] = datetime.now(UTC).isoformat(timespec="seconds")
        report["options"] = {"live": live, "max_points": max_points}
        report["method"] = METHOD
        return report

    # ------------------------------------------------------------------ 1. geometry
    def _geometry(self, conn: Connection, sid: str) -> dict[str, Any]:
        row = conn.execute(
            text(
                """
                WITH s AS (SELECT geom, ST_Transform(geom, :srid) AS g FROM sig.site
                           WHERE id = CAST(:id AS uuid))
                SELECT ST_Area(g) AS area_m2, ST_Perimeter(g) AS perimeter_m,
                       ST_NPoints(geom) AS vertices, ST_NumGeometries(geom) AS parts,
                       ST_X(ST_PointOnSurface(geom)) AS lon, ST_Y(ST_PointOnSurface(geom)) AS lat,
                       ST_XMin(geom) AS x1, ST_YMin(geom) AS y1, ST_XMax(geom) AS x2,
                       ST_YMax(geom) AS y2, ST_AsGeoJSON(geom, 7)::json AS geometry
                FROM s
                """
            ),
            {"id": sid, "srid": self.srid},
        ).one()
        return {
            "area_m2": round(row.area_m2, 1),
            "area_ha": round(row.area_m2 / 10_000, 3),
            "perimeter_m": round(row.perimeter_m, 1),
            "vertices": row.vertices,
            "parts": row.parts,
            "point": [row.lon, row.lat],
            "bbox": [row.x1, row.y1, row.x2, row.y2],
            "geometry": row.geometry,
            "valuation": "estimated",
        }

    # ------------------------------------------------------------------ 2. parcels
    def _parcels(self, conn: Connection, sid: str) -> list[dict[str, Any]]:
        rows = conn.execute(
            text(
                """
                WITH s AS (SELECT geom, ST_Transform(geom, :srid) AS g FROM sig.site
                           WHERE id = CAST(:id AS uuid)),
                u AS (SELECT ST_Union(ST_CollectionExtract(
                             ST_Intersection(s.g, ST_Transform(z.geom, :srid)), 3)) AS g
                      FROM s JOIN sig.zoning_rule z
                        ON z.market = :m AND ST_Dimension(z.geom) = 2
                       AND ST_Intersects(z.geom, s.geom)
                      WHERE z.theme = ANY(:themes)
                        AND NOT (z.layer_key || '|' || COALESCE(z.local_class, ''))
                            = ANY(:exempt)
                        AND (z.valid_to IS NULL OR z.valid_to >= current_date))
                SELECT p.npn, p.local_id, p.area_m2, p.area_reported_m2,
                       (SELECT json_object_agg(i.kind, i.value) FROM sig.parcel_identifier i
                         WHERE i.parcel_id = p.id) AS identifiers,
                       ST_Area(x.g) AS overlap_m2,
                       ST_Area(CASE WHEN u.g IS NULL THEN x.g
                                    ELSE ST_Difference(x.g, u.g) END) AS free_m2
                FROM s CROSS JOIN u
                JOIN sig.parcel p ON p.market = :m AND ST_Intersects(p.geom, s.geom)
                CROSS JOIN LATERAL (SELECT ST_CollectionExtract(
                    ST_Intersection(s.g, ST_Transform(p.geom, :srid)), 3) AS g) x
                ORDER BY overlap_m2 DESC
                """
            ),
            {
                "id": sid,
                "srid": self.srid,
                "m": self.market,
                "themes": list(RESTRICTION_THEMES),
                "exempt": self._exempt_classes(),
            },
        ).all()
        out = []
        for r in rows:
            if not r.overlap_m2 or r.overlap_m2 < 1.0:
                continue
            ids = r.identifiers or {}
            out.append(
                {
                    "npn": r.npn,
                    "local_id": r.local_id,
                    "matricula": ids.get("matricula"),
                    "parcel_area_m2": round(r.area_m2, 1) if r.area_m2 else None,
                    "area_reported_m2": r.area_reported_m2,
                    "overlap_m2": round(r.overlap_m2, 1),
                    "pct_of_parcel": round(100 * r.overlap_m2 / r.area_m2, 1)
                    if r.area_m2
                    else None,
                    "free_m2": round(r.free_m2 or 0, 1),
                    "valuation": "estimated",
                }
            )
        return out

    # ------------------------------------------------------------------ 3. overlays
    def _overlays(self, conn: Connection, sid: str, site_m2: float) -> list[dict[str, Any]]:
        from core.api.geo import _dedupe_lines, _overlay  # shared formatting of overlays

        rows = conn.execute(
            text(
                """
                WITH s AS (SELECT geom, ST_Transform(geom, :srid) AS g FROM sig.site
                           WHERE id = CAST(:id AS uuid))
                SELECT z.layer_key, l.title, z.theme, z.plan_code, z.local_class,
                       z.canonical_class, z.treatment, z.norm_code, z.sub_norm_code,
                       z.legal_act, z.source_ref, z.retrieved_at, z.attributes,
                       CASE WHEN ST_Dimension(z.geom) = 2
                            THEN ST_Area(ST_Intersection(s.g, ST_Transform(z.geom, :srid)))
                       END AS overlap_m2,
                       CASE WHEN ST_Dimension(z.geom) = 1
                            THEN ST_Distance(s.g, ST_Transform(z.geom, :srid)) END AS distance_m
                FROM s JOIN sig.zoning_rule z
                  ON z.market = :m AND (
                     (ST_Dimension(z.geom) = 2 AND ST_Intersects(z.geom, s.geom))
                  OR (ST_Dimension(z.geom) = 1 AND ST_DWithin(z.geom, s.geom, 0.0005)))
                JOIN sig.layer l ON l.key = z.layer_key
                WHERE z.valid_to IS NULL OR z.valid_to >= current_date
                ORDER BY z.theme, z.layer_key
                """
            ),
            {"id": sid, "srid": self.srid, "m": self.market},
        )
        items = [_overlay(dict(r._mapping), site_m2) for r in rows]
        out = _dedupe_lines([o for o in items if o])
        return [
            {k: (v.isoformat() if hasattr(v, "isoformat") else v) for k, v in o.items()}
            for o in out
        ]

    # ------------------------------------------------------------------ 4. free area
    def _areas(self, conn: Connection, sid: str) -> dict[str, Any]:
        row = conn.execute(
            text(
                """
                WITH s AS (SELECT geom, ST_Transform(geom, :srid) AS g FROM sig.site
                           WHERE id = CAST(:id AS uuid)),
                u AS (SELECT ST_Union(ST_CollectionExtract(
                             ST_Intersection(s.g, ST_Transform(z.geom, :srid)), 3)) AS g,
                             array_agg(DISTINCT z.layer_key ORDER BY z.layer_key) AS layers
                      FROM s JOIN sig.zoning_rule z
                        ON z.market = :m AND ST_Dimension(z.geom) = 2
                       AND ST_Intersects(z.geom, s.geom)
                      WHERE z.theme = ANY(:themes)
                        AND NOT (z.layer_key || '|' || COALESCE(z.local_class, ''))
                            = ANY(:exempt)
                        AND (z.valid_to IS NULL OR z.valid_to >= current_date)),
                pc AS (SELECT ST_Union(ST_CollectionExtract(
                              ST_Intersection(s.g, ST_Transform(p.geom, :srid)), 3)) AS g
                       FROM s JOIN sig.parcel p
                         ON p.market = :m AND ST_Intersects(p.geom, s.geom)),
                f AS (SELECT CASE WHEN u.g IS NULL THEN s.g ELSE ST_Difference(s.g, u.g) END
                             AS g FROM s, u),
                fp AS (SELECT CASE WHEN pc.g IS NULL THEN NULL
                                   ELSE ST_Intersection(f.g, pc.g) END AS g FROM f, pc)
                SELECT ST_Area(s.g) AS site_m2, COALESCE(ST_Area(u.g), 0) AS restricted_m2,
                       ST_Area(f.g) AS free_m2, COALESCE(ST_Area(pc.g), 0) AS parcels_m2,
                       COALESCE(ST_Area(fp.g), 0) AS free_private_m2, u.layers,
                       ST_AsGeoJSON(ST_Transform(ST_CollectionExtract(
                           ST_MakeValid(f.g), 3), 4326), 7) AS free_geojson,
                       ST_AsGeoJSON(ST_Transform(ST_CollectionExtract(
                           ST_MakeValid(u.g), 3), 4326), 7) AS restricted_geojson,
                       ST_AsGeoJSON(ST_Transform(ST_CollectionExtract(
                           ST_MakeValid(fp.g), 3), 4326), 7) AS free_private_geojson
                FROM s, u, pc, f, fp
                """
            ),
            {
                "id": sid,
                "srid": self.srid,
                "m": self.market,
                "themes": list(RESTRICTION_THEMES),
                "exempt": self._exempt_classes(),
            },
        ).one()
        site_m2 = row.site_m2 or 0.0
        has_parcels = row.parcels_m2 > 1.0
        buildable = row.free_private_m2 if has_parcels else row.free_m2
        gross = row.parcels_m2 if has_parcels else site_m2

        def pct(x: float) -> float | None:
            return round(100 * x / site_m2, 1) if site_m2 else None

        def geo(s: str | None) -> Any:
            g = json.loads(s) if s else None
            return g if g and g.get("coordinates") else None

        return {
            "site_m2": round(site_m2, 1),
            "restricted_m2": round(row.restricted_m2, 1),
            "restricted_pct": pct(row.restricted_m2),
            "free_m2": round(row.free_m2, 1),
            "free_pct": pct(row.free_m2),
            "private_m2": round(row.parcels_m2, 1),
            "private_pct": pct(row.parcels_m2),
            "non_private_m2": round(max(0.0, site_m2 - row.parcels_m2), 1),
            "free_private_m2": round(row.free_private_m2, 1),
            "buildable_m2": round(buildable, 1),
            "gross_private_m2": round(gross, 1),
            "restriction_layers": [k for k in (row.layers or []) if k],
            "themes": list(RESTRICTION_THEMES),
            "geometry": {
                "free": geo(row.free_geojson),
                "restricted": geo(row.restricted_geojson),
                "free_private": geo(row.free_private_geojson),
            },
            "valuation": "estimated",
            "note": (
                "Área libre = área trazada menos la unión de restricciones poligonales de riesgo "
                "y protección cargadas. 'Aprovechable' = libre y dentro de predios privados "
                "(excluye vías y espacio público). No descuenta retiros viales, aislamientos ni "
                "pendientes: ver la sección de terreno."
            ),
        }

    # ------------------------------------------------------------------ 5. terrain
    def _terrain(
        self,
        conn: Connection,
        site: dict[str, Any],
        areas: dict[str, Any],
        max_points: int,
        warnings: list[str],
    ) -> dict[str, Any]:
        if self.raster_sampler is None:
            return {"status": "unavailable", "layers": []}
        geojson = json.dumps(site["geometry"])
        points, spacing = grid_points_for_geometry(conn, geojson, self.srid, max_points)
        free = areas["geometry"]["free"]
        in_free = [False] * len(points)
        if free and points:
            mp = {"type": "MultiPoint", "coordinates": [list(p) for p in points]}
            rows = conn.execute(
                text(
                    """
                    SELECT (d).path[1] AS i,
                           ST_Within((d).geom, ST_SetSRID(ST_GeomFromGeoJSON(:f), 4326)) AS w
                    FROM (SELECT ST_Dump(ST_SetSRID(ST_GeomFromGeoJSON(:p), 4326)) AS d) q
                    """
                ),
                {"p": json.dumps(mp), "f": json.dumps(free)},
            ).all()
            for r in rows:
                in_free[r.i - 1] = bool(r.w)
        try:
            values = self.raster_sampler.sample_points(points)
        except Exception as exc:  # network / server problems must not kill the report
            logger.warning("raster sampling failed: %s", exc)
            warnings.append(
                "No se pudo consultar el servidor municipal para pendientes y amenaza "
                f"({type(exc).__name__}). Repita el análisis desde el computador de la casa."
            )
            return {"status": f"error: {type(exc).__name__}", "layers": []}
        layers = []
        for layer in self.raster_sampler.raster_layers():
            vals = [v.get(layer.key) for v in values]
            whole = summarize(layer, vals)
            free_s = summarize(layer, [v for v, f in zip(vals, in_free, strict=True) if f])
            layers.append(
                {
                    "layer_key": layer.key,
                    "title": layer.title,
                    "canonical": layer.canonical,
                    "source_ref": layer.source_ref,
                    "labels_status": layer.labels_status,
                    "whole": whole,
                    "free": free_s,
                }
            )
        return {
            "status": "ok",
            "n_points": len(points),
            "n_points_free": sum(in_free),
            "spacing_m": spacing,
            "method": f"identify at {len(points)} grid points (spacing ~{spacing} m)",
            "layers": layers,
            "valuation": "estimated",
        }

    # ------------------------------------------------------------------ 6. context
    def _context(self, conn: Connection, sid: str, warnings: list[str]) -> dict[str, Any]:
        if self.context_provider is None:
            return {"status": "unavailable", "items": []}
        simple = conn.execute(
            text(
                "SELECT ST_AsGeoJSON(ST_SimplifyPreserveTopology(geom, 0.00002), 7) "
                "FROM sig.site WHERE id = CAST(:id AS uuid)"
            ),
            {"id": sid},
        ).scalar_one()
        try:
            items = self.context_provider.context(json.loads(simple))
        except Exception as exc:  # provider contract says no raise; be defensive anyway
            logger.warning("site context failed: %s", exc)
            warnings.append(f"No se pudo leer el contexto del servidor municipal ({exc}).")
            return {"status": f"error: {type(exc).__name__}", "items": []}
        failed = [i for i in items if i.get("status") != "ok"]
        if failed and len(failed) == len(items):
            warnings.append(
                "Ninguna consulta de contexto respondió (servidor municipal no accesible desde "
                "este equipo). Repita el análisis desde el computador de la casa."
            )
        return {"status": "ok" if len(failed) < len(items) else "error", "items": items}

    # ------------------------------------------------------------------ 7. comparables
    def _comparables(
        self, conn: Connection, sid: str, areas: dict[str, Any], parcels: list[dict[str, Any]]
    ) -> dict[str, Any]:
        cfg = self.comparables or {}
        radius = float(cfg.get("radius_m", 1500))
        rows = conn.execute(
            text(
                """
                WITH s AS (SELECT ST_Transform(geom, :srid) AS g FROM sig.site
                           WHERE id = CAST(:id AS uuid))
                SELECT p.id, p.kind, p.channel, p.status, p.area_built_m2, p.area_land_m2,
                       p.price, p.geocode_method, p.geocode_confidence, p.address_norm,
                       p.source_ref, p.last_seen, ST_X(p.point) AS lon, ST_Y(p.point) AS lat,
                       ST_Distance(ST_Transform(p.point, :srid), s.g) AS distance_m,
                       d.portal, d.url, d.barrio, d.estrato
                FROM s JOIN sig.property p
                  ON p.market = :m AND p.point IS NOT NULL
                 AND ST_DWithin(ST_Transform(p.point, :srid), s.g, :r)
                LEFT JOIN sig.listing_detail d ON d.property_id = p.id
                WHERE p.channel IN ('listing', 'auction')
                ORDER BY distance_m LIMIT 300
                """
            ),
            {"id": sid, "srid": self.srid, "m": self.market, "r": radius},
        ).all()
        items = []
        for r in rows:
            price_obj = r.price or {}
            key = "asking" if r.channel == "listing" else "appraisal"
            amount = (price_obj.get(key) or {}).get("amount")
            amount = float(amount) if amount not in (None, "") else None
            area = (
                r.area_built_m2
                if r.kind in ("apartment", "house", "office", "commercial")
                else (r.area_land_m2 or r.area_built_m2)
            )
            area = area or r.area_built_m2 or r.area_land_m2
            items.append(
                {
                    "id": str(r.id),
                    "kind": r.kind,
                    "channel": r.channel,
                    "status": r.status,
                    "price": amount,
                    "price_type": key,
                    "area_m2": area,
                    "area_land_m2": r.area_land_m2,
                    "price_per_m2": round(amount / area) if amount and area else None,
                    "distance_m": round(r.distance_m),
                    "barrio": r.barrio,
                    "estrato": r.estrato,
                    "portal": r.portal,
                    "url": r.url,
                    "source_ref": r.source_ref,
                    "geocode_method": r.geocode_method,
                    "geocode_confidence": r.geocode_confidence,
                    "last_seen": r.last_seen.isoformat() if r.last_seen else None,
                    "lon": r.lon,
                    "lat": r.lat,
                    "valuation": "observed",
                }
            )
        same = self._same_lot(items, areas, parcels, cfg)
        same_ids = {s["id"] for s in same}  # never compare the lot with its own ad
        stats = {}
        for kind in ("lot", "apartment", "house"):
            vals = [
                i["price_per_m2"]
                for i in items
                if i["kind"] == kind
                and i["channel"] == "listing"
                and i["price_per_m2"]
                and i["id"] not in same_ids
            ]
            if vals:
                stats[kind] = {
                    "n": len(vals),
                    "median_m2": round(median(vals)),
                    "min_m2": round(min(vals)),
                    "max_m2": round(max(vals)),
                }
        return {
            "radius_m": radius,
            "counts": dict(Counter(f"{i['channel']}:{i['kind']}" for i in items)),
            "stats": stats,
            "possible_same_lot": same,
            "items": items[:60],
            "label": "Precio pedido en anuncios (no es precio de cierre); avalúo en remates.",
        }

    @staticmethod
    def _same_lot(
        items: list[dict[str, Any]],
        areas: dict[str, Any],
        parcels: list[dict[str, Any]],
        cfg: dict[str, Any],
    ) -> list[dict[str, Any]]:
        """Lot ads close by whose land area matches the area or one of its parcels."""
        tol = float(cfg.get("same_lot_area_tolerance", 0.05))
        near = float(cfg.get("same_lot_radius_m", 400))
        targets = [areas["site_m2"], areas["gross_private_m2"]] + [
            a for p in parcels for a in (p.get("parcel_area_m2"), p.get("area_reported_m2")) if a
        ]
        out = []
        for i in items:
            land = i.get("area_land_m2") or (i["area_m2"] if i["kind"] in ("lot", "farm") else None)
            if i["kind"] not in ("lot", "farm") or not land or i["distance_m"] > near:
                continue
            match = next((t for t in targets if t and abs(land - t) / t <= tol), None)
            if match:
                out.append(
                    {
                        **i,
                        "matched_area_m2": round(match, 1),
                        "diff_pct": round(100 * (land - match) / match, 1),
                    }
                )
        return out

    # ------------------------------------------------------------------ 8. interpretation
    def _interpret(self, report: dict[str, Any]) -> dict[str, Any] | None:
        if not self.interpretation:
            return None
        areas = report["areas"]
        props = {
            "area_m2": areas["site_m2"],
            "overlays": report["overlays"],
            "restrictions": {
                "union_m2": areas["restricted_m2"],
                "free_m2": areas["free_m2"],
                "union_pct": areas["restricted_pct"],
                "layers": areas["restriction_layers"],
            },
            "raster_samples": [
                {
                    "layer_key": lyr["layer_key"],
                    "source_ref": lyr["source_ref"],
                    "method": report["terrain"].get("method", ""),
                    "n_points": lyr["whole"]["n_with_data"],
                    "labels_status": lyr["labels_status"],
                    "distribution": lyr["whole"]["distribution"],
                }
                for lyr in report["terrain"].get("layers", [])
                if lyr["whole"]["n_with_data"]
            ],
        }
        return interpret(props, self.interpretation, extra_facts=site_facts(report))

    # ------------------------------------------------------------------ 9. summary
    @staticmethod
    def _summary(report: dict[str, Any]) -> dict[str, Any]:
        areas = report["areas"]
        interp = report.get("interpretation") or {}
        val = report.get("valuation") or {}
        base = (val.get("scenarios") or {}).get("base") or {}
        zoning = sorted(
            (o for o in report["overlays"] if o.get("theme") == "zoning"),
            key=lambda o: -(o.get("overlap_m2") or 0),
        )
        return {
            "color": (interp.get("semaforo") or {}).get("color"),
            "headline": interp.get("headline"),
            "area_m2": areas["site_m2"],
            "buildable_m2": areas["buildable_m2"],
            "restricted_pct": areas["restricted_pct"],
            "parcels": len(report["parcels"]),
            "norm": zoning[0].get("norm_code") if zoning else None,
            "land_base_per_m2": base.get("land_per_gross_m2"),
            "land_base_pv_per_m2": base.get("pv_per_gross_m2"),
            "currency": val.get("currency"),
        }

    @staticmethod
    def _standing_warnings(report: dict[str, Any]) -> list[str]:
        out = [
            "Información de referencia calculada con capas públicas: no reemplaza el concepto "
            "de norma, el certificado de tradición, el levantamiento topográfico ni el estudio "
            "geotécnico."
        ]
        if report["terrain"].get("status") == "not_requested":
            out.append(
                "Pendientes, amenaza por deslizamiento y contexto (valor catastral, obras) no se "
                "consultaron: active 'Consultar servidor municipal' para incluirlos."
            )
        if report["comparables"]["possible_same_lot"]:
            out.append(
                "Hay anuncios de lotes cercanos con un área casi igual: podría ser este mismo "
                "lote publicado. Revíselos antes de usarlos como comparables."
            )
        return out


# ---------------------------------------------------------------------- facts for the rules

_RANGE = re.compile(r"(\d+(?:[.,]\d+)?)")


def _slope_share(dist: dict[str, float], threshold: float) -> float | None:
    """Share of points whose slope class starts at or above ``threshold``."""
    if not dist:
        return None
    total = 0.0
    for label, pct in dist.items():
        m = _RANGE.search(label)
        if m and float(m.group(1).replace(",", ".")) >= threshold:
            total += pct
    return round(total, 1)


def site_facts(report: dict[str, Any]) -> dict[str, Fact]:
    """Extra facts only an area analysis has (assembly, private share, slope, value)."""
    facts: dict[str, Fact] = {}

    def put(key: str, value: Any, valuation: str, source: str) -> None:
        if value is not None and value != "":
            facts[key] = Fact(key, value, valuation, source)

    a = report["areas"]
    put("site.area_m2", a["site_m2"], "estimated", "drawn polygon (metric CRS)")
    put("site.parcel_count", len(report["parcels"]), "estimated", "sig.parcel overlay")
    if report["parcels"]:
        put(
            "site.non_private_pct",
            round(100 - (a["private_pct"] or 0), 1),
            "estimated",
            "site minus cadastral parcels",
        )
        put(
            "site.non_private_m2",
            round(a["non_private_m2"]),
            "estimated",
            "site minus cadastral parcels",
        )
    put(
        "site.buildable_m2",
        round(a["buildable_m2"]),
        "estimated",
        "free of restrictions and inside private parcels",
    )
    partial = [p for p in report["parcels"] if (p.get("pct_of_parcel") or 100) < 90]
    if partial:
        put("site.partial_parcels", len(partial), "estimated", "sig.parcel overlay")

    for lyr in report["terrain"].get("layers", []):
        if lyr["canonical"] == "slope":
            src = f"{lyr['source_ref']} ({report['terrain'].get('method')})"
            put("slope.gt30_pct", _slope_share(lyr["whole"]["distribution"], 30), "estimated", src)
            put(
                "slope.free_gt30_pct",
                _slope_share(lyr["free"]["distribution"], 30),
                "estimated",
                src,
            )
            put(
                "slope.free_gt40_pct",
                _slope_share(lyr["free"]["distribution"], 40),
                "estimated",
                src,
            )
        if lyr["canonical"] == "landslide_hazard":
            src = lyr["source_ref"]
            put("hazard.free_high_pct", lyr["free"]["distribution"].get("high"), "estimated", src)

    for item in report["context"].get("items", []):
        if item.get("status") != "ok" or item.get("value") is None:
            continue
        if isinstance(item["value"], list):
            vals = [v["value"] for v in item["value"] if isinstance(v.get("value"), int | float)]
            if vals:
                put(f"context.{item['key']}.max", max(vals), "observed", item["source_ref"])
        else:
            put(f"context.{item['key']}", item["value"], "observed", item["source_ref"])

    comps = report["comparables"]
    if comps["possible_same_lot"]:
        put(
            "comparables.same_lot_count",
            len(comps["possible_same_lot"]),
            "observed",
            "sig.property listings",
        )
    for kind, s in comps["stats"].items():
        put(f"comparables.{kind}.median_m2", s["median_m2"], "observed", "sig.property listings")
        put(f"comparables.{kind}.n", s["n"], "observed", "sig.property listings")
    auctions = [i for i in comps["items"] if i["channel"] == "auction"]
    if auctions:
        put("comparables.auctions_n", len(auctions), "observed", "sig.property auctions")

    val = report.get("valuation") or {}
    base = (val.get("scenarios") or {}).get("base")
    if base:
        put("valuation.base_per_m2", base["land_per_gross_m2"], "estimated", "core/site/valuation")
        put("valuation.base_pv_per_m2", base["pv_per_gross_m2"], "estimated", "core/site/valuation")
        put("valuation.base_total", base["land_value"], "estimated", "core/site/valuation")
        put(
            "valuation.price_source",
            val["price_basis"]["source"],
            "estimated",
            "core/site/valuation",
        )
        cons = val["scenarios"]["conservador"]
        opt = val["scenarios"]["optimista"]
        put("valuation.low_per_m2", cons["land_per_gross_m2"], "estimated", "core/site/valuation")
        put("valuation.high_per_m2", opt["land_per_gross_m2"], "estimated", "core/site/valuation")
    return facts
