"""Listings: per-listing facts (asking price context) and cross-source match candidates.

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-13
"""

from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None

UPGRADE = [
    """
    CREATE TABLE sig.listing_detail (
        property_id        uuid PRIMARY KEY REFERENCES sig.property(id) ON DELETE CASCADE,
        portal             text NOT NULL,
        listing_id         text,
        url                text,
        operation          text NOT NULL DEFAULT 'sale' CHECK (operation IN ('sale','rent')),
        municipality       text,
        barrio             text,
        estrato            smallint CHECK (estrato BETWEEN 1 AND 6),
        rooms              smallint,
        baths              smallint,
        parking            smallint,
        admin_fee          jsonb,
        advertiser_company text,
        facts              jsonb NOT NULL DEFAULT '{}'::jsonb,
        matches            jsonb NOT NULL DEFAULT '[]'::jsonb
    )
    """,
    "CREATE INDEX listing_detail_portal ON sig.listing_detail (portal, listing_id)",
]
DOWNGRADE = ["DROP TABLE sig.listing_detail"]


def upgrade() -> None:
    for stmt in UPGRADE:
        op.execute(stmt)


def downgrade() -> None:
    for stmt in DOWNGRADE:
        op.execute(stmt)
