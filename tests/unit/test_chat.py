"""Project chat: drawing recipes, answer parsing, providers and the API round trip."""

from __future__ import annotations

import json
import os
import stat
import sys
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from core.chat import visuals as vis
from core.chat.provider import (
    ClaudeCodeCLI,
    InboxProvider,
    LLMRequest,
    LLMResult,
    ProviderError,
    parse_json_answer,
)
from core.chat.schema import ANSWER_SCHEMA, Answer
from core.dossier.store import DossierStore

# A 100 m x 100 m square in Manizales (EPSG:9377 is metric there), split in two slope classes.
LON0, LAT0 = -75.5138, 5.0689
D = 100 / 111_320  # ~100 m in degrees near the equator


def _sq(x0: float, y0: float, w: float, h: float) -> dict[str, Any]:
    return {
        "type": "Polygon",
        "coordinates": [[[x0, y0], [x0 + w, y0], [x0 + w, y0 + h], [x0, y0 + h], [x0, y0]]],
    }


SLOPES = {
    "type": "FeatureCollection",
    "features": [
        {
            "type": "Feature",
            "properties": {"from_pct": 0, "to_pct": 30},
            "geometry": _sq(LON0, LAT0, D / 2, D),
        },
        {
            "type": "Feature",
            "properties": {"from_pct": 30, "to_pct": 100},
            "geometry": _sq(LON0 + D / 2, LAT0, D / 2, D),
        },
    ],
}


def _layers() -> vis.Layers:
    lot = _sq(LON0, LAT0, D, D)
    return vis.Layers(
        {
            "lot": lambda: [{"type": "Feature", "geometry": lot, "properties": {}}],
            "plan:x:slope_classes": lambda: SLOPES["features"],
        },
        {"lot": "lot"},
    )


def _render(shape: dict[str, Any], **kw: Any) -> dict[str, Any]:
    return vis.render([{"title": "t", "shape": shape, **kw}], _layers(), "EPSG:9377", (LON0, LAT0))[
        0
    ]


def test_ref_and_where_filter() -> None:
    lot = _render({"ref": "lot"})
    assert lot["area_m2"] == pytest.approx(10_000, rel=0.02)
    gentle = _render({"ref": "plan:x:slope_classes", "where": {"to_pct": {"lte": 30}}})
    assert gentle["area_m2"] == pytest.approx(5_000, rel=0.02)


def test_setback_difference_grid_and_rect() -> None:
    setback = _render({"op": "buffer", "of": {"ref": "lot"}, "m": -10})
    assert setback["area_m2"] == pytest.approx(80 * 80, rel=0.03)
    ring = _render(
        {
            "op": "difference",
            "shapes": [{"ref": "lot"}, {"op": "buffer", "of": {"ref": "lot"}, "m": -10}],
        }
    )
    assert ring["area_m2"] == pytest.approx(10_000 - 6_400, rel=0.05)
    grid = _render(
        {"op": "grid", "within": {"ref": "lot"}, "cell_m": 25, "min_share": 0.9}, explode=True
    )
    assert 12 <= len(grid["geojson"]["features"]) <= 16
    assert all("area_m2" in f["properties"] for f in grid["geojson"]["features"])
    rect = _render(
        {
            "op": "rect",
            "center": [LON0 + D / 2, LAT0 + D / 2],
            "width_m": 20,
            "depth_m": 10,
            "angle_deg": 30,
        }
    )
    assert rect["area_m2"] == pytest.approx(200, rel=0.01)


def test_bad_recipes_are_reported_not_raised() -> None:
    assert "desconocida" in _render({"ref": "nope"})["error"]
    assert "desconocida" in _render({"op": "explode"})["error"]
    assert "celdas" in _render({"op": "grid", "within": {"ref": "lot"}, "cell_m": 2})["error"]
    out = _render({"ref": "lot"}, style={"color": "red;}", "fill_opacity": 9})
    assert out["style"]["color"].startswith("#") and out["style"]["fill_opacity"] == 0.8


def test_catalog_lists_property_values() -> None:
    cat = {c["ref"]: c for c in _layers().catalog()}
    assert cat["plan:x:slope_classes"]["features"] == 2
    assert cat["plan:x:slope_classes"]["properties"]["from_pct"] == ["0", "30"]


