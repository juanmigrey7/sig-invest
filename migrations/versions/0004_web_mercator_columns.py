"""Stored Web-Mercator geometry columns for fast vector tiles.

Re-projecting tens of thousands of polygons per tile request took 7-16 s for the rural
landslide layers. A stored, indexed EPSG:3857 copy makes tiles a plain index lookup.

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-12
"""

from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    for table, gtype in (("zoning_rule", "Geometry"), ("parcel", "MultiPolygon")):
        op.execute(
            f"ALTER TABLE sig.{table} ADD COLUMN geom_3857 geometry({gtype}, 3857) "
            "GENERATED ALWAYS AS "
            "(ST_Transform(geom, 3857)) STORED"
        )
        op.execute(f"CREATE INDEX {table}_geom3857_gist ON sig.{table} USING gist (geom_3857)")
    op.execute("CREATE INDEX zoning_rule_layer_key ON sig.zoning_rule (layer_key)")
    op.execute("ANALYZE sig.zoning_rule")


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS sig.zoning_rule_layer_key")
    for table in ("zoning_rule", "parcel"):
        op.execute(f"ALTER TABLE sig.{table} DROP COLUMN IF EXISTS geom_3857")
