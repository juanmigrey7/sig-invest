"""Quick residual land value of an area (market-agnostic).

Generalises the model used by hand for the first validation lot. The land value is what a
developer could pay after selling the project and paying construction, indirect costs,
financing and profit, capped at a share of sales (``alpha_cap``). All inputs come from the
market adapter's ``valuation.yaml`` and every output is an ESTIMATE.

When enough nearby asking prices of new/used apartments exist, the sale price per m2 of the
scenarios is anchored to them (asking minus a negotiation discount); otherwise the adapter's
default prices are used and labelled as assumptions.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from statistics import median
from typing import Any

import yaml

SCENARIOS = ("conservador", "base", "optimista")


@dataclass(frozen=True)
class Scenario:
    """Inputs of one scenario (shares are fractions, money in the market currency)."""

    cesion: float  # share of the net free area given up for roads / parks
    ic: float  # built m2 per m2 of useful land (construction index)
    price: float  # sale price per sellable m2
    cost: float  # direct construction cost per built m2
    profit: float  # developer profit, share of sales


@dataclass(frozen=True)
class ValuationConfig:
    """Global assumptions plus the three scenarios."""

    currency: str
    scenarios: dict[str, Scenario]
    sellable_ratio: float
    indirect: float
    finance: float
    alpha_cap: float
    years_to_payout: float
    discount_rate: float
    asking_discount: float
    min_price_comparables: int
    sensitivity_ic: tuple[float, ...]
    sensitivity_cost: tuple[float, ...]
    notes: tuple[str, ...] = ()


def load_valuation_config(path: Path) -> ValuationConfig:
    """Read an adapter's ``valuation.yaml``."""
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    scen = {name: Scenario(**raw["scenarios"][name]) for name in SCENARIOS}
    g = raw["global"]
    return ValuationConfig(
        currency=raw["currency"],
        scenarios=scen,
        sellable_ratio=g["sellable_ratio"],
        indirect=g["indirect"],
        finance=g["finance"],
        alpha_cap=g["alpha_cap"],
        years_to_payout=g["years_to_payout"],
        discount_rate=g["discount_rate"],
        asking_discount=g["asking_discount"],
        min_price_comparables=g["min_price_comparables"],
        sensitivity_ic=tuple(raw["sensitivity"]["ic"]),
        sensitivity_cost=tuple(raw["sensitivity"]["cost"]),
        notes=tuple(raw.get("notes") or ()),
    )


def _quantile(values: list[float], q: float) -> float:
    s = sorted(values)
    pos = q * (len(s) - 1)
    lo = int(pos)
    hi = min(lo + 1, len(s) - 1)
    return s[lo] + (s[hi] - s[lo]) * (pos - lo)


def anchored_prices(
    cfg: ValuationConfig, apartment_prices_m2: list[float]
) -> tuple[dict[str, float], dict[str, Any]]:
    """Sale price per scenario: from nearby asking prices when there are enough, else defaults."""
    if len(apartment_prices_m2) >= cfg.min_price_comparables:
        k = 1 - cfg.asking_discount
        prices = {
            "conservador": _quantile(apartment_prices_m2, 0.25) * k,
            "base": median(apartment_prices_m2) * k,
            "optimista": _quantile(apartment_prices_m2, 0.75) * k,
        }
        basis = {
            "source": "comparables",
            "n": len(apartment_prices_m2),
            "text": (
                f"Precio de venta anclado a {len(apartment_prices_m2)} anuncios de apartamentos "
                f"cercanos (percentiles 25/50/75 del precio pedido por m², menos "
                f"{cfg.asking_discount:.0%} de negociación)."
            ),
        }
    else:
        prices = {n: s.price for n, s in cfg.scenarios.items()}
        basis = {
            "source": "assumption",
            "n": len(apartment_prices_m2),
            "text": (
                "Precio de venta SUPUESTO (valores por defecto del adaptador): no hay al menos "
                f"{cfg.min_price_comparables} anuncios de apartamentos cercanos cargados."
            ),
        }
    return {k: round(v) for k, v in prices.items()}, basis


def residual(
    cfg: ValuationConfig, s: Scenario, free_m2: float, gross_m2: float, price: float
) -> dict[str, Any]:
    """Land residual of one scenario for ``free_m2`` buildable land out of ``gross_m2``."""
    useful = free_m2 * (1 - s.cesion)
    built = useful * s.ic
    sellable = built * cfg.sellable_ratio
    sales = sellable * price
    land = sales * (1 - cfg.indirect - cfg.finance - s.profit) - built * s.cost
    capped = land > cfg.alpha_cap * sales
    land = max(0.0, min(land, cfg.alpha_cap * sales))
    pv = land / (1 + cfg.discount_rate) ** cfg.years_to_payout
    return {
        "inputs": {
            "cesion": s.cesion,
            "ic": s.ic,
            "price_m2": round(price),
            "cost_m2": s.cost,
            "profit": s.profit,
        },
        "useful_land_m2": round(useful),
        "built_m2": round(built),
        "sellable_m2": round(sellable),
        "units_100m2": round(sellable / 100),
        "sales": round(sales),
        "land_value": round(land),
        "alpha_pct": round(100 * land / sales, 1) if sales else None,
        "capped_by_alpha": capped,
        "land_per_gross_m2": round(land / gross_m2) if gross_m2 else None,
        "land_per_free_m2": round(land / free_m2) if free_m2 else None,
        "pv_today": round(pv),
        "pv_per_gross_m2": round(pv / gross_m2) if gross_m2 else None,
    }


def sensitivity(
    cfg: ValuationConfig, free_m2: float, gross_m2: float, price: float
) -> dict[str, Any]:
    """Land value per gross m2 for the base scenario, varying IC and direct cost."""
    b = cfg.scenarios["base"]
    rows = []
    for ic in cfg.sensitivity_ic:
        row = []
        for cost in cfg.sensitivity_cost:
            s = Scenario(cesion=b.cesion, ic=ic, price=price, cost=cost, profit=b.profit)
            row.append(residual(cfg, s, free_m2, gross_m2, price)["land_per_gross_m2"])
        rows.append({"ic": ic, "values": row})
    return {"cost_columns": list(cfg.sensitivity_cost), "rows": rows}


def value_site(
    cfg: ValuationConfig, free_m2: float, gross_m2: float, apartment_prices_m2: list[float]
) -> dict[str, Any]:
    """Three scenarios + sensitivity grid. Everything returned is an estimate."""
    prices, basis = anchored_prices(cfg, apartment_prices_m2)
    out = {
        name: residual(cfg, cfg.scenarios[name], free_m2, gross_m2, prices[name])
        for name in SCENARIOS
    }
    return {
        "currency": cfg.currency,
        "free_m2": round(free_m2),
        "gross_m2": round(gross_m2),
        "price_basis": basis,
        "scenarios": out,
        "sensitivity": sensitivity(cfg, free_m2, gross_m2, prices["base"]),
        "assumptions": {
            "sellable_ratio": cfg.sellable_ratio,
            "indirect": cfg.indirect,
            "finance": cfg.finance,
            "alpha_cap": cfg.alpha_cap,
            "years_to_payout": cfg.years_to_payout,
            "discount_rate": cfg.discount_rate,
        },
        "notes": list(cfg.notes),
        "valuation": "estimated",
    }
