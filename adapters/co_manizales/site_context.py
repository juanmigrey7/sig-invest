"""Live context of a drawn area from the Manizales municipal ArcGIS server."""

from __future__ import annotations

import json
import logging
from datetime import UTC, datetime
from itertools import pairwise
from pathlib import Path
from typing import Any

import yaml

from core.harvest.arcgis import ArcGISClient, HarvestError, check_out_fields

from .catalog import load_catalog, personal_fields

logger = logging.getLogger(__name__)

CONTEXT_FILE = Path(__file__).with_name("site_context.yaml")


def _signed_area(ring: list[list[float]]) -> float:
    """Shoelace sum: positive for counter-clockwise rings, negative for clockwise."""
    return sum(x0 * y1 - x1 * y0 for (x0, y0), (x1, y1) in pairwise(ring))


def esri_polygon(geometry: dict[str, Any]) -> dict[str, Any]:
    """GeoJSON (Multi)Polygon in EPSG:4326 -> Esri JSON polygon.

    Esri reads ring orientation: outer rings must be clockwise and holes counter-clockwise,
    the opposite of GeoJSON (RFC 7946). Sent as-is, a counter-clockwise outer ring is taken
    as a hole, and the server answers HTTP 400 to queries with a small ``distance`` buffer
    (verified live on the Manizales server, 2026-12-13: 80 m failed, 500 m did not).
    """
    polys = [geometry["coordinates"]] if geometry["type"] == "Polygon" else geometry["coordinates"]
    rings: list[list[list[float]]] = []
    for poly in polys:
        for i, ring in enumerate(poly):
            pts = [[round(x, 7), round(y, 7)] for x, y, *_ in ring]
            clockwise = _signed_area(pts) < 0
            if clockwise != (i == 0):  # outer ring -> clockwise, holes -> counter-clockwise
                pts.reverse()
            rings.append(pts)
    return {"rings": rings, "spatialReference": {"wkid": 4326}}


class ManizalesSiteContext:
    """Runs the queries of ``site_context.yaml`` for one area; never raises on a failed query."""

    source_id = "co_manizales.site_context"
    enabled = True

    def __init__(self, config_path: Path = CONTEXT_FILE, client: ArcGISClient | None = None):
        self.config = yaml.safe_load(config_path.read_text(encoding="utf-8"))
        self.root = load_catalog().services_root.rstrip("/")
        self.client = client or ArcGISClient(self.root)
        self.max_vertices = int(self.config.get("max_vertices", 150))
        for q in self.config["queries"]:
            fields = [f for f in (q.get("label_field"), q.get("value_field")) if f]
            if personal_fields(fields):
                raise ValueError(f"site_context query {q['key']} asks for personal fields")

    def context(self, geometry: dict[str, Any]) -> list[dict[str, Any]]:
        """One item per configured query (``status`` = ``ok`` or the error)."""
        geom = json.dumps(esri_polygon(geometry), separators=(",", ":"))
        return [self._run(q, geom) for q in self.config["queries"]]

    def _run(self, q: dict[str, Any], geom: str) -> dict[str, Any]:
        item: dict[str, Any] = {
            "key": q["key"],
            "title": q["title"],
            "value": None,
            "unit": q.get("unit"),
            "valuation": "observed",
            "source_ref": f"{self.root}/{q['path']}",
            "retrieved_at": datetime.now(UTC).isoformat(timespec="seconds"),
            "note": (q.get("note") or "").strip() or None,
            "status": "ok",
        }
        params: dict[str, Any] = {
            "f": "json",
            "geometry": geom,
            "geometryType": "esriGeometryPolygon",
            "inSR": 4326,
            "spatialRel": "esriSpatialRelIntersects",
            "where": "1=1",
            "returnGeometry": "false",
        }
        if q.get("mode") == "within":
            params.update(distance=q["distance_m"], units="esriSRUnit_Meter")
        try:
            if q.get("summary") == "values":
                fields = [q["label_field"], q["value_field"]]
                check_out_fields(fields)
                params["outFields"] = ",".join(fields)
                data = self.client.get_json(f"{q['path']}/query", params)
                seen: dict[str, Any] = {}
                for feat in data.get("features") or []:
                    attrs = feat.get("attributes") or {}
                    seen[str(attrs.get(q["label_field"]))] = attrs.get(q["value_field"])
                item["value"] = [{"label": k, "value": v} for k, v in sorted(seen.items())]
            else:
                params["returnCountOnly"] = "true"
                data = self.client.get_json(f"{q['path']}/query", params)
                item["value"] = int(data.get("count", 0))
        except (HarvestError, ValueError, KeyError, OSError) as exc:
            logger.warning("site context query %s failed: %s", q["key"], exc)
            item["status"] = f"error: {type(exc).__name__}: {str(exc)[:160]}"
        return item
