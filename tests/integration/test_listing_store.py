"""Listing storage: new -> price drop -> closed, price history, match with an auction."""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest
from sqlalchemy import create_engine, text

from core.auctions.records import LocatedRecord
from core.interfaces import GeocodeResult
from core.listings import ListingRecord, store_listings
from core.listings.match import match_listings
from core.pipeline import ensure_source
from core.schemas.canonical import Source

pytestmark = pytest.mark.integration
MARKET = "zz_test_listing"
SRC = "zz_test_listing_src"


class _Locator:
    def locate(self, conn: Any, record: Any) -> LocatedRecord:
        return LocatedRecord(GeocodeResult(-75.5, 5.06, None, "address_cadastre", 0.75))


def _rec(seen: date, price: int, **kw: Any) -> ListingRecord:
    base = {
        "portal": "test",
        "listing_id": "L1",
        "url": "https://example.org/l/1",
        "seen_on": seen,
        "kind": "apartment",
        "price": price,
        "area_built_m2": 80.0,
        "municipality": "MANIZALES",
    }
    base.update(kw)
    return ListingRecord(**base)


def test_listing_lifecycle_and_match(database_url: str) -> None:
    engine = create_engine(database_url)
    with engine.begin() as conn:
        conn.execute(text("DELETE FROM sig.property WHERE market = :m"), {"m": MARKET})
        ensure_source(
            conn, Source(id=SRC, name="t", kind="test", access_method="fixture", market=MARKET)
        )
        s1 = store_listings(conn, MARKET, SRC, [_rec(date(2026, 12, 1), 330_000_000)], _Locator())
        s2 = store_listings(conn, MARKET, SRC, [_rec(date(2026, 12, 1), 330_000_000)], _Locator())
        s3 = store_listings(conn, MARKET, SRC, [_rec(date(2026, 12, 8), 300_000_000)], _Locator())
        assert (s1.new, s2.unchanged, s3.updated, s3.price_drops) == (1, 1, 1, 1)
        row = conn.execute(
            text(
                "SELECT p.status, d.facts FROM sig.property p JOIN sig.listing_detail d "
                "ON d.property_id = p.id WHERE p.market = :m"
            ),
            {"m": MARKET},
        ).one()
        assert row[0] == "updated"
        assert [h["price"] for h in row[1]["price_history"]] == [330_000_000, 300_000_000]
        assert row[1]["last_drop_pct"] == 9.1
        n_obs = conn.execute(
            text(
                "SELECT count(*) FROM sig.price_observation o JOIN sig.property p "
                "ON p.id = o.property_id WHERE p.market = :m AND o.price_type = 'asking'"
            ),
            {"m": MARKET},
        ).scalar_one()
        assert n_obs == 2
        # an auction of the same apartment 20 m away
        conn.execute(
            text(
                "INSERT INTO sig.property (market, kind, channel, point, geocode_method, "
                "geocode_confidence, area_built_m2, price, status, source_id, retrieved_at) "
                "VALUES (:m, 'apartment', 'auction', ST_SetSRID(ST_MakePoint(-75.5002, 5.06), "
                "4326), 'address_cadastre', 0.75, 81, "
                "'{\"appraisal\": {\"amount\": 310000000}}'::jsonb, 'new', :s, now())"
            ),
            {"m": MARKET, "s": SRC},
        )
        out = match_listings(conn, MARKET)
        assert out["with_auction"] == 1 and out["probable"] == 1
        s4 = store_listings(
            conn, MARKET, SRC, [_rec(date(2026, 12, 15), 300_000_000, available=False)], _Locator()
        )
        assert s4.closed == 1
        conn.execute(text("DELETE FROM sig.property WHERE market = :m"), {"m": MARKET})
