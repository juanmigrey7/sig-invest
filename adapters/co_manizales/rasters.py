"""Raster layers of the municipal ArcGIS server sampled per point with ``/identify``."""

from __future__ import annotations

from typing import Any

from core.geo.raster_sample import RasterLayer
from core.harvest.arcgis import ArcGISClient

from .catalog import Catalog, load_catalog


class ManizalesRasterSampler:
    """Reads pixel values of the catalogue layers marked ``ingest: sample``.

    One request per point covers every sampled layer of the same service; requests go
    through the polite, caching ``ArcGISClient`` (>= 1 s apart).
    """

    def __init__(self, catalog: Catalog | None = None, client: ArcGISClient | None = None) -> None:
        self.catalog = catalog or load_catalog()
        self.client = client or ArcGISClient(self.catalog.services_root)
        self.specs = [layer for layer in self.catalog.layers if layer.ingest == "sample"]

    def raster_layers(self) -> list[RasterLayer]:
        """Sampled layers with their (possibly UNVERIFIED) value -> class mapping."""
        root = self.catalog.services_root.rstrip("/")
        return [
            RasterLayer(
                key=spec.key,
                title=spec.title,
                canonical=spec.extra.get("canonical", spec.key),
                source_ref=f"{root}/{spec.service}/MapServer/{spec.layer_id}",
                value_labels={str(k): v for k, v in (spec.extra.get("value_labels") or {}).items()},
                labels_status=spec.extra.get("value_labels_status", "UNVERIFIED"),
            )
            for spec in self.specs
        ]

    def sample_points(self, points: list[tuple[float, float]]) -> list[dict[str, str | None]]:
        """Pixel value per layer key at each point."""
        by_service: dict[str, list[Any]] = {}
        for spec in self.specs:
            by_service.setdefault(spec.service, []).append(spec)
        out: list[dict[str, str | None]] = [{} for _ in points]
        for service, specs in by_service.items():
            ids = {spec.layer_id: spec.key for spec in specs}
            labels = {spec.key: spec.extra.get("label_attribute") for spec in specs}
            for i, (x, y) in enumerate(points):
                d = 0.0005
                res = self.client.get_json(
                    f"{service}/MapServer/identify",
                    {
                        "f": "json",
                        "geometry": f"{x:.7f},{y:.7f}",
                        "geometryType": "esriGeometryPoint",
                        "sr": 4326,
                        "layers": "all:" + ",".join(str(k) for k in ids),
                        "tolerance": 0,
                        "mapExtent": f"{x - d:.7f},{y - d:.7f},{x + d:.7f},{y + d:.7f}",
                        "imageDisplay": "100,100,96",
                        "returnGeometry": "false",
                    },
                )
                for key in ids.values():
                    out[i].setdefault(key, None)
                for r in res.get("results", []):
                    key = ids.get(r.get("layerId"))
                    if key:
                        out[i][key] = pixel_value(r.get("attributes") or {}, labels.get(key))
        return out


def pixel_value(attrs: dict[str, Any], label_attribute: str | None) -> str | None:
    """Raw value of an identify result: the class-label attribute when the layer has one
    (e.g. a slope raster whose attribute table holds the range), else ``Raster.Value``."""
    if label_attribute:
        for name in (label_attribute, *attrs):
            if name.lower() == label_attribute.lower() or (
                name.lower().endswith(".clase") and label_attribute.lower().endswith("clase")
            ):
                value = attrs.get(name)
                if value not in (None, "", "Null"):
                    return str(value).strip()
    value = attrs.get("Raster.Value")
    return None if value is None else str(value)
