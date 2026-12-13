"""Urban cadastral parcels of Manizales (municipal ArcGIS server, MASORA data).

Only non-personal fields are requested (see ``layers.yaml`` and
``catalog.PERSONAL_FIELD_PATTERNS``): parcel codes, areas, economic destination and the
cadastral vintage. Owner names and document numbers are never requested.
"""

from __future__ import annotations

import logging
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any

from core.harvest.arcgis import ArcGISClient
from core.schemas.canonical import Parcel, Source

from .catalog import Catalog, load_catalog

logger = logging.getLogger(__name__)

MARKET = "co_manizales"
SOURCE_ID = "mzl_cadastre"
GEOMETRY_LAYER = "mzl.cad.urban_parcels"
ATTRIBUTE_TABLE = "mzl.cad.urban_attributes"


def _num(value: Any) -> float | None:
    try:
        return None if value is None else float(value)
    except (TypeError, ValueError):
        return None


class ManizalesParcels:
    """``ParcelSource`` + identifier helpers for urban parcels."""

    source_id = SOURCE_ID
    enabled = True
    source = Source(
        id=SOURCE_ID,
        name="Cadastre Manizales (MASORA) - municipal ArcGIS server, non-personal fields",
        kind="parcels",
        url="https://sig.manizales.gov.co/wadmzl/rest/services/2022_WEB",
        access_method="ArcGIS REST /query with explicit outFields allow-list",
        terms_status="No licence declared; upstream contains personal data (never requested)",
        risk="medium",
        market=MARKET,
    )

    def __init__(self, client: ArcGISClient | None = None, catalog: Catalog | None = None) -> None:
        self.catalog = catalog or load_catalog()
        self.client = client or ArcGISClient(self.catalog.services_root)

    def _attributes_by_id_ph2(self) -> dict[str, dict[str, Any]]:
        spec = self.catalog.get(ATTRIBUTE_TABLE)
        rows: dict[str, dict[str, Any]] = {}
        for row in self.client.iter_table_rows(
            spec.service, spec.layer_id, spec.fields, order_by="OBJECTID"
        ):
            key = row.get("id_ph2")
            if key:
                rows[str(key)] = row
        logger.info("cadastral attribute rows loaded n=%d", len(rows))
        return rows

    def fetch_addresses(self) -> Iterator[dict[str, Any]]:
        """Yield cadastral addresses and neighbourhoods keyed by ``id_ph2`` (no personal data)."""
        from .address import normalize_address

        spec = self.catalog.get("mzl.cad.urban_addresses")
        for row in self.client.iter_table_rows(
            spec.service, spec.layer_id, spec.fields, order_by="OBJECTID"
        ):
            raw = (row.get("direccion") or "").strip() or None
            yield {
                "id_ph2": str(row.get("id_ph2") or "") or None,
                "ficha": row.get("Ficha_Nuev"),
                "address_raw": raw,
                "address_norm": normalize_address(raw, cadastral=True),
                "barrio": (row.get("barrio") or "").strip().upper() or None,
            }

    def fetch_parcels(self, where: str = "1=1") -> Iterator[Parcel]:
        """Yield canonical parcels joined with their (non-personal) cadastral attributes."""
        spec = self.catalog.get(GEOMETRY_LAYER)
        attrs = self._attributes_by_id_ph2()
        retrieved_at = datetime.now(UTC)
        base = f"{self.catalog.services_root}/{spec.service}/MapServer/{spec.layer_id}"
        for feat in self.client.iter_features(
            spec.service, spec.layer_id, spec.fields, where=where, order_by="OBJECTID"
        ):
            if feat.get("geometry") is None:
                continue
            yield self.to_parcel(feat, attrs, retrieved_at, base)

    @staticmethod
    def to_parcel(
        feat: dict[str, Any],
        attrs: dict[str, dict[str, Any]],
        retrieved_at: datetime,
        base_url: str,
    ) -> Parcel:
        """Map one GeoJSON feature (+ attribute row) to a canonical ``Parcel``."""
        p = feat.get("properties") or {}
        id_ph2 = str(p.get("id_ph2") or "") or None
        row = attrs.get(id_ph2 or "", {})
        identifiers = {
            "npn": p.get("npn"),
            "cadastral_code": p.get("local_id"),
            "id_ph2": id_ph2,
            "ficha": row.get("Ficha_Nuev"),
            "nro_ficha": str(row["nro_ficha"]) if row.get("nro_ficha") is not None else None,
        }
        attributes = {
            "destino_economico": row.get("destino_economico"),
            "area_lote_privada_m2": _num(row.get("area_lote_privada")),
            "area_construida_m2": _num(row.get("AREA_CONS")),
            "vigencia_catastral": row.get("VIGENCIA"),
            "src_objectid": p.get("OBJECTID"),
        }
        npn = p.get("npn")
        return Parcel(
            market=MARKET,
            source_id=SOURCE_ID,
            source_ref=f"{base_url}?objectid={p.get('OBJECTID')}",
            retrieved_at=retrieved_at,
            local_id=p.get("local_id"),
            npn=str(npn) if npn and str(npn).isdigit() else None,
            identifiers={k: str(v) for k, v in identifiers.items() if v},
            geom=feat["geometry"],
            area_reported_m2=_num(p.get("area_geo")),
            attributes={k: v for k, v in attributes.items() if v is not None},
        )
