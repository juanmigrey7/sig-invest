"""Live context queries of a drawn area (mocked municipal server)."""

from __future__ import annotations

import json
from itertools import pairwise
from pathlib import Path

import httpx

from adapters.co_manizales.site_context import ManizalesSiteContext, esri_polygon
from core.harvest.arcgis import ArcGISClient

SQUARE = {
    "type": "Polygon",
    "coordinates": [[[-75.481, 5.042], [-75.479, 5.042], [-75.479, 5.044], [-75.481, 5.042]]],
}


def test_esri_polygon() -> None:
    g = esri_polygon({"type": "MultiPolygon", "coordinates": [SQUARE["coordinates"]]})
    assert g["spatialReference"] == {"wkid": 4326} and len(g["rings"]) == 1


def _signed(ring: list[list[float]]) -> float:
    return sum(x0 * y1 - x1 * y0 for (x0, y0), (x1, y1) in pairwise(ring))


def test_esri_polygon_orients_rings_for_esri() -> None:
    """GeoJSON CCW outer / CW hole -> Esri CW outer / CCW hole (else small buffers fail)."""
    outer = [[0.0, 0.0], [4.0, 0.0], [4.0, 4.0], [0.0, 4.0], [0.0, 0.0]]  # CCW
    hole = [[1.0, 1.0], [1.0, 2.0], [2.0, 2.0], [2.0, 1.0], [1.0, 1.0]]  # CW
    rings = esri_polygon({"type": "Polygon", "coordinates": [outer, hole]})["rings"]
    assert _signed(rings[0]) < 0 and _signed(rings[1]) > 0
    # already Esri-oriented input is left as it is
    again = esri_polygon({"type": "Polygon", "coordinates": rings})["rings"]
    assert again == rings


def test_context_items_never_raise(tmp_path: Path) -> None:
    seen: list[httpx.URL] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.url)
        url = str(request.url)
        assert "outFields=%2A" not in url and "outFields=*" not in url
        if "ZonasHomogeneas" in url:
            body = {
                "features": [
                    {"attributes": {"codigo_zona_geoeconomica": "064", "valor_metro_2026": 5551.36}}
                ]
            }
        elif "PLUSVALIA" in url:
            return httpx.Response(500, text="boom")
        else:
            body = {"count": 4}
        return httpx.Response(200, content=json.dumps(body))

    client = ArcGISClient(
        "https://x.test/rest/services",
        cache_dir=tmp_path,
        max_retries=1,
        transport=httpx.MockTransport(handler),
        sleep=lambda _s: None,
    )
    items = {i["key"]: i for i in ManizalesSiteContext(client=client).context(SQUARE)}
    assert items["cadastral_land_value"]["value"] == [{"label": "064", "value": 5551.36}]
    assert items["value_capture"]["status"].startswith("error")
    assert items["water_network_80m"]["value"] == 4
    assert all(i["source_ref"].startswith("https://") for i in items.values())
    within = [u for u in seen if "PROYECTOS" in str(u)]
    assert within and "distance=1000" in str(within[0])
