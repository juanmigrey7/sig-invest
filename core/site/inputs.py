"""Read areas drawn by the owner: GeoJSON, KML and KMZ (Google Earth exports).

Google Earth (Pro desktop and the web version) saves a drawn polygon or path as KML, or as
KMZ (a zip holding ``doc.kml``). This module extracts the polygons from those files without
any extra dependency. Paths (``LineString``) with three or more vertices are closed into a
polygon, because people often trace a lot as a path; that conversion is reported.

Only coordinates and placemark names are read: descriptions, photos and styles are ignored.
"""

from __future__ import annotations

import io
import json
import re
import zipfile
from dataclasses import dataclass, field
from typing import Any
from xml.etree import ElementTree as ET

MAX_FILE_BYTES = 5_000_000
MAX_KMZ_UNCOMPRESSED = 20_000_000
MAX_VERTICES = 5_000
_DTD = re.compile(rb"<!(DOCTYPE|ENTITY)", re.IGNORECASE)


class SiteInputError(ValueError):
    """The file or geometry cannot be used as a site."""


@dataclass
class ParsedArea:
    """One polygon found in an input file (GeoJSON geometry in EPSG:4326)."""

    name: str
    geometry: dict[str, Any]
    notes: list[str] = field(default_factory=list)


# --------------------------------------------------------------------------- GeoJSON


def _ring_ok(ring: list[Any]) -> list[list[float]]:
    pts = [[float(p[0]), float(p[1])] for p in ring]
    if len(pts) >= 2 and pts[0] == pts[-1]:
        pts = pts[:-1]
    if len(pts) < 3:
        raise SiteInputError("un polígono necesita al menos 3 vértices")
    for lon, lat in pts:
        if not (-180 <= lon <= 180 and -90 <= lat <= 90):
            raise SiteInputError(f"coordenada fuera de rango: {lon}, {lat}")
    return [*pts, pts[0]]


def normalize_geometry(geom: dict[str, Any]) -> dict[str, Any]:
    """Validate a GeoJSON Polygon/MultiPolygon (lon/lat) and return it as a MultiPolygon."""
    if not isinstance(geom, dict) or "type" not in geom:
        raise SiteInputError("geometría GeoJSON inválida")
    kind = geom["type"]
    coords = geom.get("coordinates")
    if kind == "Polygon":
        polys = [coords]
    elif kind == "MultiPolygon":
        polys = coords
    else:
        raise SiteInputError(f"se esperaba un polígono, llegó {kind}")
    if not polys:
        raise SiteInputError("polígono vacío")
    out = [[_ring_ok(r) for r in poly] for poly in polys if poly]
    n = sum(len(r) for poly in out for r in poly)
    if n > MAX_VERTICES:
        raise SiteInputError(f"demasiados vértices ({n}; máximo {MAX_VERTICES})")
    return {"type": "MultiPolygon", "coordinates": out}


def parse_geojson(data: bytes | str | dict[str, Any]) -> list[ParsedArea]:
    """Polygons of a GeoJSON geometry, Feature or FeatureCollection."""
    obj = json.loads(data) if isinstance(data, bytes | str) else data
    feats: list[tuple[str, dict[str, Any]]] = []
    if obj.get("type") == "FeatureCollection":
        for i, f in enumerate(obj.get("features") or []):
            name = (f.get("properties") or {}).get("name") or f"Área {i + 1}"
            feats.append((str(name), f.get("geometry") or {}))
    elif obj.get("type") == "Feature":
        feats.append(((obj.get("properties") or {}).get("name") or "Área", obj["geometry"]))
    else:
        feats.append(("Área", obj))
    out = []
    for name, g in feats:
        if g.get("type") in ("Polygon", "MultiPolygon"):
            out.append(ParsedArea(name, normalize_geometry(g)))
    if not out:
        raise SiteInputError("el GeoJSON no contiene polígonos")
    return out


# --------------------------------------------------------------------------- KML / KMZ


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _children(el: ET.Element, name: str) -> list[ET.Element]:
    return [c for c in el.iter() if _local(c.tag) == name]


def _coords(text: str | None) -> list[list[float]]:
    pts = []
    for tok in (text or "").split():
        parts = tok.split(",")
        if len(parts) >= 2:
            pts.append([float(parts[0]), float(parts[1])])
    return pts


