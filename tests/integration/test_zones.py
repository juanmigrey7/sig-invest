"""Zone run end to end on a synthetic town (no network): grid, indicators, scores, API, audit.

Uses the real Manizales ``zones.yaml`` so that its indicator definitions are exercised, but the
data are invented squares under the throw-away market ``zz_zones``.
"""

from __future__ import annotations

import itertools
import json
from datetime import UTC, datetime
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from adapters.co_manizales.adapter import MarketInfo as ManizalesInfo
from core.interfaces import ProviderKind
from core.pipeline import ensure_source
from core.registry import registry
from core.schemas.canonical import Source
from core.zones.build import ZoneBuildError, build_zones
from core.zones.config import load_zone_config

pytestmark = pytest.mark.integration
MARKET = "zz_zones"
SRC = "zz_zones_src"
NOW = datetime(2026, 12, 14, tzinfo=UTC)
X0, X1, Y0, Y1 = -75.52, -75.51, 5.06, 5.07  # ~1.1 x 1.1 km
XM = (X0 + X1) / 2
_OID = itertools.count(-990_000, -1)  # negative ids never clash with real source object ids


class _Info:
    metric_srid = 9377
    zones_file = ManizalesInfo.zones_file


def _box(x0: float, y0: float, x1: float, y1: float) -> str:
    return f"POLYGON(({x0} {y0},{x1} {y0},{x1} {y1},{x0} {y1},{x0} {y0}))"


def _cleanup(conn: Any) -> None:
    conn.execute(text("DELETE FROM sig.zone_run WHERE market = :m"), {"m": MARKET})
    conn.execute(text("DELETE FROM sig.zoning_rule WHERE market = :m"), {"m": MARKET})
    conn.execute(text("DELETE FROM sig.layer WHERE market = :m"), {"m": MARKET})
    conn.execute(text("DELETE FROM sig.parcel WHERE market = :m"), {"m": MARKET})
    conn.execute(text("DELETE FROM sig.property WHERE market = :m"), {"m": MARKET})


def _rule(conn: Any, layer: str, theme: str, wkt: str, **cols: Any) -> None:
    attrs = cols.pop("attributes", {})
    conn.execute(
        text(
            "INSERT INTO sig.zoning_rule (market, layer_key, src_objectid, theme, treatment, "
            "canonical_class, attributes, geom, source_id, retrieved_at) VALUES (:m, :l, :o, :th, "
            ":tr, :cc, CAST(:a AS jsonb), ST_GeomFromText(:w, 4326), :s, :t)"
        ),
        {
            "m": MARKET,
            "l": layer,
            "o": next(_OID),
            "th": theme,
            "tr": cols.get("treatment"),
            "cc": cols.get("canonical_class"),
            "a": json.dumps(attrs),
            "w": wkt,
            "s": SRC,
            "t": NOW,
        },
    )


def _parcel(conn: Any, wkt: str, built: float, lot: float, use: str | float = "1") -> None:
    conn.execute(
        text(
            "INSERT INTO sig.parcel (market, geom, area_m2, attributes, source_id, retrieved_at) "
            "VALUES (:m, ST_Multi(ST_GeomFromText(:w, 4326)), "
            "ST_Area(ST_Transform(ST_GeomFromText(:w, 4326), 9377)), CAST(:a AS jsonb), :s, :t)"
        ),
        {
            "m": MARKET,
            "w": wkt,
            "s": SRC,
            "t": NOW,
            "a": json.dumps(
                {"area_construida_m2": built, "area_lote_privada_m2": lot, "destino_economico": use}
            ),
        },
    )