def test_parse_answer_and_lenient_schema() -> None:
    assert parse_json_answer('Aquí va:\n```json\n{"answer": "hola"}\n```') == {"answer": "hola"}
    with pytest.raises(ProviderError):
        parse_json_answer("sin json")
    a = Answer.model_validate(
        {
            "answer": "x",
            "reasoning": ["a"],
            "confidence": "segura",
            "visuals": [{"title": "v", "shape": '{"ref": "lot"}'}],
            "what_if": [{"label": "IC 3", "changes": [{"field": "ic", "value": 3}]}],
        }
    )
    assert a.visuals[0]["shape"] == {"ref": "lot"}
    assert a.what_if[0]["changes"] == {"ic": 3}
    assert a.confidence == "media"
    assert ANSWER_SCHEMA["required"] == ["answer", "reasoning", "confidence"]


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX fake executable")
def test_cli_provider_strips_api_keys(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The CLI gets no API key (owner's subscription only) and its envelope is parsed."""
    fake = tmp_path / "claude"
    fake.write_text(
        f"#!{sys.executable}\n"
        "import json, os, sys\n"
        "prompt = sys.stdin.read()\n"
        "ans = {'answer': 'key=' + str('ANTHROPIC_API_KEY' in os.environ), 'reasoning': [],\n"
        "       'confidence': 'alta', 'n_args': len(sys.argv)}\n"
        "print(json.dumps({'type': 'result', 'is_error': False, 'duration_ms': 1500,\n"
        "  'structured_output': ans, 'modelUsage': {'claude-opus-x': {}}}))\n",
        encoding="utf-8",
    )
    fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-should-not-pass")
    res = ClaudeCodeCLI(str(fake)).ask(LLMRequest("sys", "hola", ANSWER_SCHEMA))
    assert res.status == "done" and res.data["answer"] == "key=False"
    assert res.model == "claude-opus-x" and res.duration_s == 1.5
    assert os.environ["ANTHROPIC_API_KEY"] == "sk-should-not-pass"  # caller env untouched


def test_find_claude_bin_skips_stale_configured_path(tmp_path: Path) -> None:
    from core.chat.provider import _newest, find_claude_bin

    old, new = tmp_path / "2.1.1" / "claude.exe", tmp_path / "2.1.2" / "claude.exe"
    for p, t in ((old, 1_000), (new, 2_000)):
        p.parent.mkdir()
        p.write_text("")
        os.utime(p, (t, t))
    assert _newest(f"{tmp_path}/*/claude.exe") == [new, old]
    # a configured path that disappeared (app update) falls back to the normal search
    assert find_claude_bin(str(tmp_path / "gone" / "claude.exe")) != str(
        tmp_path / "gone" / "claude.exe"
    )


def test_cli_provider_reports_auth_errors(tmp_path: Path) -> None:
    cli = ClaudeCodeCLI("claude")
    env = json.dumps({"is_error": True, "result": "Not logged in"})
    with pytest.raises(ProviderError, match=r"claude_login\.cmd"):
        cli._parse(env, "", 1)
    other = json.dumps({"is_error": True, "result": "Rate limited"})
    with pytest.raises(ProviderError, match="Rate limited"):
        cli._parse(other, "", 1)
    with pytest.raises(ProviderError, match="código 2"):
        cli._parse("boom", "", 2)


# ---------------------------------------------------------------------------- API


class FakeProvider:
    name = "fake"

    def __init__(self) -> None:
        self.prompts: list[str] = []

    def available(self) -> bool:
        return True

    def ask(self, req: LLMRequest) -> LLMResult:
        self.prompts.append(req.prompt)
        return LLMResult(
            status="done",
            method="fake",
            data={
                "answer": "La zona suave mide lo que se ve en el mapa.",
                "reasoning": ["Filtré la capa de pendientes del plano"],
                "confidence": "alta",
                "visuals": [
                    {
                        "title": "Suave",
                        "shape": json.dumps(
                            {
                                "ref": "plan:plano.dxf:slope_classes",
                                "where": {"to_pct": {"lte": 30}},
                            }
                        ),
                    }
                ],
                "what_if": [
                    {
                        "label": "IC 3",
                        "changes": [{"field": "ic", "value": 3}, {"field": "rm -rf", "value": 1}],
                    }
                ],
                "charts": [
                    {
                        "title": "c",
                        "type": "bar",
                        "labels": ["a"],
                        "series": [{"name": "s", "values": [1]}],
                    }
                ],
            },
        )


@pytest.fixture
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[TestClient, str, Path]:
    from core.api import chat, dossiers
    from core.api.app import create_app

    store = DossierStore(tmp_path / "dossiers")
    monkeypatch.setattr(dossiers, "STORE", store)
    monkeypatch.setattr(chat, "INBOX", tmp_path / "inbox")
    c = TestClient(create_app())
    slug = c.post("/dossiers", json={"name": "Lote chat"}).json()["slug"]
    der = store.folder(slug) / "_derived" / "plano.dxf"
    der.mkdir(parents=True)
    (der / "slope_classes.geojson").write_text(json.dumps(SLOPES), encoding="utf-8")
    land = {"key": "a", "label": "Lote", "gross_m2": 10000, "free_m2": 4000}
    c.patch(f"/dossiers/{slug}", json={"land_options": [land]})
    return c, slug, tmp_path


def test_api_chat_round_trip(
    client: tuple[TestClient, str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    from core.api import chat

    c, slug, _ = client
    fake = FakeProvider()
    monkeypatch.setattr(chat, "_provider", lambda: fake)
    d = c.get(f"/dossiers/{slug}").json()
    r = c.post(
        f"/dossiers/{slug}/chat",
        json={
            "question": "¿Cuánta área suave hay?",
            "inputs": d["presets"]["base"],
            "land_key": "a",
        },
    )
    assert r.status_code == 200, r.text
    t = r.json()
    assert t["status"] == "done"
    assert t["visuals"][0]["area_m2"] == pytest.approx(5_000, rel=0.02)
    wi = t["what_if"][0]
    assert wi["changes"] == {"ic": 3} and wi["result"]["land_value"] >= 0
    assert "plan:plano.dxf:slope_classes" in fake.prompts[0]
    assert "¿Cuánta área suave hay?" in fake.prompts[0]
    # the conversation is kept, fed back as history, and hidden from the documents list
    c.post(f"/dossiers/{slug}/chat", json={"question": "¿Y la otra mitad?"})
    assert "¿Cuánta área suave hay?" in fake.prompts[1]
    assert len(c.get(f"/dossiers/{slug}/chat").json()["turns"]) == 2
    assert not any(
        f["path"].startswith("_chat") for f in c.get(f"/dossiers/{slug}").json()["files"]
    )
    assert c.delete(f"/dossiers/{slug}/chat").json()["archived"].startswith("conversation_")
    assert c.get(f"/dossiers/{slug}/chat").json()["turns"] == []


def test_api_chat_inbox_mode(
    client: tuple[TestClient, str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    from core.api import chat

    c, slug, tmp = client
    monkeypatch.setattr(chat, "_provider", lambda: InboxProvider(tmp / "inbox"))
    t = c.post(f"/dossiers/{slug}/chat", json={"question": "hola"}).json()
    assert t["status"] == "pending"
    task = json.loads((tmp / "inbox" / f"chat_{t['task_id']}.json").read_text(encoding="utf-8"))
    assert task["output_schema"] == ANSWER_SCHEMA and "hola" in task["prompt"]
    assert c.get(f"/dossiers/{slug}/chat").json()["turns"][0]["status"] == "pending"
    done = tmp / "inbox" / "done"
    done.mkdir()
    (done / f"chat_{t['task_id']}.json").write_text(
        json.dumps({"answer": "listo", "reasoning": [], "confidence": "baja"}), encoding="utf-8"
    )
    turn = c.get(f"/dossiers/{slug}/chat").json()["turns"][0]
    assert turn["status"] == "done" and turn["answer"]["answer"] == "listo"


def test_chat_status_endpoint(client: tuple[TestClient, str, Path]) -> None:
    c, _, _ = client
    s = c.get("/chat/status").json()
    assert s["setting"] == "auto" and s["provider"] in ("claude_cli", "inbox")


def test_grid_auto_angle_follows_a_rotated_lot() -> None:
    rot = vis.Builder(_layers(), "EPSG:9377", (LON0, LAT0)).build(
        {"op": "rect", "center": [LON0, LAT0], "width_m": 100, "depth_m": 25, "angle_deg": 35}
    )
    ang = vis._main_axis_deg(rot) % 180
    assert abs(ang - 145) < 1  # rect angles turn clockwise (compass-like)
