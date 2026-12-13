"""Place Manizales/Caldas auction records on the map.

Order (first hit wins): registry number (matrícula) known for a parcel -> cadastral code
(NPN / ficha) -> street address matched against cadastral addresses (Manizales only) ->
municipal seat point (DANE DIVIPOLA) with low confidence. The method and confidence are
stored with every point.
"""

from __future__ import annotations

import json
import unicodedata
import uuid
from functools import lru_cache
from pathlib import Path
from typing import Any

from sqlalchemy import Connection, text

from core.auctions.records import AuctionRecord, LocatedRecord
from core.interfaces import GeocodeResult

MARKET = "co_manizales"
SEATS_FILE = Path(__file__).resolve().parent.parent / "reference" / "caldas_municipalities.json"

_PARCELS_BY_ID = text(
    "SELECT DISTINCT parcel_id FROM sig.parcel_identifier "
    "WHERE market = :m AND kind = ANY(:kinds) AND value = ANY(:values)"
)
_PARCELS_BY_ADDRESS_PREFIX = text(
    "SELECT value, parcel_id FROM sig.parcel_identifier "
    "WHERE market = :m AND kind = 'address' AND value LIKE :prefix"
)
_PARCELS_BY_NPN_PREFIX = text(
    "SELECT id FROM sig.parcel WHERE market = :m AND npn LIKE :prefix LIMIT 50"
)
_POINT = text(
    "SELECT ST_X(c), ST_Y(c), (SELECT count(*) FROM unnest(CAST(:ids AS uuid[]))) "
    "FROM (SELECT ST_PointOnSurface(ST_Collect(geom)) AS c FROM sig.parcel "
    "WHERE id = ANY(CAST(:ids AS uuid[]))) q"
)
_SPREAD = text(
    "SELECT coalesce(max(ST_Distance(ST_Transform(ST_Centroid(a.geom), 9377), "
    "ST_Transform(ST_Centroid(b.geom), 9377))), 0) FROM sig.parcel a, sig.parcel b "
    "WHERE a.id = ANY(CAST(:ids AS uuid[])) AND b.id = ANY(CAST(:ids AS uuid[]))"
)


def _fold(name: str) -> str:
    name = unicodedata.normalize("NFKD", name)
    return "".join(c for c in name if not unicodedata.combining(c)).upper().strip()


@lru_cache(maxsize=1)
def municipal_seats() -> dict[str, Any]:
    """DANE municipal seat points of Caldas (file shipped with the adapter)."""
    return json.loads(SEATS_FILE.read_text(encoding="utf-8"))


class ManizalesAuctionLocator:
    """``Locator`` for co_manizales auction records."""

    def __init__(self, market: str = MARKET) -> None:
        self.market = market

    def _parcels(self, conn: Connection, kinds: list[str], values: list[str]) -> list[uuid.UUID]:
        if not values:
            return []
        rows = conn.execute(_PARCELS_BY_ID, {"m": self.market, "kinds": kinds, "values": values})
        return [r[0] for r in rows]

    def _located(
        self,
        conn: Connection,
        ids: list[uuid.UUID],
        method: str,
        confidence: float,
        norm: str | None,
    ) -> LocatedRecord:
        ids = ids[:50]
        lon, lat, n = conn.execute(_POINT, {"ids": [str(i) for i in ids]}).one()
        if n > 1:
            spread = conn.execute(_SPREAD, {"ids": [str(i) for i in ids]}).scalar_one()
            if spread > 150:
                confidence = min(confidence, 0.4)
                method = f"{method}_ambiguous"
            else:
                confidence = round(confidence - 0.1, 2)
        result = GeocodeResult(lon, lat, norm, method, confidence)
        return LocatedRecord(result, ids[0] if len(ids) == 1 else None)

    def _near_address(self, conn: Connection, address: str) -> list[uuid.UUID]:
        """Parcels on the same block face: same street and cross, nearest plate, same side."""
        prefix, _, plate = address.rpartition(" ")
        if not plate.isdigit() or not prefix:
            return []
        rows = conn.execute(
            _PARCELS_BY_ADDRESS_PREFIX, {"m": self.market, "prefix": prefix + " %"}
        ).all()
        target = int(plate)
        best: tuple[int, list[uuid.UUID]] | None = None
        for value, pid in rows:
            other = value.rpartition(" ")[2]
            if value.rpartition(" ")[0] != prefix or not other.isdigit():
                continue
            diff = abs(int(other) - target)
            if diff > 20 or (int(other) - target) % 2:
                continue
            if best is None or diff < best[0]:
                best = (diff, [pid])
            elif diff == best[0]:
                best[1].append(pid)
        return best[1] if best else []

    def locate(self, conn: Connection, record: AuctionRecord) -> LocatedRecord:
        """Best available location of ``record`` (never raises for a missing match)."""
        town = _fold(record.municipality or "")
        mats = list(record.identifiers.get("matriculas") or [])
        # ORIP 100 = Manizales registry office; other prefixes are other circuits.
        in_market = town == "MANIZALES" or (town == "" and all(m.startswith("100-") for m in mats))
        ids = self._parcels(conn, ["matricula"], mats)
        if ids:
            return self._located(conn, ids, "registry_number", 0.95, record.address_norm)
        code = record.identifiers.get("cadastral_code")
        if code and in_market:
            ids = self._parcels(conn, ["npn", "ficha", "cadastral_code"], [code, code[-25:]])
            if ids:
                return self._located(conn, ids, "cadastral_code", 0.9, record.address_norm)
            if len(code) == 30:
                rows = conn.execute(
                    _PARCELS_BY_NPN_PREFIX, {"m": self.market, "prefix": code[:21] + "%"}
                )
                ids = [r[0] for r in rows]
                if ids:
                    return self._located(conn, ids, "cadastral_code_prefix", 0.75, None)
        if record.address_norm and in_market:
            ids = self._parcels(conn, ["address"], [record.address_norm])
            if ids:
                return self._located(conn, ids, "address_cadastre", 0.75, record.address_norm)
            near = self._near_address(conn, record.address_norm)
            if near:
                return self._located(conn, near, "address_same_block", 0.55, record.address_norm)
        seat = municipal_seats()["municipalities"].get(town or "MANIZALES")
        if seat:
            return LocatedRecord(
                GeocodeResult(seat["lon"], seat["lat"], None, "municipality_seat", 0.2)
            )
        return LocatedRecord(GeocodeResult(None, None, None, "not_located", 0.0))
