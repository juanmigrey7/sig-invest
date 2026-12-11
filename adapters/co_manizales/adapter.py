"""Manizales (Colombia) market adapter: registration entry point.

Providers are added phase by phase; Phase 0 only declares market metadata.
"""

from __future__ import annotations

from core.interfaces import ProviderKind
from core.registry import Registry

MARKET = "co_manizales"


class MarketInfo:
    """Static facts about the market used by the core."""

    source_id = "co_manizales.meta"
    enabled = True
    country = "CO"
    currency = "COP"
    storage_crs = "EPSG:4326"
    metric_crs = "EPSG:9377"  # MAGNA-SIRGAS / Origen-Nacional
    timezone = "America/Bogota"


def register(reg: Registry) -> None:
    """Register this market's providers in ``reg``."""
    reg.register(MARKET, ProviderKind.ZONING, "meta", MarketInfo())
