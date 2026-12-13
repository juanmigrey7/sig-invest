"""Auction lifecycle: dedup key on property, notice details on auction_detail.

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-13
"""

from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None

UPGRADE = [
    "ALTER TABLE sig.property ADD COLUMN dedup_key text",
    "CREATE UNIQUE INDEX property_dedup ON sig.property (market, channel, dedup_key) "
    "WHERE dedup_key IS NOT NULL",
    "ALTER TABLE sig.auction_detail ADD COLUMN published_on date",
    "ALTER TABLE sig.auction_detail ADD COLUMN details jsonb NOT NULL DEFAULT '{}'::jsonb",
    # notice text with personal data removed (IDs, phones, e-mails, person names)
    "ALTER TABLE sig.auction_detail ADD COLUMN notice_text_redacted text",
    "CREATE UNIQUE INDEX price_observation_once ON sig.price_observation "
    "(property_id, price_type, observed_at, source_ref)",
]
DOWNGRADE = [
    "DROP INDEX sig.price_observation_once",
    "ALTER TABLE sig.auction_detail DROP COLUMN notice_text_redacted",
    "ALTER TABLE sig.auction_detail DROP COLUMN details",
    "ALTER TABLE sig.auction_detail DROP COLUMN published_on",
    "DROP INDEX sig.property_dedup",
    "ALTER TABLE sig.property DROP COLUMN dedup_key",
]


def upgrade() -> None:
    for stmt in UPGRADE:
        op.execute(stmt)


def downgrade() -> None:
    for stmt in DOWNGRADE:
        op.execute(stmt)
