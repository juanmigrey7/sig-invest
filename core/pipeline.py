"""Idempotent ingestion runs (market-agnostic).

Usage::

    python -m core.pipeline ingest --market co_manizales            # overlays + parcels
    python -m core.pipeline ingest --market co_manizales --only-layers mzl.u.zoning
    python -m core.pipeline ingest --market co_manizales --skip-parcels

Every run writes an ``ingestion_run`` row, one ``raw_document`` row per fetched page
(payloads live under ``data/raw``), an ``audit_log`` entry per layer snapshot, and a
``review_item`` per unknown vocabulary term.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import uuid
from collections.abc import Iterable, Iterator
from datetime import UTC, datetime
from itertools import islice
from typing import Any, TypeVar

from sqlalchemy import Connection, text

from core.config import get_settings
from core.db.session import get_engine
from core.harvest.arcgis import HarvestBlockedError, HarvestError
from core.interfaces import ProviderKind
from core.logging import configure_logging
from core.registry import load_adapters, registry
from core.schemas.canonical import Parcel, Source, ZoningRule

logger = logging.getLogger(__name__)
T = TypeVar("T")
BATCH = 500


def _batched(items: Iterable[T], n: int) -> Iterator[list[T]]:
    it = iter(items)
    while chunk := list(islice(it, n)):
        yield chunk


def peak_rss_mb() -> float | None:
    """Peak resident memory of this process in MB (None if unavailable)."""
    try:
        import psutil

        info = psutil.Process(os.getpid()).memory_info()
        return round(getattr(info, "peak_wset", info.rss) / 2**20, 1)
    except Exception:  # memory reporting must never break a run
        logger.debug("peak RSS unavailable", exc_info=True)
        return None


# -- bookkeeping ------------------------------------------------------------------------------
def ensure_source(conn: Connection, src: Source) -> None:
    """Insert or refresh a ``source`` row."""
    conn.execute(
        text(
            """
            INSERT INTO sig.source (id, name, kind, url, access_method, terms_status, risk,
                                    enabled, market)
            VALUES (:id, :name, :kind, :url, :access_method, :terms_status, :risk, :enabled,
                    :market)
            ON CONFLICT (id) DO UPDATE SET name = EXCLUDED.name, url = EXCLUDED.url,
                access_method = EXCLUDED.access_method, terms_status = EXCLUDED.terms_status,
                risk = EXCLUDED.risk, market = EXCLUDED.market
            """
        ),
        src.model_dump(exclude={"schema_version"}),
    )


def start_run(conn: Connection, source_id: str, params: dict[str, Any]) -> uuid.UUID:
    """Open an ``ingestion_run`` and return its id."""
    return conn.execute(
        text(
            "INSERT INTO sig.ingestion_run (source_id, params) VALUES (:s, CAST(:p AS jsonb)) "
            "RETURNING id"
        ),
        {"s": source_id, "p": json.dumps(params)},
    ).scalar_one()


def finish_run(
    conn: Connection,
    run_id: uuid.UUID,
    status: str,
    n_new: int = 0,
    n_failed: int = 0,
    error: str | None = None,
) -> None:
    """Close an ``ingestion_run`` with its counts."""
    conn.execute(
        text(
            "UPDATE sig.ingestion_run SET finished_at = now(), status = :st, n_new = :n, "
            "n_failed = :f, error = :e, peak_rss_mb = :m WHERE id = :id"
        ),
        {"st": status, "n": n_new, "f": n_failed, "e": error, "m": peak_rss_mb(), "id": run_id},
    )


def record_raw_documents(
    conn: Connection, source_id: str, run_id: uuid.UUID, fetched: list[Any]
) -> int:
    """Register fetched pages (``FetchRecord``) as ``raw_document`` rows (deduplicated)."""
    rows = [
        {
            "s": source_id,
            "u": f.url,
            "t": datetime.fromtimestamp(f.cache_path.stat().st_mtime, UTC),
            "h": f.content_hash,
            "p": str(f.cache_path),
            "r": run_id,
        }
        for f in fetched
        if f.cache_path.exists()
    ]
    if rows:
        conn.execute(
            text(
                "INSERT INTO sig.raw_document (source_id, url, fetched_at, content_hash, "
                "storage_path, ingestion_run_id) VALUES (:s, :u, :t, :h, :p, :r) "
                "ON CONFLICT (source_id, content_hash) DO NOTHING"
            ),
            rows,
        )
    return len(rows)


def audit(
    conn: Connection, entity: str, entity_id: str, reason: str, new: dict[str, Any] | None = None
) -> None:
    """Append one entry to the append-only audit log."""
    conn.execute(
        text(
            "INSERT INTO sig.audit_log (actor, entity, entity_id, new_value, reason) "
            "VALUES ('pipeline', :e, :i, CAST(:n AS jsonb), :r)"
        ),
        {"e": entity, "i": entity_id, "n": json.dumps(new or {}), "r": reason},
    )


def queue_review(conn: Connection, entity: str, key: str, reason: str, payload: dict) -> None:
    """Add a ``review_item`` once (idempotent)."""
    conn.execute(
        text(
            "INSERT INTO sig.review_item (entity, entity_key, reason, payload) "
            "VALUES (:e, :k, :r, CAST(:p AS jsonb)) ON CONFLICT DO NOTHING"
        ),
        {"e": entity, "k": key, "r": reason, "p": json.dumps(payload, ensure_ascii=False)},
    )


# -- loaders ----------------------------------------------------------------------------------
def upsert_layer(conn: Connection, row: dict[str, Any]) -> None:
    """Insert or update a catalogue row in ``sig.layer``."""
    conn.execute(
        text(
            """
            INSERT INTO sig.layer (key, market, source_id, service_url, layer_id, title, theme,
                plan_code, geometry_type, legal_act, record_count, retrieved_at, ingested, note)
            VALUES (:key, :market, :source_id, :service_url, :layer_id, :title, :theme,
                :plan_code, :geometry_type, :legal_act, :record_count, :retrieved_at,
                :ingested, :note)
            ON CONFLICT (key) DO UPDATE SET title = EXCLUDED.title, theme = EXCLUDED.theme,
                plan_code = EXCLUDED.plan_code, geometry_type = EXCLUDED.geometry_type,
                legal_act = EXCLUDED.legal_act,
                record_count = COALESCE(EXCLUDED.record_count, sig.layer.record_count),
                retrieved_at = COALESCE(EXCLUDED.retrieved_at, sig.layer.retrieved_at),
                ingested = EXCLUDED.ingested OR sig.layer.ingested, note = EXCLUDED.note
            """
        ),
        row,
    )


_INSERT_RULE = text(
    """
    INSERT INTO sig.zoning_rule (id, market, layer_key, src_objectid, theme, plan_code,
        local_class, canonical_class, treatment, norm_code, sub_norm_code, attributes, geom,
        area_m2, legal_act, valid_from, valid_to, source_id, source_ref, retrieved_at,
        ingestion_run_id, confidence)
    SELECT :id, :market, :layer_key, :src_objectid, :theme, :plan_code, :local_class,
        :canonical_class, :treatment, :norm_code, :sub_norm_code, CAST(:attributes AS jsonb), g,
        CASE WHEN ST_Dimension(g) = 2 THEN ST_Area(ST_Transform(g, :srid)) END,
        :legal_act, :valid_from, :valid_to, :source_id, :source_ref, :retrieved_at, :run_id,
        :confidence
    FROM (SELECT ST_MakeValid(ST_SetSRID(ST_GeomFromGeoJSON(:geom), 4326)) AS g) AS s
    WHERE NOT ST_IsEmpty(g)
    ON CONFLICT (layer_key, src_objectid, valid_from) DO UPDATE SET
        local_class = EXCLUDED.local_class, canonical_class = EXCLUDED.canonical_class,
        treatment = EXCLUDED.treatment, norm_code = EXCLUDED.norm_code,
        sub_norm_code = EXCLUDED.sub_norm_code, attributes = EXCLUDED.attributes,
        geom = EXCLUDED.geom, area_m2 = EXCLUDED.area_m2, retrieved_at = EXCLUDED.retrieved_at,
        ingestion_run_id = EXCLUDED.ingestion_run_id
    """
)


def load_zoning_rules(
    conn: Connection, rules: Iterable[ZoningRule], run_id: uuid.UUID, metric_srid: int
) -> int:
    """Upsert zoning rules (idempotent on layer + source object id + validity start)."""
    n = 0
    for chunk in _batched(rules, BATCH):
        params = []
        for r in chunk:
            oid = r.attributes.get("src_objectid")
            if oid is None:
                raise HarvestError(f"feature without object id in {r.layer_key}")
            params.append(
                {
                    "id": r.id,
                    "market": r.market,
                    "layer_key": r.layer_key,
                    "src_objectid": int(oid),
                    "theme": str(r.theme),
                    "plan_code": r.plan_code,
                    "local_class": r.local_class,
                    "canonical_class": r.canonical_class,
                    "treatment": r.treatment,
                    "norm_code": r.norm_code,
                    "sub_norm_code": r.sub_norm_code,
                    "attributes": json.dumps(r.attributes, ensure_ascii=False, default=str),
                    "geom": json.dumps(r.geom),
                    "srid": metric_srid,
                    "legal_act": r.legal_act,
                    "valid_from": r.valid_from,
                    "valid_to": r.valid_to,
                    "source_id": r.source_id,
                    "source_ref": r.source_ref,
                    "retrieved_at": r.retrieved_at,
                    "run_id": run_id,
                    "confidence": r.confidence,
                }
            )
        conn.execute(_INSERT_RULE, params)
        n += len(params)
    return n


_INSERT_PARCEL = text(
    """
    INSERT INTO sig.parcel (id, market, local_id, npn, geom, area_m2, area_reported_m2,
        attributes, source_id, source_ref, retrieved_at, ingestion_run_id, confidence)
    SELECT :id, :market, :local_id, :npn, g, ST_Area(ST_Transform(g, :srid)),
        :area_reported_m2, CAST(:attributes AS jsonb), :source_id, :source_ref, :retrieved_at,
        :run_id, :confidence
    FROM (SELECT ST_Multi(ST_CollectionExtract(
            ST_MakeValid(ST_SetSRID(ST_GeomFromGeoJSON(:geom), 4326)), 3)) AS g) AS s
    WHERE NOT ST_IsEmpty(g)
    ON CONFLICT (market, npn) DO UPDATE SET local_id = EXCLUDED.local_id,
        geom = EXCLUDED.geom, area_m2 = EXCLUDED.area_m2,
        area_reported_m2 = EXCLUDED.area_reported_m2, attributes = EXCLUDED.attributes,
        source_ref = EXCLUDED.source_ref, retrieved_at = EXCLUDED.retrieved_at,
        ingestion_run_id = EXCLUDED.ingestion_run_id
    RETURNING id, npn
    """
)


def load_parcels(
    conn: Connection, parcels: Iterable[Parcel], run_id: uuid.UUID, metric_srid: int
) -> tuple[int, int]:
    """Upsert parcels keyed by (market, npn) and their identifiers. Returns (loaded, skipped)."""
    loaded = skipped = 0
    for chunk in _batched(parcels, BATCH):
        for p in chunk:
            if not p.npn:
                skipped += 1
                continue
            row = conn.execute(
                _INSERT_PARCEL,
                {
                    "id": p.id,
                    "market": p.market,
                    "local_id": p.local_id,
                    "npn": p.npn,
                    "geom": json.dumps(p.geom),
                    "srid": metric_srid,
                    "area_reported_m2": p.area_reported_m2,
                    "attributes": json.dumps(p.attributes, ensure_ascii=False, default=str),
                    "source_id": p.source_id,
                    "source_ref": p.source_ref,
                    "retrieved_at": p.retrieved_at,
                    "run_id": run_id,
                    "confidence": p.confidence,
                },
            ).first()
            if row is None:  # empty geometry after repair
                skipped += 1
                continue
            add_identifiers(conn, row.id, p.market, p.identifiers, p.source_id)
            loaded += 1
    return loaded, skipped


def add_identifiers(
    conn: Connection,
    parcel_id: uuid.UUID,
    market: str,
    identifiers: dict[str, str],
    source_id: str,
    confidence: float = 1.0,
) -> None:
    """Register lookup identifiers of a parcel (npn, cadastral code, matrícula, ...)."""
    rows = [
        {"p": parcel_id, "m": market, "k": k, "v": v, "s": source_id, "c": confidence}
        for k, v in identifiers.items()
        if v
    ]
    if rows:
        conn.execute(
            text(
                "INSERT INTO sig.parcel_identifier (parcel_id, market, kind, value, source_id, "
                "confidence) VALUES (:p, :m, :k, :v, :s, :c) ON CONFLICT DO NOTHING"
            ),
            rows,
        )


# -- orchestration ----------------------------------------------------------------------------
def _layer_row(provider: Any, spec: Any, market: str, info: dict | None, count: int | None) -> dict:
    return {
        "key": spec.key,
        "market": market,
        "source_id": provider.source_id,
        "service_url": provider.service_url(spec)
        if hasattr(provider, "service_url")
        else spec.service,
        "layer_id": spec.layer_id,
        "title": spec.title,
        "theme": spec.theme,
        "plan_code": spec.plan,
        "geometry_type": (info or {}).get("geometryType"),
        "legal_act": spec.legal_act,
        "record_count": count,
        "retrieved_at": datetime.now(UTC) if count is not None else None,
        "ingested": False,
        "note": spec.note,
    }


def ingest_overlays(market: str, only: list[str] | None = None) -> dict[str, int]:
    """Ingest the zoning/risk overlays of ``market``. Returns counts per layer key."""
    provider = registry.get(market, ProviderKind.ZONING, "pot")()
    info = registry.get(market, ProviderKind.MARKET_INFO, "meta")
    engine = get_engine()
    counts: dict[str, int] = {}
    with engine.begin() as conn:
        ensure_source(conn, provider.source)
        for spec in provider.catalog.layers:
            if spec.theme != "parcels":
                upsert_layer(conn, _layer_row(provider, spec, market, None, None))
    for key in only or provider.list_layers():
        spec = provider.layer_spec(key)
        provider.client.fetched.clear()
        with engine.begin() as conn:
            run_id = start_run(conn, provider.source_id, {"layer": key})
        try:
            layer_info = provider.client.layer_info(
                spec.service, spec.layer_id, server=getattr(spec, "server", "MapServer")
            )
            with engine.begin() as conn:
                n = load_zoning_rules(conn, provider.fetch(key), run_id, info.metric_srid)
                upsert_layer(
                    conn, _layer_row(provider, spec, market, layer_info, n) | {"ingested": True}
                )
                record_raw_documents(conn, provider.source_id, run_id, provider.client.fetched)
                audit(conn, "layer", key, "layer snapshot loaded", {"features": n})
                for vocab, terms in provider.vocab.unknown.items():
                    for term in sorted(terms):
                        queue_review(
                            conn,
                            "vocab",
                            f"{market}:{vocab}:{term}",
                            "unknown local term",
                            {"vocab": vocab, "term": term, "layer": key},
                        )
                finish_run(conn, run_id, "ok", n_new=n)
            counts[key] = n
            logger.info("layer ingested key=%s features=%d", key, n)
        except HarvestBlockedError as exc:
            with engine.begin() as conn:
                finish_run(conn, run_id, "blocked", error=str(exc))
            logger.error("source blocked us; stopping run: %s", exc)
            break
        except (HarvestError, ValueError) as exc:
            with engine.begin() as conn:
                finish_run(conn, run_id, "failed", error=str(exc)[:2000])
            logger.error("layer failed key=%s err=%s", key, exc)
            counts[key] = -1
    return counts


def ingest_parcels(market: str, where: str = "1=1") -> tuple[int, int]:
    """Ingest the cadastral parcels of ``market`` (non-personal fields only)."""
    provider = registry.get(market, ProviderKind.PARCEL_SOURCE, "cadastre")()
    info = registry.get(market, ProviderKind.MARKET_INFO, "meta")
    engine = get_engine()
    with engine.begin() as conn:
        ensure_source(conn, provider.source)
        run_id = start_run(conn, provider.source_id, {"where": where})
    try:
        with engine.begin() as conn:
            loaded, skipped = load_parcels(
                conn, provider.fetch_parcels(where), run_id, info.metric_srid
            )
            record_raw_documents(conn, provider.source_id, run_id, provider.client.fetched)
            audit(conn, "parcel", market, "parcel snapshot loaded", {"loaded": loaded})
            finish_run(conn, run_id, "ok", n_new=loaded, n_failed=skipped)
    except HarvestBlockedError as exc:
        with engine.begin() as conn:
            finish_run(conn, run_id, "blocked", error=str(exc))
        raise
    return loaded, skipped


def ingest_addresses(market: str) -> dict[str, int]:
    """Attach cadastral addresses / neighbourhoods to already-loaded parcels (for geocoding)."""
    provider = registry.get(market, ProviderKind.PARCEL_SOURCE, "cadastre")()
    with get_engine().begin() as conn:
        ensure_source(conn, provider.source)
        run_id = start_run(conn, provider.source_id, {"what": "addresses"})
        by_ph2 = dict(
            conn.execute(
                text(
                    "SELECT value, parcel_id FROM sig.parcel_identifier "
                    "WHERE market = :m AND kind = 'id_ph2'"
                ),
                {"m": market},
            ).all()
        )
        stats = {"rows": 0, "matched": 0, "normalised": 0}
        attrs: dict[Any, dict[str, Any]] = {}
        for row in provider.fetch_addresses():
            stats["rows"] += 1
            pid = by_ph2.get(row["id_ph2"])
            if pid is None:
                continue
            stats["matched"] += 1
            stats["normalised"] += int(bool(row["address_norm"]))
            add_identifiers(
                conn,
                pid,
                market,
                {"address": row["address_norm"], "barrio": row["barrio"]},
                provider.source_id,
                confidence=0.9,
            )
            a = attrs.setdefault(pid, {})
            if row["address_raw"] and "direccion" not in a:
                a["direccion"] = row["address_raw"]
            if row["barrio"]:
                a["barrio"] = row["barrio"]
        conn.execute(
            text(
                "UPDATE sig.parcel SET attributes = attributes || CAST(:a AS jsonb) WHERE id = :id"
            ),
            [{"id": k, "a": json.dumps(v, ensure_ascii=False)} for k, v in attrs.items()],
        )
        audit(conn, "parcel", "*", "cadastral addresses attached", stats)
        finish_run(conn, run_id, "ok", n_new=stats["matched"])
    return stats


def add_manual_alias(market: str, npn: str, kind: str, value: str, source: str) -> int:
    """Attach an identifier given by a person (e.g. a matrícula) to an existing parcel."""
    with get_engine().begin() as conn:
        pid = conn.execute(
            text("SELECT id FROM sig.parcel WHERE market = :m AND npn = :n"),
            {"m": market, "n": npn},
        ).scalar_one_or_none()
        if pid is None:
            logger.error("no parcel with npn=%s in market=%s", npn, market)
            return 1
        add_identifiers(conn, pid, market, {kind: value}, source, confidence=0.9)
        audit(conn, "parcel_identifier", str(pid), "manual identifier added", {kind: value})
    print(json.dumps({"parcel_id": str(pid), kind: value}))
    return 0


def main(argv: list[str] | None = None) -> int:
    """CLI entry point."""
    ap = argparse.ArgumentParser(prog="python -m core.pipeline")
    sub = ap.add_subparsers(dest="cmd", required=True)
    ing = sub.add_parser("ingest")
    ing.add_argument("--market", required=True)
    ing.add_argument("--only-layers", default="")
    ing.add_argument("--skip-overlays", action="store_true")
    ing.add_argument("--skip-parcels", action="store_true")
    ing.add_argument("--parcel-where", default="1=1")
    ali = sub.add_parser("alias", help="attach a manual identifier (e.g. matricula) to a parcel")
    ali.add_argument("--market", required=True)
    ali.add_argument("--npn", required=True)
    ali.add_argument("--kind", required=True)
    ali.add_argument("--value", required=True)
    ali.add_argument("--source", default="manual_owner")
    adr = sub.add_parser("addresses", help="attach cadastral addresses to parcels")
    adr.add_argument("--market", required=True)
    args = ap.parse_args(argv)
    configure_logging(get_settings().log_level)
    load_adapters([args.market])
    if args.cmd == "addresses":
        print(json.dumps(ingest_addresses(args.market)))
        return 0
    if args.cmd == "alias":
        return add_manual_alias(args.market, args.npn, args.kind, args.value, args.source)
    if not args.skip_overlays:
        only = [k for k in args.only_layers.split(",") if k] or None
        print(json.dumps(ingest_overlays(args.market, only), indent=1))
    if not args.skip_parcels:
        loaded, skipped = ingest_parcels(args.market, args.parcel_where)
        print(json.dumps({"parcels_loaded": loaded, "parcels_skipped": skipped}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
