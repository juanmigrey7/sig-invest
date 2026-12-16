"""Zone run CLI.

    python -m core.zones.cli build --market co_manizales
    python -m core.zones.cli build --market co_manizales --skip-rasters

The first run samples the landslide rasters once per cell (one polite request per cell, about
1 s each, cached under data/raw/arcgis); later runs reuse the cache.
"""

from __future__ import annotations

import argparse
import json
import logging
from pathlib import Path

from core.config import get_settings
from core.db.session import get_engine
from core.interfaces import ProviderKind
from core.logging import configure_logging
from core.registry import RegistryError, load_adapters, registry
from core.zones.build import build_zones
from core.zones.config import ZoneConfig, load_zone_config

logger = logging.getLogger(__name__)


def market_zone_config(market: str) -> ZoneConfig:
    """Zone configuration declared by the market adapter (``MarketInfo.zones_file``)."""
    info = registry.get(market, ProviderKind.MARKET_INFO, "meta")
    path = getattr(info, "zones_file", None)
    if not path or not Path(path).is_file():
        raise RegistryError(f"market {market!r} declares no zones_file")
    return load_zone_config(Path(path))


def main(argv: list[str] | None = None) -> int:
    """CLI entry point."""
    ap = argparse.ArgumentParser(prog="python -m core.zones.cli")
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build", help="compute a new zone run")
    b.add_argument("--market", required=True)
    b.add_argument("--skip-rasters", action="store_true", help="do not sample raster layers")
    args = ap.parse_args(argv)
    configure_logging(get_settings().log_level)
    load_adapters([args.market])
    cfg = market_zone_config(args.market)
    info = registry.get(args.market, ProviderKind.MARKET_INFO, "meta")
    sample = None
    labels: dict[str, dict[str, str]] = {}
    if not args.skip_rasters:
        try:
            sampler = registry.get(args.market, ProviderKind.RASTER_SAMPLER, "landslide")()
            sample = sampler.sample_points
            labels = {lay.key: lay.value_labels for lay in sampler.raster_layers()}
        except RegistryError:
            logger.warning(
                "market %s has no raster sampler; raster indicators skipped", args.market
            )
    summary = build_zones(get_engine(), cfg, args.market, int(info.metric_srid), sample, labels)
    print(json.dumps(summary, indent=1, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
