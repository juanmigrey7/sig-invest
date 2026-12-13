"""Rule engine: bands, overrides, gaps and the 'no claim without a fact' guarantee."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from core.interpret import extract_facts, interpret, load_config

MZL = Path(__file__).resolve().parents[2] / "adapters" / "co_manizales" / "interpretation.yaml"

CONFIG: dict[str, Any] = {
    "disclaimer": "ref only",
    "semaforo": {
        "fact": "restrictions.pct",
        "bands": [
            {"below": 20, "color": "verde"},
            {"below": 50, "color": "amarillo"},
            {"below": 100.01, "color": "rojo"},
        ],
        "reasons": {"verde": "v {restrictions.pct}", "amarillo": "a", "rojo": "r"},
        "missing": {"color": "amarillo", "reason": "no data"},
        "overrides": [
            {
                "when": {"fact": "overlay.non_mitigable.present", "exists": True},
                "color": "rojo",
                "reason": "non mitigable",
            }
        ],
    },
    "headline": {c: "h {zoning.norm_code}" for c in ("verde", "amarillo", "rojo")}
    | {"fallback": "fallback"},
    "rules": [
        {"id": "always", "list": "que_falta_verificar", "text": "verify norm"},
        {
            "id": "gap",
            "list": "que_falta_verificar",
            "lowers_confidence": True,
            "when": {"fact": "parcel.area_diff_pct", "gte": 3},
            "text": "diff {parcel.area_diff_pct:.1f}",
        },
        {
            "id": "needs_missing_fact",
            "list": "puntos_en_contra",
            "text": "ATG {overlay.geotechnical_treatment_area.labels}",
        },
        {
            "id": "dev",
            "list": "puntos_a_favor",
            "when": {"fact": "zoning.treatment", "eq": "development"},
            "text": "free {restrictions.free_m2:,} m2",
        },
    ],
    "glossary": [
        {
            "id": "an",
            "term": "AN",
            "when": {"fact": "zoning.norm_code", "exists": True},
            "text": "x",
        },
        {
            "id": "pv",
            "term": "PV",
            "when": {"fact": "overlay.value_capture_area.present", "exists": True},
            "text": "y",
        },
    ],
    "parcel_attributes": {"area_record_m2": "lot_m2"},
}


def _props(pct: float | None = 10.0, **extra: Any) -> dict[str, Any]:
    props: dict[str, Any] = {
        "area_m2": 1000.0,
        "attributes": {"lot_m2": 1000.0},
        "overlays": [
            {
                "layer_key": "z",
                "theme": "zoning",
                "norm_code": "AN 8",
                "treatment": "development",
                "canonical_class": "mixed_use",
                "overlap_m2": 1000.0,
                "overlap_pct": 100.0,
            },
        ],
        "restrictions": None
        if pct is None
        else {"union_pct": pct, "union_m2": pct * 10, "free_m2": 1000 - pct * 10, "layers": ["r"]},
    }
    props.update(extra)
    return props


@pytest.mark.parametrize(
    ("pct", "color"),
    [
        (0, "verde"),
        (19.9, "verde"),
        (20, "amarillo"),
        (49.9, "amarillo"),
        (50, "rojo"),
        (100, "rojo"),
    ],
)
def test_semaforo_bands(pct: float, color: str) -> None:
    assert interpret(_props(pct), CONFIG)["semaforo"]["color"] == color


def test_missing_restrictions_gives_configured_colour_and_reason() -> None:
    r = interpret(_props(None), CONFIG)
    assert r["semaforo"]["color"] == "amarillo"
    assert r["semaforo"]["reasons"] == ["no data"]


def test_override_only_makes_colour_worse() -> None:
    bad = {
        "layer_key": "k",
        "theme": "risk",
        "canonical_class": "non_mitigable",
        "overlap_m2": 5.0,
        "overlap_pct": 0.5,
    }
    props = _props(5.0)
    props["overlays"].append(bad)
    r = interpret(props, CONFIG)
    assert r["semaforo"]["color"] == "rojo"
    assert "non mitigable" in r["semaforo"]["reasons"]


def test_no_statement_without_its_fact() -> None:
    r = interpret(_props(10.0), CONFIG)
    ids = {
        s["id"]
        for name in ("puntos_a_favor", "puntos_en_contra", "que_falta_verificar")
        for s in r[name]
    }
    assert "needs_missing_fact" not in ids  # its text needs an ATG fact that does not exist
    assert {"always", "dev"} <= ids
    for s in r["puntos_a_favor"]:
        assert s["facts"], "every claim carries its supporting facts"
        assert all(f["valuation"] in ("observed", "estimated") and f["source"] for f in s["facts"])


def test_gap_lowers_confidence_and_is_explicit() -> None:
    ok = interpret(_props(10.0), CONFIG)
    assert ok["confianza"] == "alta"
    gap = interpret(_props(10.0, attributes={"lot_m2": 1100.0}), CONFIG)
    texts = [s["text"] for s in gap["que_falta_verificar"]]
    assert any(t.startswith("diff 9,1") for t in texts)
    assert gap["confianza"] == "media"


def test_glossary_only_for_terms_that_apply() -> None:
    terms = {g["id"] for g in interpret(_props(), CONFIG)["que_significa"]}
    assert terms == {"an"}


def test_spanish_number_format() -> None:
    r = interpret(_props(10.0, area_m2=12345.0), CONFIG)
    assert r["puntos_a_favor"][0]["text"] == "free 900 m2"
    facts = extract_facts(_props(10.0, area_m2=12345.0), CONFIG)
    assert facts["parcel.area_m2"].valuation == "estimated"


def test_manizales_config_is_valid_and_consistent() -> None:
    cfg = load_config(MZL)
    bands = [b["below"] for b in cfg["semaforo"]["bands"]]
    assert bands == sorted(bands) and bands[-1] > 100
    for rule in cfg["rules"]:
        assert rule["list"] in (
            "puntos_a_favor",
            "puntos_en_contra",
            "que_falta_verificar",
            "siguientes_analisis",
        ), rule["id"]
    always = {r["id"] for r in cfg["rules"] if "when" not in r}
    assert {"verify_norm", "verify_title", "verify_pot_changes"} <= always
    landslide = {r["id"] for r in cfg["rules"] if r["id"].startswith("verify_landslide")}
    assert landslide == {"verify_landslide", "verify_landslide_legend"}  # one always applies
    text = MZL.read_text(encoding="utf-8").lower()
    for banned in ("índice de construcción es", "altura máxima es", "$", "cop "):
        assert banned not in text  # no invented indices, heights or prices


def test_raster_sample_facts_and_rules() -> None:
    cfg = load_config(MZL)
    sample = {
        "layer_key": "mzl.u.landslide_risk",
        "n_points": 19,
        "method": "identify",
        "source_ref": "https://x/MapServer/37",
        "labels_status": "UNVERIFIED",
        "distribution": {"low": 30.0, "high": 40.0, "medium": 30.0},
    }
    hz = dict(sample, layer_key="mzl.u.landslide_hazard", distribution={"low": 100.0})
    props = _props(10.0, raster_samples=[hz, sample])
    facts = extract_facts(props, cfg)
    assert facts["raster.landslide_risk.high_pct"].value == 40.0
    assert facts["raster.landslide_risk.high_pct"].valuation == "estimated"
    r = interpret(props, cfg)
    ids = {s["id"] for k in ("puntos_en_contra", "que_falta_verificar") for s in r[k]}
    assert "landslide_risk_high" in ids and "verify_landslide_legend" in ids
    assert "verify_landslide" not in ids
    assert r["semaforo"]["color"] == "amarillo"  # 10 % restricted would be verde; override


def test_unsampled_landslide_is_an_explicit_gap() -> None:
    r = interpret(_props(10.0), load_config(MZL))
    assert "verify_landslide" in {s["id"] for s in r["que_falta_verificar"]}
