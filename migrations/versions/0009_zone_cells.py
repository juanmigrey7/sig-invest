"""Zones: hexagonal cells with indicators and pillar scores ("Explorar zonas", step 1).

Revision ID: 0009
Revises: 0007
Create Date: 2026-12-14

Note: revision 0008 (sites) lives on another branch. Whichever of the two is merged second
must point its ``down_revision`` at the other so that the history keeps a single head.
Statements are idempotent so the tables can be created ahead of the merge (on the owner's
machine, without moving the shared database's alembic version) and the upgrade still passes.
"""

from alembic import op

revision = "0009"
down_revision = "0007"
branch_labels = None
depends_on = None

UPGRADE = [
    """
    CREATE TABLE IF NOT EXISTS sig.zone_run (
        id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        market        text NOT NULL,
        started_at    timestamptz NOT NULL DEFAULT now(),
        finished_at   timestamptz,
        status        text NOT NULL DEFAULT 'running'
                      CHECK (status IN ('running', 'ok', 'partial', 'failed')),
        config_version text NOT NULL,
        config_hash   text NOT NULL,
        grid          jsonb NOT NULL DEFAULT '{}'::jsonb,
        n_cells       integer,
        notes         jsonb NOT NULL DEFAULT '[]'::jsonb,
        error         text
    )
    """,
    "CREATE INDEX IF NOT EXISTS zone_run_market ON sig.zone_run (market, started_at DESC)",
    """
    CREATE TABLE IF NOT EXISTS sig.zone_cell (
        run_id        uuid NOT NULL REFERENCES sig.zone_run(id) ON DELETE CASCADE,
        cell_key      text NOT NULL,
        market        text NOT NULL,
        geom          geometry(Polygon, 4326) NOT NULL,
        land_area_m2  double precision NOT NULL,
        indicators    jsonb NOT NULL DEFAULT '{}'::jsonb,
        scores        jsonb NOT NULL DEFAULT '{}'::jsonb,
        pillars       jsonb NOT NULL DEFAULT '{}'::jsonb,
        ioz           jsonb NOT NULL DEFAULT '{}'::jsonb,
        PRIMARY KEY (run_id, cell_key)
    )
    """,
    "CREATE INDEX IF NOT EXISTS zone_cell_geom ON sig.zone_cell USING gist (geom)",
]
DOWNGRADE = ["DROP TABLE IF EXISTS sig.zone_cell", "DROP TABLE IF EXISTS sig.zone_run"]


def upgrade() -> None:
    for stmt in UPGRADE:
        op.execute(stmt)


def downgrade() -> None:
    for stmt in DOWNGRADE:
        op.execute(stmt)
