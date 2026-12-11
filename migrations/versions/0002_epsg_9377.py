"""Ensure EPSG:9377 (MAGNA-SIRGAS / Origen-Nacional) exists in spatial_ref_sys.

Some PostGIS builds ship a spatial_ref_sys without it. Colombia's national metric CRS is
used for every distance/area computation (CLAUDE.md §4).

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-11
"""

from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

PROJ4 = (
    "+proj=tmerc +lat_0=4 +lon_0=-73 +k=0.9992 +x_0=5000000 +y_0=2000000 "
    "+ellps=GRS80 +towgs84=0,0,0,0,0,0,0 +units=m +no_defs"
)


def upgrade() -> None:
    op.execute(
        f"""
        INSERT INTO spatial_ref_sys (srid, auth_name, auth_srid, proj4text, srtext)
        SELECT 9377, 'EPSG', 9377, '{PROJ4}', 'MAGNA-SIRGAS / Origen-Nacional'
        WHERE NOT EXISTS (SELECT 1 FROM spatial_ref_sys WHERE srid = 9377)
        """
    )


def downgrade() -> None:
    # Leave the CRS in place: removing it could break data that depends on it.
    pass
