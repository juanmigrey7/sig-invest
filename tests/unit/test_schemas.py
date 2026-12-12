"""Canonical schema validation (offline)."""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal

import pytest
from pydantic import ValidationError

from core.schemas.canonical import (
    AuctionDetail,
    Money,
    Parcel,
    PriceType,
    Property,
    Theme,
    ZoningRule,
)

NOW = datetime(2026, 12, 12, tzinfo=UTC)
SQUARE = {
    "type": "MultiPolygon",
    "coordinates": [[[[-75.5, 5.0], [-75.5, 5.001], [-75.499, 5.001], [-75.5, 5.0]]]],
}


def _zoning(**kw) -> ZoningRule:
    base = {
        "market": "co_manizales",
        "source_id": "s",
        "retrieved_at": NOW,
        "layer_key": "k",
        "theme": Theme.ZONING,
        "geom": SQUARE,
    }
    return ZoningRule(**(base | kw))


def test_zoning_rule_ok_and_versioned() -> None:
    z = _zoning(norm_code="AN 8", valid_from=date(2017, 1, 1))
    assert z.schema_version == 1
    with pytest.raises(ValidationError):
        _zoning(valid_from=date(2020, 1, 1), valid_to=date(2019, 1, 1))


def test_bad_geometry_rejected() -> None:
    with pytest.raises(ValidationError):
        _zoning(geom={"type": "Square", "coordinates": []})
    with pytest.raises(ValidationError):
        _zoning(geom={"type": "Polygon"})


def test_extra_fields_forbidden_so_personal_data_cannot_slip_in() -> None:
    with pytest.raises(ValidationError):
        Parcel(
            market="m",
            source_id="s",
            retrieved_at=NOW,
            geom=SQUARE,
            owner_name="X",  # type: ignore[call-arg]
        )


def test_npn_digits_only() -> None:
    p = Parcel(market="m", source_id="s", retrieved_at=NOW, geom=SQUARE, npn="1700101")
    assert p.npn == "1700101"
    with pytest.raises(ValidationError):
        Parcel(market="m", source_id="s", retrieved_at=NOW, geom=SQUARE, npn="17-001")


def test_money_and_property() -> None:
    m = Money(amount=Decimal("320000000"), currency="COP", price_type=PriceType.ASKING)
    p = Property(
        market="m", source_id="s", retrieved_at=NOW, kind="lot", channel="listing", price=m
    )
    assert p.price is not None and p.price.valuation == "observed"
    with pytest.raises(ValidationError):
        Money(amount=Decimal(-1), currency="COP", price_type=PriceType.ASKING)


def test_auction_warning_is_always_true() -> None:
    from uuid import uuid4

    a = AuctionDetail(property_id=uuid4(), radicado="1" * 23)
    assert a.verification_warning is True
    with pytest.raises(ValidationError):
        AuctionDetail(property_id=uuid4(), verification_warning=False)  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        AuctionDetail(property_id=uuid4(), radicado="123")
