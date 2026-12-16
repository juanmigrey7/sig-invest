"""Zoning / risk / protection overlays from the Manizales POT ArcGIS services."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any

from core.harvest.arcgis import ArcGISClient
from core.schemas.canonical import Source, Theme, ZoningRule
from core.vocab import Vocabulary, normalize_term

from .catalog import VOCAB_FILE, Catalog, LayerSpec, load_catalog

MARKET = "co_manizales"
SOURCE_ID = "mzl_pot"

_VOCAB_BY_THEME = {
    "zoning": "activity_area",
    "risk": "risk_level",
    "road_plan": "road_type",
}


def _clean(value: Any) -> Any:
    """Strip strings and turn blanks into None."""
    if isinstance(value, str):
        value = " ".join(value.split())
        return value or None
    return value


class ManizalesZoning:
    """``ZoningProvider`` over the municipal ArcGIS server."""

    source_id = SOURCE_ID
    enabled = True
    source = Source(
        id=SOURCE_ID,
        name="POT Manizales (Acuerdo 0958/2017) - municipal ArcGIS server",
        kind="zoning",
        url="https://sig.manizales.gov.co/wadmzl/rest/services/20_WEB",
        access_method="ArcGIS REST /query (outSR=4326, paginated, cached)",
        terms_status="No licence declared; robots.txt UNVERIFIED",
        risk="low",
        market=MARKET,
    )

    def __init__(
        self,
        client: ArcGISClient | None = None,
        catalog: Catalog | None = None,
        vocab: Vocabulary | None = None,
    ) -> None:
        self.catalog = catalog or load_catalog()
        self.client = client or ArcGISClient(self.catalog.services_root)
        self.vocab = vocab or Vocabulary.from_yaml(VOCAB_FILE)

    def list_layers(self) -> list[str]:
        """Keys of the overlay layers this provider ingests."""
        return [layer.key for layer in self.catalog.overlays()]

    def layer_spec(self, key: str) -> LayerSpec:
        """Catalogue entry of one layer."""
        return self.catalog.get(key)

    def service_url(self, spec: LayerSpec) -> str:
        """Public URL of the layer (for traceability)."""
        return f"{self.catalog.services_root}/{spec.service}/{spec.server}/{spec.layer_id}"

    def fetch(
        self, layer: str, bbox: tuple[float, float, float, float] | None = None
    ) -> Iterator[ZoningRule]:
        """Yield canonical ``ZoningRule`` records for one layer key."""
        spec = self.catalog.get(layer)
        retrieved_at = datetime.now(UTC)
        oid_field = spec.fields[0]
        for feat in self.client.iter_features(
            spec.service, spec.layer_id, spec.fields, order_by=oid_field, server=spec.server
        ):
            if feat.get("geometry") is None:
                continue
            yield self.to_rule(spec, feat, retrieved_at)

    def to_rule(self, spec: LayerSpec, feat: dict[str, Any], retrieved_at: datetime) -> ZoningRule:
        """Map one GeoJSON feature of ``spec`` to a canonical record."""
        props = {k: _clean(v) for k, v in (feat.get("properties") or {}).items()}
        oid = props.get(spec.fields[0])
        if spec.class_field:
            local_class = props.get(spec.class_field)
            vocab_name = _VOCAB_BY_THEME.get(spec.theme, "layer_class")
            canonical = self.vocab.map(vocab_name, local_class)
        else:
            local_class = spec.fixed_class
            canonical = self.vocab.map("layer_class", local_class)
        treatment_local = props.get("TRATAMIENT") if spec.theme == "zoning" else None
        treatment = self.vocab.map("treatment", treatment_local)
        attributes = dict(props)
        if treatment_local:
            attributes["treatment_local"] = treatment_local
        return ZoningRule(
            market=MARKET,
            source_id=SOURCE_ID,
            source_ref=f"{self.service_url(spec)}?objectid={oid}",
            retrieved_at=retrieved_at,
            layer_key=spec.key,
            theme=Theme(spec.theme),
            plan_code=spec.plan,
            local_class=normalize_term(local_class) and str(local_class),
            canonical_class=canonical,
            treatment=treatment,
            norm_code=props.get("NORMATIVA") if spec.theme == "zoning" else None,
            sub_norm_code=props.get("NOR_USO_SU") if spec.theme == "zoning" else None,
            attributes={**attributes, "src_objectid": oid},
            geom=feat["geometry"],
            legal_act=spec.legal_act or self.catalog.default_legal_act,
        )
