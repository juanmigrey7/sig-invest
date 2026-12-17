"""Analyse a lot from a topographic survey drawing (DXF) and attach the terrain to a site.

Usage (from the repo root)::

    python -m core.site.survey_cli --dxf data/x/plan.dxf --market co_manizales \
        --name "Lot (survey 2018)" --boundary-layer "ACHURADO LOTE" \
        --compare-parcel 170010101000004300001000000000 --out data/x/out --live

What it does:

1. reads the drawing (CRS and slope classes from the market's ``survey.yaml``);
2. builds a 1 m DEM from the survey TIN/contours;
3. stores the surveyed boundary (and, optionally, a cadastral parcel to compare) as sites and
   runs the normal area analysis (zoning, restrictions, context, value);
4. adds a ``survey`` block to each report: slope classes for the whole lot and for its free
   part, and the area that is free of restrictions AND below the buildable slope;
5. writes GeoJSON (slope classes, contours, boundaries), an OBJ mesh for Blender and a JSON
   summary to ``--out``.

DWG files must be converted first (LibreDWG): ``dwg2dxf -y -o plan.dxf plan.dwg``.
"""

from __future__ import annotations

import argparse
import json
import logging
from pathlib import Path
from typing import Any

import shapely
import yaml
from shapely.geometry import mapping

from core.api.geo import _resolve_parcel_id, market_info, metric_srid
from core.api.sites import build_analyzer
from core.db.session import get_engine
from core.registry import load_adapters
from core.site import store
from core.site import survey as sv

logger = logging.getLogger(__name__)


def load_survey_config(market: str) -> dict[str, Any]:
    """The market's survey settings (CRS of drawings, slope classes, thresholds)."""
    path = getattr(market_info(market), "survey_file", None)
    if not path or not Path(path).is_file():
        raise SystemExit(f"Market {market} has no survey.yaml")
    return yaml.safe_load(Path(path).read_text(encoding="utf-8"))


def terrain_block(
    dem: sv.DEM, lot: Any, free: Any | None, cfg: dict[str, Any], source: dict[str, Any]
) -> dict[str, Any]:
    """Survey terrain summary for one lot (drawing CRS geometries)."""
    classes = cfg.get("slope_classes") or sv.DEFAULT_SLOPE_CLASSES
    max_ok = float(cfg.get("max_buildable_slope_pct", 100))
    costly = float(cfg.get("costly_slope_pct", 50))
    block: dict[str, Any] = {
        "source": source,
        "thresholds": {"max_buildable_slope_pct": max_ok, "costly_slope_pct": costly},
        "whole": sv.slope_stats(dem, lot, classes),
        "below_max_slope_m2": sv.area_below(dem, lot, max_ok),
        "below_costly_slope_m2": sv.area_below(dem, lot, costly),
        "valuation": "estimated",
    }
    if free is not None and not free.is_empty:
        block["free"] = sv.slope_stats(dem, free, classes)
        block["free_below_max_slope_m2"] = sv.area_below(dem, free, max_ok)
        block["free_below_costly_slope_m2"] = sv.area_below(dem, free, costly)
    return block


