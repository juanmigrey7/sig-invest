"""Topographic survey (CAD drawing) -> terrain model, lot boundaries and slope statistics.

A surveyor's DXF (DWG converted with LibreDWG ``dwg2dxf``) usually carries much better
terrain information than any public raster: a TIN (3D lines or faces), contour lines every
metre and the surveyed lot boundary. This module is market-agnostic: the caller passes the
CRS of the drawing (it comes from the market adapter, e.g. a city's local grid) and the slope
classes to report.

Outputs:

* elevation points (TIN vertices first, contour vertices as a fallback);
* a regular DEM on a metric grid (linear interpolation on the Delaunay triangulation),
  masked to cells close to surveyed points;
* slope (%) per cell, statistics of slope classes inside any polygon;
* boundary candidates (hatched areas and closed polylines) with their drawing-unit area;
* GeoJSON (EPSG:4326) of slope classes and contours, and an OBJ mesh for Blender.

Every value derived here is ``estimated`` (interpolated from the survey); the survey itself
is the ``observed`` source and is referenced by file name and drawing date.
"""

from __future__ import annotations

import itertools
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
import shapely
from pyproj import Transformer
from shapely.geometry import MultiPolygon, Polygon, mapping, shape

logger = logging.getLogger(__name__)

DEFAULT_SLOPE_CLASSES: list[float] = [0, 15, 30, 50, 100]  # % lower bounds
MAX_GAP_M = 8.0  # grid cells farther than this from a surveyed point are left empty


class SurveyError(ValueError):
    """The drawing cannot be read or has no usable terrain."""


@dataclass
class BoundaryCandidate:
    """A closed shape in the drawing that may be a lot boundary."""

    layer: str
    kind: str  # "hatch" | "polyline"
    area: float  # drawing units (m2 when the CRS is metric)
    polygon: Polygon


@dataclass
class SurveyDrawing:
    """What we read from one CAD drawing."""

    path: str
    crs: str
    points: np.ndarray  # (n, 3) x, y, z in the drawing CRS
    point_source: str  # "tin" | "contours"
    contours: list[tuple[float, list[tuple[float, float]]]]
    boundaries: list[BoundaryCandidate]
    labels: list[dict[str, Any]]
    layers: dict[str, int] = field(default_factory=dict)


# ---------------------------------------------------------------------------- reading


def _plausible(z: np.ndarray) -> np.ndarray:
    """Mask of elevations close to the median (drops 0 and bogus negative elevations)."""
    nz = z[z != 0]
    if nz.size == 0:
        return np.zeros_like(z, dtype=bool)
    med = float(np.median(nz))
    return (z != 0) & (np.abs(z - med) < 500)