def parse_kml(data: bytes) -> list[ParsedArea]:
    """Polygons (and closed paths) of every Placemark of a KML document."""
    if len(data) > MAX_FILE_BYTES:
        raise SiteInputError("archivo KML demasiado grande")
    if _DTD.search(data):
        raise SiteInputError("el KML trae DOCTYPE/ENTITY; no se procesa por seguridad")
    try:
        root = ET.fromstring(data)  # noqa: S314 - DTD/entities rejected above
    except ET.ParseError as exc:
        raise SiteInputError(f"KML ilegible: {exc}") from exc
    out: list[ParsedArea] = []
    for i, pm in enumerate(_children(root, "Placemark")):
        name_el = next((c for c in pm if _local(c.tag) == "name"), None)
        name = (name_el.text or "").strip() if name_el is not None else ""
        name = name or f"Área {i + 1}"
        polys = []
        notes: list[str] = []
        for poly in _children(pm, "Polygon"):
            rings = []
            for boundary in poly:
                if _local(boundary.tag) not in ("outerBoundaryIs", "innerBoundaryIs"):
                    continue
                for c in _children(boundary, "coordinates"):
                    rings.append((_local(boundary.tag), _coords(c.text)))
            outer = [r for k, r in rings if k == "outerBoundaryIs"]
            inner = [r for k, r in rings if k == "innerBoundaryIs"]
            if outer:
                polys.append([outer[0], *inner])
        for line in _children(pm, "LineString"):
            pts = [c for el in _children(line, "coordinates") for c in _coords(el.text)]
            if len(pts) >= 3:
                polys.append([pts])
                notes.append("Trazado como ruta (línea) en Google Earth: se cerró como polígono.")
        if polys:
            geom = normalize_geometry({"type": "MultiPolygon", "coordinates": polys})
            out.append(ParsedArea(name, geom, notes))
    if not out:
        raise SiteInputError(
            "no se encontraron polígonos en el KML (en Google Earth use 'Agregar polígono' y "
            "guarde el lugar como KML/KMZ)"
        )
    return out


def parse_kmz(data: bytes) -> list[ParsedArea]:
    """Polygons of the main KML inside a KMZ archive."""
    if len(data) > MAX_FILE_BYTES:
        raise SiteInputError("archivo KMZ demasiado grande")
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as exc:
        raise SiteInputError("el KMZ no es un zip válido") from exc
    kmls = [i for i in zf.infolist() if i.filename.lower().endswith(".kml")]
    if not kmls:
        raise SiteInputError("el KMZ no contiene ningún .kml")
    main = next((i for i in kmls if i.filename.lower() == "doc.kml"), kmls[0])
    if main.file_size > MAX_KMZ_UNCOMPRESSED:
        raise SiteInputError("el KML dentro del KMZ es demasiado grande")
    return parse_kml(zf.read(main))


def parse_upload(filename: str, data: bytes) -> list[ParsedArea]:
    """Dispatch on the file extension (``.kml``, ``.kmz``, ``.geojson``/``.json``)."""
    name = filename.lower()
    if name.endswith(".kmz"):
        return parse_kmz(data)
    if name.endswith(".kml"):
        return parse_kml(data)
    if name.endswith((".geojson", ".json")):
        try:
            return parse_geojson(data)
        except (json.JSONDecodeError, AttributeError, KeyError, TypeError) as exc:
            raise SiteInputError(f"GeoJSON ilegible: {exc}") from exc
    raise SiteInputError("formato no soportado: use .kml, .kmz o .geojson")


# --------------------------------------------------------------------------- export


def to_kml(name: str, layers: list[tuple[str, dict[str, Any], str]]) -> str:
    """KML document with one Placemark per (name, GeoJSON polygon geometry, AABBGGRR colour)."""

    def esc(s: str) -> str:
        return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

    def ring(r: list[list[float]]) -> str:
        return " ".join(f"{x:.7f},{y:.7f},0" for x, y in (p[:2] for p in r))

    def polygon(coords: list[Any]) -> str:
        outer = (
            f"<outerBoundaryIs><LinearRing><coordinates>{ring(coords[0])}</coordinates>"
            "</LinearRing></outerBoundaryIs>"
        )
        inner = "".join(
            f"<innerBoundaryIs><LinearRing><coordinates>{ring(r)}</coordinates></LinearRing>"
            "</innerBoundaryIs>"
            for r in coords[1:]
        )
        return f"<Polygon><tessellate>1</tessellate>{outer}{inner}</Polygon>"

    marks = []
    for i, (title, geom, color) in enumerate(layers):
        if not geom:
            continue
        polys = [geom["coordinates"]] if geom["type"] == "Polygon" else geom["coordinates"]
        body = "".join(polygon(p) for p in polys if p)
        if not body:
            continue
        marks.append(
            f'<Style id="s{i}"><LineStyle><color>ff{color[2:]}</color><width>2</width></LineStyle>'
            f"<PolyStyle><color>{color}</color></PolyStyle></Style>"
            f"<Placemark><name>{esc(title)}</name><styleUrl>#s{i}</styleUrl>"
            f"<MultiGeometry>{body}</MultiGeometry></Placemark>"
        )
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<kml xmlns="http://www.opengis.net/kml/2.2"><Document>'
        f"<name>{esc(name)}</name>{''.join(marks)}</Document></kml>\n"
    )
