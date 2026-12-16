"""Pure scoring functions for zone cells (no database, no network).

Raw indicator values are turned into 0-100 scores (city percentile by default), grouped into
pillar scores with a confidence, and combined into the zone opportunity index (IOZ) for an
investor profile. The viewer repeats only the last step (pillars x profile weights) in
JavaScript, so moving a slider never needs a server round trip.
"""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections.abc import Mapping
from typing import Any

from .config import Classes, Indicator, ZoneConfig

VALUATION_CONFIDENCE = {"observed": 1.0, "estimated": 0.5}


def percentile_scores(values: Mapping[str, float | None], direction: int = 1) -> dict[str, float]:
    """Mid-rank percentile (0-100) of each non-missing value among all of them.

    Ties share the same score; with a single value the score is 50. ``direction=-1`` flips the
    scale so that the lowest raw value gets the highest score.
    """
    present = {k: float(v) for k, v in values.items() if v is not None}
    if not present:
        return {}
    ordered = sorted(present.values())
    n = len(ordered)
    out: dict[str, float] = {}
    for key, v in present.items():
        if n == 1:
            pct = 50.0
        else:
            below = bisect_left(ordered, v)
            equal = bisect_right(ordered, v) - below
            pct = 100.0 * (below + (equal - 1) / 2) / (n - 1)
        out[key] = round(pct if direction == 1 else 100.0 - pct, 1)
    return out


def linear_scores(
    values: Mapping[str, float | None], lo: float, hi: float, direction: int = 1
) -> dict[str, float]:
    """Linear map of [lo, hi] onto [0, 100] (clipped); ``direction=-1`` flips it."""
    if hi == lo:
        raise ValueError("scale min and max must differ")
    out: dict[str, float] = {}
    for key, v in values.items():
        if v is None:
            continue
        s = max(0.0, min(100.0, 100.0 * (float(v) - lo) / (hi - lo)))
        out[key] = round(s if direction == 1 else 100.0 - s, 1)
    return out


def indicator_scores(ind: Indicator, values: Mapping[str, float | None]) -> dict[str, float]:
    """Scores of one indicator for every cell that has a value."""
    if ind.scale is not None:
        return linear_scores(values, ind.scale[0], ind.scale[1], ind.direction)
    return percentile_scores(values, ind.direction)


def pillar_scores(
    cfg: ZoneConfig, scores: Mapping[str, float], confidences: Mapping[str, float]
) -> dict[str, dict[str, float | None]]:
    """Weighted pillar score and confidence for one cell.

    ``scores`` / ``confidences`` are keyed by indicator. Confidence of a pillar = share of its
    indicator weight that is present, each indicator counted at its own confidence (observed
    1.0, estimated 0.5). A pillar with no indicator present has score None and confidence 0.
    """
    out: dict[str, dict[str, float | None]] = {}
    for pillar in cfg.pillars:
        inds = [i for i in cfg.indicators if i.pillar == pillar and i.weight > 0]
        total_w = sum(i.weight for i in inds)
        num = den = 0.0
        for ind in inds:
            if ind.key not in scores:
                continue
            c = confidences.get(ind.key, VALUATION_CONFIDENCE[ind.valuation])
            num += ind.weight * c * scores[ind.key]
            den += ind.weight * c
        out[pillar] = {
            "score": round(num / den, 1) if den else None,
            "confidence": round(den / total_w, 2) if total_w else 0.0,
        }
    return out


def zone_index(
    pillars: Mapping[str, Mapping[str, Any]], weights: Mapping[str, float]
) -> dict[str, float | None]:
    """IOZ = sum(w * c * P) / sum(w * c) over pillars with a score; confidence = sum(w*c)/sum(w).

    Missing pillars hand their weight to the others (and lower the confidence) instead of
    being filled with an invented value.
    """
    num = den = 0.0
    total = sum(w for w in weights.values() if w > 0)
    for name, w in weights.items():
        p = pillars.get(name) or {}
        if w <= 0 or p.get("score") is None:
            continue
        c = float(p.get("confidence") or 0.0)
        num += w * c * float(p["score"])
        den += w * c
    return {
        "score": round(num / den, 1) if den else None,
        "confidence": round(den / total, 2) if total else 0.0,
    }


