"""Everything the chat model may use about one project, as compact JSON."""

from __future__ import annotations

import json
from typing import Any

import shapely
from shapely.geometry import mapping, shape

MAX_REPORT_CHARS = 24_000
MAX_STR = 2_000
HISTORY_TURNS = 6


def _clip(v: Any, depth: int = 0) -> Any:
    """Shorten long strings and lists so one odd field cannot flood the prompt."""
    if isinstance(v, str):
        return v if len(v) <= MAX_STR else v[:MAX_STR] + "…"
    if isinstance(v, list):
        return [_clip(x, depth + 1) for x in v[:60]]
    if isinstance(v, dict):
        return {k: _clip(x, depth + 1) for k, x in v.items()} if depth < 8 else "…"
    return v


def simple_geometry(g: dict[str, Any] | None, tol_deg: float = 1e-5) -> dict[str, Any] | None:
    """A GeoJSON geometry simplified to ~1 m with 6-decimal coordinates (for the prompt)."""
    if not g:
        return None
    try:
        s = shape(g).simplify(tol_deg, preserve_topology=True)
        return mapping(shapely.set_precision(s, 1e-6))
    except Exception:  # an odd geometry must not break the chat
        return None


def history_block(turns: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The last turns, answers only (no drawings), oldest first."""
    out = []
    for t in turns[-HISTORY_TURNS:]:
        a = t.get("answer") or {}
        if t.get("status") != "done":
            continue
        out.append(
            {
                "question": t.get("question"),
                "answer": (a.get("answer") or "")[:3000],
                "drawn": [v.get("title") for v in t.get("visuals") or []],
                "what_if": [
                    {
                        "label": w.get("label"),
                        "changes": w.get("changes"),
                        "result": w.get("result"),
                    }
                    for w in t.get("what_if") or []
                ],
            }
        )
    return out


def build_prompt(
    dossier: dict[str, Any],
    *,
    question: str,
    current: dict[str, Any] | None,
    report_text: str | None,
    layer_catalog: list[dict[str, Any]],
    history: list[dict[str, Any]],
    now: str,
) -> str:
    """The user message: question first, then the project context as JSON."""
    d = dossier
    sites = [
        {
            "n": n,
            "name": s.get("name"),
            "site_m2": s.get("site_m2"),
            "free_m2": s.get("free_m2"),
            "restricted_m2": s.get("restricted_m2"),
            "analysed_at": s.get("analysed_at"),
            "summary": s.get("summary"),
            "boundary": simple_geometry(s.get("geometry")),
        }
        for n, s in enumerate(d.get("sites") or [])
    ]
    plans = [
        {k: v for k, v in p.items() if k not in ("labels", "layers", "crs_tried")}
        for p in d.get("plans") or []
    ]
    ctx = {
        "today": now,
        "project": {
            k: d.get(k)
            for k in (
                "name",
                "market",
                "currency",
                "location",
                "summary",
                "facts",
                "questions",
                "land_options",
                "file_notes",
            )
        },
        "files": [
            {"path": f.get("path"), "kind": f.get("kind"), "note": f.get("note")}
            for f in (d.get("files") or [])[:80]
        ],
        "land_scopes": d.get("land"),
        "map_areas": sites,
        "plans": plans,
        "saved_scenarios": {
            k: {
                "note": v.get("note"),
                "land_key": v.get("land_key"),
                "result": v.get("result"),
                "inputs": v.get("inputs"),
            }
            for k, v in (d.get("scenarios") or {}).items()
        },
        "current": current,
        "layer_catalog": layer_catalog,
        "previous_turns": history_block(history),
    }
    report = (report_text or "")[:MAX_REPORT_CHARS]
    parts = [
        f"## Pregunta del propietario\n\n{question}\n",
        "## Contexto del proyecto (JSON)\n\n```json\n"
        + json.dumps(_clip(ctx), ensure_ascii=False, default=str)
        + "\n```\n",
    ]
    if report:
        parts.append(f"## Informe principal del proyecto ({d.get('report')})\n\n{report}\n")
    return "\n".join(parts)
