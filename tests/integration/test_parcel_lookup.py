"""End-to-end parcel lookup on the validation lot (fixture: one parcel + overlapping overlays).

The fixture holds only public cadastral identifiers and POT polygons; no personal data.
Data is loaded under a throw-away market (``zz_test``) and removed afterwards.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from core.interfaces import ProviderKind
from core.pipeline import add_identifiers, ensure_source, load_parcels, load_zoning_rules
from core.registry import registry
from core.schemas.canonical import Parcel, Source, ZoningRule

pytestmark = pytest.mark.integration

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "validation_parcel.json"
MARKET = "zz_test"
SRC = "zz_test_src"
NOW = datetime(2026, 12, 12, tzinfo=UTC)


class _Info:
    metric_srid = 9377


def _cleanup(conn: Any) -> None:
    conn.execute(text("DELETE FROM sig.zoning_rule WHERE market = :m"), {"m": MARKET})
    conn.execute(text("DELETE FROM sig.layer WHERE market = :m"), {"m": MARKET})
    conn.execute(text("DELETE FROM sig.parcel WHERE market = :m"), {"m": MARKET})
    conn.execute(text("DELETE FROM sig.ingestion_run WHERE source_id = :s"), {"s": SRC})


@pytest.fixture(scope="module")
def client(database_url: str, monkeypatch_module: pytest.MonkeyPatch) -> Any:
    from core.config import get_settings
    from core.db import session

    monkeypatch_module.setenv("SIG_DATABASE_URL", database_url)
    get_settings.cache_clear()
    session.get_engine.cache_clear()
    if (MARKET, ProviderKind.MARKET_INFO, "meta") not in registry.list(market=MARKET):
        registry.register(MARKET, ProviderKind.MARKET_INFO, "meta", _Info())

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
                {"k": key, "m": MARKET, "s": SRC, "t": title, "th": theme},
            )
        rules = [
            ZoningRule(
                market=MARKET,
                source_id=SRC,
                retrieved_at=NOW,
                **{k: v for k, v in o.items() if k != "title"},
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

    from core.api.app import create_app

    yield TestClient(create_app())

    with engine.begin() as conn:
        _cleanup(conn)
    registry.unregister(MARKET, ProviderKind.MARKET_INFO, "meta")
    get_settings.cache_clear()
    session.get_engine.cache_clear()


@pytest.fixture(scope="module")
def monkeypatch_module() -> Any:
    mp = pytest.MonkeyPatch()
    yield mp
    mp.undo()


def _lookup(client: TestClient, code: str) -> dict:
    res = client.get(f"/parcels/{code}", params={"market": MARKET})
    assert res.status_code == 200, res.text
    return res.json()


def test_lookup_by_npn_returns_zoning(client: TestClient) -> None:
    data = json.loads(FIXTURE.read_text(encoding="utf-8"))
    body = _lookup(client, data["parcel"]["npn"])
    props = body["properties"]
    assert body["geometry"]["type"] == "MultiPolygon"
    assert 12_900 < props["area_m2"] < 13_100  # computed in EPSG:9377
    zoning = [o for o in props["overlays"] if o["theme"] == "zoning"]
    main = max(zoning, key=lambda o: o["overlap_m2"])
    assert main["norm_code"] == "AN 8"
    assert main["treatment"] == "development"
    assert main["canonical_class"] == "mixed_use"


def test_lookup_reports_risk_and_protection_overlaps(client: TestClient) -> None:
    data = json.loads(FIXTURE.read_text(encoding="utf-8"))
    props = _lookup(client, data["parcel"]["npn"])["properties"]
    found = {o["canonical_class"] for o in props["overlays"] if o.get("overlap_m2")}
    assert "geotechnical_treatment_area" in found
    assert "hydraulic_protection_zone" in found or "hydraulic_protection_strip" in found
    for o in props["overlays"]:
        if o.get("overlap_m2") is not None:
            assert 0 < o["overlap_pct"] <= 100.5


def test_lookup_by_matricula_and_cadastral_code(client: TestClient) -> None:
    data = json.loads(FIXTURE.read_text(encoding="utf-8"))
    npn = data["parcel"]["npn"]
    for code in (data["manual_identifiers"]["matricula"], data["parcel"]["local_id"]):
        assert _lookup(client, code)["properties"]["npn"] == npn


def test_unknown_code_is_404(client: TestClient) -> None:
    res = client.get("/parcels/999999999", params={"market": MARKET})
    assert res.status_code == 404


def test_geotechnical_area_number_is_reported(client: TestClient) -> None:
    data = json.loads(FIXTURE.read_text(encoding="utf-8"))
    props = _lookup(client, data["parcel"]["npn"])["properties"]
    labels = {o.get("label") for o in props["overlays"]}
    assert "ATG 324" in labels


def test_restriction_union_counts_overlaps_once(client: TestClient) -> None:
    data = json.loads(FIXTURE.read_text(encoding="utf-8"))
    props = _lookup(client, data["parcel"]["npn"])["properties"]
    r = props["restrictions"]
    parts = [
        o["overlap_m2"]
        for o in props["overlays"]
        if o["theme"] in ("risk", "protection") and o.get("overlap_m2")
    ]
    assert r["union_m2"] < sum(parts)  # overlapping layers are not double-counted
    assert max(parts) <= r["union_m2"]
    assert 8_000 < r["union_m2"] < 8_200  # 8,088 m2 on 2026-12-12 data
    assert abs(r["union_m2"] + r["free_m2"] - props["area_m2"]) < 1
    assert r["valuation"] == "estimated"


def test_interpretation_of_validation_lot_matches_thresholds(client: TestClient) -> None:
    from core.interpret import load_config

    data = json.loads(FIXTURE.read_text(encoding="utf-8"))
    cfg = load_config(
        Path(__file__).resolve().parents[2] / "adapters" / "co_manizales" / "interpretation.yaml"
    )
    res = client.get(f"/parcels/{data['parcel']['npn']}/interpretation", params={"market": MARKET})
    # zz_test has no interpretation file registered -> 404; evaluate directly on the lookup.
    assert res.status_code == 404
    from core.interpret import interpret

    props = _lookup(client, data["parcel"]["npn"])["properties"]
    r = interpret(props, cfg)
    pct = props["restrictions"]["union_pct"]
    expected = next(b["color"] for b in cfg["semaforo"]["bands"] if pct < b["below"])
    assert r["semaforo"]["color"] == expected
    assert r["semaforo"]["color"] in ("amarillo", "rojo")
    ids = {s["id"] for k in ("puntos_a_favor", "puntos_en_contra") for s in r[k]}
    assert {"treatment_development", "activity_mixed_use", "atg", "hydraulic_protection"} <= ids
    assert "ATG 324" in " ".join(s["text"] for s in r["puntos_en_contra"])
    assert r["disclaimer"]