def read_dxf(
    path: str | Path,
    crs: str,
    *,
    contour_layer_hint: str | list[str] = "CURVA",
    require_terrain: bool = True,
) -> SurveyDrawing:
    """Read terrain, contours, boundary candidates and labels from a DXF survey.

    ``crs`` is the coordinate system of the drawing (e.g. ``"EPSG:6256"``). Contour layers
    are those whose name contains ``contour_layer_hint`` (one text or a list; case-insensitive)
    and whose polylines carry a non-zero elevation. With ``require_terrain=False`` a flat plan
    (no 3D data) is accepted and returns an empty point array, so its boundaries can still be used.
    """
    import ezdxf  # local import: optional dependency of the survey feature only
    from ezdxf import path as zpath
    from ezdxf import recover

    try:
        doc, auditor = recover.readfile(str(path))
    except (OSError, ezdxf.DXFStructureError) as exc:
        raise SurveyError(f"Cannot read DXF {path}: {exc}") from exc
    if auditor.has_errors:
        logger.warning("DXF %s has %d unrecoverable errors", path, len(auditor.errors))
    msp = doc.modelspace()

    tin: list[tuple[float, float, float]] = []
    cont_pts: list[tuple[float, float, float]] = []
    contours: list[tuple[float, list[tuple[float, float]]]] = []
    boundaries: list[BoundaryCandidate] = []
    labels: list[dict[str, Any]] = []
    layers: dict[str, int] = {}
    hints = [contour_layer_hint] if isinstance(contour_layer_hint, str) else contour_layer_hint
    hints = [h.lower() for h in hints]

    for e in msp:
        layer = e.dxf.layer
        layers[layer] = layers.get(layer, 0) + 1
        kind = e.dxftype()
        if kind == "LINE":
            s, t = e.dxf.start, e.dxf.end
            if s.z and t.z:
                tin.extend([(s.x, s.y, s.z), (t.x, t.y, t.z)])
        elif kind == "3DFACE":
            for v in (e.dxf.vtx0, e.dxf.vtx1, e.dxf.vtx2, e.dxf.vtx3):
                if v.z:
                    tin.append((v.x, v.y, v.z))
        elif kind == "LWPOLYLINE":
            pts = [(float(p[0]), float(p[1])) for p in e.get_points()]
            z = float(e.dxf.elevation)
            if any(h in layer.lower() for h in hints) and z and len(pts) > 1:
                contours.append((z, pts))
                cont_pts.extend((x, y, z) for x, y in pts)
            elif e.closed and len(pts) >= 3:
                poly = Polygon(pts)
                if poly.is_valid and poly.area > 0:
                    boundaries.append(BoundaryCandidate(layer, "polyline", poly.area, poly))
        elif kind == "POLYLINE" and e.is_3d_polyline:
            for v in e.vertices:
                loc = v.dxf.location
                if loc.z:
                    cont_pts.append((loc.x, loc.y, loc.z))
        elif kind == "HATCH":
            for p in zpath.from_hatch(e):
                ring = [(v.x, v.y) for v in p.flattening(0.05)]
                if len(ring) >= 3:
                    poly = shapely.make_valid(Polygon(ring))
                    if poly.area > 0:
                        boundaries.append(BoundaryCandidate(layer, "hatch", poly.area, poly))
        elif kind in ("TEXT", "MTEXT"):
            txt = e.dxf.text if kind == "TEXT" else e.plain_text()
            ins = e.dxf.insert
            labels.append({"layer": layer, "text": txt.strip(), "x": ins.x, "y": ins.y})

    if tin:
        arr, source = np.array(tin, dtype=float), "tin"
    elif cont_pts:
        arr, source = np.array(cont_pts, dtype=float), "contours"
    elif require_terrain:
        raise SurveyError("The drawing has no 3D terrain (no TIN lines/faces nor contours).")
    else:
        arr, source = np.empty((0, 3)), "none"
    if len(arr):
        arr = arr[_plausible(arr[:, 2])]
        arr = np.unique(np.round(arr, 3), axis=0)
    if len(arr) < 10 and require_terrain:
        raise SurveyError("Too few terrain points in the drawing.")
    boundaries.sort(key=lambda b: -b.area)
    logger.info("survey %s: %d %s points, %d contours", path, len(arr), source, len(contours))
    return SurveyDrawing(str(path), crs, arr, source, contours, boundaries, labels, layers)


# ---------------------------------------------------------------------------- DEM + slope


@dataclass
class DEM:
    """Regular elevation grid in the drawing CRS (row 0 = south)."""

    x0: float
    y0: float
    cell: float
    z: np.ndarray  # (ny, nx), NaN where unknown
    crs: str

    @property
    def xs(self) -> np.ndarray:
        return self.x0 + (np.arange(self.z.shape[1]) + 0.5) * self.cell

    @property
    def ys(self) -> np.ndarray:
        return self.y0 + (np.arange(self.z.shape[0]) + 0.5) * self.cell

    def slope_pct(self) -> np.ndarray:
        """Slope in percent (rise/run x 100) per cell; NaN at the edges of known data."""
        gy, gx = np.gradient(self.z, self.cell)
        return np.hypot(gx, gy) * 100.0

    def cell_centers(self) -> tuple[np.ndarray, np.ndarray]:
        return np.meshgrid(self.xs, self.ys)


def build_dem(points: np.ndarray, crs: str, cell: float = 1.0, max_gap: float = MAX_GAP_M) -> DEM:
    """Interpolate a DEM from scattered survey points (linear on Delaunay triangles)."""
    from scipy.interpolate import LinearNDInterpolator
    from scipy.spatial import cKDTree

    xmin, ymin = points[:, 0].min(), points[:, 1].min()
    xmax, ymax = points[:, 0].max(), points[:, 1].max()
    nx = int(np.ceil((xmax - xmin) / cell))
    ny = int(np.ceil((ymax - ymin) / cell))
    dem = DEM(float(xmin), float(ymin), cell, np.empty((ny, nx)), crs)
    gx, gy = dem.cell_centers()
    interp = LinearNDInterpolator(points[:, :2], points[:, 2])
    z = interp(gx, gy)
    dist, _ = cKDTree(points[:, :2]).query(np.column_stack([gx.ravel(), gy.ravel()]))
    z[dist.reshape(z.shape) > max_gap] = np.nan
    dem.z = z
    return dem


