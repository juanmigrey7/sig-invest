"""CAD plans in a dossier: DWG -> DXF (LibreDWG), then terrain, slopes and boundaries.

Reuses ``core.site.survey`` (the topographic-survey reader). What is added here:

* conversion of DWG with the LibreDWG ``dwg2dxf`` tool (path from ``SIG_LIBREDWG_DIR``,
  default ``data/tools/libredwg``; never downloaded automatically);
* detection of the drawing's coordinate system among the market's candidates (a plan whose
  extent does not land inside the market's region with any candidate is reported, not
  guessed);
* plans without 3D data are accepted: boundaries and text labels are still extracted;
* outputs for the viewer in ``_derived/<file>/``: ``boundaries.geojson``, ``slope_classes``,
  ``contours_5m`` and ``summary.json`` (slope statistics of the dossier boundary and of its
  restriction-free land, and the shares the evaluator uses).

Everything computed here is an ESTIMATE derived from the drawing (the drawing itself is the
observed source).
"""

from __future__ import annotations

import json
import logging
import os
import subprocess
from pathlib import Path
from typing import Any

import shapely
from pyproj import Transformer
from shapely.geometry import mapping, shape

from core.site import survey as sv

logger = logging.getLogger(__name__)

DEFAULT_TOOLS = Path(__file__).resolve().parents[2] / "data" / "tools" / "libredwg"
MAX_SLOPE_POLY_M = 2500.0  # skip slope polygons for drawings wider than this (memory)
CLUSTER_RADIUS_M = 4000.0  # geometry farther than this from the plan's median is ignored


class CadError(ValueError):
    """The plan cannot be converted or read."""


def dwg2dxf_path() -> Path:
    """Location of LibreDWG's ``dwg2dxf`` (``SIG_LIBREDWG_DIR`` overrides the default)."""
    base = Path(os.environ.get("SIG_LIBREDWG_DIR") or DEFAULT_TOOLS)
    for name in ("dwg2dxf.exe", "dwg2dxf", "bin/dwg2dxf.exe", "bin/dwg2dxf"):
        if (base / name).is_file():
            return base / name
    raise CadError(
        f"LibreDWG dwg2dxf not found in {base}. Install LibreDWG there or set SIG_LIBREDWG_DIR."
    )


def to_dxf(src: Path, out_dir: Path) -> Path:
    """DWG -> DXF (cached: converted again only when the DWG is newer)."""
    if src.suffix.lower() == ".dxf":
        return src
    out_dir.mkdir(parents=True, exist_ok=True)
    dxf = out_dir / "drawing.dxf"
    if dxf.is_file() and dxf.stat().st_mtime >= src.stat().st_mtime:
        return dxf
    cmd = [str(dwg2dxf_path()), "-y", "-o", str(dxf), str(src)]
    try:
        res = subprocess.run(  # noqa: S603 - fixed tool, file paths only
            cmd, capture_output=True, text=True, timeout=600, check=False
        )
    except subprocess.TimeoutExpired as exc:
        raise CadError("DWG conversion took more than 10 minutes") from exc
    if not dxf.is_file() or dxf.stat().st_size == 0:
        raise CadError(f"dwg2dxf failed ({res.returncode}): {res.stderr.strip()[-400:]}")
    if res.returncode:
        logger.warning(
            "dwg2dxf exit %s on %s (output kept): %s", res.returncode, src, res.stderr[-300:]
        )
    return dxf


def _probe_center(dxf: Path) -> tuple[float, float] | None:
    """Median x/y of the drawing's geometry (robust to stray objects far from the site).

    Plans often carry a few objects in another grid or at the origin; a bounding-box centre
    would then land nowhere, the median of the vertices lands on the site.
    """
    import ezdxf
    import numpy as np
    from ezdxf import recover

    try:
        doc, _ = recover.readfile(str(dxf))
    except (OSError, ezdxf.DXFStructureError) as exc:
        raise CadError(f"Cannot read DXF: {exc}") from exc
    pts: list[tuple[float, float]] = []
    for e in doc.modelspace():
        kind = e.dxftype()
        if kind == "LINE":
            pts.append((e.dxf.start.x, e.dxf.start.y))
        elif kind == "LWPOLYLINE":
            pts.extend((p[0], p[1]) for p in list(e.get_points())[:5])
        elif kind == "POLYLINE":
            pts.extend((v.dxf.location.x, v.dxf.location.y) for v in list(e.vertices)[:5])
        elif kind in ("INSERT", "TEXT", "MTEXT", "CIRCLE"):
            loc = e.dxf.insert if kind != "CIRCLE" else e.dxf.center
            pts.append((loc.x, loc.y))
    if not pts:
        return None
    arr = np.array(pts)
    return float(np.median(arr[:, 0])), float(np.median(arr[:, 1]))


