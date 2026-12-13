"""Sites: user-drawn or imported areas (e.g. from Google Earth KML) and their analyses.

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-13
"""

from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None

UPGRADE = [
    """
    CREATE TABLE sig.site (
        id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        market       text NOT NULL,
        name         text NOT NULL,
        origin       text NOT NULL CHECK (origin IN ('drawn','kml','geojson','parcels')),
        source_ref   text,
        parcel_codes text[] NOT NULL DEFAULT '{}',
        geom         geometry(MultiPolygon, 4326) NOT NULL,
        area_m2      double precision NOT NULL,
        created_at   timestamptz NOT NULL DEFAULT now(),
        archived     boolean NOT NULL DEFAULT false
    )
    """,
    "CREATE INDEX site_geom_gist ON sig.site USING gist (geom)",
    "CREATE INDEX site_market_created ON sig.site (market, created_at DESC)",
    """
    CREATE TABLE sig.site_analysis (
        id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        site_id     uuid NOT NULL REFERENCES sig.site(id) ON DELETE CASCADE,
        created_at  timestamptz NOT NULL DEFAULT now(),
        options     jsonb NOT NULL DEFAULT '{}'::jsonb,
        summary     jsonb NOT NULL DEFAULT '{}'::jsonb,
        report      jsonb NOT NULL,
        method      text NOT NULL
    )
    """,
    "CREATE INDEX site_analysis_site ON sig.site_analysis (site_id, created_at DESC)",
]
DOWNGRADE = ["DROP TABLE sig.site_analysis", "DROP TABLE sig.site"]


def upgrade() -> None:
    for stmt in UPGRADE:
        op.execute(stmt)


def downgrade() -> None:
    for stmt in DOWNGRADE:
        op.execute(stmt)
