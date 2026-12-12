"""Manizales zoning and parcel providers map features to canonical records (offline)."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import httpx

from adapters.co_manizales.parcels import ManizalesParcels
from adapters.co_manizales.zoning import ManizalesZoning
from core.harvest.arcgis import ArcGISClient

NOW = datetime(2026, 12, 12, tzinfo=UTC)
POLY = {
    "type": "Polygon",
    "coordinates": [[[-75.48, 5.04], [-75.48, 5.041], [-75.479, 5.041], [-75.48, 5.04]]],
}


def _offline_client(tmp_path: Path) -> ArcGISClient:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise AssertionError(f"unexpected network call {request.url}")

    return ArcGISClient(
        "https://x.test/rest/services", cache_dir=tmp_path, transport=httpx.MockTransport(refuse)
    )


def test_zoning_feature_maps_to_canonical(tmp_path: Path) -> None:
    prov = ManizalesZoning(client=_offline_client(tmp_path))
    spec = prov.layer_spec("mzl.u.zoning")
    feat = {
        "type": "Feature",
        "geometry": POLY,
        "properties": {
            "OBJECTID_12": 42,
            "LAYER": "AA USOS MIXTOS",
            "TRATAMIENT": "DESARROLLO",
            "NORMATIVA": "AN 8",
            "NOR_USO_SU": "AN 8",
        },
    }
    rule = prov.to_rule(spec, feat, NOW)
    assert rule.canonical_class == "mixed_use"
    assert rule.treatment == "development"
    assert rule.norm_code == "AN 8"
    assert rule.plan_code == "U-28"
    assert rule.attributes["src_objectid"] == 42
    assert rule.source_ref and rule.source_ref.endswith("MapServer/190?objectid=42")


def test_unknown_terms_are_collected_not_dropped(tmp_path: Path) -> None:
    prov = ManizalesZoning(client=_offline_client(tmp_path))
    spec = prov.layer_spec("mzl.u.zoning")
    feat = {"geometry": POLY, "properties": {"OBJECTID_12": 1, "LAYER": "AA NUEVA"}}
    rule = prov.to_rule(spec, feat, NOW)
    assert rule.canonical_class is None
    assert rule.local_class == "AA NUEVA"
    assert prov.vocab.unknown["activity_area"] == {"AA NUEVA"}


def test_fixed_class_layer(tmp_path: Path) -> None:
    prov = ManizalesZoning(client=_offline_client(tmp_path))
    spec = prov.layer_spec("mzl.u.hydraulic_protection")
    rule = prov.to_rule(spec, {"geometry": POLY, "properties": {"OBJECTID_12": 7}}, NOW)
    assert rule.canonical_class == "hydraulic_protection_zone"
    assert rule.legal_act and "1767" in rule.legal_act


def test_parcel_join_keeps_only_non_personal_fields() -> None:
    feat = {
        "geometry": {"type": "MultiPolygon", "coordinates": [POLY["coordinates"]]},
        "properties": {
            "OBJECTID": 36974,
            "npn": "170010101000004300001000000000",
            "id_ph2": "0101000004300001",
            "local_id": "17001010104300001000",
            "area_geo": 13003.2,
        },
    }
    attrs = {
        "0101000004300001": {
            "Ficha_Nuev": "0101000004300001000000000",
            "nro_ficha": 1984772,
            "area_lote_privada": 13474.0,
            "AREA_CONS": 0.0,
            "destino_economico": 13.0,
            "VIGENCIA": 2026.0,
        }
    }
    p = ManizalesParcels.to_parcel(feat, attrs, NOW, "https://x.test/MapServer/1")
    assert p.npn == "170010101000004300001000000000"
    assert p.identifiers["cadastral_code"] == "17001010104300001000"
    assert p.identifiers["nro_ficha"] == "1984772"
    assert p.area_reported_m2 == 13003.2
    assert p.attributes["area_lote_privada_m2"] == 13474.0
    dumped = p.model_dump_json().lower()
    for word in ("nombre", "apellido", "documento", "razon_social"):
        assert word not in dumped