def _mask(dem: DEM, polygon: Polygon | MultiPolygon) -> np.ndarray:
    gx, gy = dem.cell_centers()
    return shapely.contains_xy(polygon, gx, gy)


def class_label(lo: float, hi: float | None) -> str:
    return f"{lo:g}-{hi:g} %" if hi is not None else f">= {lo:g} %"


def slope_stats(
    dem: DEM,
    polygon: Polygon | MultiPolygon,
    classes: list[float] | None = None,
) -> dict[str, Any]:
    """Area per slope class, elevation range and coverage of ``polygon`` (drawing CRS)."""
    classes = classes or DEFAULT_SLOPE_CLASSES
    inside = _mask(dem, polygon)
    slope = dem.slope_pct()
    known = inside & np.isfinite(slope)
    cell_area = dem.cell**2
    s = slope[known]
    z = dem.z[known]
    out: dict[str, Any] = {
        "polygon_m2": round(polygon.area, 1),
        "covered_m2": round(float(known.sum()) * cell_area, 1),
        "coverage_pct": round(100 * float(known.sum()) / max(int(inside.sum()), 1), 1),
        "cell_m": dem.cell,
        "classes": [],
        "valuation": "estimated",
    }
    if s.size == 0:
        return out
    bounds = [*classes, None]
    for lo, hi in itertools.pairwise(bounds):
        sel = (s >= lo) & (s < hi) if hi is not None else (s >= lo)
        out["classes"].append(
            {
                "label": class_label(lo, hi),
                "from_pct": lo,
                "to_pct": hi,
                "m2": round(float(sel.sum()) * cell_area, 1),
                "share_pct": round(100 * float(sel.mean()), 1),
            }
        )
    out.update(
        {
            "slope_mean_pct": round(float(s.mean()), 1),
            "slope_median_pct": round(float(np.median(s)), 1),
            "slope_p90_pct": round(float(np.percentile(s, 90)), 1),
            "z_min": round(float(z.min()), 2),
            "z_max": round(float(z.max()), 2),
            "relief_m": round(float(z.max() - z.min()), 2),
        }
    )
    return out


def area_below(dem: DEM, polygon: Polygon | MultiPolygon, max_slope_pct: float) -> float:
    """m2 of ``polygon`` with slope strictly below ``max_slope_pct``."""
    inside = _mask(dem, polygon)
    slope = dem.slope_pct()
    return round(float((inside & (slope < max_slope_pct)).sum()) * dem.cell**2, 1)


# ---------------------------------------------------------------------------- vectors


def slope_polygons(
    dem: DEM, classes: list[float] | None = None, clip: Polygon | MultiPolygon | None = None
) -> list[dict[str, Any]]:
    """Slope-class polygons (drawing CRS) built by merging grid cells of each class."""
    classes = classes or DEFAULT_SLOPE_CLASSES
    slope = dem.slope_pct()
    bounds = [*classes, None]
    out = []
    c = dem.cell
    for lo, hi in itertools.pairwise(bounds):
        sel = np.isfinite(slope) & (slope >= lo)
        if hi is not None:
            sel &= slope < hi
        rows, cols = np.nonzero(sel)
        if rows.size == 0:
            continue
        x = dem.x0 + cols * c
        y = dem.y0 + rows * c
        boxes = shapely.box(x, y, x + c, y + c)
        geom = shapely.union_all(boxes).simplify(c * 0.5)
        if clip is not None:
            geom = geom.intersection(clip)
        if not geom.is_empty:
            out.append({"label": class_label(lo, hi), "from_pct": lo, "to_pct": hi, "geom": geom})
    return out


def to_wgs84(geom: Any, crs: str) -> Any:
    """Reproject a shapely geometry from ``crs`` to EPSG:4326 (lon, lat)."""
    t = Transformer.from_crs(crs, "EPSG:4326", always_xy=True)

    def f(a: np.ndarray) -> np.ndarray:
        x, y = t.transform(a[:, 0], a[:, 1])
        return np.column_stack([x, y])

    return shapely.transform(geom, f)


def from_wgs84(geom_geojson: dict[str, Any], crs: str) -> Any:
    """GeoJSON geometry in EPSG:4326 -> shapely geometry in ``crs``."""
    t = Transformer.from_crs("EPSG:4326", crs, always_xy=True)

    def f(a: np.ndarray) -> np.ndarray:
        x, y = t.transform(a[:, 0], a[:, 1])
        return np.column_stack([x, y])

    return shapely.transform(shape(geom_geojson), f)


