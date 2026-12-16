"""Rule-based, market-agnostic interpretation of a parcel lookup.

The core only (1) turns the ``/parcels`` properties into flat, traceable *facts* and
(2) evaluates the rules of a market's ``interpretation.yaml``. All wording, thresholds and
glossary entries live in the adapter configuration. A statement is emitted only when every
fact it refers to exists, and each statement carries the facts (value, observed/estimated,
source) that support it.
"""

from __future__ import annotations

import string
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import yaml

LISTS = ("puntos_a_favor", "puntos_en_contra", "que_falta_verificar", "siguientes_analisis")
COLORS = ("verde", "amarillo", "rojo")  # ordered from best to worst
CONFIDENCE = ("alta", "media", "baja")


@dataclass(frozen=True)
class Fact:
    """One traceable value about the parcel."""

    key: str
    value: Any
    valuation: str  # "observed" | "estimated"
    source: str  # layer key, table or method


@dataclass
class Statement:
    """One sentence of the interpretation plus the facts it rests on."""

    id: str
    text: str
    facts: list[dict[str, Any]] = field(default_factory=list)


class InterpretationConfigError(ValueError):
    """The market's interpretation file is malformed."""


def load_config(path: Path) -> dict[str, Any]:
    """Read and minimally validate an interpretation YAML file."""
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    for key in ("disclaimer", "semaforo", "rules", "glossary"):
        if key not in data:
            raise InterpretationConfigError(f"{path.name}: missing section {key!r}")
    return data


# --------------------------------------------------------------------------- facts


def extract_facts(props: dict[str, Any], config: dict[str, Any]) -> dict[str, Fact]:
    """Flatten ``/parcels`` properties into facts keyed by dotted names."""
    facts: dict[str, Fact] = {}
    parcel_src = props.get("source_ref") or "parcel"

    def put(key: str, value: Any, valuation: str, source: str) -> None:
        if value is not None and value != "":
            facts[key] = Fact(key, value, valuation, source)

    put("parcel.area_m2", props.get("area_m2"), "estimated", "parcel geometry (metric CRS)")
    put("parcel.area_reported_m2", props.get("area_reported_m2"), "observed", parcel_src)
    attrs = props.get("attributes") or {}
    for fact_name, attr in (config.get("parcel_attributes") or {}).items():
        put(f"parcel.{fact_name}", attrs.get(attr), "observed", parcel_src)
    a_map, a_rec = props.get("area_m2"), facts.get("parcel.area_record_m2")
    if a_map and a_rec and a_rec.value:
        diff = 100 * abs(a_map - a_rec.value) / a_rec.value
        put("parcel.area_diff_pct", round(diff, 1), "estimated", "map area vs. record area")

    overlays = props.get("overlays") or []
    zoning = sorted(
        (o for o in overlays if o.get("theme") == "zoning" and o.get("overlap_m2")),
        key=lambda o: -o["overlap_m2"],
    )
    if zoning:
        z = zoning[0]
        for name in ("norm_code", "sub_norm_code", "treatment", "canonical_class", "local_class"):
            put(f"zoning.{name}", z.get(name), "observed", z["layer_key"])
        put("zoning.pct", z.get("overlap_pct"), "estimated", z["layer_key"])
        relevant = [o for o in zoning if (o.get("overlap_pct") or 0) >= 1]
        put("zoning.count", len(relevant), "estimated", z["layer_key"])
        if len(relevant) > 1:
            others = ", ".join(
                f"{o.get('norm_code')} ({o.get('overlap_pct')} %)" for o in relevant[1:]
            )
            put("zoning.others", others, "estimated", z["layer_key"])

    by_class: dict[str, list[dict[str, Any]]] = {}
    for o in overlays:
        if o.get("theme") != "zoning" and o.get("canonical_class"):
            by_class.setdefault(o["canonical_class"], []).append(o)
    for cls, items in by_class.items():
        layer = items[0]["layer_key"]
        put(f"overlay.{cls}.present", True, "observed", layer)
        polys = [o for o in items if o.get("overlap_m2") is not None]
        if polys:
            put(f"overlay.{cls}.m2", round(sum(o["overlap_m2"] for o in polys)), "estimated", layer)
            pct = min(100.0, sum(o.get("overlap_pct") or 0 for o in polys))
            put(f"overlay.{cls}.pct", round(pct, 1), "estimated", layer)
        labels = sorted({o["label"] for o in items if o.get("label")})
        if labels:
            put(f"overlay.{cls}.labels", ", ".join(labels), "observed", layer)
        dists = [o["distance_m"] for o in items if o.get("distance_m") is not None]
        if dists:
            put(f"overlay.{cls}.distance_m", round(min(dists)), "estimated", layer)
    for o in overlays:  # line layers without a canonical class (e.g. road codes)
        if o.get("distance_m") is not None:
            key = f"line.{o.get('theme')}.distance_m"
            if key not in facts or o["distance_m"] < facts[key].value:
                put(key, round(o["distance_m"]), "estimated", o["layer_key"])

    r = props.get("restrictions") or {}
    src = ", ".join(r.get("layers") or []) or "restriction layers"
    if r.get("union_pct") is not None:
        put("restrictions.pct", r["union_pct"], "estimated", src)
        put("restrictions.union_m2", round(r["union_m2"]), "estimated", src)
        put("restrictions.free_m2", round(r["free_m2"]), "estimated", src)

    for sample in props.get("raster_samples") or []:
        name = sample["layer_key"].split(".")[-1]  # e.g. landslide_hazard
        src = f"{sample['source_ref']} ({sample['method']})"
        put(f"raster.{name}.sampled", True, "estimated", src)
        put(f"raster.{name}.n_points", sample["n_points"], "estimated", src)
        put(f"raster.{name}.labels_status", sample.get("labels_status"), "estimated", src)
        for label, pct in (sample.get("distribution") or {}).items():
            put(f"raster.{name}.{label}_pct", pct, "estimated", src)

    for key, names in (config.get("labels_es") or {}).items():
        if key in facts and facts[key].value in names:
            f = facts[key]
            put(f"{key}_es", names[f.value], f.valuation, f.source)
    return facts