def _seed(conn: Any) -> None:
    _cleanup(conn)
    ensure_source(
        conn, Source(id=SRC, name="t", kind="test", access_method="fixture", market=MARKET)
    )
    # layer keys are global: reuse the real catalogue rows when they exist (owner's machine)
    for key, theme in [
        ("mzl.u.perimeter", "boundary"),
        ("mzl.u.zoning", "zoning"),
        ("mzl.u.atg", "risk"),
        ("mzl.ctx.land_value_zones", "context"),
        ("mzl.ctx.licensing_2023", "context"),
        ("mzl.ctx.cable", "context"),
    ]:
        conn.execute(
            text(
                "INSERT INTO sig.layer (key, market, source_id, service_url, layer_id, title, "
                "theme, ingested, retrieved_at) VALUES (:k, :m, :s, 'fixture', 0, :k, :th, "
                "true, :t) ON CONFLICT (key) DO NOTHING"
            ),
            {"k": key, "m": MARKET, "s": SRC, "th": theme, "t": NOW},
        )
    _rule(conn, "mzl.u.perimeter", "boundary", _box(X0, Y0, X1, Y1))
    # west half: Desarrollo / usos mixtos; east half: Conservación / residencial
    _rule(
        conn,
        "mzl.u.zoning",
        "zoning",
        _box(X0, Y0, XM, Y1),
        treatment="development",
        canonical_class="mixed_use",
    )
    _rule(
        conn,
        "mzl.u.zoning",
        "zoning",
        _box(XM, Y0, X1, Y1),
        treatment="conservation",
        canonical_class="residential",
    )
    # geotechnical area covering the north-east corner
    _rule(conn, "mzl.u.atg", "risk", _box(XM, Y0 + 0.006, X1, Y1))
    # land value zones: west cheaper but grew more
    _rule(
        conn,
        "mzl.ctx.land_value_zones",
        "context",
        _box(X0, Y0, XM, Y1),
        attributes={"valor_metro_2022": 100000, "valor_metro_2026": 180000},
    )
    _rule(
        conn,
        "mzl.ctx.land_value_zones",
        "context",
        _box(XM, Y0, X1, Y1),
        attributes={"valor_metro_2022": 400000, "valor_metro_2026": 420000},
    )
    # licensing actions clustered in the south-west
    for i in range(5):
        x, y = X0 + 0.001 + i * 0.0003, Y0 + 0.001
        _rule(conn, "mzl.ctx.licensing_2023", "context", f"POINT({x} {y})")
    _rule(conn, "mzl.ctx.cable", "context", f"LINESTRING({X0} {Y0}, {X0} {Y1})")
    # parcels: a big vacant lot in the south-west, built-up blocks elsewhere
    _parcel(conn, _box(X0 + 0.0005, Y0 + 0.0005, X0 + 0.0009, Y0 + 0.0009), 0, 1900)
    _parcel(conn, _box(X1 - 0.0009, Y1 - 0.0009, X1 - 0.0005, Y1 - 0.0005), 3000, 1900)
    _parcel(conn, _box(X1 - 0.0019, Y0 + 0.0005, X1 - 0.0015, Y0 + 0.0009), 300, 1900)
    # next to the vacant lot (same cell): an excluded use code (horizontal-property unit) with no
    # built area is never a vacant lot; the cadastre stores codes as numbers ("60.0")
    _parcel(conn, _box(X0 + 0.0010, Y0 + 0.0005, X0 + 0.0014, Y0 + 0.0009), 0, 1900, use=60.0)
    conn.execute(
        text(
            "INSERT INTO sig.property (market, kind, channel, point, status, source_id, "
            "retrieved_at) VALUES (:m, 'lot', 'auction', ST_SetSRID(ST_MakePoint(:x, :y), "
            "4326), 'new', :s, :t)"
        ),
        {"m": MARKET, "x": X0 + 0.0007, "y": Y0 + 0.0007, "s": SRC, "t": NOW},
    )


def _fake_sample(points: list[tuple[float, float]]) -> list[dict[str, str | None]]:
    # high landslide hazard (pixel 5) in the east, low (1) in the west
    return [
        {"mzl.u.landslide_hazard": "5" if x > XM else "1", "mzl.u.landslide_risk": None}
        for x, _ in points
    ]


LABELS = {"mzl.u.landslide_hazard": {"1": "low", "5": "high"}}


