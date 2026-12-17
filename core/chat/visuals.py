"""Map drawings requested by the chat, computed deterministically.

The model never sends finished coordinates for derived shapes. It sends a small recipe
("free land with slope under 30 %, minus a 10 m setback from the lot edge, cut in a 25 m
grid") and this module computes it with Shapely in a metric CRS, so every area shown on the
map is exact and traceable to the layers it came from.

Shape recipe (a JSON object):

* ``{"ref": "<layer ref>", "where": {"prop": value | {"gte"|"gt"|"lte"|"lt": n} | {"in": [..]}}}``
* ``{"op": "buffer", "of": S, "m": 10}`` (negative = inward setback)
* ``{"op": "union" | "intersection" | "difference", "shapes": [S, S, ...]}``
  (difference = first minus the rest)
* ``{"op": "grid", "within": S, "cell_m": 25, "angle_deg": 0 | "auto", "min_share": 0.5}``
  ("auto" aligns the grid with the shape's long side)
* ``{"op": "largest", "of": S, "n": 1}`` and ``{"op": "min_area", "of": S, "m2": 200}``
* ``{"op": "centroid", "of": S}``
* ``{"op": "rect", "center": [lon, lat], "width_m": 20, "depth_m": 12, "angle_deg": 0}``
* ``{"op": "circle", "center": [lon, lat], "radius_m": 30}``
* ``{"op": "point", "at": [lon, lat]}``, ``{"op": "line", "coords": [[lon, lat], ...]}``,
  ``{"op": "polygon", "coords": [[lon, lat], ...]}``
"""

from __future__ import annotations

import math
import re
from collections.abc import Callable
from typing import Any

import numpy as np
import shapely
import shapely.affinity
import shapely.errors
from pyproj import CRS, Transformer
from shapely.geometry import Point, Polygon, box, mapping, shape
from shapely.geometry.base import BaseGeometry
from shapely.ops import unary_union

MAX_DEPTH = 12
MAX_GRID_CELLS = 2000
MAX_VISUALS = 12
COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
PALETTE = ["#7c3aed", "#0ea5e9", "#f97316", "#db2777", "#0d9488", "#ca8a04", "#4f46e5"]


class VisualError(ValueError):
    """A recipe that cannot be computed (message is shown next to the drawing)."""


Loader = Callable[[], list[dict[str, Any]]]  # GeoJSON features in EPSG:4326


class Layers:
    """Named layers the recipes can reference, loaded lazily."""

    def __init__(self, loaders: dict[str, Loader], descriptions: dict[str, str]) -> None:
        self.loaders = loaders
        self.descriptions = descriptions
        self._cache: dict[str, list[dict[str, Any]]] = {}

    def features(self, ref: str) -> list[dict[str, Any]]:
        if ref not in self.loaders:
            known = ", ".join(sorted(self.loaders)) or "ninguna"
            raise VisualError(f"capa desconocida {ref!r} (disponibles: {known})")
        if ref not in self._cache:
            self._cache[ref] = [f for f in self.loaders[ref]() if f.get("geometry")]
        return self._cache[ref]

    def catalog(self, max_values: int = 8) -> list[dict[str, Any]]:
        """What each layer holds, for the prompt: feature count and property values."""
        out = []
        for ref in sorted(self.loaders):
            try:
                feats = self.features(ref)
            except Exception as exc:  # a broken file must not hide the other layers
                out.append({"ref": ref, "error": str(exc)[:200]})
                continue
            props: dict[str, set[str]] = {}
            for f in feats:
                for k, v in (f.get("properties") or {}).items():
                    if isinstance(v, (str, int, float)) and len(props.setdefault(k, set())) < 40:
                        props[k].add(str(v))
            out.append(
                {
                    "ref": ref,
                    "description": self.descriptions.get(ref, ""),
                    "features": len(feats),
                    "properties": {
                        k: sorted(vs, key=_num_key)[:max_values]
                        + (["…"] if len(vs) > max_values else [])
                        for k, vs in props.items()
                    },
                }
            )
        return out


def _num_key(s: str) -> tuple[int, float, str]:
    try:
        return (0, float(s), "")
    except ValueError:
        return (1, 0.0, s)


def _matches(props: dict[str, Any], where: dict[str, Any]) -> bool:
    for k, cond in where.items():
        v = props.get(k)
        if isinstance(cond, dict):
            if "in" in cond and v not in cond["in"] and str(v) not in map(str, cond["in"]):
                return False
            for op, fn in (
                ("gte", float.__ge__),
                ("gt", float.__gt__),
                ("lte", float.__le__),
                ("lt", float.__lt__),
            ):
                if op in cond:
                    try:
                        if v is None or not fn(float(v), float(cond[op])):
                            return False
                    except (TypeError, ValueError):
                        return False
        elif v != cond and str(v) != str(cond):
            return False
    return True


