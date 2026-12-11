"""Baseline: enable PostGIS and create the schema used by the engine.

Revision ID: 0001
Revises:
Create Date: 2026-12-11
"""

from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS postgis")
    op.execute("CREATE EXTENSION IF NOT EXISTS pgcrypto")  # gen_random_uuid()
    op.execute("CREATE SCHEMA IF NOT EXISTS sig")
    # Append-only audit log exists from day one (CLAUDE.md §4).
    op.execute(
        """
        CREATE TABLE sig.audit_log (
            id          bigserial PRIMARY KEY,
            ts          timestamptz NOT NULL DEFAULT now(),
            actor       text NOT NULL,
            entity      text NOT NULL,
            entity_id   text NOT NULL,
            field       text,
            old_value   jsonb,
            new_value   jsonb,
            reason      text NOT NULL,
            source_ref  text,
            confidence  real CHECK (confidence BETWEEN 0 AND 1)
        )
        """
    )
    op.execute(
        """
        CREATE FUNCTION sig.audit_log_block_changes() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            RAISE EXCEPTION 'audit_log is append-only';
        END;
        $$
        """
    )
    op.execute(
        "CREATE TRIGGER audit_log_append_only BEFORE UPDATE OR DELETE ON sig.audit_log "
        "FOR EACH ROW EXECUTE FUNCTION sig.audit_log_block_changes()"
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS sig.audit_log")
    op.execute("DROP FUNCTION IF EXISTS sig.audit_log_block_changes()")
    op.execute("DROP SCHEMA IF EXISTS sig")
