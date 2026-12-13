"""Raster sample summary and the Manizales identify-based sampler (offline)."""

from __future__ import annotations

import json
from pathlib import Path

import httpx

from adapters.co_manizales.rasters import ManizalesRasterSampler
from core.geo.raster_sample import RasterLayer, summarize
from core.harvest.arcgis import ArcGISClient


def test_summarize_maps_values_and_ignores_nodata() -> None:
    layer = RasterLayer("k", "t", "c", "src", {"1": "low", "2": "low", "3": "medium"})
    s = summarize(layer, ["1", "2", "3", "3", None, "NoData", "9"])
    assert s["counts"] == {"1": 1, "2": 1, "3": 2, "9": 1}
    assert s["distribution"] == {"low": 40.0, "medium": 40.0, "value_9": 20.0}
    assert s["n_with_data"] == 5


def test_sampler_reads_pixel_values(tmp_path: Path) -> None:
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url)
        body = {
            "results": [
                {"layerId": 36, "attributes": {"Raster.Value": "3"}},
                {"layerId": 37, "attributes": {"Raster.Value": "4"}},
            ]
        }
        return httpx.Response(200, content=json.dumps(body))

    client = ArcGISClient(
        "https://x.test/rest/services",
        cache_dir=tmp_path,
        transport=httpx.MockTransport(handler),
        sleep=lambda _s: None,
    )
    sampler = ManizalesRasterSampler(client=client)
    layers = {layer.key: layer for layer in sampler.raster_layers()}
    assert layers["mzl.u.landslide_hazard"].labels_status.startswith("UNVERIFIED")
    out = sampler.sample_points([(-75.48, 5.043), (-75.481, 5.044)])
    assert out == [{"mzl.u.landslide_hazard": "3", "mzl.u.landslide_risk": "4"}] * 2
    assert len(calls) == 2 and all("identify" in str(u) for u in calls)
