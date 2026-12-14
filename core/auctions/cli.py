"""Auction pipeline CLI.

    python -m core.auctions.cli ingest --market co_manizales --days 92
    python -m core.auctions.cli ingest --market co_manizales --days 14 --source rama_judicial
    python -m core.auctions.cli shortlist --market co_manizales --min 300000000 --max 350000000

Runs are sequential and polite (the source enforces its own rate limit and cache).
"""

from __future__ import annotations

import argparse
import csv
import json
import logging
from dataclasses import asdict
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import yaml
from sqlalchemy import Connection, text

from core.auctions.records import VERIFY_WARNING
from core.auctions.store import close_past_auctions, store_records
from core.config import get_settings
from core.db.session import get_engine
from core.interfaces import ProviderKind
from core.logging import configure_logging
from core.pipeline import ensure_source, finish_run, start_run
from core.registry import load_adapters, registry

logger = logging.getLogger(__name__)
ROOT = Path(__file__).resolve().parents[2]
REPORTS = ROOT / "data" / "reports"
INBOX = ROOT / "inbox" / "auctions"


def source_enabled(source_id: str) -> bool:
    """Global kill switch from ``config/sources.yaml`` (missing = enabled)."""
    path = ROOT / "config" / "sources.yaml"
    conf = yaml.safe_load(path.read_text(encoding="utf-8")) if path.exists() else {}
    return bool((conf.get("enabled") or {}).get(source_id, True))


def ingest(market: str, days: int, source_name: str = "la_patria") -> dict[str, Any]:
    """Collect notices of the last ``days`` days, store them and close past auctions."""
    load_adapters([market])
    source = registry.get(market, ProviderKind.AUCTION_SOURCE, source_name)()
    if not source_enabled(source.source_id):
        return {"skipped": f"source {source.source_id} disabled in config/sources.yaml"}
    locator = registry.get(market, ProviderKind.GEOCODER, "auction_locator")()
    since = date.today() - timedelta(days=days)
    records = source.collect(since)
    unreadable = [asdict(u) for u in getattr(source, "unreadable", [])]
    with get_engine().begin() as conn:
        ensure_source(conn, source.source)
        run_id = start_run(conn, source.source_id, {"since": since.isoformat(), "days": days})
        stats = store_records(
            conn, market, source.source_id, records, locator, run_id=run_id, inbox=INBOX
        )
        closed = close_past_auctions(conn, market)
        finish_run(conn, run_id, "ok", n_new=stats.new)
    # optional source hook, run only after the transaction committed (e.g. archive files)
    on_stored = getattr(source, "on_stored", None)
    moved = on_stored() if callable(on_stored) else None
    out = asdict(stats)
    out["closed"] = closed
    out["source"] = source_name
    if hasattr(source, "skipped_not_notice"):
        out["skipped_not_notice"] = source.skipped_not_notice
    if moved is not None:
        out["files_archived"] = len(moved)
    if unreadable:
        # files the parser could not read (scanned, not a PDF...): manual queue, local only
        INBOX.mkdir(parents=True, exist_ok=True)
        path = INBOX / f"unreadable_{source.source_id}_{date.today():%Y%m%d}.json"
        path.write_text(json.dumps(unreadable, ensure_ascii=False, indent=2), encoding="utf-8")
        out["unreadable"] = len(unreadable)
        out["unreadable_file"] = str(path)
    return out


SHORTLIST_SQL = text(
    """
    SELECT p.id, p.kind, p.status, p.geocode_method, p.geocode_confidence, p.address_norm,
           d.court, d.radicado, d.process_type, d.auction_at, d.modality,
           (d.appraisal->>'amount')::numeric AS appraisal,
           d.base_pct, (d.base_value->>'amount')::numeric AS base_value,
           d.base_value->>'valuation' AS base_valuation, d.deposit_pct, d.share_fraction,
           d.notice_url, d.published_on, d.details->>'municipality' AS municipality,
           d.details->>'notice_code' AS notice_code, d.details->'issues' AS issues,
           p.identifiers->'matriculas' AS matriculas, p.parcel_id
    FROM sig.property p JOIN sig.auction_detail d ON d.property_id = p.id
    WHERE p.market = :m AND p.channel = 'auction' AND p.status <> 'closed'
      AND ((d.appraisal->>'amount')::numeric BETWEEN :lo AND :hi
           OR (d.base_value->>'amount')::numeric BETWEEN :lo AND :hi)
    ORDER BY d.auction_at NULLS LAST
    """
)


