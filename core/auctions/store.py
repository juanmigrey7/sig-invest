"""Persist auction records: dedup, lifecycle (new / updated / closed), prices, review queue."""

from __future__ import annotations

import json
import logging
import re
import uuid
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime, time
from pathlib import Path
from typing import Any

from sqlalchemy import Connection, text

from core.auctions.records import VERIFY_WARNING, AuctionRecord, Locator

logger = logging.getLogger(__name__)
CHANNEL = "auction"
LOW_GEOCODE = 0.5
_UNSAFE_FILENAME = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def safe_filename(name: str, max_len: int = 150) -> str:
    """File-name-safe form of ``name`` on every OS (Windows forbids ``<>:"/\\|?*``)."""
    return _UNSAFE_FILENAME.sub("_", name).strip(" .")[:max_len] or "notice"


@dataclass
class StoreStats:
    """Counts of one storage pass."""

    seen: int = 0
    new: int = 0
    updated: int = 0
    unchanged: int = 0
    skipped_not_real_estate: int = 0
    review_items: int = 0
    inbox_tasks: int = 0
    geocode_methods: dict[str, int] = field(default_factory=dict)


def _money(amount: int | None, currency: str, valuation: str | None) -> dict[str, Any] | None:
    if amount is None:
        return None
    return {"amount": amount, "currency": currency, "valuation": valuation or "observed"}


def _published_at(record: AuctionRecord) -> datetime:
    return datetime.combine(record.published_on, time(12, 0), tzinfo=UTC)


def _signature(record: AuctionRecord) -> dict[str, Any]:
    """Fields whose change makes an auction 'updated'."""
    return {
        "auction_at": record.auction_at.isoformat() if record.auction_at else None,
        "appraisal": record.appraisal,
        "base_pct": record.base_pct,
        "base_value": record.base_value,
    }


def _audit(conn: Connection, entity_id: str, reason: str, new: dict, old: dict | None) -> None:
    conn.execute(
        text(
            "INSERT INTO sig.audit_log (actor, entity, entity_id, old_value, new_value, reason) "
            "VALUES ('auction_ingest', 'property', :i, CAST(:o AS jsonb), CAST(:n AS jsonb), :r)"
        ),
        {
            "i": entity_id,
            "o": json.dumps(old) if old is not None else None,
            "n": json.dumps(new, default=str),
            "r": reason,
        },
    )


def _upsert_detail(conn: Connection, pid: uuid.UUID, rec: AuctionRecord, history: list) -> None:
    details = dict(rec.details)
    details.update(
        {
            "notice_code": rec.notice_code,
            "link": rec.link,
            "municipality": rec.municipality,
            "kind": rec.kind,
            "issues": rec.issues,
            "history": history,
            "warning": VERIFY_WARNING,
        }
    )
    conn.execute(
        text(
            """
            INSERT INTO sig.auction_detail (property_id, court, radicado, process_type,
                auction_at, modality, appraisal, base_pct, base_value, deposit_pct,
                share_fraction, notice_url, verification_warning, published_on, details,
                notice_text_redacted)
            VALUES (:p, :court, :rad, :pt, :at, :mod, CAST(:appr AS jsonb), :bp,
                CAST(:bv AS jsonb), :dp, :sf, :url, true, :pub, CAST(:det AS jsonb), :txt)
            ON CONFLICT (property_id) DO UPDATE SET court = EXCLUDED.court,
                radicado = EXCLUDED.radicado, process_type = EXCLUDED.process_type,
                auction_at = EXCLUDED.auction_at, modality = EXCLUDED.modality,
                appraisal = EXCLUDED.appraisal, base_pct = EXCLUDED.base_pct,
                base_value = EXCLUDED.base_value, deposit_pct = EXCLUDED.deposit_pct,
                share_fraction = EXCLUDED.share_fraction, notice_url = EXCLUDED.notice_url,
                published_on = EXCLUDED.published_on, details = EXCLUDED.details,
                notice_text_redacted = EXCLUDED.notice_text_redacted
            """
        ),
        {
            "p": pid,
            "court": rec.court,
            "rad": rec.radicado,
            "pt": rec.process_type,
            "at": rec.auction_at,
            "mod": rec.modality,
            "appr": json.dumps(_money(rec.appraisal, rec.currency, "observed")),
            "bp": rec.base_pct,
            "bv": json.dumps(_money(rec.base_value, rec.currency, rec.base_value_valuation)),
            "dp": rec.deposit_pct,
            "sf": rec.share_pct / 100 if rec.share_pct else None,
            "url": rec.notice_url,
            "pub": rec.published_on,
            "det": json.dumps(details, default=str, ensure_ascii=False),
            "txt": rec.notice_text_redacted,
        },
    )


