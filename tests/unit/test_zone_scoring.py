"""Zone scoring maths and the Manizales zone configuration."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from adapters.co_manizales.adapter import MarketInfo
from core.zones.config import Indicator, load_zone_config
from core.zones.scoring import (
    classify,
    explain,
    linear_scores,
    percentile_scores,
    score_cells,
    zone_index,
)


def test_percentiles_mid_rank_ties_and_direction() -> None:
    s = percentile_scores({"a": 1, "b": 2, "c": 2, "d": 3, "e": None})
    assert s == {"a": 0.0, "b": 50.0, "c": 50.0, "d": 100.0}
    assert percentile_scores({"a": 1, "d": 3}, direction=-1) == {"a": 100.0, "d": 0.0}
    assert percentile_scores({"x": 7}) == {"x": 50.0}
    assert percentile_scores({"x": None}) == {}


def test_linear_scale_clips_and_flips() -> None:
    assert linear_scores({"a": 0.25, "b": 2.0, "c": -1}, 0, 1) == {"a": 25.0, "b": 100.0, "c": 0.0}
    assert linear_scores({"a": 0.25}, 0, 1, direction=-1) == {"a": 75.0}
    with pytest.raises(ValueError):
        linear_scores({"a": 1}, 1, 1)


def test_zone_index_redistributes_missing_pillars() -> None:
    pillars = {"a": {"score": 80, "confidence": 1.0}, "b": {"score": None, "confidence": 0.0}}
    r = zone_index(pillars, {"a": 1, "b": 1})
    assert r == {"score": 80.0, "confidence": 0.5}
    r = zone_index(
        {"a": {"score": 80, "confidence": 1.0}, "b": {"score": 20, "confidence": 0.5}},
        {"a": 1, "b": 1},
    )
    assert r["score"] == pytest.approx((80 + 0.5 * 20) / 1.5, abs=0.1)
    assert zone_index({}, {"a": 1})["score"] is None


def test_classify_thresholds() -> None:
    cfg = load_zone_config(MarketInfo.zones_file)
    assert classify(65, 0.9, cfg.classes) == "green"
    assert classify(45, 0.9, cfg.classes) == "yellow"
    assert classify(10, 0.9, cfg.classes) == "red"
    assert classify(90, 0.2, cfg.classes) == "insufficient"
    assert classify(None, 1.0, cfg.classes) == "insufficient"


def test_manizales_config_is_consistent() -> None:
    cfg = load_zone_config(MarketInfo.zones_file)
    assert cfg.default_profile in cfg.profiles
    assert len(cfg.config_hash) == 16
    for prof in cfg.profiles.values():
        assert set(prof.weights) == set(cfg.pillars)
    for pillar in cfg.pillars:  # every pillar has at least one scored indicator
        assert any(i.pillar == pillar and i.weight > 0 for i in cfg.indicators)


def test_score_cells_and_explain() -> None:
    cfg = load_zone_config(MarketInfo.zones_file)
    raw = {
        "good": {
            "treatment_score": {"value": 100},
            "restricted_share": {"value": 0.0},
            "land_value_growth": {"value": 0.8},
            "landslide_hazard": {"value": 100},
        },
        "bad": {
            "treatment_score": {"value": 10},
            "restricted_share": {"value": 0.9},
            "land_value_growth": {"value": 0.05},
            "landslide_hazard": {"value": 0},
        },
    }
    out = score_cells(cfg, raw)
    assert out["good"]["ioz"]["desarrollar"]["score"] > out["bad"]["ioz"]["desarrollar"]["score"]
    assert out["good"]["scores"]["restricted_share"] == 100.0  # direction -1, scale [0, 1]
    ex = explain(cfg, out["bad"]["scores"], raw["bad"])
    assert "treatment_score" in {x["key"] for x in ex["cons"]}
    assert "licensing_500m" in {x["key"] for x in ex["missing"]}


def test_indicator_validation() -> None:
    with pytest.raises(ValidationError):
        Indicator(key="x", pillar="p", kind="feature_count_within", label="x", layers=["l"])
    with pytest.raises(ValidationError):
        Indicator(
            key="x",
            pillar="p",
            kind="polygon_attribute_mean",
            label="x",
            layers=["l"],
            attribute="bad name; drop",
        )
    ind = Indicator(
        key="x",
        pillar="p",
        kind="polygon_attribute_mean",
        label="x",
        layers=["l"],
        attribute="valor_metro_2026",
    )
    assert ind.attribute_sql() == "z.attributes->>'valor_metro_2026'"
    ind = Indicator(
        key="t",
        pillar="p",
        kind="zoning_attribute_score",
        label="t",
        layers=["l"],
        attribute="treatment",
        scores={"development": 100},
    )
    assert ind.attribute_sql() == "z.treatment"


def test_rank_classes_paint_only_the_top_green() -> None:
    from core.zones.config import Classes
    from core.zones.scoring import rank_classes

    cls = Classes(mode="rank", green_top=0.2, yellow_top=0.5)
    res = {f"c{i}": {"score": 50 + i, "confidence": 0.9} for i in range(10)}
    res["weak"] = {"score": 99, "confidence": 0.1}
    out = rank_classes(res, cls)
    assert [k for k, v in out.items() if v == "green"] == ["c8", "c9"]
    assert sum(v == "yellow" for v in out.values()) == 3
    assert out["weak"] == "insufficient"
