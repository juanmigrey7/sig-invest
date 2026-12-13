"""Cross-source matching: the same property seen in two listings, or in a listing and an auction.

Score in [0, 1] from three signals, each optional (weights re-normalised over the available
ones): distance (≤ 300 m, both points with geocode confidence ≥ 0.5, or the same normalised
address), area (relative difference), and price (asking vs asking / appraisal). A candidate
is kept with score ≥ 0.6 and labelled ``probable`` from 0.8. Results are written to
``listing_detail.matches`` for review; nothing is merged automatically.
"""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy import Connection, text

KIND_GROUPS = {
    "apartment": "dwelling",
    "house": "dwelling",
    "lot": "land",
    "farm": "land",
    "commercial": "business",
    "office": "business",
    "warehouse": "business",
}
MAX_DISTANCE_M = 300.0
KEEP, PROBABLE = 0.6, 0.8

CANDIDATES_SQL = text(
    """
    SELECT a.id AS a_id, b.id AS b_id, b.channel AS b_channel, a.kind AS a_kind,
           b.kind AS b_kind, a.address_norm AS a_addr, b.address_norm AS b_addr,
           COALESCE(a.area_built_m2, a.area_land_m2) AS a_area,
           COALESCE(b.area_built_m2, b.area_land_m2) AS b_area,
           (a.price->'asking'->>'amount')::numeric AS a_price,
           COALESCE((b.price->'asking'->>'amount')::numeric,
                    (b.price->'appraisal'->>'amount')::numeric) AS b_price,
           ST_Distance(a.point::geography, b.point::geography) AS dist,
           LEAST(a.geocode_confidence, b.geocode_confidence) AS geo_conf
    FROM sig.property a JOIN sig.property b
      ON b.market = a.market AND b.id <> a.id AND b.point IS NOT NULL
     AND (ST_DWithin(a.point::geography, b.point::geography, :maxd)
          OR (a.address_norm IS NOT NULL AND a.address_norm = b.address_norm))
    WHERE a.market = :m AND a.channel = 'listing' AND a.point IS NOT NULL
      AND b.channel IN ('listing', 'auction')
    """
)


def _closeness(x: float | None, y: float | None, tolerance: float) -> float | None:
    if not x or not y:
        return None
    diff = abs(float(x) - float(y)) / max(float(x), float(y))
    return max(0.0, 1.0 - diff / tolerance)


def score_pair(row: dict[str, Any]) -> float | None:
    """Match score of one candidate pair, or ``None`` when the kinds are incompatible."""
    if KIND_GROUPS.get(row["a_kind"], row["a_kind"]) != KIND_GROUPS.get(
        row["b_kind"], row["b_kind"]
    ):
        return None
    same_address = bool(row["a_addr"]) and row["a_addr"] == row["b_addr"]
    if same_address:
        dist = 1.0
    elif (row["geo_conf"] or 0) >= 0.5 and row["dist"] is not None:
        dist = max(0.0, 1.0 - float(row["dist"]) / MAX_DISTANCE_M)
    else:
        dist = None
    parts = [
        (0.35, dist),
        (0.35, _closeness(row["a_area"], row["b_area"], 0.15)),
        (0.30, _closeness(row["a_price"], row["b_price"], 0.30)),
    ]
    present = [(w, v) for w, v in parts if v is not None]
    if len(present) < 2 or dist is None:
        return None
    return round(sum(w * v for w, v in present) / sum(w for w, _ in present), 3)


def match_listings(conn: Connection, market: str) -> dict[str, int]:
    """Recompute match candidates for every listing of ``market``."""
    found: dict[Any, list[dict[str, Any]]] = {}
    for r in conn.execute(CANDIDATES_SQL, {"m": market, "maxd": MAX_DISTANCE_M}).mappings():
        score = score_pair(dict(r))
        if score is None or score < KEEP:
            continue
        found.setdefault(r["a_id"], []).append(
            {
                "property_id": str(r["b_id"]),
                "channel": r["b_channel"],
                "score": score,
                "label": "probable" if score >= PROBABLE else "possible",
                "distance_m": round(float(r["dist"]), 1) if r["dist"] is not None else None,
            }
        )
    conn.execute(
        text(
            "UPDATE sig.listing_detail d SET matches = '[]'::jsonb FROM sig.property p "
            "WHERE p.id = d.property_id AND p.market = :m"
        ),
        {"m": market},
    )
    for pid, items in found.items():
        items.sort(key=lambda x: -x["score"])
        conn.execute(
            text(
                "UPDATE sig.listing_detail SET matches = CAST(:j AS jsonb) WHERE property_id = :p"
            ),
            {"j": json.dumps(items), "p": pid},
        )
    return {
        "listings_with_matches": len(found),
        "probable": sum(1 for v in found.values() for x in v if x["label"] == "probable"),
        "with_auction": sum(1 for v in found.values() if any(x["channel"] == "auction" for x in v)),
    }