def detect_crs(
    center: tuple[float, float] | None,
    candidates: list[str],
    region_bbox: list[float] | None,
) -> tuple[str | None, list[dict[str, Any]]]:
    """First candidate CRS that places ``center`` inside ``region_bbox`` (lon/lat).

    Candidates are EPSG codes or PROJ strings (for known mislabelled local grids).
    """
    tried: list[dict[str, Any]] = []
    if not center:
        return None, tried
    cx, cy = center
    for crs in candidates:
        try:
            lon, lat = Transformer.from_crs(crs, "EPSG:4326", always_xy=True).transform(cx, cy)
        except Exception as exc:  # pyproj raises several types; record and try the next one
            tried.append({"crs": crs, "error": type(exc).__name__})
            continue
        inside = bool(
            region_bbox
            and region_bbox[0] <= lon <= region_bbox[2]
            and region_bbox[1] <= lat <= region_bbox[3]
        )
        tried.append({"crs": crs, "lon": round(lon, 5), "lat": round(lat, 5), "inside": inside})
        if inside:
            return crs, tried
    return None, tried


def keep_near(drawing: sv.SurveyDrawing, center: tuple[float, float], radius: float) -> int:
    """Drop geometry farther than ``radius`` from ``center`` (in place); returns items dropped."""
    import numpy as np
    from shapely.geometry import Point

    cx, cy = center
    before = len(drawing.points) + len(drawing.contours) + len(drawing.boundaries)
    if len(drawing.points):
        d = np.hypot(drawing.points[:, 0] - cx, drawing.points[:, 1] - cy)
        drawing.points = drawing.points[d <= radius]
    drawing.contours = [
        (z, pts)
        for z, pts in drawing.contours
        if abs(pts[0][0] - cx) + abs(pts[0][1] - cy) <= radius
    ]
    zone = Point(cx, cy).buffer(radius)
    drawing.boundaries = [b for b in drawing.boundaries if b.polygon.within(zone)]
    drawing.labels = [
        lb for lb in drawing.labels if abs(lb["x"] - cx) + abs(lb["y"] - cy) <= 2 * radius
    ]
    if drawing.points.size == 0:
        drawing.point_source = "none"
    return before - (len(drawing.points) + len(drawing.contours) + len(drawing.boundaries))


def _shares(free_m2: float, below_max: float, below_costly: float) -> dict[str, Any]:
    """Usable share of the free land and steep share of the usable land."""
    if not free_m2:
        return {}
    usable = below_max
    return {
        "usable_share": round(min(1.0, usable / free_m2), 3),
        "steep_share": round(max(0.0, (usable - below_costly) / usable), 3) if usable else 0.0,
    }


