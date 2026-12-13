"""Listings CLI.

python -m core.listings.cli import --market co_manizales [--source manual_csv] [--file X]
python -m core.listings.cli match --market co_manizales
"""

from __future__ import annotations

import argparse
import json
import logging
from dataclasses import asdict
from pathlib import Path
from typing import Any

from core.auctions.cli import source_enabled
from core.config import get_settings
from core.db.session import get_engine
from core.interfaces import ProviderKind
from core.listings.match import match_listings
from core.listings.quality import broken_fields, fill_rates
from core.listings.store import store_listings
from core.logging import configure_logging
from core.pipeline import ensure_source, finish_run, start_run
from core.registry import load_adapters, registry

logger = logging.getLogger(__name__)


def import_listings(market: str, source_name: str, file: Path | None = None) -> dict[str, Any]:
    """Collect listings from one source, store them, check field fill rates, re-match."""
    load_adapters([market])
    source = registry.get(market, ProviderKind.LISTING_SOURCE, source_name)()
    if file is not None:
        source.path = file  # file-based sources (manual CSV) accept another path
    if not source_enabled(source.source_id):
        return {"skipped": f"source {source.source_id} disabled in config/sources.yaml"}
    locator = registry.get(market, ProviderKind.GEOCODER, "listing_locator")()
    records = source.collect()
    rates = fill_rates(records)
    broken = broken_fields(rates)
    with get_engine().begin() as conn:
        ensure_source(conn, source.source)
        run_id = start_run(conn, source.source_id, {"n": len(records), "fill_rates": rates})
        stats = store_listings(conn, market, source.source_id, records, locator, run_id=run_id)
        matches = match_listings(conn, market)
        status = "partial" if broken else "ok"
        error = f"parser-break check: fields under 50% filled: {broken}" if broken else None
        finish_run(conn, run_id, status, n_new=stats.new, error=error)
    return {**asdict(stats), "fill_rates": rates, "broken_fields": broken, "matches": matches}


def main(argv: list[str] | None = None) -> int:
    """CLI entry point."""
    ap = argparse.ArgumentParser(prog="core.listings.cli")
    sub = ap.add_subparsers(dest="cmd", required=True)
    imp = sub.add_parser("import")
    imp.add_argument("--market", required=True)
    imp.add_argument("--source", default="manual_csv")
    imp.add_argument("--file", type=Path)
    mt = sub.add_parser("match")
    mt.add_argument("--market", required=True)
    args = ap.parse_args(argv)
    configure_logging(get_settings().log_level)
    if args.cmd == "import":
        out = import_listings(args.market, args.source, args.file)
    else:
        with get_engine().begin() as conn:
            out = match_listings(conn, args.market)
    print(json.dumps(out, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