def feature_collection(features: list[tuple[Any, dict[str, Any]]], crs: str) -> dict[str, Any]:
    """GeoJSON FeatureCollection in EPSG:4326 from (geometry in ``crs``, properties) pairs."""
    return {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "properties": props,
                "geometry": mapping(shapely.set_precision(to_wgs84(g, crs), 1e-7)),
            }
            for g, props in features
        ],
    }


def contour_features(
    drawing: SurveyDrawing, every_m: float = 5.0
) -> list[tuple[Any, dict[str, Any]]]:
    """Contour lines whose elevation is a multiple of ``every_m`` (index contours)."""
    from shapely.geometry import LineString

    out = []
    for z, pts in drawing.contours:
        if abs(z / every_m - round(z / every_m)) < 1e-6 and len(pts) > 1:
            out.append((LineString(pts), {"z": z}))
    return out


# ---------------------------------------------------------------------------- 3D export


def write_obj(
    dem: DEM,
    path: str | Path,
    *,
    clip: Polygon | MultiPolygon | None = None,
    step: int = 1,
    origin: tuple[float, float, float] | None = None,
) -> dict[str, Any]:
    """Write the DEM as a Wavefront OBJ mesh (opens in Blender: File > Import > OBJ).

    Coordinates are shifted to a local origin (default: south-west corner, min elevation) so
    Blender does not lose precision with 7-digit map coordinates. Blender uses Z up, which
    matches: X = east, Y = north, Z = elevation, in metres.
    """
    z = dem.z[::step, ::step]
    xs = dem.xs[::step]
    ys = dem.ys[::step]
    ok = np.isfinite(z)
    if clip is not None:
        gx, gy = np.meshgrid(xs, ys)
        ok &= shapely.contains_xy(clip.buffer(dem.cell * step * 1.5), gx, gy)
    if origin is None:
        origin = (float(xs[0]), float(ys[0]), float(np.nanmin(z[ok])))
    idx = -np.ones(z.shape, dtype=np.int64)
    idx[ok] = np.arange(1, int(ok.sum()) + 1)
    lines = [
        "# SIG INVEST terrain mesh",
        f"# CRS {dem.crs}; origin {origin[0]:.3f} {origin[1]:.3f} {origin[2]:.3f}",
        "o terrain",
    ]
    rr, cc = np.nonzero(ok)
    for r, c in zip(rr, cc, strict=True):
        lines.append(f"v {xs[c] - origin[0]:.3f} {ys[r] - origin[1]:.3f} {z[r, c] - origin[2]:.3f}")
    nf = 0
    for r in range(z.shape[0] - 1):
        for c in range(z.shape[1] - 1):
            a, b, d, e = idx[r, c], idx[r, c + 1], idx[r + 1, c + 1], idx[r + 1, c]
            if min(a, b, d, e) > 0:
                lines.append(f"f {a} {b} {d} {e}")
                nf += 1
    Path(path).write_text("\n".join(lines) + "\n", encoding="utf-8")
    return {"path": str(path), "vertices": int(ok.sum()), "faces": nf, "origin": origin}


def write_obj_outline(
    polygon: Polygon | MultiPolygon,
    dem: DEM,
    path: str | Path,
    origin: tuple[float, float, float],
    name: str,
) -> None:
    """Write a polygon outline draped on the DEM (+0.3 m) as an OBJ polyline object."""
    from scipy.interpolate import RegularGridInterpolator

    f = RegularGridInterpolator((dem.ys, dem.xs), dem.z, bounds_error=False, fill_value=np.nan)
    lines = [f"o {name}"]
    base = 0
    for part in getattr(polygon, "geoms", [polygon]):
        ring = np.asarray(shapely.segmentize(part.exterior, 1.0).coords)
        zz = f(np.column_stack([ring[:, 1], ring[:, 0]]))
        zz = np.where(np.isfinite(zz), zz, np.nanmin(dem.z))
        for (x, y), zv in zip(ring, zz, strict=True):
            lines.append(f"v {x - origin[0]:.3f} {y - origin[1]:.3f} {zv - origin[2] + 0.3:.3f}")
        lines.append("l " + " ".join(str(base + i) for i in range(1, len(ring) + 1)))
        base += len(ring)
    Path(path).write_text("\n".join(lines) + "\n", encoding="utf-8")
