"""Export one parcel and the overlays that touch it to tests/fixtures/validation_parcel.json.

Usage::

    .venv\\Scripts\\python scripts\\make_validation_fixture.py <npn> [--matricula 100-xxxxx]

Only public identifiers and POT geometry are exported (no personal data). Overlay layer keys
are prefixed with ``zz_test.`` so the fixture never collides with real catalogue rows.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from sqlalchemy import text

from core.db.session import get_engine

OUT = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "validation_parcel.json"

PARCEL = text(
    """
    SELECT npn, local_id, area_reported_m2, attributes,
           ST_AsGeoJSON(geom, 7)::json AS geom,
           (SELECT json_object_agg(kind, value) FROM sig.parcel_identifier i
             WHERE i.parcel_id = p.id AND i.source_id <> 'manual_owner') AS identifiers
    FROM sig.parcel p WHERE market = 'co_manizales' AND npn = :npn
    """
)

OVERLAYS = text(
    """
    SELECT z.layer_key, l.title, z.theme, z.plan_code, z.local_class, z.canonical_class,
           z.treatment, z.norm_code, z.sub_norm_code, z.legal_act, z.attributes,
           ST_AsGeoJSON(ST_Intersection(z.geom, ST_Buffer(p.geom, 0.001)), 7)::json AS geom
    FROM sig.parcel p
    JOIN sig.zoning_rule z ON ST_Intersects(z.geom, ST_Buffer(p.geom, 0.0005))
    JOIN sig.layer l ON l.key = z.layer_key
    WHERE p.market = 'co_manizales' AND p.npn = :npn AND z.theme <> 'boundary'
    ORDER BY z.layer_key, z.src_objectid
    """
)


def main() -> int:
    """Write the fixture file."""
    ap = argparse.ArgumentParser()
    ap.add_argument("npn")
    ap.add_argument("--matricula")
    args = ap.parse_args()
    with get_engine().connect() as conn:
        p = dict(conn.execute(PARCEL, {"npn": args.npn}).one()._mapping)
        overlays = []
        for r in conn.execute(OVERLAYS, {"npn": args.npn}):
            o = dict(r._mapping)
            attrs = o.pop("attributes") or {}
            o["layer_key"] = f"zz_test.{o['layer_key']}"
            o["attributes"] = {k: v for k, v in attrs.items() if v is not None}
            overlays.append(o)
    fixture = {
        "note": "Validation lot (Alto del Perro). Public cadastral ids + POT polygons only.",
        "parcel": {
            "npn": p["npn"],
            "local_id": p["local_id"],
            "identifiers": p["identifiers"] or {},
            "geom": p["geom"],
            "area_reported_m2": p["area_reported_m2"],
            "attributes": p["attributes"],
        },
        "manual_identifiers": {"matricula": args.matricula} if args.matricula else {},
        "overlays": overlays,
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(fixture, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"wrote {OUT} overlays={len(overlays)} bytes={OUT.stat().st_size}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
