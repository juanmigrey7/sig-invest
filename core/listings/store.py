"""Persist listings: dedup per source, asking-price history, drop detection, audit."""

from __future__ import annotations

import json
import logging
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime, time
from typing import Any

from sqlalchemy import Connection, text

from core.auctions.records import Locator
from core.interfaces import GeocodeResult
from core.listings.records import ListingRecord

logger = logging.getLogger(__name__)
CHANNEL = "listing"
PRICE_TYPE = "asking"


@dataclass
class ListingStats:
    """Counts of one storage pass."""

    seen: int = 0
    new: int = 0
    updated: int = 0
    unchanged: int = 0
    closed: int = 0
    price_drops: int = 0
    review_items: int = 0
    geocode_methods: dict[str, int] = field(default_factory=dict)


def _money(amount: int | None, currency: str) -> dict[str, Any] | None:
    return (
        None
        if amount is None
        else {"amount": amount, "currency": currency, "valuation": "observed"}
    )


def _seen_at(rec: ListingRecord) -> datetime:
    return datetime.combine(rec.seen_on, time(12, 0), tzinfo=UTC)


def _audit(conn: Connection, pid: uuid.UUID, reason: str, new: dict, old: dict | None) -> None:
    conn.execute(
        text(
            "INSERT INTO sig.audit_log (actor, entity, entity_id, old_value, new_value, reason) "
            "VALUES ('listing_ingest', 'property', :i, CAST(:o AS jsonb), CAST(:n AS jsonb), :r)"
        ),
        {
            "i": str(pid),
            "o": json.dumps(old, default=str) if old is not None else None,
            "n": json.dumps(new, default=str),
            "r": reason,
        },
    )


def _locate(conn: Connection, rec: ListingRecord, locator: Locator) -> tuple[GeocodeResult, Any]:
    if rec.lat is not None and rec.lon is not None:
        # point placed by a person (owner) or published by the source: approximate.
        return GeocodeResult(rec.lon, rec.lat, rec.address_norm, "source_point", 0.7), None
    located = locator.locate(conn, rec)  # type: ignore[arg-type]
    return located.result, located.parcel_id


def _last_price(conn: Connection, pid: uuid.UUID) -> tuple[datetime, float] | None:
    row = conn.execute(
        text(
            "SELECT observed_at, amount FROM sig.price_observation WHERE property_id = :p "
            "AND price_type = 'asking' ORDER BY observed_at DESC LIMIT 1"
        ),
        {"p": pid},
    ).first()
    return (row[0], float(row[1])) if row else None


def _upsert_detail(conn: Connection, pid: uuid.UUID, rec: ListingRecord, facts: dict) -> None:
    conn.execute(
        text(
            """
            INSERT INTO sig.listing_detail (property_id, portal, listing_id, url, operation,
                municipality, barrio, estrato, rooms, baths, parking, admin_fee,
                advertiser_company, facts)
            VALUES (:p, :portal, :lid, :url, :op, :mun, :barrio, :estrato, :rooms, :baths,
                :parking, CAST(:fee AS jsonb), :adv, CAST(:facts AS jsonb))
            ON CONFLICT (property_id) DO UPDATE SET url = EXCLUDED.url,
                municipality = EXCLUDED.municipality, barrio = EXCLUDED.barrio,
                estrato = EXCLUDED.estrato, rooms = EXCLUDED.rooms, baths = EXCLUDED.baths,
                parking = EXCLUDED.parking, admin_fee = EXCLUDED.admin_fee,
                advertiser_company = EXCLUDED.advertiser_company, facts = EXCLUDED.facts
            """
        ),
        {
            "p": pid,
            "portal": rec.portal,
            "lid": rec.listing_id,
            "url": rec.url,
            "op": rec.operation,
            "mun": rec.municipality,
            "barrio": rec.barrio,
            "estrato": rec.estrato,
            "rooms": rec.rooms,
            "baths": rec.baths,
            "parking": rec.parking,
            "fee": json.dumps(_money(rec.admin_fee, rec.currency)),
            "adv": rec.advertiser_company,
            "facts": json.dumps(facts, default=str),
        },
    )