@pytest.fixture(scope="module")
def built(database_url: str) -> Any:
    engine = create_engine(database_url)
    with engine.begin() as conn:
        _seed(conn)
    cfg = load_zone_config(ManizalesInfo.zones_file)
    summary = build_zones(engine, cfg, MARKET, 9377, _fake_sample, LABELS)
    yield engine, cfg, summary
    with engine.begin() as conn:
        _cleanup(conn)


def _cells(engine: Any) -> dict[str, Any]:
    with engine.connect() as conn:
        rows = conn.execute(
            text(
                "SELECT c.cell_key, c.indicators, c.scores, c.pillars, c.ioz, "
                "ST_X(ST_Centroid(c.geom)) AS x FROM sig.zone_cell c JOIN sig.zone_run r "
                "ON r.id = c.run_id WHERE r.market = :m AND r.id = "
                "(SELECT id FROM sig.zone_run WHERE market = :m ORDER BY started_at DESC "
                "LIMIT 1)"
            ),
            {"m": MARKET},
        ).all()
    return {r.cell_key: r for r in rows}


def test_grid_covers_study_area(built: Any) -> None:
    engine, _, summary = built
    assert 18 <= summary["cells"] <= 60  # ~1.2 km2 / 5.8 ha per cell, plus clipped edges
    # layers that are not loaded in this synthetic town are reported, not invented
    assert any("public_works_1km" in n for n in summary["notes"])
    with engine.connect() as conn:
        status = conn.execute(
            text("SELECT status FROM sig.zone_run WHERE market = :m"), {"m": MARKET}
        ).scalar_one()
    assert status == "partial"


def test_indicators_follow_the_data(built: Any) -> None:
    engine, _, _ = built
    cells = _cells(engine)
    west = [c for c in cells.values() if c.x < XM - 0.002]
    east = [c for c in cells.values() if c.x > XM + 0.002]
    assert west and east
    assert all(c.indicators["treatment_score"]["value"] == 100 for c in west)
    assert all(c.indicators["treatment_score"]["dominant"] == "development" for c in west)
    assert all(c.indicators["treatment_score"]["value"] == 10 for c in east)
    growth_w = {round(c.indicators["land_value_growth"]["value"], 2) for c in west}
    assert growth_w == {0.8}
    assert all(c.indicators["landslide_hazard"]["class"] == "low" for c in west)
    assert all(c.indicators["landslide_hazard"]["value"] == 0 for c in east)
    assert "landslide_risk" not in next(iter(west)).indicators  # NoData is not a value
    restricted = [c.indicators["restricted_share"]["value"] for c in east]
    assert max(restricted) > 0.9 and min(restricted) == 0.0
    vacant = [c for c in cells.values() if c.indicators.get("large_vacant_lots", {}).get("value")]
    assert len(vacant) == 1
    assert vacant[0].indicators["large_vacant_lots"]["value"] == 1  # the "60.0" unit is excluded
    assert vacant[0].indicators["offers_in_cell"]["value"] == 1


def test_scores_and_profiles(built: Any) -> None:
    engine, cfg, _ = built
    cells = _cells(engine)
    west = [c for c in cells.values() if c.x < XM - 0.002]
    east = [c for c in cells.values() if c.x > XM + 0.002]
    mean = lambda cs, p: sum(c.ioz[p]["score"] for c in cs) / len(cs)  # noqa: E731
    assert mean(west, "desarrollar") > mean(east, "desarrollar")
    for c in cells.values():
        for prof in cfg.profiles:
            r = c.ioz[prof]
            assert r["score"] is None or 0 <= r["score"] <= 100
            assert 0 <= r["confidence"] <= 1
            assert r["class"] in {"green", "yellow", "red", "insufficient"}
        assert c.pillars["riesgo"]["confidence"] < 1  # landslide_risk raster missing


