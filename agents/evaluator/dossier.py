"""Build the evidence dossier handed to the independent lot evaluator.

The evaluator (see ``GUIDE.md``) must judge a lot only from evidence, so the dossier is a
self-contained JSON with:

* the lot variants to compare (e.g. surveyed boundary vs. cadastral parcel), each with the
  standard area analysis (zoning, restrictions, live context, comparables, residual value)
  and the survey terrain block (slopes from the topographic survey);
* a terrain-adjusted residual value: useful land limited to free land below the buildable
  slope, extra cost on steep land, sale price anchored to the market evidence file;
* market evidence gathered by hand (asking prices, trends) with URLs;
* open questions and known data gaps.

Nothing here calls an LLM. The evaluation itself runs in assisted mode: the dossier is written
to ``inbox/evaluations/<id>.json`` and processed by an independent Claude session that sees
only the guide, the rubric and this dossier.

Usage::

    python -m agents.evaluator.dossier --report data/x/out/report_survey.json \
        --report data/x/out/report_parcel_X.json --market co_manizales \
        --evidence data/x/market_evidence.yaml --title "Lot X" --out inbox/evaluations
"""

from __future__ import annotations

import argparse
import hashlib
import json
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from statistics import median
from typing import Any

import yaml

from core.api.geo import market_info
from core.registry import load_adapters
from core.site.valuation import SCENARIOS, load_valuation_config, residual

DOSSIER_VERSION = "1"


def _price_anchor(evidence: dict[str, Any]) -> dict[str, Any] | None:
    """Per-m2 asking prices in the evidence file -> conservative / base / optimistic."""
    vals: list[float] = []
    for it in evidence.get("items", []):
        if "value_cop_m2" in it:
            vals.append(float(it["value_cop_m2"]))
        if "value_cop_m2_range" in it:
            vals.extend(float(v) for v in it["value_cop_m2_range"])
    if len(vals) < 2:
        return None
    vals.sort()
    return {
        "conservador": vals[0],
        "base": median(vals),
        "optimista": vals[-1],
        "n": len(vals),
        "basis": "asking prices per m2 from market_evidence (min / median / max), "
        "before the negotiation discount",
    }


def terrain_adjusted_value(
    report: dict[str, Any], market: str, evidence: dict[str, Any], survey_cfg: dict[str, Any]
) -> dict[str, Any] | None:
    """Residual land value with slope-limited useful land and market-anchored prices."""
    sv = report.get("survey")
    path = getattr(market_info(market), "valuation_file", None)
    if not sv or not path:
        return None
    cfg = load_valuation_config(Path(path))
    gross = report["areas"]["site_m2"]
    usable = sv.get("free_below_max_slope_m2", sv["below_max_slope_m2"])
    gentle = sv.get("free_below_costly_slope_m2", sv["below_costly_slope_m2"])
    steep_share = max(0.0, (usable - gentle) / usable) if usable else 0.0
    premium = float(survey_cfg.get("steep_cost_premium", 0.0))
    anchor = _price_anchor(evidence)
    out: dict[str, Any] = {
        "gross_m2": gross,
        "usable_free_m2": usable,
        "usable_gentle_m2": gentle,
        "steep_share_of_usable": round(steep_share, 3),
        "steep_cost_premium": premium,
        "price_anchor": anchor,
        "scenarios": {},
        "method": (
            "core.site.valuation.residual with free_m2 = free land below the maximum "
            "buildable slope (survey), direct cost x (1 + premium x steep share), sale price "
            "from market evidence less the negotiation discount when available"
        ),
        "valuation": "estimated",
    }
    for name in SCENARIOS:
        s = cfg.scenarios[name]
        price = s.price
        if anchor:
            price = anchor[name] * (1 - cfg.asking_discount)
        s2 = replace(s, cost=s.cost * (1 + premium * steep_share), price=price)
        out["scenarios"][name] = residual(cfg, s2, usable, gross, price)
    return out


def _variant(report: dict[str, Any], tav: dict[str, Any] | None) -> dict[str, Any]:
    """The parts of a site report the evaluator needs (drops heavy geometries)."""
    areas = {k: v for k, v in report["areas"].items() if k != "geometry"}
    return {
        "site": {k: v for k, v in report["site"].items() if k not in ("geometry",)},
        "summary": report.get("summary"),
        "areas": areas,
        "parcels": report.get("parcels"),
        "overlays": report.get("overlays"),
        "terrain_public_rasters": report.get("terrain"),
        "survey_terrain": report.get("survey"),
        "context": report.get("context"),
        "comparables": report.get("comparables"),
        "residual_value_default": report.get("valuation"),
        "residual_value_terrain_adjusted": tav,
        "rule_based_interpretation": report.get("interpretation"),
        "warnings": report.get("warnings"),
    }


def build_dossier(
    reports: list[dict[str, Any]],
    market: str,
    evidence: dict[str, Any],
    title: str,
    open_questions: list[str],
    owner_facts: dict[str, Any],
) -> dict[str, Any]:
    """Assemble the dossier (pure function, testable)."""
    path = getattr(market_info(market), "survey_file", None)
    survey_cfg = yaml.safe_load(Path(path).read_text(encoding="utf-8")) if path else {}
    variants = {}
    for r in reports:
        key = r["site"].get("source_ref") or r["site"]["id"]
        variants[key] = _variant(r, terrain_adjusted_value(r, market, evidence, survey_cfg))
    body = json.dumps(
        [variants, owner_facts, evidence, open_questions], sort_keys=True, default=str
    )
    return {
        "dossier_version": DOSSIER_VERSION,
        "id": hashlib.sha1(body.encode()).hexdigest()[:12],  # noqa: S324 - not security
        "title": title,
        "market": market,
        "created_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "owner_facts": owner_facts,
        "open_questions": open_questions,
        "survey_settings": survey_cfg,
        "variants": variants,
        "market_evidence": evidence,
        "rules": [
            "Observed = read from an official source or document; estimated = computed.",
            "Asking prices are not transaction prices.",
            "Values marked UNVERIFIED must not drive the verdict on their own.",
        ],
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Build an evaluator dossier")
    ap.add_argument("--report", action="append", required=True)
    ap.add_argument("--market", default="co_manizales")
    ap.add_argument("--evidence", required=True)
    ap.add_argument("--owner-facts", help="YAML with facts the owner gave (optional)")
    ap.add_argument("--question", action="append", default=[])
    ap.add_argument("--title", required=True)
    ap.add_argument("--out", default="inbox/evaluations")
    args = ap.parse_args(argv)
    load_adapters([args.market])
    reports = [json.loads(Path(p).read_text(encoding="utf-8")) for p in args.report]
    evidence = yaml.safe_load(Path(args.evidence).read_text(encoding="utf-8"))
    facts = (
        yaml.safe_load(Path(args.owner_facts).read_text(encoding="utf-8"))
        if args.owner_facts
        else {}
    )
    d = build_dossier(reports, args.market, evidence, args.title, args.question, facts)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    p = out / f"dossier_{d['id']}.json"
    p.write_text(json.dumps(d, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    print(p)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