def store_listings(
    conn: Connection,
    market: str,
    source_id: str,
    records: list[ListingRecord],
    locator: Locator,
    *,
    run_id: uuid.UUID | None = None,
) -> ListingStats:
    """Upsert listings (oldest sighting first); record each asking price once per day."""
    stats = ListingStats()
    for rec in sorted(records, key=lambda r: (r.seen_on, r.dedup_key)):
        stats.seen += 1
        geo, parcel_id = _locate(conn, rec, locator)
        stats.geocode_methods[geo.method] = stats.geocode_methods.get(geo.method, 0) + 1
        point = f"SRID=4326;POINT({geo.lon} {geo.lat})" if geo.lon is not None else None
        existing = conn.execute(
            text(
                "SELECT p.id, p.status, d.facts FROM sig.property p "
                "LEFT JOIN sig.listing_detail d ON d.property_id = p.id "
                "WHERE p.market = :m AND p.channel = :c AND p.dedup_key = :k"
            ),
            {"m": market, "c": CHANNEL, "k": rec.dedup_key},
        ).first()
        seen = _seen_at(rec)
        common = {
            "kind": rec.kind,
            "ids": json.dumps(rec.identifiers, ensure_ascii=False),
            "ar": rec.address_raw,
            "an": rec.address_norm,
            "pt": point,
            "gm": geo.method,
            "gc": geo.confidence,
            "parcel": parcel_id,
            "bm2": rec.area_built_m2,
            "lm2": rec.area_land_m2,
            "price": json.dumps({"asking": _money(rec.price, rec.currency)}),
            "src": source_id,
            "ref": rec.url,
            "run": run_id,
            "conf": 0.6 if rec.issues else 0.9,
            "seen": seen,
        }
        facts: dict[str, Any] = dict(existing[2]) if existing and existing[2] else {}
        history = list(facts.get("price_history") or [])
        status = "new"
        if existing is None:
            pid = conn.execute(
                text(
                    """
                    INSERT INTO sig.property (market, parcel_id, kind, channel, identifiers,
                        address_raw, address_norm, point, geocode_method, geocode_confidence,
                        area_built_m2, area_land_m2, price, status, first_seen, last_seen,
                        source_id, source_ref, retrieved_at, ingestion_run_id, confidence,
                        dedup_key)
                    VALUES (:m, :parcel, :kind, :c, CAST(:ids AS jsonb), :ar, :an,
                        ST_GeomFromEWKT(:pt), :gm, :gc, :bm2, :lm2, CAST(:price AS jsonb),
                        :status, :seen, :seen, :src, :ref, now(), :run, :conf, :k)
                    RETURNING id
                    """
                ),
                {"m": market, "c": CHANNEL, "k": rec.dedup_key, "status": "new", **common},
            ).scalar_one()
            stats.new += 1
            _audit(conn, pid, "listing: new", {"key": rec.dedup_key, "price": rec.price}, None)
        else:
            pid = existing[0]
            last = _last_price(conn, pid)
            status = existing[1] if existing[1] in ("new", "active", "updated") else "active"
            if last and rec.price is not None and seen > last[0] and rec.price != last[1]:
                status = "updated"
                stats.updated += 1
                change = {"from": last[1], "to": rec.price, "on": rec.seen_on.isoformat()}
                if rec.price < last[1]:
                    change["drop_pct"] = round((last[1] - rec.price) / last[1] * 100, 1)
                    facts["last_drop_pct"] = change["drop_pct"]
                    stats.price_drops += 1
                _audit(conn, pid, "listing: asking price changed", change, {"price": last[1]})
            else:
                stats.unchanged += 1
            if not rec.available:
                status = "closed"
                stats.closed += 1
                _audit(conn, pid, "listing: no longer available", {"on": rec.seen_on}, None)
            conn.execute(
                text(
                    """
                    UPDATE sig.property SET parcel_id = :parcel, kind = :kind,
                        identifiers = CAST(:ids AS jsonb), address_raw = :ar, address_norm = :an,
                        point = ST_GeomFromEWKT(:pt), geocode_method = :gm,
                        geocode_confidence = :gc, area_built_m2 = :bm2, area_land_m2 = :lm2,
                        price = CAST(:price AS jsonb), status = :status,
                        last_seen = GREATEST(last_seen, :seen), source_ref = :ref,
                        retrieved_at = now(), ingestion_run_id = :run, confidence = :conf
                    WHERE id = :id
                    """
                ),
                {"id": pid, "status": status, **common},
            )
        if rec.price is not None:
            inserted = conn.execute(
                text(
                    "INSERT INTO sig.price_observation (property_id, observed_at, amount, "
                    "currency, price_type, valuation, source_id, source_ref) VALUES (:p, :t, :a, "
                    ":cur, 'asking', 'observed', :s, :r) ON CONFLICT DO NOTHING RETURNING id"
                ),
                {
                    "p": pid,
                    "t": seen,
                    "a": rec.price,
                    "cur": rec.currency,
                    "s": source_id,
                    "r": rec.url or rec.dedup_key,
                },
            ).first()
            if inserted:
                history.append({"on": rec.seen_on.isoformat(), "price": rec.price})
        facts.update(
            {
                "price_history": history,
                "price_per_m2": round(rec.price / rec.area_m2)
                if rec.price and rec.area_m2
                else None,
                "issues": rec.issues,
            }
        )
        _upsert_detail(conn, pid, rec, facts)
        if rec.issues:
            conn.execute(
                text(
                    "INSERT INTO sig.review_item (entity, entity_key, reason, payload) VALUES "
                    "('listing', :k, 'listing_issues', CAST(:p AS jsonb)) "
                    "ON CONFLICT (entity, entity_key, reason) "
                    "DO UPDATE SET payload = EXCLUDED.payload"
                ),
                {"k": rec.dedup_key, "p": json.dumps({"issues": rec.issues, "url": rec.url})},
            )
            stats.review_items += 1
    logger.info("listings stored market=%s stats=%s", market, stats)
    return stats