def process_plan(
    src: Path,
    out_dir: Path,
    cfg: dict[str, Any],
    *,
    boundary_wgs84: dict[str, Any] | None = None,
    free_wgs84: dict[str, Any] | None = None,
    crs: str | None = None,
) -> dict[str, Any]:
    """Convert and analyse one plan. Returns (and writes) ``summary.json``.

    ``cfg`` is the market's ``survey.yaml``. ``boundary_wgs84`` / ``free_wgs84`` are the
    dossier's lot and its restriction-free land (GeoJSON geometries, EPSG:4326), if known.
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    dxf = to_dxf(src, out_dir)
    candidates = [crs] if crs else (cfg.get("crs_candidates") or [cfg["crs"]])
    center = _probe_center(dxf)
    found, tried = detect_crs(center, candidates, cfg.get("region_bbox_wgs84"))
    summary: dict[str, Any] = {
        "file": src.name,
        "dxf": dxf.name,
        "crs": found,
        "crs_tried": tried,
        "valuation": "estimated",
    }
    if not found:
        summary["error"] = (
            "No se pudo ubicar el plano: sus coordenadas no caen en la región del mercado con "
            "ningún sistema conocido. Puede ser un plano sin georreferenciar."
        )
        _write(out_dir / "summary.json", summary)
        return summary

    hints = cfg.get("contour_layer_hints") or [cfg.get("contour_layer_hint", "CURVA")]
    drawing = sv.read_dxf(dxf, found, contour_layer_hint=hints, require_terrain=False)
    summary["dropped_far_objects"] = keep_near(drawing, center, CLUSTER_RADIUS_M)
    summary["layers"] = dict(sorted(drawing.layers.items(), key=lambda kv: -kv[1])[:40])
    summary["points"] = len(drawing.points)
    summary["point_source"] = drawing.point_source
    summary["contours"] = len(drawing.contours)
    summary["labels"] = [
        lb for lb in drawing.labels if lb["text"] and any(ch.isdigit() for ch in lb["text"])
    ][:60]
    cands = [b for b in drawing.boundaries if b.area >= 50][:25]
    summary["boundaries"] = [
        {"i": i, "layer": b.layer, "kind": b.kind, "area_m2": round(b.area, 1)}
        for i, b in enumerate(cands)
    ]
    _write(
        out_dir / "boundaries.geojson",
        sv.feature_collection(
            [
                (b.polygon, {"i": i, "layer": b.layer, "kind": b.kind, "area_m2": round(b.area, 1)})
                for i, b in enumerate(cands)
            ],
            found,
        ),
    )

    if len(drawing.points) < 10:
        summary["terrain"] = None
        summary["note"] = "El plano no trae curvas de nivel ni puntos 3D: solo linderos y textos."
        _write(out_dir / "summary.json", summary)
        return summary

    dem = sv.build_dem(drawing.points, found, float(cfg.get("cell_m", 1.0)))
    classes = cfg.get("slope_classes") or sv.DEFAULT_SLOPE_CLASSES
    max_ok = float(cfg.get("max_buildable_slope_pct", 100))
    costly = float(cfg.get("costly_slope_pct", 50))
    summary["thresholds"] = {"max_buildable_slope_pct": max_ok, "costly_slope_pct": costly}
    summary["z_range"] = [
        round(float(drawing.points[:, 2].min()), 1),
        round(float(drawing.points[:, 2].max()), 1),
    ]

    if boundary_wgs84:
        lot, basis = sv.from_wgs84(boundary_wgs84, found), "dossier boundary"
    elif cands:
        lot, basis = cands[0].polygon, "largest closed shape"
    else:
        lot, basis = None, None
    summary["lot_basis"] = basis
    if lot is not None and not lot.is_empty:
        summary["lot"] = sv.slope_stats(dem, lot, classes)
        summary["lot"]["below_max_slope_m2"] = sv.area_below(dem, lot, max_ok)
        summary["lot"]["below_costly_slope_m2"] = sv.area_below(dem, lot, costly)
    if free_wgs84:
        free = sv.from_wgs84(free_wgs84, found)
        st = sv.slope_stats(dem, free, classes)
        bm, bc = sv.area_below(dem, free, max_ok), sv.area_below(dem, free, costly)
        st.update({"below_max_slope_m2": bm, "below_costly_slope_m2": bc})
        st.update(_shares(free.area, bm, bc))
        summary["free"] = st

    # vectors for the map, clipped around the lot to keep them light
    clip = None
    if lot is not None and not lot.is_empty:
        clip = lot.buffer(15)
    xmin, ymin, xmax, ymax = (clip or shapely.MultiPoint(drawing.points[:, :2])).bounds
    if max(xmax - xmin, ymax - ymin) <= MAX_SLOPE_POLY_M:
        slopes = sv.slope_polygons(dem, classes, clip=clip)
        _write(
            out_dir / "slope_classes.geojson",
            sv.feature_collection(
                [(s["geom"], {k: v for k, v in s.items() if k != "geom"}) for s in slopes], found
            ),
        )
    contours = sv.contour_features(drawing, 5.0)
    if clip is not None:
        contours = [(g.intersection(clip), p) for g, p in contours if g.intersects(clip)]
    _write(out_dir / "contours_5m.geojson", sv.feature_collection(contours, found))
    _write(out_dir / "summary.json", summary)
    return summary


def boundary_feature(out_dir: Path, index: int) -> dict[str, Any]:
    """GeoJSON geometry (EPSG:4326) of one boundary candidate of a processed plan."""
    p = out_dir / "boundaries.geojson"
    if not p.is_file():
        raise CadError("The plan has not been processed yet")
    fc = json.loads(p.read_text(encoding="utf-8"))
    for f in fc["features"]:
        if f["properties"].get("i") == index:
            return mapping(shape(f["geometry"]))
    raise CadError(f"No boundary #{index} in this plan")


def _write(path: Path, data: Any) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, default=str), encoding="utf-8")
