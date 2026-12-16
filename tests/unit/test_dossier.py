"""Project evaluator model, dossier store and the dossier API (no database needed)."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from core.dossier import cad
from core.dossier.model import ProjectInputs, evaluate, inputs_from_config, sensitivity
from core.dossier.store import DossierError, DossierStore, slugify
from core.site.valuation import load_valuation_config

MZL = Path(__file__).resolve().parents[2] / "adapters" / "co_manizales"


def test_model_reproduces_manual_validation_lot() -> None:
    """S1 base of the manual model (lotes/alto-del-perro): 7.08 bn nominal, 3.77 bn today."""
    cfg = load_valuation_config(MZL / "valuation.yaml")
    p = inputs_from_config(cfg, "base", gross_m2=13003, free_m2=4915)
    r = evaluate(p)
    assert r["land"]["value"] == pytest.approx(7.08e9, rel=0.005)
    assert r["land"]["pv_today"] == pytest.approx(3.77e9, rel=0.005)
    assert r["land"]["per_gross_m2"] == pytest.approx(544_000, rel=0.005)
    assert r["areas"]["units"] == pytest.approx(78.6, abs=0.1)
    m = r["money"]
    parts = m["direct_cost"] + m["site_works"] + m["indirect"] + m["finance"]
    assert abs(m["sales"] - parts - m["developer_profit"] - m["land_uncapped"]) <= 3


def test_floors_mode_cap_and_negative() -> None:
    base = ProjectInputs(gross_m2=10000, free_m2=5000, cesion=0.2)
    fl = evaluate(
        ProjectInputs(
            gross_m2=10000, free_m2=5000, cesion=0.2, ic_mode="floors", occupancy=0.25, floors=10
        )
    )
    assert fl["areas"]["ic_effective"] == 2.5
    assert fl["areas"]["built_m2"] == evaluate(base)["areas"]["built_m2"]
    rich = evaluate(ProjectInputs(gross_m2=10000, free_m2=5000, cost_m2=1_000_000))
    assert rich["land"]["capped_by_alpha"] and rich["land"]["alpha_pct"] == 15.0
    poor = evaluate(ProjectInputs(gross_m2=10000, free_m2=5000, cost_m2=6_000_000))
    assert poor["land"]["value"] == 0 and poor["land"]["negative"]


def test_steep_share_usable_and_asking() -> None:
    flat = evaluate(ProjectInputs(gross_m2=10000, free_m2=5000))
    steep = evaluate(ProjectInputs(gross_m2=10000, free_m2=5000, steep_share=1.0, usable_share=0.5))
    assert steep["areas"]["useful_m2"] == flat["areas"]["useful_m2"] / 2
    assert steep["money"]["direct_cost_m2_effective"] == 3_795_000
    ask = evaluate(ProjectInputs(gross_m2=10000, free_m2=5000, asking_m2=500_000))
    assert ask["asking"]["total"] == 5_000_000_000
    assert ask["asking"]["alpha_pct"] > 0


def test_sensitivity_grid_and_validation() -> None:
    p = ProjectInputs(gross_m2=10000, free_m2=5000)
    g = sensitivity(p, "ic", "price_m2")
    assert len(g["rows"]) == 5 and len(g["cols"]) == 5
    vals = [row["cells"][2] for row in g["rows"]]
    assert vals == sorted(vals)  # more index, more land value
    assert ProjectInputs(gross_m2=10, free_m2=20).validate()
    with pytest.raises(ValueError):
        ProjectInputs.from_dict({"gross_m2": 1})


def test_store_files_uploads_and_paths(tmp_path: Path) -> None:
    st = DossierStore(tmp_path)
    assert slugify("Hacienda Guadalajara (Neira)") == "hacienda-guadalajara-neira"
    d = st.create("Lote Prueba", "co_manizales", "COP")
    assert st.get(d.slug).name == "Lote Prueba"
    # a file copied by hand is listed, derived outputs and metadata are not
    (tmp_path / d.slug / "planos").mkdir()
    (tmp_path / d.slug / "planos" / "topo.dwg").write_bytes(b"AC1015")
    (tmp_path / d.slug / "_derived" / "x").mkdir(parents=True)
    (tmp_path / d.slug / "_derived" / "x" / "a.geojson").write_text("{}")
    up = st.add_file(d.slug, "../../informe.md", b"# hola")
    assert up["path"] == "docs/informe.md"
    assert st.add_file(d.slug, "informe.md", b"x")["path"] == "docs/informe (2).md"
    kinds = {f["path"]: f["kind"] for f in st.files(d.slug)}
    assert kinds == {
        "docs/informe (2).md": "report",
        "docs/informe.md": "report",
        "planos/topo.dwg": "cad",
    }
    assert [x["layer"] for x in st.layers(d.slug)] == ["a"]
    with pytest.raises(DossierError):
        st.safe_path(d.slug, "../../etc/passwd")
    with pytest.raises(DossierError):
        st.folder("../x")
    # folder without metadata (files dropped by another process) still opens
    (tmp_path / "guadalajara").mkdir()
    assert st.get("guadalajara").name == "Guadalajara"
    assert [x.slug for x in st.list()] == ["guadalajara", "lote-prueba"]


def test_crs_detection() -> None:
    region = [-76.2, 4.6, -74.4, 5.9]
    cands = ["EPSG:6256", "EPSG:3116", "EPSG:9377"]
    ext_6256 = (1177200.0, 1049600.0)
    assert cad.detect_crs(ext_6256, cands, region)[0] == "EPSG:6256"
    ext_3116 = (844450.0, 1049550.0)
    assert cad.detect_crs(ext_3116, cands, region)[0] == "EPSG:3116"
    crs, tried = cad.detect_crs((50.0, 50.0), cands, region)
    assert crs is None and len(tried) == 3


def test_api_create_upload_evaluate(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from core.api import dossiers
    from core.api.app import create_app

    monkeypatch.setattr(dossiers, "STORE", DossierStore(tmp_path))
    c = TestClient(create_app())
    r = c.post("/dossiers", json={"name": "Lote API"})
    assert r.status_code == 200
    slug = r.json()["slug"]
    assert (
        c.post(f"/dossiers/{slug}/files", params={"filename": "nota.md"}, content=b"# Nota").json()[
            "path"
        ]
        == "docs/nota.md"
    )
    land = {"key": "a", "label": "Lote", "gross_m2": 10000, "free_m2": 4000}
    assert c.patch(f"/dossiers/{slug}", json={"land_options": [land]}).status_code == 200
    d = c.get(f"/dossiers/{slug}").json()
    assert d["land"][0]["free_m2"] == 4000 and set(d["presets"]) == {
        "conservador",
        "base",
        "optimista",
    }
    ev = c.post(f"/dossiers/{slug}/evaluate", json={"inputs": d["presets"]["base"]}).json()
    assert ev["land"]["value"] > 0 and ev["sensitivity"]["rows"]
    bad = c.post(f"/dossiers/{slug}/evaluate", json={"inputs": {"gross_m2": 1, "free_m2": 5}})
    assert bad.status_code == 400
    sc = c.post(
        f"/dossiers/{slug}/scenarios", json={"name": "Mi caso", "inputs": d["presets"]["base"]}
    )
    assert sc.json()["result"]["land_value"] == ev["land"]["value"]
    assert c.get(f"/dossiers/{slug}/files/docs/nota.md").text == "# Nota"
    assert c.get(f"/dossiers/{slug}/files/../../x").status_code in (400, 404)
    assert c.delete(f"/dossiers/{slug}/scenarios/Mi caso").json() == {"removed": True}


def test_restriction_exempt_classes_from_adapter_config():
    """Low/medium rural landslide classes do not count as restrictions (adapter config)."""
    from pathlib import Path

    from core.interpret.engine import load_config
    from core.site.analysis import SiteAnalyzer

    cfg = load_config(Path("adapters/co_manizales/interpretation.yaml"))
    exempt = SiteAnalyzer(market="co_manizales", srid=9377, interpretation=cfg)._exempt_classes()
    assert "mzl.r.landslide_risk|BAJA" in exempt
    assert "mzl.r.landslide_risk|MEDIA" in exempt
    assert not any(e.endswith("|ALTA") for e in exempt)
    assert SiteAnalyzer(market="x", srid=9377)._exempt_classes() == []
