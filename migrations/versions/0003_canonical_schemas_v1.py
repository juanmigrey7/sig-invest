"""Canonical schemas v1: sources, runs, raw documents, parcels, zoning, properties, scores.

Geometries are stored in EPSG:4326 with GiST indexes; areas are computed in EPSG:9377.
No table has a column for owner names or personal document numbers.

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-12
"""

from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None

TABLES = [
    """
    CREATE TABLE sig.source (
        id              text PRIMARY KEY,
        name            text NOT NULL,
        kind            text NOT NULL,
        url             text,
        access_method   text NOT NULL,
        terms_status    text NOT NULL DEFAULT 'UNVERIFIED',
        risk            text NOT NULL DEFAULT 'low' CHECK (risk IN ('low','medium','high')),
        enabled         boolean NOT NULL DEFAULT true,
        market          text,
        schema_version  smallint NOT NULL DEFAULT 1
    )
    """,
    """
    CREATE TABLE sig.ingestion_run (
        id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        source_id       text NOT NULL REFERENCES sig.source(id),
        started_at      timestamptz NOT NULL DEFAULT now(),
        finished_at     timestamptz,
        status          text NOT NULL DEFAULT 'running'
                        CHECK (status IN ('running','ok','partial','failed','blocked')),
        n_new           integer NOT NULL DEFAULT 0,
        n_updated       integer NOT NULL DEFAULT 0,
        n_failed        integer NOT NULL DEFAULT 0,
        error           text,
        peak_rss_mb     real,
        params          jsonb NOT NULL DEFAULT '{}'::jsonb
    )
    """,
    """
    CREATE TABLE sig.raw_document (
        id               uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        source_id        text NOT NULL REFERENCES sig.source(id),
        url              text NOT NULL,
        fetched_at       timestamptz NOT NULL,
        content_hash     text NOT NULL,
        mime             text NOT NULL DEFAULT 'application/json',
        storage_path     text NOT NULL,
        redacted         boolean NOT NULL DEFAULT false,
        ingestion_run_id uuid REFERENCES sig.ingestion_run(id),
        UNIQUE (source_id, content_hash)
    )
    """,
    """
    CREATE TABLE sig.layer (
        key             text PRIMARY KEY,
        market          text NOT NULL,
        source_id       text NOT NULL REFERENCES sig.source(id),
        service_url     text NOT NULL,
        layer_id        integer NOT NULL,
        title           text NOT NULL,
        theme           text NOT NULL,
        plan_code       text,
        geometry_type   text,
        legal_act       text,
        record_count    integer,
        retrieved_at    timestamptz,
        ingested        boolean NOT NULL DEFAULT false,
        note            text
    )
    """,
    """
    CREATE TABLE sig.zoning_rule (
        id               uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        market           text NOT NULL,
        layer_key        text NOT NULL REFERENCES sig.layer(key),
        src_objectid     bigint NOT NULL,
        theme            text NOT NULL,
        plan_code        text,
        local_class      text,
        canonical_class  text,
        treatment        text,
        norm_code        text,
        sub_norm_code    text,
        attributes       jsonb NOT NULL DEFAULT '{}'::jsonb,
        geom             geometry(Geometry, 4326) NOT NULL,
        area_m2          double precision,
        legal_act        text,
        valid_from       date,
        valid_to         date,
        source_id        text NOT NULL REFERENCES sig.source(id),
        source_ref       text,
        retrieved_at     timestamptz NOT NULL,
        ingestion_run_id uuid REFERENCES sig.ingestion_run(id),
        confidence       real NOT NULL DEFAULT 1 CHECK (confidence BETWEEN 0 AND 1),
        schema_version   smallint NOT NULL DEFAULT 1,
        CHECK (valid_to IS NULL OR valid_from IS NULL OR valid_to >= valid_from),
        UNIQUE NULLS NOT DISTINCT (layer_key, src_objectid, valid_from)
    )
    """,
    "CREATE INDEX zoning_rule_geom_gist ON sig.zoning_rule USING gist (geom)",
    "CREATE INDEX zoning_rule_theme ON sig.zoning_rule (market, theme)",
    """
    CREATE TABLE sig.parcel (
        id                uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        market            text NOT NULL,
        local_id          text,
        npn               text,
        geom              geometry(MultiPolygon, 4326) NOT NULL,
        area_m2           double precision,
        area_reported_m2  double precision,
        attributes        jsonb NOT NULL DEFAULT '{}'::jsonb,
        source_id         text NOT NULL REFERENCES sig.source(id),
        source_ref        text,
        retrieved_at      timestamptz NOT NULL,
        ingestion_run_id  uuid REFERENCES sig.ingestion_run(id),
        confidence        real NOT NULL DEFAULT 1 CHECK (confidence BETWEEN 0 AND 1),
        schema_version    smallint NOT NULL DEFAULT 1,
        UNIQUE (market, npn)
    )
    """,
    "CREATE INDEX parcel_geom_gist ON sig.parcel USING gist (geom)",
    "CREATE INDEX parcel_local_id ON sig.parcel (market, local_id)",
    """
    CREATE TABLE sig.parcel_identifier (
        parcel_id   uuid NOT NULL REFERENCES sig.parcel(id) ON DELETE CASCADE,
        market      text NOT NULL,
        kind        text NOT NULL,
        value       text NOT NULL,
        source_id   text NOT NULL,
        confidence  real NOT NULL DEFAULT 1 CHECK (confidence BETWEEN 0 AND 1),
        PRIMARY KEY (market, kind, value, parcel_id)
    )
    """,
    "CREATE INDEX parcel_identifier_lookup ON sig.parcel_identifier (market, value)",
    """
    CREATE TABLE sig.property (
        id                 uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        market             text NOT NULL,
        parcel_id          uuid REFERENCES sig.parcel(id),
        kind               text NOT NULL,
        channel            text NOT NULL,
        identifiers        jsonb NOT NULL DEFAULT '{}'::jsonb,
        address_raw        text,
        address_norm       text,
        point              geometry(Point, 4326),
        geocode_method     text,
        geocode_confidence real,
        area_built_m2      double precision,
        area_land_m2       double precision,
        price              jsonb,
        status             text NOT NULL DEFAULT 'new',
        first_seen         timestamptz,
        last_seen          timestamptz,
        source_id          text NOT NULL REFERENCES sig.source(id),
        source_ref         text,
        retrieved_at       timestamptz NOT NULL,
        ingestion_run_id   uuid REFERENCES sig.ingestion_run(id),
        confidence         real NOT NULL DEFAULT 1 CHECK (confidence BETWEEN 0 AND 1),
        schema_version     smallint NOT NULL DEFAULT 1
    )
    """,
    "CREATE INDEX property_point_gist ON sig.property USING gist (point)",
    """
    CREATE TABLE sig.price_observation (
        id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        property_id  uuid NOT NULL REFERENCES sig.property(id) ON DELETE CASCADE,
        observed_at  timestamptz NOT NULL,
        amount       numeric(18,2) NOT NULL CHECK (amount >= 0),
        currency     char(3) NOT NULL,
        price_type   text NOT NULL,
        valuation    text NOT NULL DEFAULT 'observed' CHECK (valuation IN ('observed','estimated')),
        source_id    text NOT NULL REFERENCES sig.source(id),
        source_ref   text
    )
    """,
    """
    CREATE TABLE sig.auction_detail (
        property_id          uuid PRIMARY KEY REFERENCES sig.property(id) ON DELETE CASCADE,
        court                text,
        radicado             text CHECK (radicado ~ '^[0-9]{23}$'),
        process_type         text,
        auction_at           timestamptz,
        modality             text,
        appraisal            jsonb,
        base_pct             real,
        base_value           jsonb,
        deposit_pct          real,
        share_fraction       real,
        notice_url           text,
        verification_warning boolean NOT NULL DEFAULT true CHECK (verification_warning)
    )
    """,
    """
    CREATE TABLE sig.catalyst (
        id               uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        market           text NOT NULL,
        type             text NOT NULL,
        status           text NOT NULL,
        title            text NOT NULL,
        budget           jsonb,
        starts_on        date,
        ends_on          date,
        geom             geometry(Geometry, 4326),
        impact_profile   text,
        evidence_urls    text[] NOT NULL DEFAULT '{}',
        review_status    text NOT NULL DEFAULT 'pending',
        source_id        text NOT NULL REFERENCES sig.source(id),
        source_ref       text,
        retrieved_at     timestamptz NOT NULL,
        ingestion_run_id uuid REFERENCES sig.ingestion_run(id),
        confidence       real NOT NULL DEFAULT 1 CHECK (confidence BETWEEN 0 AND 1),
        schema_version   smallint NOT NULL DEFAULT 1
    )
    """,
    "CREATE INDEX catalyst_geom_gist ON sig.catalyst USING gist (geom)",
    """
    CREATE TABLE sig.market_transaction (
        id               uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        market           text NOT NULL,
        geography        text NOT NULL,
        period           text NOT NULL,
        value            numeric NOT NULL,
        unit             text NOT NULL,
        kind             text NOT NULL CHECK (kind IN ('transaction','asking','index')),
        source_id        text NOT NULL REFERENCES sig.source(id),
        source_ref       text,
        retrieved_at     timestamptz NOT NULL,
        ingestion_run_id uuid REFERENCES sig.ingestion_run(id),
        confidence       real NOT NULL DEFAULT 1 CHECK (confidence BETWEEN 0 AND 1),
        schema_version   smallint NOT NULL DEFAULT 1
    )
    """,
    """
    CREATE TABLE sig.score (
        id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        property_id     uuid NOT NULL REFERENCES sig.property(id) ON DELETE CASCADE,
        computed_at     timestamptz NOT NULL,
        total           real NOT NULL,
        components      jsonb NOT NULL,
        weights_version text NOT NULL,
        zoning_version  text,
        inputs_hash     text NOT NULL,
        confidence      real NOT NULL CHECK (confidence BETWEEN 0 AND 1),
        explanation     jsonb NOT NULL DEFAULT '{}'::jsonb
    )
    """,
    """
    CREATE TABLE sig.alert (
        id        uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        score_id  uuid NOT NULL REFERENCES sig.score(id) ON DELETE CASCADE,
        channel   text NOT NULL,
        rule      text NOT NULL,
        sent_at   timestamptz
    )
    """,
    """
    CREATE TABLE sig.review_item (
        id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        entity       text NOT NULL,
        entity_key   text NOT NULL,
        reason       text NOT NULL,
        payload      jsonb NOT NULL DEFAULT '{}'::jsonb,
        created_at   timestamptz NOT NULL DEFAULT now(),
        resolved_at  timestamptz,
        resolved_by  text,
        decision     text,
        UNIQUE (entity, entity_key, reason)
    )
    """,
]

DROP_ORDER = [
    "review_item",
    "alert",
    "score",
    "market_transaction",
    "catalyst",
    "auction_detail",
    "price_observation",
    "property",
    "parcel_identifier",
    "parcel",
    "zoning_rule",
    "layer",
    "raw_document",
    "ingestion_run",
    "source",
]


def upgrade() -> None:
    for sql in TABLES:
        op.execute(sql)


def downgrade() -> None:
    for name in DROP_ORDER:
        op.execute(f"DROP TABLE IF EXISTS sig.{name}")