class Builder:
    """Evaluate recipes in a metric CRS."""

    def __init__(self, layers: Layers, metric_crs: str | None, anchor: tuple[float, float]) -> None:
        crs = CRS.from_user_input(metric_crs) if metric_crs else _utm_for(*anchor)
        self.to_m = Transformer.from_crs("EPSG:4326", crs, always_xy=True).transform
        self.to_ll = Transformer.from_crs(crs, "EPSG:4326", always_xy=True).transform
        self.layers = layers

    def _xy(self, ll: Any) -> tuple[float, float]:
        if not (isinstance(ll, (list, tuple)) and len(ll) >= 2):
            raise VisualError(f"coordenada inválida: {ll!r}")
        lon, lat = float(ll[0]), float(ll[1])
        if not (-180 <= lon <= 180 and -90 <= lat <= 90):
            raise VisualError(f"coordenada fuera de rango: {ll!r}")
        return self.to_m(lon, lat)

    def build(self, s: Any, depth: int = 0) -> BaseGeometry:
        if depth > MAX_DEPTH:
            raise VisualError("receta demasiado anidada")
        if not isinstance(s, dict):
            raise VisualError(f"forma inválida: {str(s)[:80]}")
        if "ref" in s:
            feats = self.layers.features(str(s["ref"]))
            where = s.get("where") or {}
            geoms = [
                _project(shape(f["geometry"]), self.to_m)
                for f in feats
                if _matches(f.get("properties") or {}, where)
            ]
            g = unary_union([x.buffer(0) if x.geom_type.endswith("Polygon") else x for x in geoms])
            return g
        op = s.get("op")
        sub = lambda k: self.build(s.get(k), depth + 1)  # noqa: E731
        if op == "buffer":
            return sub("of").buffer(float(s.get("m", 0)), join_style="mitre")
        if op in ("union", "intersection", "difference"):
            parts = [self.build(x, depth + 1) for x in s.get("shapes") or []]
            if not parts:
                raise VisualError(f"{op} sin formas")
            if op == "union":
                return unary_union(parts)
            out = parts[0]
            for p in parts[1:]:
                out = out.intersection(p) if op == "intersection" else out.difference(p)
            return out
        if op == "grid":
            within = sub("within")
            angle = s.get("angle_deg", 0)
            angle = _main_axis_deg(within) if angle == "auto" else float(angle)
            return self._grid(
                within, float(s.get("cell_m", 20)), angle, float(s.get("min_share", 0.0))
            )
        if op == "largest":
            parts = sorted(_polys(sub("of")), key=lambda p: -p.area)
            return unary_union(parts[: max(1, int(s.get("n", 1)))])
        if op == "min_area":
            return unary_union([p for p in _polys(sub("of")) if p.area >= float(s.get("m2", 0))])
        if op == "centroid":
            return sub("of").centroid
        if op == "rect":
            x, y = self._xy(s.get("center"))
            w, d = float(s.get("width_m", 10)) / 2, float(s.get("depth_m", 10)) / 2
            r = box(x - w, y - d, x + w, y + d)
            return shapely.affinity.rotate(r, -float(s.get("angle_deg", 0)), origin=(x, y))
        if op == "circle":
            return Point(self._xy(s.get("center"))).buffer(float(s.get("radius_m", 10)))
        if op == "point":
            return Point(self._xy(s.get("at")))
        if op in ("line", "polygon"):
            pts = [self._xy(c) for c in s.get("coords") or []]
            if op == "line" and len(pts) >= 2:
                return shapely.LineString(pts)
            if op == "polygon" and len(pts) >= 3:
                return Polygon(pts).buffer(0)
            raise VisualError(f"{op} con muy pocos puntos")
        raise VisualError(f"operación desconocida: {op!r}")

    def _grid(
        self, within: BaseGeometry, cell: float, angle: float, min_share: float
    ) -> BaseGeometry:
        if within.is_empty:
            return within
        if cell < 2:
            raise VisualError("celda mínima 2 m")
        c = within.centroid
        rot = shapely.affinity.rotate(within, angle, origin=c)
        x0, y0, x1, y1 = rot.bounds
        n = math.ceil((x1 - x0) / cell) * math.ceil((y1 - y0) / cell)
        if n > MAX_GRID_CELLS:
            raise VisualError(f"la grilla tendría {n} celdas; use una celda más grande")
        cells = []
        y = y0
        while y < y1:
            x = x0
            while x < x1:
                b = box(x, y, x + cell, y + cell)
                part = b.intersection(rot)
                if not part.is_empty and part.area >= min_share * cell * cell:
                    cells.append(shapely.affinity.rotate(part, -angle, origin=c))
                x += cell
            y += cell
        return shapely.MultiPolygon([p for g in cells for p in _polys(g)]) if cells else Polygon()

    def to_features(self, g: BaseGeometry, props: dict[str, Any], explode: bool) -> list[dict]:
        parts = list(getattr(g, "geoms", [g])) if explode else [g]
        out = []
        for i, p in enumerate(parts):
            if p.is_empty:
                continue
            ll = shapely.set_precision(_project(p, self.to_ll), 1e-7)
            fp = dict(props)
            if p.area:
                fp["area_m2"] = round(p.area, 1)
            elif p.length:
                fp["length_m"] = round(p.length, 1)
            if explode and len(parts) > 1:
                fp["part"] = i + 1
            out.append({"type": "Feature", "geometry": mapping(ll), "properties": fp})
        return out


