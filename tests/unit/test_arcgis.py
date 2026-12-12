"""ArcGIS harvester: pagination, fallback, cache, politeness, allow-list (offline)."""

from __future__ import annotations

import json
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest

from core.harvest.arcgis import (
    ArcGISClient,
    HarvestBlockedError,
    check_out_fields,
    esri_geometry_to_geojson,
    object_id_field,
)

ROOT = "https://gis.example.test/arcgis/rest/services"


def _feature(i: int) -> dict:
    return {
        "type": "Feature",
        "properties": {"OBJECTID": i},
        "geometry": {"type": "Point", "coordinates": [-75.5, 5.0]},
    }


def _client(tmp_path: Path, handler, sleeps: list[float] | None = None) -> ArcGISClient:
    return ArcGISClient(
        ROOT,
        cache_dir=tmp_path,
        transport=httpx.MockTransport(handler),
        sleep=(sleeps.append if sleeps is not None else (lambda s: None)),
    )


def test_paginates_with_offset_and_stops_on_short_page(tmp_path: Path) -> None:
    calls: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        q = {k: v[0] for k, v in parse_qs(urlsplit(str(request.url)).query).items()}
        calls.append(q)
        start = int(q["resultOffset"])
        n = 2 if start < 4 else 1
        feats = [_feature(start + i) for i in range(n)]
        return httpx.Response(200, json={"type": "FeatureCollection", "features": feats})

    client = _client(tmp_path, handler)
    feats = list(client.iter_features("svc", 7, ["OBJECTID"], order_by="OBJECTID", page_size=2))
    assert [f["properties"]["OBJECTID"] for f in feats] == [0, 1, 2, 3, 4]
    assert [c["resultOffset"] for c in calls] == ["0", "2", "4"]
    assert all(c["outSR"] == "4326" and c["f"] == "geojson" for c in calls)


def test_falls_back_to_esri_json_and_converts(tmp_path: Path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        q = parse_qs(urlsplit(str(request.url)).query)
        if q["f"] == ["geojson"]:
            return httpx.Response(200, json={"error": {"code": 400, "message": "nope"}})
        ring = [[0, 0], [0, 1], [1, 1], [1, 0], [0, 0]]  # clockwise = outer in Esri
        return httpx.Response(
            200, json={"features": [{"attributes": {"OBJECTID": 1}, "geometry": {"rings": [ring]}}]}
        )

    feats = list(_client(tmp_path, handler).iter_features("svc", 1, ["OBJECTID"], order_by="x"))
    assert feats[0]["geometry"]["type"] == "MultiPolygon"
    assert feats[0]["properties"] == {"OBJECTID": 1}


def test_cache_avoids_second_request_and_throttles(tmp_path: Path) -> None:
    hits: list[str] = []
    sleeps: list[float] = []

    def handler(request: httpx.Request) -> httpx.Response:
        hits.append(str(request.url))
        assert request.headers["User-Agent"].startswith("sig-invest/")
        return httpx.Response(200, json={"count": 3})

    c = _client(tmp_path, handler, sleeps)
    assert c.count("svc", 1) == 3
    assert c.count("svc", 1) == 3
    assert len(hits) == 1
    assert c.fetched[1].from_cache is True
    c2 = _client(tmp_path, handler, sleeps)
    c2.count("svc", 2)
    c2.count("svc", 3)
    assert any(s > 0.5 for s in sleeps)  # second live request waited ~1 s


def test_stops_on_403_without_retry(tmp_path: Path) -> None:
    hits: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        hits.append(1)
        return httpx.Response(403)

    with pytest.raises(HarvestBlockedError):
        _client(tmp_path, handler).count("svc", 1)
    assert len(hits) == 1


def test_retries_server_errors_then_succeeds(tmp_path: Path) -> None:
    answers = [httpx.Response(503), httpx.Response(200, json={"count": 1})]
    c = _client(tmp_path, lambda r: answers.pop(0))
    assert c.count("svc", 1) == 1


def test_error_payload_is_not_cached(tmp_path: Path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"error": {"code": 500, "message": "boom"}})

    with pytest.raises(Exception, match="ArcGIS error"):
        _client(tmp_path, handler).count("svc", 1)
    assert not list(tmp_path.rglob("*.json"))


def test_wildcard_out_fields_refused() -> None:
    with pytest.raises(ValueError):
        check_out_fields(["*"])
    with pytest.raises(ValueError):
        check_out_fields([])


def test_min_interval_floor() -> None:
    with pytest.raises(ValueError):
        ArcGISClient(ROOT, min_interval=0.2)


def test_polygon_with_hole_conversion() -> None:
    outer = [[0, 0], [0, 10], [10, 10], [10, 0], [0, 0]]  # clockwise
    hole = [[2, 2], [4, 2], [4, 4], [2, 4], [2, 2]]  # counter-clockwise
    g = esri_geometry_to_geojson({"rings": [outer, hole]})
    assert g == {"type": "MultiPolygon", "coordinates": [[outer, hole]]}
    assert esri_geometry_to_geojson({"paths": [[[0, 0], [1, 1]]]})["type"] == "MultiLineString"
    assert esri_geometry_to_geojson(None) is None


def test_object_id_field_detection() -> None:
    assert object_id_field({"fields": [{"name": "OBJECTID_12", "type": "esriFieldTypeOID"}]}) == (
        "OBJECTID_12"
    )
    assert object_id_field({"objectIdField": "FID"}) == "FID"
    assert json.dumps(object_id_field({})) == '"OBJECTID"'
