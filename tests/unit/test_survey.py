"""Survey drawing -> DEM -> slope statistics (core.site.survey)."""

from __future__ import annotations

import numpy as np
import pytest
from shapely.geometry import Polygon, box

sv = pytest.importorskip("core.site.survey")
ezdxf = pytest.importorskip("ezdxf")

CRS = "EPSG:6256"
X0, Y0 = 1_177_000.0, 1_049_500.0


def _plane_points(slope_pct: float, n: int = 41, size: float = 80.0) -> np.ndarray:
    """Points of a plane rising to the north with the given slope."""
    xs, ys = np.meshgrid(np.linspace(0, size, n), np.linspace(0, size, n))
    z = 2100 + ys * slope_pct / 100
    return np.column_stack([X0 + xs.ravel(), Y0 + ys.ravel(), z.ravel()])


def test_plane_slope_is_recovered() -> None:
    dem = sv.build_dem(_plane_points(40.0), CRS, cell=1.0)
    lot = box(X0 + 10, Y0 + 10, X0 + 70, Y0 + 70)
    st = sv.slope_stats(dem, lot, [0, 30, 50])
    assert st["slope_median_pct"] == pytest.approx(40.0, abs=0.5)
    mid = next(c for c in st["classes"] if c["from_pct"] == 30)
    assert mid["share_pct"] > 99
    assert st["relief_m"] == pytest.approx(60 * 0.4, abs=1.5)
    assert sv.area_below(dem, lot, 50) == pytest.approx(lot.area, rel=0.03)
    assert sv.area_below(dem, lot, 30) == 0


def test_cells_far_from_points_are_empty() -> None:
    pts = _plane_points(10.0)
    pts = pts[(pts[:, 0] < X0 + 30) | (pts[:, 0] > X0 + 60)]  # a 30 m gap without data
    dem = sv.build_dem(pts, CRS, cell=1.0, max_gap=5.0)
    st = sv.slope_stats(dem, box(X0 + 35, Y0 + 10, X0 + 55, Y0 + 70))
    assert st["coverage_pct"] < 5


def test_read_dxf_tin_contours_boundary_and_obj(tmp_path) -> None:
    doc = ezdxf.new()
    msp = doc.modelspace()
    pts = _plane_points(25.0, n=11, size=50.0)
    grid = pts.reshape(11, 11, 3)
    for i in range(10):
        for j in range(10):
            a, b, c = grid[i, j], grid[i, j + 1], grid[i + 1, j]
            msp.add_line(tuple(a), tuple(b), dxfattribs={"layer": "SRF-VIEW"})
            msp.add_line(tuple(a), tuple(c), dxfattribs={"layer": "SRF-VIEW"})
    msp.add_lwpolyline(
        [(X0, Y0 + 20), (X0 + 50, Y0 + 20)], dxfattribs={"layer": "CURVA 2018", "elevation": 2105.0}
    )
    lot = [(X0 + 5, Y0 + 5), (X0 + 45, Y0 + 5), (X0 + 45, Y0 + 45), (X0 + 5, Y0 + 45)]
    h = msp.add_hatch(dxfattribs={"layer": "LOTE"})
    h.paths.add_polyline_path(lot, is_closed=True)
    msp.add_text("AREA : 1600 M2", dxfattribs={"layer": "TEXTO1", "insert": (X0 + 20, Y0 + 20)})
    path = tmp_path / "s.dxf"
    doc.saveas(path)

    d = sv.read_dxf(path, CRS)
    assert d.point_source == "tin"
    assert len(d.contours) == 1 and d.contours[0][0] == 2105.0
    hatch = next(b for b in d.boundaries if b.layer == "LOTE")
    assert hatch.area == pytest.approx(1600, rel=1e-6)
    assert any("AREA" in lab["text"] for lab in d.labels)

    dem = sv.build_dem(d.points, CRS, 1.0)
    st = sv.slope_stats(dem, hatch.polygon)
    assert st["slope_median_pct"] == pytest.approx(25.0, abs=0.5)

    info = sv.write_obj(dem, tmp_path / "t.obj", clip=Polygon(lot))
    text = (tmp_path / "t.obj").read_text()
    assert info["faces"] > 1000 and text.count("\nf ") == info["faces"]
    sv.write_obj_outline(Polygon(lot), dem, tmp_path / "o.obj", info["origin"], "lot")
    assert (tmp_path / "o.obj").read_text().startswith("o lot")

    gj = sv.feature_collection([(hatch.polygon, {"k": 1})], CRS)
    lon, lat = gj["features"][0]["geometry"]["coordinates"][0][0]
    assert -75.6 < lon < -75.4 and 5.0 < lat < 5.1