def _main_axis_deg(g: BaseGeometry) -> float:
    """Angle (degrees) of the longest side of the minimum rotated rectangle around ``g``."""
    if g.is_empty:
        return 0.0
    c = list(g.minimum_rotated_rectangle.exterior.coords)
    (x0, y0), (x1, y1), (x2, y2) = c[0], c[1], c[2]
    dx, dy = (
        (x1 - x0, y1 - y0)
        if math.hypot(x1 - x0, y1 - y0) >= math.hypot(x2 - x1, y2 - y1)
        else (x2 - x1, y2 - y1)
    )
    return math.degrees(math.atan2(dy, dx))


def _project(g: BaseGeometry, fn: Callable[..., Any]) -> BaseGeometry:
    """Reproject a geometry with a pyproj ``transform`` function (x/y arrays)."""
    return shapely.transform(g, lambda xy: np.column_stack(fn(xy[:, 0], xy[:, 1])))


def _polys(g: BaseGeometry) -> list[Polygon]:
    if g.is_empty:
        return []
    if isinstance(g, Polygon):
        return [g]
    return [p for x in getattr(g, "geoms", []) for p in _polys(x)]


def _utm_for(lon: float, lat: float) -> CRS:
    zone = int((lon + 180) // 6) + 1
    return CRS.from_epsg((32600 if lat >= 0 else 32700) + zone)


def _style(v: dict[str, Any], i: int) -> dict[str, Any]:
    st = v.get("style") or {}
    color = (
        st.get("color") if COLOR_RE.match(str(st.get("color", ""))) else PALETTE[i % len(PALETTE)]
    )
    try:
        op = min(0.8, max(0.0, float(st.get("fill_opacity", 0.35))))
    except (TypeError, ValueError):
        op = 0.35
    return {"color": color, "fill_opacity": op, "dashed": bool(st.get("dashed", False))}


def render(
    visuals: list[dict[str, Any]],
    layers: Layers,
    metric_crs: str | None,
    anchor: tuple[float, float],
) -> list[dict[str, Any]]:
    """Compute every map visual of an answer. A failing recipe is reported, not raised."""
    b = Builder(layers, metric_crs, anchor)
    out = []
    for i, v in enumerate(visuals[:MAX_VISUALS]):
        title = str(v.get("title") or f"Dibujo {i + 1}")[:120]
        item: dict[str, Any] = {
            "id": f"v{i + 1}",
            "title": title,
            "label": str(v.get("label") or "")[:60],
            "note": str(v.get("note") or "")[:400],
            "style": _style(v, i),
            "recipe": v.get("shape"),
        }
        try:
            g = b.build(v.get("shape"))
            if g.is_empty:
                raise VisualError("el resultado quedó vacío")
            item["area_m2"] = round(g.area, 1) if g.area else None
            item["length_m"] = round(g.length, 1) if not g.area and g.length else None
            props = {
                "vid": item["id"],
                "title": title,
                "label": item["label"],
                "color": item["style"]["color"],
                "fill_opacity": item["style"]["fill_opacity"],
            }
            item["geojson"] = {
                "type": "FeatureCollection",
                "features": b.to_features(g, props, bool(v.get("explode"))),
            }
        except (VisualError, ValueError, TypeError, shapely.errors.GEOSException) as exc:
            item["error"] = str(exc)[:300]
        out.append(item)
    return out