def _price_observations(
    conn: Connection, pid: uuid.UUID, rec: AuctionRecord, source_id: str
) -> None:
    rows = []
    for price_type, amount, valuation in (
        ("appraisal", rec.appraisal, "observed"),
        ("auction_base", rec.base_value, rec.base_value_valuation or "observed"),
    ):
        if amount:
            rows.append(
                {
                    "p": pid,
                    "at": _published_at(rec),
                    "amt": amount,
                    "cur": rec.currency,
                    "pt": price_type,
                    "val": valuation,
                    "src": source_id,
                    "ref": f"{rec.notice_url}#{rec.notice_code}",
                }
            )
    if rows:
        conn.execute(
            text(
                "INSERT INTO sig.price_observation (property_id, observed_at, amount, currency, "
                "price_type, valuation, source_id, source_ref) VALUES (:p, :at, :amt, :cur, "
                ":pt, :val, :src, :ref) ON CONFLICT DO NOTHING"
            ),
            rows,
        )


def _review(conn: Connection, rec: AuctionRecord, reason: str, payload: dict) -> None:
    conn.execute(
        text(
            "INSERT INTO sig.review_item (entity, entity_key, reason, payload) VALUES "
            "('auction', :k, :r, CAST(:p AS jsonb)) ON CONFLICT (entity, entity_key, reason) "
            "DO UPDATE SET payload = EXCLUDED.payload"
        ),
        {
            "k": rec.dedup_key,
            "r": reason,
            "p": json.dumps(payload, default=str, ensure_ascii=False),
        },
    )


def _inbox_task(inbox: Path, rec: AuctionRecord, source_id: str) -> Path:
    """Assisted-extraction task: redacted notice text + current extraction + open questions."""
    inbox.mkdir(parents=True, exist_ok=True)
    path = inbox / f"{rec.published_on.isoformat()}_{safe_filename(rec.notice_code)}.json"
    task = {
        "task": "complete_auction_fields",
        "instructions": (
            "Fill only the fields listed in 'issues' using 'notice_text_redacted'. Never add "
            "names or ID numbers of people. Leave a field null if the text does not state it."
        ),
        "source_id": source_id,
        "notice_url": rec.notice_url,
        "notice_code": rec.notice_code,
        "dedup_key": rec.dedup_key,
        "issues": rec.issues,
        "extracted": {
            k: v
            for k, v in asdict(rec).items()
            if k not in ("notice_text_redacted", "details") and v not in (None, [], {})
        },
        "notice_text_redacted": rec.notice_text_redacted,
    }
    path.write_text(json.dumps(task, default=str, ensure_ascii=False, indent=1), encoding="utf-8")
    return path


