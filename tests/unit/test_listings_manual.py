"""Manual listing CSV: normalisation and data minimisation."""

from __future__ import annotations

from datetime import date
from pathlib import Path

from adapters.co_manizales.listings import normalize as nz
from adapters.co_manizales.listings.manual_csv import TEMPLATE, ManualCsvListings, parse_row
from core.listings.match import score_pair
from core.listings.quality import broken_fields, fill_rates


def _row(**kw: str) -> dict[str, str]:
    base = {
        "seen_on": "2026-12-13",
        "portal": "Fincaraiz",
        "url": "https://example.org/a/1",
        "type": "Apartamento",
        "price": "$ 320.000.000",
        "area_built_m2": "85,5",
        "estrato": "4",
        "barrio": "Palermo",
        "municipality": "Villa María",
        "address": "Calle 65 # 23-40 Apto 502",
        "advertiser_company": "Juan Pérez",
    }
    base.update(kw)
    return base


def test_parse_row_normalises_and_minimises() -> None:
    rec = parse_row(_row(), 2)
    assert rec is not None
    assert rec.kind == "apartment" and rec.price == 320_000_000
    assert rec.area_built_m2 == 85.5 and rec.estrato == 4
    assert rec.municipality == "VILLAMARIA"
    assert rec.address_raw is not None and "502" not in rec.address_raw
    assert rec.advertiser_company is None  # private person: never stored
    assert rec.portal == "fincaraiz" and rec.dedup_key == "fincaraiz:https://example.org/a/1"
    assert rec.issues == []


def test_company_advertiser_kept_and_issues_flagged() -> None:
    rec = parse_row(
        _row(advertiser_company="Inmobiliaria Ejemplo SAS", price="", municipality="Bogotá"), 3
    )
    assert rec is not None
    assert rec.advertiser_company == "INMOBILIARIA EJEMPLO SAS"
    assert "missing_price" in rec.issues and "missing_municipality" in rec.issues


def test_money_variants() -> None:
    assert nz.money("350 millones") == 350_000_000
    assert nz.money("350M") == 350_000_000
    assert nz.money("1.250.000") == 1_250_000
    assert nz.money("abc") is None
    assert nz.kind_of("Casa campestre") == "farm"
    assert nz.kind_of("Bodega") == "warehouse"


def test_template_parses(tmp_path: Path) -> None:
    recs = ManualCsvListings(TEMPLATE).collect()
    assert len(recs) == 1 and recs[0].seen_on == date(2026, 12, 13)
    semi = tmp_path / "m.csv"
    semi.write_text(TEMPLATE.read_text(encoding="utf-8").replace(",", ";"), encoding="utf-8")
    assert ManualCsvListings(semi).collect()[0].price == 320_000_000


def test_parser_break_check() -> None:
    recs = [parse_row(_row(price=""), i) for i in range(4)]
    rates = fill_rates(recs)
    assert rates["price"] == 0.0
    assert broken_fields(rates) == ["price"]


def test_match_score() -> None:
    row = {
        "a_kind": "apartment", "b_kind": "apartment", "a_addr": None, "b_addr": None,
        "a_area": 85, "b_area": 86, "a_price": 320e6, "b_price": 310e6, "dist": 30, "geo_conf": 0.7,
    }  # fmt: skip
    assert score_pair(row) > 0.8
    assert score_pair({**row, "b_kind": "lot"}) is None
    assert score_pair({**row, "geo_conf": 0.2}) is None  # seat-level points never match
