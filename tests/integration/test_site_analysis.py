"""Area analysis end to end on the validation lot (drawn = cadastral outline, KML, englobe).

Loads the public validation fixture under a throw-away market (``zz_site``), plus a few
synthetic listings (no personal data), and checks the numbers found by hand in
``lotes/alto-del-perro`` (free area ~4,900 m2, AN 8 Desarrollo, ATG 324).
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from core.geo.raster_sample import RasterLayer
from core.interfaces import ProviderKind
from core.pipeline import add_identifiers, ensure_source, load_parcels, load_zoning_rules
from core.registry import registry
from core.schemas.canonical import Parcel, Source, ZoningRule

pytestmark = pytest.mark.integration

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / "tests" / "fixtures" / "validation_parcel.json"
MZL = ROOT / "adapters" / "co_manizales"
MARKET = "zz_site"
SRC = "zz_site_src"
NOW = datetime(2026, 12, 13, tzinfo=UTC)


class _Info:
    metric_srid = 9377
    currency = "COP"
    bbox_wgs84 = (-75.65, 4.95, -75.35, 5.15)
    interpretation_file = MZL / "interpretation.yaml"
    valuation_file = MZL / "valuation.yaml"


class _FakeSampler:
    """Slope / hazard answers without network: steep everywhere, medium hazard."""

    def raster_layers(self) -> list[RasterLayer]:
        return [
            RasterLayer("zz.slope", "Pendientes", "slope", "https://x/230"),
            RasterLayer(
                "zz.landslide_hazard",
                "Amenaza",
                "landslide_hazard",
                "https://x/36",
                {"1": "low", "3": "medium", "4": "high"},
            ),
        ]

    def sample_points(self, points: list[tuple[float, float]]) -> list[dict[str, str | None]]:
        return [{"zz.slope": "30-40", "zz.landslide_hazard": "3"} for _ in points]


class _FakeContext:
    def context(self, geometry: dict[str, Any]) -> list[dict[str, Any]]:
        assert geometry["type"] in ("Polygon", "MultiPolygon")
        return [
            {
                "key": "cadastral_land_value",
                "title": "ZHE",
                "status": "ok",
                "value": [{"label": "064", "value": 5551.36}],
                "valuation": "observed",
                "source_ref": "https://x/zhe",
            },
            {
                "key": "water_network_80m",
                "title": "agua",
                "status": "ok",
                "value": 3,
                "valuation": "observed",
                "source_ref": "https://x/140",
            },
            {
                "key": "sewer_network_80m",
                "title": "alc",
                "status": "ok",
                "value": 2,
                "valuation": "observed",
                "source_ref": "https://x/145",
            },
            {
                "key": "public_works_1km",
                "title": "obras",
                "status": "error: HarvestError: x",
                "value": None,
                "valuation": "observed",
                "source_ref": "https://x/obras",
            },
        ]


def _cleanup(conn: Any) -> None:
    conn.execute(text("DELETE FROM sig.site WHERE market = :m"), {"m": MARKET})
    conn.execute(text("DELETE FROM sig.property WHERE market = :m"), {"m": MARKET})
    conn.execute(text("DELETE FROM sig.zoning_rule WHERE market = :m"), {"m": MARKET})
    conn.execute(text("DELETE FROM sig.layer WHERE market = :m"), {"m": MARKET})
    conn.execute(text("DELETE FROM sig.parcel WHERE market = :m"), {"m": MARKET})
    conn.execute(text("DELETE FROM sig.ingestion_run WHERE source_id = :s"), {"s": SRC})


def _listing(
    conn: Any,
    kind: str,
    lon: float,
    lat: float,
    price: float,
    built: float | None,
    land: float | None,
) -> None:
    pid = conn.execute(
        text(
            "INSERT INTO sig.property (market, kind, channel, point, area_built_m2, area_land_m2, "
            "price, status, source_id, retrieved_at) VALUES (:m, :k, 'listing', "
            "ST_SetSRID(ST_MakePoint(:x, :y), 4326), :b, :l, CAST(:p AS jsonb), 'new', :s, :t) "
            "RETURNING id"
        ),
        {
            "m": MARKET,
            "k": kind,
            "x": lon,
            "y": lat,
            "b": built,
            "l": land,
            "s": SRC,
            "t": NOW,
            "p": json.dumps({"asking": {"amount": price, "currency": "COP"}}),
        },
    ).scalar_one()
    conn.execute(
        text(
            "INSERT INTO sig.listing_detail (property_id, portal, barrio) "
            "VALUES (:p, 'test', 'El Trébol')"
        ),
        {"p": pid},
    )


@pytest.fixture(scope="module")
def client(database_url: str) -> Any:
    from core.config import get_settings
    from core.db import session

    mp = pytest.MonkeyPatch()
    mp.setenv("SIG_DATABASE_URL", database_url)
    mp.setattr("core.api.sites.INBOX", Path(database_url and "/tmp") / "sig_site_inbox_test")
    get_settings.cache_clear()
    session.get_engine.cache_clear()
    registry.register(MARKET, ProviderKind.MARKET_INFO, "meta", _Info())
    registry.register(MARKET, ProviderKind.RASTER_SAMPLER, "landslide", _FakeSampler)
    registry.register(MARKET, ProviderKind.SITE_CONTEXT, "arcgis", _FakeContext)

    data = json.loads(FIXTURE.read_text(encoding="utf-8"))
    engine = create_engine(database_url)
    with engine.begin() as conn:
        _cleanup(conn)
        ensure_source(
            conn, Source(id=SRC, name="test", kind="test", access_method="fixture", market=MARKET)
        )
        run_id = conn.execute(
            text("INSERT INTO sig.ingestion_run (source_id) VALUES (:s) RETURNING id"), {"s": SRC}
        ).scalar_one()
        for key, title, theme in {
            (o["layer_key"], o["title"], o["theme"]) for o in data["overlays"]
        }:
            conn.execute(
                text(
                    "INSERT INTO sig.layer (key, market, source_id, service_url, layer_id, title, "
                    "theme, ingested) VALUES (:k, :m, :s, 'fixture', 0, :t, :th, true)"
                ),
                {
                    "k": key.replace("zz_test.", "zz_site."),
                    "m": MARKET,
                    "s": SRC,
                    "t": title,
                    "th": theme,
                },
            )
        rules = [
            ZoningRule(
                market=MARKET,
                source_id=SRC,
                retrieved_at=NOW,
                **{
                    k: (v.replace("zz_test.", "zz_site.") if k == "layer_key" else v)
                    for k, v in o.items()
                    if k != "title"
                },
            )
            for o in data["overlays"]
        ]
        load_zoning_rules(conn, rules, run_id, 9377)
        parcel = Parcel(market=MARKET, source_id=SRC, retrieved_at=NOW, **data["parcel"])
        load_parcels(conn, [parcel], run_id, 9377)
        pid = conn.execute(
            text("SELECT id FROM sig.parcel WHERE market = :m"), {"m": MARKET}
        ).scalar_one()
        add_identifiers(conn, pid, MARKET, data["manual_identifiers"], SRC, 0.9)
        # Synthetic ads around the lot (El Trébol): 6 apartments and one lot whose area is
        # within 3 % of the parcel (the case seen on a portal in December 2026).
        for i in range(6):
            _listing(conn, "apartment", -75.4790 + i * 0.001, 5.0440, 560e6 + i * 20e6, 80, None)
        _listing(conn, "lot", -75.4810, 5.0425, 4_665e6, None, 13_322)

    from core.api.app import create_app

    yield TestClient(create_app())

    with engine.begin() as conn:
        _cleanup(conn)
    for kind, name in (
        (ProviderKind.MARKET_INFO, "meta"),
        (ProviderKind.RASTER_SAMPLER, "landslide"),
        (ProviderKind.SITE_CONTEXT, "arcgis"),
    ):
        registry.unregister(MARKET, kind, name)
    mp.undo()
    get_settings.cache_clear()
    session.get_engine.cache_clear()


def _parcel_geometry() -> dict[str, Any]:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))["parcel"]["geom"]


def _create(client: TestClient, **body: Any) -> dict[str, Any]:
    res = client.post("/sites", params={"market": MARKET}, json=body)
    assert res.status_code == 200, res.text
    return res.json()


def test_drawn_lot_reproduces_manual_analysis(client: TestClient) -> None:
    site = _create(client, name="Speletia (trazo)", origin="drawn", geometry=_parcel_geometry())
    assert 12_900 < site["properties"]["area_m2"] < 13_100
    res = client.post(f"/sites/{site['id']}/analyze")
    assert res.status_code == 200, res.text
    rep = res.json()
    a = rep["areas"]
    assert 8_000 < a["restricted_m2"] < 8_200  # 8,088 m2 by PostGIS on 2026-12-13
    assert 4_800 < a["free_m2"] < 5_000  # 4,915 m2
    assert abs(a["free_m2"] + a["restricted_m2"] - a["site_m2"]) < 1
    assert a["private_pct"] > 99 and a["buildable_m2"] == pytest.approx(a["free_m2"], abs=2)
    assert a["geometry"]["free"]["type"] == "MultiPolygon"
    assert [p["npn"] for p in rep["parcels"]] == ["170010101000004300001000000000"]
    assert rep["parcels"][0]["matricula"] == "100-202536"
    zoning = [o for o in rep["overlays"] if o["theme"] == "zoning"]
    assert max(zoning, key=lambda o: o["overlap_m2"])["norm_code"] == "AN 8"
    assert rep["terrain"]["status"] == "not_requested"

    interp = rep["interpretation"]
    assert interp["semaforo"]["color"] == "rojo"  # 62 % restricted
    ids = {
        s["id"]
        for k in (
            "puntos_a_favor",
            "puntos_en_contra",
            "que_falta_verificar",
            "siguientes_analisis",
        )
        for s in interp[k]
    }
    assert {
        "treatment_development",
        "atg",
        "site_buildable",
        "valuation_base",
        "same_lot_listed",
        "next_topo_geotech",
    } <= ids
    assert "next_residual" not in ids  # done by the analysis itself

    comps = rep["comparables"]
    assert comps["stats"]["apartment"]["n"] == 6
    assert len(comps["possible_same_lot"]) == 1
    assert any("mismo lote" in w for w in rep["warnings"])

    val = rep["valuation"]
    assert val["price_basis"]["source"] == "comparables"  # 6 >= 5 apartment ads
    base = val["scenarios"]["base"]
    assert base["land_value"] > 0 and base["land_per_gross_m2"] > 0
    assert val["valuation"] == "estimated"
    assert rep["summary"]["color"] == "rojo" and rep["summary"]["parcels"] == 1


def test_live_analysis_adds_terrain_and_context(client: TestClient) -> None:
    site = _create(client, name="Speletia (en vivo)", geometry=_parcel_geometry())
    rep = client.post(
        f"/sites/{site['id']}/analyze", params={"live": True, "max_points": 30}
    ).json()
    t = rep["terrain"]
    assert t["status"] == "ok" and 0 < t["n_points"] <= 30
    assert 0 < t["n_points_free"] < t["n_points"]
    slope = next(x for x in t["layers"] if x["canonical"] == "slope")
    assert slope["whole"]["distribution"] == {"30-40": 100.0}
    items = {i["key"]: i for i in rep["context"]["items"]}
    assert items["public_works_1km"]["status"].startswith("error")
    facts = {f["key"]: f for f in rep["interpretation"]["facts"]}
    assert facts["slope.free_gt30_pct"]["value"] == 100.0
    assert facts["context.cadastral_land_value.max"]["value"] == 5551.36
    ids = {s["id"] for s in rep["interpretation"]["puntos_en_contra"]}
    assert "slope_steep_free" in ids
    assert "context_utilities" in {s["id"] for s in rep["interpretation"]["puntos_a_favor"]}


def test_assembly_from_parcel_codes_and_listing(client: TestClient) -> None:
    site = _create(client, name="Englobe", parcel_codes=["100-202536"])
    assert site["properties"]["origin"] == "parcels"
    assert site["properties"]["parcel_codes"] == ["100-202536"]
    rows = client.get("/sites", params={"market": MARKET}).json()
    assert any(r["name"] == "Englobe" for r in rows)
    assert client.delete(f"/sites/{site['id']}").json() == {"archived": True}
    rows = client.get("/sites", params={"market": MARKET}).json()
    assert not any(r["name"] == "Englobe" for r in rows)


def test_kml_round_trip_and_export(client: TestClient) -> None:
    from core.site.inputs import to_kml

    kml = to_kml("Lote", [("Lote", _parcel_geometry(), "40ff6f1f")])
    parsed = client.post(
        "/sites/parse", params={"filename": "lote.kml"}, content=kml.encode()
    ).json()
    assert len(parsed["areas"]) == 1
    site = _create(
        client,
        name="Desde Google Earth",
        origin="kml",
        geometry=parsed["areas"][0]["geometry"],
        source_ref="lote.kml",
    )
    assert 12_900 < site["properties"]["area_m2"] < 13_100
    client.post(f"/sites/{site['id']}/analyze")
    res = client.get(f"/sites/{site['id']}/kml")
    assert res.status_code == 200
    assert "Área libre de restricciones" in res.text and "<Polygon>" in res.text


def test_assisted_mode_writes_inbox_task(client: TestClient) -> None:
    site = _create(client, name="Asistido", geometry=_parcel_geometry())
    assert client.post(f"/sites/{site['id']}/assist").status_code == 404  # not analysed yet
    client.post(f"/sites/{site['id']}/analyze")
    res = client.post(f"/sites/{site['id']}/assist").json()
    task = json.loads(Path(res["task_file"]).read_text(encoding="utf-8"))
    assert task["task"] == "site_suggestions" and task["facts"]
    assert "geometry" not in task["report"]["site"]
    assert client.get(f"/sites/{site['id']}/assist").json()["status"] == "pending"
    done = Path(res["task_file"]).parent / "done" / f"site_{site['id']}.json"
    done.parent.mkdir(exist_ok=True)
    done.write_text(json.dumps({"verdict": "ok", "suggestions": []}), encoding="utf-8")
    assert client.get(f"/sites/{site['id']}/assist").json()["status"] == "done"


def test_rejects_bad_input(client: TestClient) -> None:
    far = {"type": "Polygon", "coordinates": [[[0, 0], [0.001, 0], [0.001, 0.001], [0, 0]]]}
    assert (
        client.post("/sites", params={"market": MARKET}, json={"geometry": far}).status_code == 400
    )
    tiny = {
        "type": "Polygon",
        "coordinates": [[[-75.48, 5.04], [-75.48001, 5.04], [-75.48001, 5.04001], [-75.48, 5.04]]],
    }
    assert (
        client.post("/sites", params={"market": MARKET}, json={"geometry": tiny}).status_code == 400
    )
    assert client.get("/sites/not-a-uuid").status_code == 400
    bad = client.post(
        "/sites/parse",
        params={"filename": "x.kml"},
        content=b'<!DOCTYPE x [<!ENTITY a "b">]><kml/>',
    )
    assert bad.status_code == 400