def store_records(
    conn: Connection,
    market: str,
    source_id: str,
    records: list[AuctionRecord],
    locator: Locator,
    *,
    run_id: uuid.UUID | None = None,
    inbox: Path | None = None,
) -> StoreStats:
    """Upsert records (oldest first, so the latest notice wins); route doubtful ones to review."""
    stats = StoreStats()
    now = datetime.now(UTC)
    for rec in sorted(records, key=lambda r: (r.published_on, r.notice_code)):
        stats.seen += 1
        if not rec.is_real_estate:
            stats.skipped_not_real_estate += 1
            continue
        located = locator.locate(conn, rec)
        geo = located.result
        stats.geocode_methods[geo.method] = stats.geocode_methods.get(geo.method, 0) + 1
        point = f"SRID=4326;POINT({geo.lon} {geo.lat})" if geo.lon is not None and geo.lat else None
        sig = _signature(rec)
        existing = conn.execute(
            text(
                "SELECT p.id, p.status, d.details, d.published_on FROM sig.property p "
                "LEFT JOIN sig.auction_detail d ON d.property_id = p.id "
                "WHERE p.market = :m AND p.channel = :c AND p.dedup_key = :k"
            ),
            {"m": market, "c": CHANNEL, "k": rec.dedup_key},
        ).first()
        price = {
            "appraisal": _money(rec.appraisal, rec.currency, "observed"),
            "auction_base": _money(rec.base_value, rec.currency, rec.base_value_valuation),
        }
        common = {
            "kind": rec.kind or "unknown",
            "ids": json.dumps(rec.identifiers, ensure_ascii=False),
            "ar": rec.address_raw,
            "an": rec.address_norm or geo.normalized_address,
            "pt": point,
            "gm": geo.method,
            "gc": geo.confidence,
            "parcel": located.parcel_id,
            "price": json.dumps(price),
            "src": source_id,
            "ref": f"{rec.notice_url}#{rec.notice_code}",
            "run": run_id,
            "conf": 0.6 if rec.needs_review else 0.9,
            "seen": _published_at(rec),
        }
        entry = {"published_on": rec.published_on.isoformat(), "code": rec.notice_code, **sig}
        if existing is None:
            pid = conn.execute(
                text(
                    """
                    INSERT INTO sig.property (market, parcel_id, kind, channel, identifiers,
                        address_raw, address_norm, point, geocode_method, geocode_confidence,
                        price, status, first_seen, last_seen, source_id, source_ref,
                        retrieved_at, ingestion_run_id, confidence, dedup_key)
                    VALUES (:m, :parcel, :kind, :c, CAST(:ids AS jsonb), :ar, :an,
                        ST_GeomFromEWKT(:pt), :gm, :gc, CAST(:price AS jsonb), 'new', :seen,
                        :seen, :src, :ref, now(), :run, :conf, :k)
                    RETURNING id
                    """
                ),
                {"m": market, "c": CHANNEL, "k": rec.dedup_key, **common},
            ).scalar_one()
            _upsert_detail(conn, pid, rec, [entry])
            _audit(conn, str(pid), "auction notice: new", entry, None)
            stats.new += 1
        else:
            pid, _status, details, last_pub = existing
            history = list((details or {}).get("history", []))
            repeat = any(h.get("code") == rec.notice_code for h in history)
            if repeat:  # same notice seen again (re-run): refresh extraction/location only
                history = [entry if h.get("code") == rec.notice_code else h for h in history]
                previous = entry
            else:
                history.append(entry)
                previous = dict(history[-2]) if len(history) > 1 else {}
            latest = last_pub is None or rec.published_on >= last_pub
            changed = not repeat and latest and any(previous.get(k) != v for k, v in sig.items())
            if latest:
                conn.execute(
                    text(
                        """
                        UPDATE sig.property SET parcel_id = :parcel, kind = :kind,
                            identifiers = CAST(:ids AS jsonb), address_raw = :ar,
                            address_norm = :an, point = ST_GeomFromEWKT(:pt),
                            geocode_method = :gm, geocode_confidence = :gc,
                            price = CAST(:price AS jsonb), last_seen = :seen,
                            status = CASE WHEN :changed THEN 'updated' ELSE status END,
                            source_ref = :ref, retrieved_at = now(), ingestion_run_id = :run,
                            confidence = :conf
                        WHERE id = :id
                        """
                    ),
                    {"id": pid, "changed": changed, **common},
                )
                _upsert_detail(conn, pid, rec, history)
            else:
                conn.execute(
                    text(
                        "UPDATE sig.auction_detail SET details = jsonb_set(details, '{history}', "
                        "CAST(:h AS jsonb)) WHERE property_id = :id"
                    ),
                    {"id": pid, "h": json.dumps(history, default=str)},
                )
            if changed:
                _audit(conn, str(pid), "auction notice: updated", entry, previous)
                stats.updated += 1
            else:
                stats.unchanged += 1
        _price_observations(conn, pid, rec, source_id)
        if rec.needs_review:
            _review(
                conn,
                rec,
                "extraction_issues",
                {"issues": rec.issues, "notice_url": rec.notice_url, "code": rec.notice_code},
            )
            stats.review_items += 1
            if inbox is not None:
                _inbox_task(inbox, rec, source_id)
                stats.inbox_tasks += 1
        if geo.confidence < LOW_GEOCODE:
            _review(
                conn,
                rec,
                "low_geocode_confidence",
                {"method": geo.method, "confidence": geo.confidence, "code": rec.notice_code},
            )
            stats.review_items += 1
    logger.info("auctions stored market=%s stats=%s at=%s", market, stats, now.isoformat())
    return stats


def close_past_auctions(conn: Connection, market: str, now: datetime | None = None) -> int:
    """Mark auctions whose date has passed as 'closed' (audited)."""
    rows = conn.execute(
        text(
            """
            UPDATE sig.property p SET status = 'closed'
            FROM sig.auction_detail d
            WHERE d.property_id = p.id AND p.market = :m AND p.channel = :c
              AND p.status <> 'closed' AND d.auction_at < :now
            RETURNING p.id, d.auction_at
            """
        ),
        {"m": market, "c": CHANNEL, "now": now or datetime.now(UTC)},
    ).all()
    for pid, at in rows:
        _audit(conn, str(pid), "auction date passed: closed", {"auction_at": str(at)}, None)
    return len(rows)
