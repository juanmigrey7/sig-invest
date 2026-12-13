"""Auction storage: dedup, lifecycle new -> updated -> closed, prices, review queue."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import create_engine, text

from core.auctions import AuctionRecord, LocatedRecord, close_past_auctions, store_records
from core.interfaces import GeocodeResult
from core.pipeline import ensure_source
from core.schemas.canonical import Source

pytestmark = pytest.mark.integration
MARKET = "zz_test_auction"
SRC = "zz_test_auction_src"


class _Locator:
    def locate(self, conn: Any, record: AuctionRecord) -> LocatedRecord:
        return LocatedRecord(GeocodeResult(-75.5, 5.06, None, "municipality_seat", 0.2))


def _record(code: str, published: date, auction: datetime, **kw: Any) -> AuctionRecord:
    base = {
        "dedup_key": "rad:17001400300320240012300|100-123456",
        "notice_code": code,
        "notice_url": "https://example.org/edictos/1",
        "published_on": published,
        "is_real_estate": True,
        "kind": "apartment",
        "radicado": "17001400300320240012300",
        "auction_at": auction,
        "appraisal": 320_500_000,
        "base_pct": 70.0,
        "base_value": 224_350_000,
        "base_value_valuation": "observed",
        "municipality": "MANIZALES",
        "identifiers": {"matriculas": ["100-123456"]},
    }
    base.update(kw)
    return AuctionRecord(**base)


def _cleanup(conn: Any) -> None:
    conn.execute(
        text(
            "DELETE FROM sig.review_item WHERE entity = 'auction' "
            "AND entity_key LIKE 'rad:1700140030032024%'"
        )
    )
    conn.execute(text("DELETE FROM sig.property WHERE market = :m"), {"m": MARKET})


def test_lifecycle(database_url: str, tmp_path: Path) -> None:
    engine = create_engine(database_url)
    first = _record("C1", date(2026, 11, 1), datetime(2026, 11, 20, 9, tzinfo=UTC))
    later = _record(
        "C2",
        date(2026, 11, 29),
        datetime(2026, 12, 20, 9, tzinfo=UTC),
        base_pct=50.0,
        base_value=160_250_000,
        issues=["auction_time_missing"],
    )
    with engine.begin() as conn:
        _cleanup(conn)
        ensure_source(
            conn, Source(id=SRC, name="t", kind="test", access_method="fixture", market=MARKET)
        )
        s1 = store_records(conn, MARKET, SRC, [first], _Locator(), inbox=tmp_path)
        s2 = store_records(conn, MARKET, SRC, [first], _Locator(), inbox=tmp_path)
        s3 = store_records(conn, MARKET, SRC, [later], _Locator(), inbox=tmp_path)
        row = conn.execute(
            text(
                "SELECT p.status, d.base_pct, jsonb_array_length(d.details->'history'), "
                "d.verification_warning FROM sig.property p JOIN sig.auction_detail d "
                "ON d.property_id = p.id WHERE p.market = :m"
            ),
            {"m": MARKET},
        ).one()
        prices = conn.execute(
            text(
                "SELECT count(*) FROM sig.price_observation o JOIN sig.property p "
                "ON p.id = o.property_id WHERE p.market = :m"
            ),
            {"m": MARKET},
        ).scalar_one()
        reviews = (
            conn.execute(
                text("SELECT reason FROM sig.review_item WHERE entity_key = :k ORDER BY reason"),
                {"k": first.dedup_key},
            )
            .scalars()
            .all()
        )
        closed = close_past_auctions(conn, MARKET, now=datetime(2026, 12, 21, tzinfo=UTC))
        status = conn.execute(
            text("SELECT status FROM sig.property WHERE market = :m"), {"m": MARKET}
        ).scalar_one()
        _cleanup(conn)
    assert (s1.new, s2.unchanged, s3.updated) == (1, 1, 1)
    assert row == ("updated", 50.0, 2, True)
    assert prices == 4  # appraisal + base for each of the two notices, never duplicated
    assert reviews == ["extraction_issues", "low_geocode_confidence"]
    assert len(list(tmp_path.glob("*.json"))) == 1  # inbox task for the doubtful notice
    assert (closed, status) == (1, "closed")
    assert timedelta(0) < datetime(2026, 12, 21, tzinfo=UTC) - later.auction_at
