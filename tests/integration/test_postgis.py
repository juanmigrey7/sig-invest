from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text

pytestmark = pytest.mark.integration


def test_postgis_version_and_audit_log(database_url: str) -> None:
    engine = create_engine(database_url)
    with engine.begin() as conn:
        assert conn.execute(text("SELECT PostGIS_Version()")).scalar_one()
        conn.execute(
            text(
                "INSERT INTO sig.audit_log (actor, entity, entity_id, reason) "
                "VALUES ('test','t','1','check')"
            )
        )
    with pytest.raises(Exception, match="append-only"), engine.begin() as conn:
        conn.execute(text("DELETE FROM sig.audit_log"))


def test_metric_crs_available(database_url: str) -> None:
    engine = create_engine(database_url)
    with engine.connect() as conn:
        srid = conn.execute(
            text("SELECT srid FROM spatial_ref_sys WHERE srid = 9377")
        ).scalar_one_or_none()
    assert srid == 9377


def test_9377_distance_is_metric(database_url: str) -> None:
    """~1 km apart in Manizales must measure ~1000 m in EPSG:9377."""
    engine = create_engine(database_url)
    sql = text(
        "SELECT ST_Distance(ST_Transform(ST_SetSRID(ST_Point(-75.5138, 5.0703), 4326), 9377),"
        " ST_Transform(ST_SetSRID(ST_Point(-75.5048, 5.0703), 4326), 9377))"
    )
    with engine.connect() as conn:
        meters = conn.execute(sql).scalar_one()
    assert 990 < meters < 1005