def test_api_config_cells_and_card(built: Any, database_url: str) -> None:
    from core.config import get_settings
    from core.db import session

    mp = pytest.MonkeyPatch()
    mp.setenv("SIG_DATABASE_URL", database_url)
    get_settings.cache_clear()
    session.get_engine.cache_clear()
    registry.register(MARKET, ProviderKind.MARKET_INFO, "meta", _Info())
    try:
        from core.api.app import create_app

        client = TestClient(create_app())
        cfg = client.get("/zones/config", params={"market": MARKET}).json()
        assert cfg["default_profile"] == "desarrollar"
        assert set(cfg["pillars"]) == {"norma", "suelo", "mercado", "catalizadores", "riesgo"}
        assert cfg["run"]["status"] == "partial" and not cfg["run"]["stale_config"]
        fc = client.get("/zones", params={"market": MARKET}).json()
        assert len(fc["features"]) == cfg["run"]["cells"]
        vac = next(f for f in fc["features"] if f["properties"]["large_vacant_lots"])
        card = client.get(f"/zones/{vac['properties']['key']}", params={"market": MARKET}).json()
        assert card["offers"] and card["offers"][0]["channel"] == "auction"
        ind = {i["key"]: i for i in card["indicators"]}
        assert ind["land_value_growth"]["sources"][0]["title"]
        assert {"pros", "cons", "missing"} <= set(card["explain"])
        assert card["to_verify"]
        assert client.get("/zones/1;drop", params={"market": MARKET}).status_code in (400, 404)
    finally:
        registry.unregister(MARKET, ProviderKind.MARKET_INFO, "meta")
        mp.undo()
        get_settings.cache_clear()
        session.get_engine.cache_clear()


def test_rebuild_writes_audit_only_for_changed_cells(built: Any) -> None:
    engine, cfg, _ = built
    with engine.begin() as conn:  # the auction disappears; nothing scored changes
        conn.execute(
            text("UPDATE sig.property SET status = 'closed' WHERE market = :m"), {"m": MARKET}
        )
    second = build_zones(engine, cfg, MARKET, 9377, _fake_sample, LABELS)
    assert second["changed"] == 0
    with engine.connect() as conn:
        n = conn.execute(
            text(
                "SELECT count(*) FROM sig.audit_log WHERE actor = 'zone_builder' "
                "AND entity_id LIKE :p"
            ),
            {"p": f"{MARKET}:run:%"},
        ).scalar_one()
    assert n >= 2


def test_missing_study_area_fails_cleanly(database_url: str) -> None:
    engine = create_engine(database_url)
    cfg = load_zone_config(ManizalesInfo.zones_file)
    with pytest.raises(ZoneBuildError):
        build_zones(engine, cfg, "zz_nothing_here", 9377)
    with engine.begin() as conn:
        st = conn.execute(text("SELECT status FROM sig.zone_run WHERE market = 'zz_nothing_here'"))
        assert st.scalar_one() == "failed"
        conn.execute(text("DELETE FROM sig.zone_run WHERE market = 'zz_nothing_here'"))


def test_attribute_mean_on_point_layer(database_url: str) -> None:
    """A point layer (one centroid per parcel with a zone value) averages the points per cell."""
    from core.zones.build import _attr_mean

    engine = create_engine(database_url)
    cfg = load_zone_config(ManizalesInfo.zones_file)
    ind = next(i for i in cfg.indicators if i.key == "land_value_2026")
    with engine.begin() as conn:
        conn.execute(text("CREATE TEMP TABLE _zc (key text, land geometry, g geometry)"))
        conn.execute(
            text("INSERT INTO _zc VALUES ('a', ST_GeomFromText(:w), ST_GeomFromText(:w))"),
            {"w": _box(0, 0, 100, 100)},
        )
        conn.execute(text("CREATE TEMP TABLE _l (v text, v2 text, gm geometry)"))
        for x, v, v2 in [(10, "100", "50"), (20, "300", "100"), (500, "900", "1")]:
            conn.execute(
                text("INSERT INTO _l VALUES (:v, :v2, ST_MakePoint(:x, 10))"),
                {"v": v, "v2": v2, "x": x},
            )
        assert _attr_mean(conn, ind, growth=False) == {"a": {"value": 200}}
        assert _attr_mean(conn, ind, growth=True) == {"a": {"value": 1.5}}
        conn.execute(text("DROP TABLE _zc, _l"))
