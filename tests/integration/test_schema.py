"""Migration 0003 matches the ORM models and enforces the key constraints."""

from __future__ import annotations

import pytest
from sqlalchemy import create_engine, inspect, text

from core.db import models  # noqa: F401  (registers tables on Base.metadata)
from core.db.base import Base

pytestmark = pytest.mark.integration

PERSONAL_WORDS = ("nombre_prop", "apellido", "documento", "cedula", "titular", "propietario")


def test_orm_columns_exist_in_database(database_url: str) -> None:
    insp = inspect(create_engine(database_url))
    for table in Base.metadata.sorted_tables:
        db_cols = {c["name"] for c in insp.get_columns(table.name, schema=table.schema)}
        missing = {c.name for c in table.columns} - db_cols
        assert not missing, f"{table.fullname}: {missing}"


def test_no_personal_columns(database_url: str) -> None:
    insp = inspect(create_engine(database_url))
    for name in insp.get_table_names(schema="sig"):
        for col in insp.get_columns(name, schema="sig"):
            assert not any(w in col["name"].lower() for w in PERSONAL_WORDS), (name, col["name"])


def test_geometry_indexes_and_srid(database_url: str) -> None:
    sql = text(
        "SELECT f_table_name, srid FROM geometry_columns WHERE f_table_schema = 'sig' "
        "AND f_geometry_column <> 'geom_3857' "
        "ORDER BY f_table_name"
    )
    with create_engine(database_url).connect() as conn:
        rows = dict(conn.execute(sql).all())
        idx = {
            r[0]
            for r in conn.execute(
                text(
                    "SELECT indexname FROM pg_indexes WHERE schemaname='sig' AND indexdef ~ 'gist'"
                )
            )
        }
    # every stored geometry is EPSG:4326; new tables only add to this set
    assert set(rows.values()) == {4326}
    assert {"catalyst", "parcel", "property", "site", "zoning_rule", "zone_cell"} <= set(rows)
    assert {"parcel_geom_gist", "zoning_rule_geom_gist", "site_geom_gist", "zone_cell_geom"} <= idx
    assert {"parcel_geom3857_gist", "zoning_rule_geom3857_gist"} <= idx


def test_auction_verification_warning_cannot_be_false(database_url: str) -> None:
    engine = create_engine(database_url)
    with pytest.raises(Exception, match="CheckViolation"), engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO sig.source (id, name, kind, access_method) "
                "VALUES ('t_src','t','test','manual') ON CONFLICT DO NOTHING"
            )
        )
        pid = conn.execute(
            text(
                "INSERT INTO sig.property (market, kind, channel, source_id, retrieved_at) "
                "VALUES ('t','lot','auction','t_src', now()) RETURNING id"
            )
        ).scalar_one()
        conn.execute(
            text(
                "INSERT INTO sig.auction_detail (property_id, verification_warning) "
                "VALUES (:p, false)"
            ),
            {"p": pid},
        )
