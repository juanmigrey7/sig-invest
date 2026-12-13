"""Cached per-parcel samples of raster layers (e.g. landslide hazard maps).

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-13
"""

from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE sig.raster_sample (
            parcel_id uuid NOT NULL REFERENCES sig.parcel(id) ON DELETE CASCADE,
            layer_key text NOT NULL,
            market text NOT NULL,
            sampled_at timestamptz NOT NULL DEFAULT now(),
            n_points integer NOT NULL,
            spacing_m double precision,
            counts jsonb NOT NULL,          -- raw pixel value -> number of points
            distribution jsonb NOT NULL,    -- class label -> share of points (0-100)
            labels_status text NOT NULL,    -- e.g. 'UNVERIFIED: inferred from legend order'
            method text NOT NULL,
            source_ref text NOT NULL,
            valuation text NOT NULL DEFAULT 'estimated' CHECK (valuation = 'estimated'),
            PRIMARY KEY (parcel_id, layer_key)
        )
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS sig.raster_sample")