def _fmt_cop(v: Any) -> str:
    return "" if v is None else f"${int(v):,}".replace(",", ".")


def shortlist(conn: Connection, market: str, lo: int, hi: int) -> list[dict[str, Any]]:
    """Open auctions whose appraisal or base falls in [lo, hi] (no personal data)."""
    rows = conn.execute(SHORTLIST_SQL, {"m": market, "lo": lo, "hi": hi}).mappings().all()
    return [dict(r) for r in rows]


def write_shortlist(
    rows: list[dict[str, Any]], lo: int, hi: int, out_dir: Path = REPORTS
) -> tuple[Path, Path]:
    """CSV + Markdown shortlist under ``data/reports/`` (gitignored)."""
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%d")
    csv_path = out_dir / f"auction_shortlist_{stamp}.csv"
    md_path = out_dir / f"auction_shortlist_{stamp}.md"
    cols = [
        "auction_at",
        "municipality",
        "kind",
        "appraisal",
        "base_pct",
        "base_value",
        "base_valuation",
        "deposit_pct",
        "share_fraction",
        "process_type",
        "court",
        "radicado",
        "matriculas",
        "address_norm",
        "geocode_method",
        "geocode_confidence",
        "status",
        "issues",
        "notice_url",
        "notice_code",
        "published_on",
    ]
    with csv_path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(cols)
        for r in rows:
            w.writerow([json.dumps(r[c]) if isinstance(r[c], list | dict) else r[c] for c in cols])
    lines = [
        f"# Remates con avalúo o base entre {_fmt_cop(lo)} y {_fmt_cop(hi)}",
        "",
        f"> {VERIFY_WARNING}",
        "",
        "| Fecha remate | Municipio | Tipo | Avalúo | Base | Cuota | Proceso | Ubicación | "
        "Alertas | Aviso |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for r in rows:
        base = _fmt_cop(r["base_value"])
        if r["base_pct"]:
            est = ", estimada" if r["base_valuation"] == "estimated" else ""
            base += f" ({r['base_pct']:g} %{est})"
        share = f"{r['share_fraction'] * 100:g} %" if r["share_fraction"] else "100 % (no indica)"
        when = r["auction_at"].strftime("%Y-%m-%d %H:%M") if r["auction_at"] else "sin fecha"
        loc = f"{r['geocode_method']} ({r['geocode_confidence']:.2f})"
        issues = ", ".join(r["issues"] or []) or "-"
        lines.append(
            f"| {when} | {r['municipality'] or ''} | {r['kind']} | {_fmt_cop(r['appraisal'])} | "
            f"{base} | {share} | {r['process_type'] or ''} | {loc} | {issues} | "
            f"[{r['notice_code']}]({r['notice_url']}) |"
        )
    md_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return csv_path, md_path


def main(argv: list[str] | None = None) -> int:
    """CLI entry point."""
    ap = argparse.ArgumentParser(prog="core.auctions.cli")
    sub = ap.add_subparsers(dest="cmd", required=True)
    ing = sub.add_parser("ingest")
    ing.add_argument("--market", required=True)
    ing.add_argument("--days", type=int, default=14)
    ing.add_argument(
        "--source",
        default="la_patria",
        help="la_patria | rama_judicial | avisos_manual (registered name)",
    )
    sl = sub.add_parser("shortlist")
    sl.add_argument("--market", required=True)
    sl.add_argument("--min", type=int, default=300_000_000)
    sl.add_argument("--max", type=int, default=350_000_000)
    args = ap.parse_args(argv)
    configure_logging(get_settings().log_level)
    if args.cmd == "ingest":
        print(json.dumps(ingest(args.market, args.days, args.source), default=str))
        return 0
    with get_engine().connect() as conn:
        rows = shortlist(conn, args.market, args.min, args.max)
    csv_path, md_path = write_shortlist(rows, args.min, args.max)
    print(json.dumps({"rows": len(rows), "csv": str(csv_path), "md": str(md_path)}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