# --------------------------------------------------------------------------- rules


class _FactFormatter(string.Formatter):
    """``str.format`` that resolves dotted fact names and records which facts were used."""

    def __init__(self, facts: dict[str, Fact]) -> None:
        self.facts = facts
        self.used: list[str] = []

    def get_field(self, field_name: str, args: Any, kwargs: Any) -> tuple[Any, str]:
        if field_name not in self.facts:
            raise KeyError(field_name)
        self.used.append(field_name)
        return self.facts[field_name].value, field_name

    def format_field(self, value: Any, format_spec: str) -> str:
        if isinstance(value, float) and not format_spec:
            format_spec = ",.0f"
        if isinstance(value, int) and not isinstance(value, bool) and not format_spec:
            format_spec = ","
        out = format(value, format_spec)
        # Spanish number style: 13,003.5 -> 13.003,5
        if format_spec and any(c in format_spec for c in ",.") and isinstance(value, int | float):
            out = out.replace(",", "\0").replace(".", ",").replace("\0", ".")
        return out


def _check(cond: dict[str, Any], facts: dict[str, Fact], used: list[str]) -> bool:
    if "all" in cond:
        return all(_check(c, facts, used) for c in cond["all"])
    if "any" in cond:
        return any(_check(c, facts, used) for c in cond["any"])
    name = cond["fact"]
    if "missing" in cond:
        return (name not in facts) == bool(cond["missing"])
    if name not in facts:
        return False
    value = facts[name].value
    used.append(name)
    ops = {
        "exists": lambda v, x: bool(x),
        "eq": lambda v, x: v == x,
        "ne": lambda v, x: v != x,
        "in": lambda v, x: v in x,
        "gte": lambda v, x: v >= x,
        "gt": lambda v, x: v > x,
        "lte": lambda v, x: v <= x,
        "lt": lambda v, x: v < x,
    }
    return all(not (op in cond and not fn(value, cond[op])) for op, fn in ops.items())


