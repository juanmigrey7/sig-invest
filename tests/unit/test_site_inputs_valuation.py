"""Reading Google Earth files and the quick residual model (no database)."""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

import pytest

from core.site.inputs import SiteInputError, parse_geojson, parse_kml, parse_upload, to_kml
from core.site.valuation import load_valuation_config, value_site

MZL = Path(__file__).resolve().parents[2] / "adapters" / "co_manizales"

# Shape of a Google Earth Pro export: namespaces, a Folder, altitude in the coordinates.
GE_KML = b"""<?xml version="1.0" encoding="UTF-8"?>
<kml xmlns="http://www.opengis.net/kml/2.2" xmlns:gx="http://www.google.com/kml/ext/2.2">
<Document><name>Lotes.kml</name><Folder><name>Mis lugares</name>
 <Placemark><name>Lote Speletia</name><styleUrl>#m</styleUrl>
  <Polygon><tessellate>1</tessellate><outerBoundaryIs><LinearRing><coordinates>
   -75.4806,5.0432,0 -75.4790,5.0432,0 -75.4790,5.0420,0 -75.4806,5.0420,0 -75.4806,5.0432,0
  </coordinates></LinearRing></outerBoundaryIs></Polygon></Placemark>
 <Placemark><name>Ruta vecino</name><LineString><coordinates>
   -75.4810,5.0430,0 -75.4807,5.0430,0 -75.4807,5.0425,0
 </coordinates></LineString></Placemark>
 <Placemark><name>Pin</name><Point><coordinates>-75.48,5.04,0</coordinates></Point></Placemark>
</Folder></Document></kml>"""


def test_google_earth_kml_polygons_and_paths() -> None:
    areas = parse_kml(GE_KML)
    assert [a.name for a in areas] == ["Lote Speletia", "Ruta vecino"]
    lot = areas[0].geometry
    assert lot["type"] == "MultiPolygon"
    ring = lot["coordinates"][0][0]
    assert ring[0] == ring[-1] and len(ring) == 5 and ring[0] == [-75.4806, 5.0432]
    assert areas[1].notes and "ruta" in areas[1].notes[0].lower()
    assert len(areas[1].geometry["coordinates"][0][0]) == 4  # closed


def test_kmz_and_dispatch() -> None:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("doc.kml", GE_KML)
        zf.writestr("files/photo.jpg", b"\xff\xd8")
    assert len(parse_upload("Lotes.KMZ", buf.getvalue())) == 2
    with pytest.raises(SiteInputError):
        parse_upload("lote.shp", b"x")
    with pytest.raises(SiteInputError):
        parse_upload("lote.kmz", b"not a zip")


def test_kml_safety_and_empty() -> None:
    with pytest.raises(SiteInputError, match="DOCTYPE"):
        parse_kml(b'<?xml version="1.0"?><!DOCTYPE k [<!ENTITY x "y">]><kml>&x;</kml>')
    with pytest.raises(SiteInputError, match="polígonos"):
        parse_kml(
            b"<kml><Document><Placemark><Point><coordinates>1,2</coordinates>"
            b"</Point></Placemark></Document></kml>"
        )


def test_geojson_feature_collection_and_round_trip() -> None:
    fc = {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "properties": {"name": "A"},
                "geometry": {"type": "Polygon", "coordinates": [[[0, 0], [1, 0], [1, 1]]]},
            },
            {
                "type": "Feature",
                "properties": {},
                "geometry": {"type": "Point", "coordinates": [0, 0]},
            },
        ],
    }
    areas = parse_geojson(fc)
    assert len(areas) == 1 and areas[0].name == "A"
    kml = to_kml("Prueba & <ok>", [("A", areas[0].geometry, "40ff6f1f"), ("vacía", None, "x")])
    assert "Prueba &amp; &lt;ok&gt;" in kml
    back = parse_kml(kml.encode())
    assert back[0].geometry["coordinates"] == areas[0].geometry["coordinates"]
    with pytest.raises(SiteInputError):
        parse_geojson({"type": "Polygon", "coordinates": [[[0, 0], [1, 0]]]})
    with pytest.raises(SiteInputError):
        parse_geojson({"type": "Polygon", "coordinates": [[[0, 0], [200, 0], [1, 1]]]})


def test_residual_matches_manual_model_of_validation_lot() -> None:
    """Same inputs as lotes/alto-del-perro/modelo (S1, 2026-12-13): base 544 k/m2, PV 290 k."""
    cfg = load_valuation_config(MZL / "valuation.yaml")
    out = value_site(cfg, free_m2=4915, gross_m2=13003, apartment_prices_m2=[])
    assert out["price_basis"]["source"] == "assumption"
    base = out["scenarios"]["base"]
    assert base["built_m2"] == 9830 and base["sellable_m2"] == 7864
    assert round(base["land_per_gross_m2"] / 1000) == 544
    assert round(base["pv_per_gross_m2"] / 1000) == 290
    assert base["alpha_pct"] == 12.0
    assert out["scenarios"]["optimista"]["capped_by_alpha"] is True
    assert round(out["scenarios"]["conservador"]["land_per_gross_m2"] / 1000) == 20
    grid = out["sensitivity"]
    assert len(grid["rows"]) == 4 and len(grid["cost_columns"]) == 3
    assert grid["rows"][2]["values"][1] == base["land_per_gross_m2"]  # IC 2.5, cost 3.3 M


def test_prices_anchor_to_comparables() -> None:
    cfg = load_valuation_config(MZL / "valuation.yaml")
    few = value_site(cfg, 1000, 2000, [7e6] * (cfg.min_price_comparables - 1))
    assert few["price_basis"]["source"] == "assumption"
    many = value_site(cfg, 1000, 2000, [6e6, 7e6, 8e6, 9e6, 10e6])
    assert many["price_basis"]["source"] == "comparables"
    assert many["scenarios"]["base"]["inputs"]["price_m2"] == round(8e6 * 0.9)
    assert many["scenarios"]["conservador"]["inputs"]["price_m2"] == round(7e6 * 0.9)
