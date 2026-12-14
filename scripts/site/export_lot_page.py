"""Export the data of an interactive lot evaluation page (one JSON file).

Inputs: the survey DXF (for the DEM and contours), the site reports written by
``core.site.survey_cli``, the dossier and the independent evaluation. Output: ``data.json``
with geometries in local metres (x east, y north from the drawing's south-west corner),
a down-sampled DEM for the 3D view, and the numbers the page shows.

Usage::

    python scripts/site/export_lot_page.py --dxf plan.dxf --out page/data.json \
        --report out/report_survey.json --report out/report_parcel_X.json \
        --dossier inbox/evaluations/dossier_ID.json \
        [--evaluation inbox/evaluations/done/evaluation_ID.json]
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

import numpy as np
import shapely
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from core.registry import load_adapters
from core.site import survey as sv


def _rings(geom: Any, ox: float, oy: float, tol: float) -> list[list[list[float]]]:
    """Polygon/line geometry -> list of coordinate lists in local metres (rounded)."""
    geom = geom.simplify(tol)
    out: list[list[list[float]]] = []
    parts = getattr(geom, "geoms", [geom])
    for p in parts:
        if p.is_empty:
            continue
        seqs = [p.exterior, *p.interiors] if p.geom_type == "Polygon" else [p]
        for s in seqs:
            out.append([[round(x - ox, 1), round(y - oy, 1)] for x, y in s.coords])
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dxf", required=True)
    ap.add_argument("--report", action="append", required=True)
    ap.add_argument("--dossier", required=True)
    ap.add_argument("--evaluation")
    ap.add_argument("--market", default="co_manizales")
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    load_adapters([args.market])
    from core.api.geo import market_info

    cfg = yaml.safe_load(Path(market_info(args.market).survey_file).read_text(encoding="utf-8"))
    crs = cfg["crs"]
    drawing = sv.read_dxf(args.dxf, crs, contour_layer_hint=cfg.get("contour_layer_hint", "CURVA"))
    dem = sv.build_dem(drawing.points, crs, 1.0)
    reports = [json.loads(Path(p).read_text(encoding="utf-8")) for p in args.report]
    dossier = json.loads(Path(args.dossier).read_text(encoding="utf-8"))

    lots = [sv.from_wgs84(r["site"]["geometry"], crs) for r in reports]
    view = shapely.union_all(lots).buffer(25)
    x0, y0, x1, y1 = view.bounds
    ox, oy = x0, y0

    # slope classes clipped to the view
    slopes = sv.slope_polygons(dem, cfg.get("slope_classes"), clip=view)
    contours = [
        {"z": z, "c": _rings(shapely.LineString(pts).intersection(view), ox, oy, 0.4)}
        for z, pts in drawing.contours
        if len(pts) > 1 and shapely.LineString(pts).intersects(view)
    ]

    # DEM for 3D: 2 m grid inside the view
    step = 2
    xs = dem.xs[::step]
    ys = dem.ys[::step]
    zz = dem.z[::step, ::step]
    cx = (xs >= x0) & (xs <= x1)
    cy = (ys >= y0) & (ys <= y1)
    zz = zz[np.ix_(cy, cx)]
    dem_out = {
        "x": [round(float(v - ox), 1) for v in xs[cx]],
        "y": [round(float(v - oy), 1) for v in ys[cy]],
        "z": [[None if not np.isfinite(v) else round(float(v), 1) for v in row] for row in zz],
    }

    variants = []
    for r, lot, (key, dv) in zip(reports, lots, dossier["variants"].items(), strict=True):
        g = r["areas"]["geometry"]
        variants.append(
            {
                "key": key,
                "name": r["site"]["name"],
                "lot": _rings(lot, ox, oy, 0.2),
                "free": _rings(sv.from_wgs84(g["free"], crs), ox, oy, 0.3) if g.get("free") else [],
                "restricted": _rings(sv.from_wgs84(g["restricted"], crs), ox, oy, 0.3)
                if g.get("restricted")
                else [],
                "areas": {k: v for k, v in r["areas"].items() if k != "geometry"},
                "overlays": [
                    {
                        k: o.get(k)
                        for k in (
                            "title",
                            "theme",
                            "norm_code",
                            "treatment",
                            "local_class",
                            "overlap_m2",
                            "legal_act",
                            "source_ref",
                        )
                    }
                    for o in r["overlays"]
                ],
                "survey": r.get("survey"),
                "terrain": r.get("terrain"),
                "context": r.get("context"),
                "comparables": r.get("comparables"),
                "valuation_default": r.get("valuation"),
                "valuation_adjusted": dv.get("residual_value_terrain_adjusted"),
                "summary": r.get("summary"),
            }
        )

    labels = [
        {"t": lab["text"], "x": round(lab["x"] - ox, 1), "y": round(lab["y"] - oy, 1)}
        for lab in drawing.labels
        if lab["layer"] in ("TEXTO1", "TEXTO2", "TEXTO3")
        and view.contains(shapely.Point(lab["x"], lab["y"]))
    ]
    hatches = [b for b in drawing.boundaries if b.kind == "hatch" and "LOTE" in b.layer.upper()]
    data = {
        "origin": {"crs": crs, "x": ox, "y": oy},
        "hatch": _rings(hatches[0].polygon, ox, oy, 0.2) if hatches else None,
        "size": [round(x1 - x0, 1), round(y1 - y0, 1)],
        "slopes": [
            {
                "label": s["label"],
                "from": s["from_pct"],
                "to": s["to_pct"],
                "r": _rings(s["geom"], ox, oy, 0.5),
            }
            for s in slopes
        ],
        "contours": contours,
        "labels": labels,
        "dem": dem_out,
        "variants": variants,
        "survey_settings": cfg,
        "valuation_globals": (variants[0]["valuation_default"] or {}).get("assumptions"),
        "market_evidence": dossier.get("market_evidence"),
        "open_questions": dossier.get("open_questions"),
        "survey_source": reports[0].get("survey", {}).get("source"),
        "evaluation": json.loads(Path(args.evaluation).read_text(encoding="utf-8"))
        if args.evaluation
        else None,
        "dossier_id": dossier["id"],
        "generated_at": dossier["created_at"],
    }
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(
        json.dumps(data, ensure_ascii=False, separators=(",", ":"), default=str), encoding="utf-8"
    )
    print(out, out.stat().st_size)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