def analyse_site(
    conn: Any,
    market: str,
    name: str,
    geometry_wgs84: dict[str, Any],
    *,
    origin: str,
    source_ref: str,
    parcel_codes: list[str] | None,
    live: bool,
) -> dict[str, Any]:
    """Create a site and run the standard analysis; returns the report (not yet saved)."""
    info = market_info(market)
    sid = store.create_site(
        conn,
        market=market,
        name=name,
        origin=origin,
        geometry=geometry_wgs84,
        srid=metric_srid(market),
        bbox=getattr(info, "bbox_wgs84", None),
        source_ref=source_ref,
        parcel_codes=parcel_codes or [],
    )
    site = store.get_site(conn, sid)
    analyzer = build_analyzer(market, live)
    report = analyzer.analyze(conn, site, live=live)
    return report


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--dxf", required=True)
    ap.add_argument("--market", default="co_manizales")
    ap.add_argument("--name", required=True)
    ap.add_argument("--boundary-layer", help="layer of the lot boundary (hatch or polyline)")
    ap.add_argument(
        "--boundary-geojson",
        help="lot boundary from a GeoJSON file (EPSG:4326) instead of the drawing, e.g. a "
        "boundary estimated from a photo; the drawing still provides the terrain",
    )
    ap.add_argument("--key", default="survey", help="key of the main lot in the outputs")
    ap.add_argument("--compare-parcel", action="append", default=[], help="cadastral code(s)")
    ap.add_argument("--out", required=True)
    ap.add_argument("--live", action="store_true", help="query the market's servers too")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")

    load_adapters([args.market])
    cfg = load_survey_config(args.market)
    crs = cfg["crs"]
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    drawing = sv.read_dxf(args.dxf, crs, contour_layer_hint=cfg.get("contour_layer_hint", "CURVA"))
    dem = sv.build_dem(drawing.points, crs, float(cfg.get("cell_m", 1.0)))
    source = {
        "file": Path(args.dxf).name,
        "crs": crs,
        "points": len(drawing.points),
        "point_source": drawing.point_source,
        "contours": len(drawing.contours),
        "method": f"linear TIN interpolation to a {dem.cell:g} m grid; slope = |grad z| x 100",
    }

    if args.boundary_geojson:
        gj = json.loads(Path(args.boundary_geojson).read_text(encoding="utf-8"))
        geom = gj.get("geometry", gj) if gj.get("type") == "Feature" else gj
        lot = sv.from_wgs84(geom, crs)
        lot_ref = f"boundary:{Path(args.boundary_geojson).name}"
    else:
        cands = [
            b
            for b in drawing.boundaries
            if not args.boundary_layer or b.layer == args.boundary_layer
        ]
        if not cands:
            raise SystemExit(f"No closed boundary on layer {args.boundary_layer!r}")
        lot = cands[0].polygon
        lot_ref = f"survey:{Path(args.dxf).name}#{cands[0].layer}"

    lots: list[tuple[str, Any, dict[str, Any]]] = []
    with get_engine().begin() as conn:
        rep = analyse_site(
            conn,
            args.market,
            args.name,
            mapping(sv.to_wgs84(lot, crs)),
            origin="geojson",
            source_ref=lot_ref,
            parcel_codes=None,
            live=args.live,
        )
        lots.append((args.key, lot, rep))
        for code in args.compare_parcel:
            pid = _resolve_parcel_id(conn, args.market, code)
            geom = store.parcels_geometry(conn, [pid])
            rep2 = analyse_site(
                conn,
                args.market,
                f"{args.name} - catastro {code}",
                geom,
                origin="parcels",
                source_ref=f"parcel:{code}",
                parcel_codes=[code],
                live=args.live,
            )
            lots.append((f"parcel_{code}", sv.from_wgs84(geom, crs), rep2))

        summary: dict[str, Any] = {"source": source, "lots": {}}
        for key, poly, report in lots:
            free_g = (report["areas"].get("geometry") or {}).get("free")
            free = sv.from_wgs84(free_g, crs) if free_g else None
            report["survey"] = terrain_block(dem, poly, free, cfg, source)
            report["analysis_id"] = store.save_analysis(
                conn, report["site"]["id"], report, {"live": args.live, "survey": source["file"]}
            )
            (out / f"report_{key}.json").write_text(
                json.dumps(report, ensure_ascii=False, indent=1, default=str), encoding="utf-8"
            )
            summary["lots"][key] = {
                "site_id": report["site"]["id"],
                "analysis_id": report["analysis_id"],
                "area_m2": report["areas"]["site_m2"],
                "free_m2": report["areas"]["free_m2"],
                "survey": report["survey"],
                "summary": report["summary"],
            }

    # vectors for the viewer / Google Earth / QGIS
    clip = shapely.union_all([p for _, p, _ in lots]).buffer(10)
    slopes = sv.slope_polygons(dem, cfg.get("slope_classes"), clip=clip)
    (out / "slope_classes.geojson").write_text(
        json.dumps(
            sv.feature_collection(
                [(s["geom"], {k: v for k, v in s.items() if k != "geom"}) for s in slopes], crs
            )
        ),
        encoding="utf-8",
    )
    (out / "contours_5m.geojson").write_text(
        json.dumps(sv.feature_collection(sv.contour_features(drawing, 5.0), crs)), encoding="utf-8"
    )
    (out / "boundaries.geojson").write_text(
        json.dumps(sv.feature_collection([(p, {"lot": k}) for k, p, _ in lots], crs)),
        encoding="utf-8",
    )
    mesh = sv.write_obj(dem, out / "terrain.obj", clip=clip)
    for k, p, _ in lots:
        sv.write_obj_outline(p, dem, out / f"outline_{k}.obj", mesh["origin"], k)
    summary["blender"] = mesh
    (out / "survey_summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=1, default=str), encoding="utf-8"
    )
    print(
        json.dumps(
            {k: {kk: v[kk] for kk in ("area_m2", "free_m2")} for k, v in summary["lots"].items()}
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
