"""Interactive project model: residual land value with every variable exposed.

This is the engine behind the viewer's "project evaluator". It generalises
``core.site.valuation.residual`` (the quick three-scenario model) so that each input can be
moved by hand and the full cost breakdown is returned for display:

    useful land  = usable free land x (1 - cesion)
    built m2     = useful land x building index (IC), or useful x occupancy x floors
    sellable m2  = built x sellable ratio            -> units = sellable / average unit
    sales        = sellable x sale price
    costs        = direct (built x cost, with a steep-land premium) + site works
                   + indirect + finance (shares of sales)
    developer    = profit (share of sales)
    land value   = sales - costs - developer profit, capped at alpha_cap x sales
    present value = land value / (1 + discount) ^ years until paid

It is market-agnostic: money is in the dossier's currency, areas in m2. Every output is an
ESTIMATE; the inputs say where each value came from (``sources``).
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, fields, replace
from typing import Any

from core.site.valuation import ValuationConfig


@dataclass(frozen=True)
class ProjectInputs:
    """Every variable of the model. Shares are fractions (0.2 = 20 %)."""

    gross_m2: float  # whole lot (for per-m2 figures and asking-price comparison)
    free_m2: float  # land free of zoning / risk / protection restrictions
    usable_share: float = 1.0  # share of the free land that is buildable (slope, shape)
    steep_share: float = 0.0  # share of the useful land on costly slopes
    cesion: float = 0.20  # land given up for roads / parks
    ic_mode: str = "ic"  # "ic" = building index given; "floors" = occupancy x floors
    ic: float = 2.5  # built m2 per m2 of useful land
    occupancy: float = 0.35  # footprint / useful land (ic_mode = "floors")
    floors: float = 8.0  # average floors (ic_mode = "floors")
    sellable_ratio: float = 0.80  # sellable / built
    unit_m2: float = 100.0  # average sellable unit
    price_m2: float = 7_500_000.0  # sale price per sellable m2
    cost_m2: float = 3_300_000.0  # direct construction cost per built m2
    steep_premium: float = 0.15  # extra direct cost on steep useful land
    site_works_m2: float = 0.0  # urbanism / retaining walls per m2 of useful land
    indirect: float = 0.13  # design, licences, taxes, fiducia, sales (share of sales)
    finance: float = 0.04  # construction loan (share of sales)
    profit: float = 0.16  # developer profit (share of sales)
    alpha_cap: float = 0.15  # land rarely above this share of sales
    years_to_payout: float = 4.5  # when the land is paid (contribution to a project)
    discount_rate: float = 0.15  # owner's annual rate to compare with cash today
    asking_m2: float = 0.0  # land price per gross m2 being asked / offered (0 = none)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ProjectInputs:
        """Build from a dict, ignoring unknown keys and coercing numbers."""
        names = {f.name: f for f in fields(cls)}
        kw: dict[str, Any] = {}
        for k, v in data.items():
            if k not in names or v is None or v == "":
                continue
            kw[k] = str(v) if k == "ic_mode" else float(v)
        if "gross_m2" not in kw or "free_m2" not in kw:
            raise ValueError("gross_m2 and free_m2 are required")
        return cls(**kw)

    def validate(self) -> list[str]:
        """Human-readable problems (Spanish, shown in the viewer); empty when fine."""
        errs = []
        if self.gross_m2 <= 0:
            errs.append("El área bruta debe ser mayor que cero.")
        if self.free_m2 < 0 or self.free_m2 > self.gross_m2 * 1.001:
            errs.append("El área libre debe estar entre 0 y el área bruta.")
        for name in ("usable_share", "steep_share", "cesion", "sellable_ratio", "occupancy"):
            if not 0 <= getattr(self, name) <= 1:
                errs.append(f"{name} debe estar entre 0 y 1.")
        if self.ic_mode not in ("ic", "floors"):
            errs.append("ic_mode debe ser 'ic' o 'floors'.")
        if self.unit_m2 <= 0:
            errs.append("El área promedio por unidad debe ser mayor que cero.")
        return errs


def inputs_from_config(cfg: ValuationConfig, scenario: str, **land: float) -> ProjectInputs:
    """Inputs for one of the adapter's scenarios (conservador / base / optimista)."""
    s = cfg.scenarios[scenario]
    return ProjectInputs(
        cesion=s.cesion,
        ic=s.ic,
        price_m2=s.price,
        cost_m2=s.cost,
        profit=s.profit,
        sellable_ratio=cfg.sellable_ratio,
        indirect=cfg.indirect,
        finance=cfg.finance,
        alpha_cap=cfg.alpha_cap,
        years_to_payout=cfg.years_to_payout,
        discount_rate=cfg.discount_rate,
        **land,
    )


def _r(x: float) -> float:
    return round(x)