def classify(score: float | None, confidence: float, classes: Classes) -> str:
    """Traffic light: green / yellow / red, or insufficient when data are too thin."""
    if score is None or confidence < classes.min_confidence:
        return "insufficient"
    if score >= classes.green:
        return "green"
    if score >= classes.yellow:
        return "yellow"
    return "red"


def rank_classes(results: Mapping[str, Mapping[str, Any]], classes: Classes) -> dict[str, str]:
    """Rank-mode classes: share of the scored, confident cells that each cell beats."""
    valid = sorted(
        (
            (float(r["score"]), k)
            for k, r in results.items()
            if r.get("score") is not None
            and float(r.get("confidence") or 0) >= classes.min_confidence
        ),
        reverse=True,
    )
    out = {k: "insufficient" for k in results}
    n = len(valid)
    for i, (_, k) in enumerate(valid):
        frac = i / n
        out[k] = (
            "green"
            if frac < classes.green_top
            else ("yellow" if frac < classes.yellow_top else "red")
        )
    return out


def score_cells(
    cfg: ZoneConfig, raw: Mapping[str, Mapping[str, Mapping[str, Any]]]
) -> dict[str, dict[str, Any]]:
    """Score every cell. ``raw[cell][indicator] = {"value": float | None, ...}``.

    Returns per cell: ``scores`` (indicator -> 0-100), ``pillars`` and ``ioz`` (profile ->
    score, confidence, class).
    """
    per_ind: dict[str, dict[str, float]] = {}
    for ind in cfg.indicators:
        values = {cell: (vals.get(ind.key) or {}).get("value") for cell, vals in raw.items()}
        per_ind[ind.key] = indicator_scores(ind, values)
    out: dict[str, dict[str, Any]] = {}
    for cell, vals in raw.items():
        scores = {k: s[cell] for k, s in per_ind.items() if cell in s}
        confidences = {
            ind.key: float(
                (vals.get(ind.key) or {}).get("confidence", VALUATION_CONFIDENCE[ind.valuation])
            )
            for ind in cfg.indicators
            if ind.key in scores
        }
        pillars = pillar_scores(cfg, scores, confidences)
        ioz = {}
        for name, prof in cfg.profiles.items():
            r = zone_index(pillars, prof.weights)
            r["class"] = classify(r["score"], float(r["confidence"] or 0), cfg.classes)
            ioz[name] = r
        out[cell] = {"scores": scores, "pillars": pillars, "ioz": ioz}
    if cfg.classes.mode == "rank":
        for name in cfg.profiles:
            ranked = rank_classes({c: v["ioz"][name] for c, v in out.items()}, cfg.classes)
            for c, cls in ranked.items():
                out[c]["ioz"][name]["class"] = cls
    return out


def explain(
    cfg: ZoneConfig,
    scores: Mapping[str, float],
    indicators: Mapping[str, Mapping[str, Any]],
    *,
    high: float = 70.0,
    low: float = 30.0,
) -> dict[str, list[dict[str, Any]]]:
    """Plain list of what helps (score >= high) and what hurts (score <= low) a cell."""
    pros: list[dict[str, Any]] = []
    cons: list[dict[str, Any]] = []
    missing: list[dict[str, Any]] = []
    for ind in cfg.indicators:
        item = {
            "key": ind.key,
            "label": ind.label,
            "pillar": ind.pillar,
            "value": (indicators.get(ind.key) or {}).get("value"),
            "unit": ind.unit,
            "score": scores.get(ind.key),
            "valuation": ind.valuation,
        }
        if ind.key not in scores:
            if ind.weight > 0:
                missing.append(item)
        elif ind.weight > 0 and scores[ind.key] >= high:
            pros.append(item)
        elif ind.weight > 0 and scores[ind.key] <= low:
            cons.append(item)
    pros.sort(key=lambda x: -x["score"])
    cons.sort(key=lambda x: x["score"])
    return {"pros": pros, "cons": cons, "missing": missing}