def _render(text: str, facts: dict[str, Fact]) -> tuple[str, list[str]] | None:
    fmt = _FactFormatter(facts)
    try:
        return fmt.format(text), fmt.used
    except KeyError:
        return None  # a referenced fact is missing: never state it


def _refs(names: list[str], facts: dict[str, Fact]) -> list[dict[str, Any]]:
    seen: dict[str, dict[str, Any]] = {}
    for n in names:
        if n in facts and n not in seen:
            seen[n] = asdict(facts[n])
    return list(seen.values())


def _semaforo(config: dict[str, Any], facts: dict[str, Fact]) -> dict[str, Any]:
    sem = config["semaforo"]
    name = sem["fact"]
    if name in facts:
        value = facts[name].value
        color = next(b["color"] for b in sem["bands"] if value < b["below"])
        reason_tpl, used = sem["reasons"][color], [name]
    else:
        color, reason_tpl, used = sem["missing"]["color"], sem["missing"]["reason"], []
    rendered = _render(reason_tpl, facts)
    reasons = [rendered[0]] if rendered else []
    used += rendered[1] if rendered else []
    for ov in sem.get("overrides", []):
        u: list[str] = []
        if _check(ov["when"], facts, u):
            r = _render(ov["reason"], facts)
            if r is None:
                continue
            if COLORS.index(ov["color"]) > COLORS.index(color):
                color = ov["color"]
            reasons.append(r[0])
            used += u + r[1]
    return {"color": color, "reasons": reasons, "facts": _refs(used, facts)}


def interpret(
    props: dict[str, Any], config: dict[str, Any], extra_facts: dict[str, Fact] | None = None
) -> dict[str, Any]:
    """Interpret one parcel or area. ``props`` are the properties returned by ``/parcels``;
    ``extra_facts`` adds facts computed elsewhere (e.g. an area analysis)."""
    facts = extract_facts(props, config)
    for key, fact in (extra_facts or {}).items():
        facts[key] = fact
    for key, names in (config.get("labels_es") or {}).items():
        if key in (extra_facts or {}) and facts[key].value in names:
            f = facts[key]
            facts[f"{key}_es"] = Fact(f"{key}_es", names[f.value], f.valuation, f.source)
    out: dict[str, Any] = {name: [] for name in LISTS}
    gaps = 0
    for rule in config["rules"]:
        used: list[str] = []
        if not _check(rule.get("when", {"all": []}), facts, used):
            continue
        rendered = _render(rule["text"], facts)
        if rendered is None:
            continue
        text, fields = rendered
        stmt = Statement(rule["id"], text, _refs(used + fields, facts))
        out[rule["list"]].append(asdict(stmt))
        gaps += int(bool(rule.get("lowers_confidence")))

    glossary = []
    for term in config["glossary"]:
        used = []
        if _check(term["when"], facts, used):
            glossary.append(
                {
                    "id": term["id"],
                    "termino": term["term"],
                    "explicacion": term["text"].strip(),
                    "facts": _refs(used, facts),
                }
            )

    semaforo = _semaforo(config, facts)
    headline = _render(config["headline"][semaforo["color"]], facts)
    confidence = CONFIDENCE[min(gaps, len(CONFIDENCE) - 1)]
    return {
        "headline": headline[0] if headline else config["headline"]["fallback"],
        "semaforo": semaforo,
        **out,
        "que_significa": glossary,
        "confianza": confidence,
        "facts": [asdict(f) for f in facts.values()],
        "disclaimer": config["disclaimer"].strip(),
        "method": "rule-based (no LLM); rules and texts from the market adapter",
    }