def evaluate(p: ProjectInputs) -> dict[str, Any]:
    """Run the model. Returns areas, money breakdown, land value and comparison."""
    usable = p.free_m2 * p.usable_share
    useful = usable * (1 - p.cesion)
    ic = p.ic if p.ic_mode == "ic" else p.occupancy * p.floors
    built = useful * ic
    footprint = useful * p.occupancy if p.ic_mode == "floors" else None
    sellable = built * p.sellable_ratio
    units = sellable / p.unit_m2 if p.unit_m2 else 0.0
    sales = sellable * p.price_m2

    cost_m2_eff = p.cost_m2 * (1 + p.steep_premium * p.steep_share)
    direct = built * cost_m2_eff
    site_works = useful * p.site_works_m2
    indirect = sales * p.indirect
    finance = sales * p.finance
    profit = sales * p.profit
    raw_land = sales - direct - site_works - indirect - finance - profit
    cap = p.alpha_cap * sales
    land = max(0.0, min(raw_land, cap))
    pv_factor = (1 + p.discount_rate) ** p.years_to_payout
    pv = land / pv_factor

    out: dict[str, Any] = {
        "areas": {
            "gross_m2": _r(p.gross_m2),
            "free_m2": _r(p.free_m2),
            "usable_m2": _r(usable),
            "useful_m2": _r(useful),
            "ic_effective": round(ic, 2),
            "footprint_m2": _r(footprint) if footprint is not None else None,
            "built_m2": _r(built),
            "sellable_m2": _r(sellable),
            "units": round(units, 1),
        },
        "money": {
            "sales": _r(sales),
            "direct_cost": _r(direct),
            "direct_cost_m2_effective": _r(cost_m2_eff),
            "site_works": _r(site_works),
            "indirect": _r(indirect),
            "finance": _r(finance),
            "developer_profit": _r(profit),
            "land_uncapped": _r(raw_land),
            "alpha_cap_value": _r(cap),
        },
        "land": {
            "value": _r(land),
            "capped_by_alpha": raw_land > cap,
            "negative": raw_land <= 0,
            "alpha_pct": round(100 * land / sales, 1) if sales else None,
            "per_gross_m2": _r(land / p.gross_m2) if p.gross_m2 else None,
            "per_free_m2": _r(land / p.free_m2) if p.free_m2 else None,
            "pv_today": _r(pv),
            "pv_per_gross_m2": _r(pv / p.gross_m2) if p.gross_m2 else None,
            "pv_factor": round(pv_factor, 3),
        },
        "inputs": asdict(p),
        "valuation": "estimated",
    }
    if p.asking_m2 > 0:
        ask_total = p.asking_m2 * p.gross_m2
        out["asking"] = {
            "per_gross_m2": _r(p.asking_m2),
            "total": _r(ask_total),
            "alpha_pct": round(100 * ask_total / sales, 1) if sales else None,
            "vs_residual_pct": round(100 * (ask_total / land - 1), 1) if land else None,
            "vs_pv_pct": round(100 * (ask_total / pv - 1), 1) if pv else None,
            # developer profit left if the land were paid at the asking price
            "developer_margin_pct": (
                round(100 * (profit + raw_land - ask_total) / sales, 1) if sales else None
            ),
        }
    return out


SENSITIVITY_AXES = {
    "ic": ("ic", [0.7, 0.85, 1.0, 1.2, 1.4]),
    "price_m2": ("price_m2", [0.85, 0.93, 1.0, 1.07, 1.15]),
    "cost_m2": ("cost_m2", [0.85, 0.93, 1.0, 1.07, 1.15]),
    "usable_share": ("usable_share", [0.5, 0.75, 1.0, 1.0, 1.0]),
}


def sensitivity(
    p: ProjectInputs, row: str = "ic", col: str = "cost_m2", metric: str = "per_gross_m2"
) -> dict[str, Any]:
    """Grid of a land metric when two inputs move around their current values."""
    if p.ic_mode == "floors" and "ic" in (row, col):
        p = replace(p, ic_mode="ic", ic=p.occupancy * p.floors)

    def values(name: str) -> list[float]:
        base = getattr(p, name)
        mults = SENSITIVITY_AXES[name][1]
        vals = sorted({round(base * m, 4) for m in mults})
        if name.endswith("share"):
            vals = sorted({min(1.0, v) for v in vals})
        return vals

    rows_v, cols_v = values(row), values(col)
    grid = []
    for rv in rows_v:
        line = []
        for cv in cols_v:
            q = replace(p, **{row: rv, col: cv})
            line.append(evaluate(q)["land"][metric])
        grid.append({"value": rv, "cells": line})
    return {"row": row, "col": col, "metric": metric, "cols": cols_v, "rows": grid}


def presets(cfg: ValuationConfig, land: dict[str, float]) -> dict[str, dict[str, Any]]:
    """The adapter's three scenarios as full input sets for the given land."""
    return {name: asdict(inputs_from_config(cfg, name, **land)) for name in cfg.scenarios}
