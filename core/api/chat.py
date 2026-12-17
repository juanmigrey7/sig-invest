"""AI chat about a project evaluation, with drawings on the project map.

The owner asks a question on the evaluator page; the answer comes from the configured
``core.chat.provider`` (local Claude Code or the inbox/ assisted mode, never a paid API).
The model sees the whole dossier context, the current inputs and the model result. What it
returns is checked: drawings are recipes computed here (``core.chat.visuals``) and what-if
scenarios are run through the real project model, so numbers and areas on screen come from
the engine, not from the model's arithmetic. Nothing in the dossier is changed by the chat;
each conversation is kept in ``data/dossiers/<slug>/_chat/``.
"""

from __future__ import annotations

import json
import logging
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, ValidationError
from shapely.geometry import shape

from core.api import dossiers
from core.api.geo import market_info
from core.chat import visuals as vis
from core.chat.context import build_prompt
from core.chat.provider import (
    ClaudeCodeCLI,
    InboxProvider,
    LLMRequest,
    ProviderError,
    find_claude_bin,
    get_provider,
)
from core.chat.schema import ANSWER_SCHEMA, Answer
from core.config import get_settings
from core.dossier.model import ProjectInputs, evaluate, sensitivity
from core.dossier.store import CHAT, DossierError

logger = logging.getLogger(__name__)
router = APIRouter(tags=["chat"])
INBOX = Path(__file__).resolve().parents[2] / "inbox"
SYSTEM = (Path(__file__).resolve().parents[1] / "chat" / "SYSTEM.md").read_text(encoding="utf-8")
WHAT_IF_FIELDS = set(ProjectInputs.__dataclass_fields__) - {"ic_mode"}
MAX_TURNS_KEPT = 200


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _provider() -> Any:
    s = get_settings()
    return get_provider(s.chat_provider, INBOX, s.chat_claude_bin, s.chat_model, s.chat_timeout_s)


# ---------------------------------------------------------------------------- conversation file


def _conv_path(slug: str) -> Path:
    try:
        return dossiers.STORE.folder(slug) / CHAT / "conversation.json"
    except DossierError as exc:
        raise HTTPException(400, str(exc)) from exc


def _load(slug: str) -> list[dict[str, Any]]:
    p = _conv_path(slug)
    if not p.is_file():
        return []
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise HTTPException(500, f"conversación ilegible ({p}): {exc}") from exc


def _save(slug: str, turns: list[dict[str, Any]]) -> None:
    p = _conv_path(slug)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(turns[-MAX_TURNS_KEPT:], ensure_ascii=False, indent=1), "utf-8")
    tmp.replace(p)


# ---------------------------------------------------------------------------- map layers


def _fc_loader(geom: dict[str, Any] | None, props: dict[str, Any]) -> vis.Loader:
    return lambda: [{"type": "Feature", "geometry": geom, "properties": props}] if geom else []


def _file_loader(path: Path) -> vis.Loader:
    return lambda: json.loads(path.read_text(encoding="utf-8")).get("features", [])


def layers_for(slug: str, d: dict[str, Any]) -> vis.Layers:
    """Layers a drawing recipe may reference: map areas and the layers derived from plans."""
    loaders: dict[str, vis.Loader] = {}
    desc: dict[str, str] = {}
    for n, s in enumerate(d.get("sites") or []):
        pre = "" if n == 0 else f"area{n + 1}."
        name = s.get("name") or s["id"][:8]
        for key, geom, text in (
            ("lot", s.get("geometry"), "boundary of the map area"),
            ("free", s.get("free"), "land free of planning restrictions (risk, protection)"),
            ("restricted", s.get("restricted"), "restricted land (risk / protection / setbacks)"),
        ):
            if geom:
                loaders[pre + key] = _fc_loader(geom, {"name": name})
                desc[pre + key] = f"{text} - {name}"
    for lyr in d.get("layers") or []:
        ref = f"plan:{lyr['source']}:{lyr['layer']}"
        try:
            loaders[ref] = _file_loader(dossiers.STORE.safe_path(slug, lyr["path"]))
        except DossierError:
            continue
        desc[ref] = {
            "slope_classes": "slope classes from the topographic plan (from_pct..to_pct, %)",
            "contours_5m": "5 m contour lines from the plan (z = elevation m)",
            "boundaries": "closed shapes drawn in the plan (i, layer, area_m2)",
        }.get(lyr["layer"], "layer derived from a plan")
    return vis.Layers(loaders, desc)


def _anchor(d: dict[str, Any]) -> tuple[float, float]:
    for s in d.get("sites") or []:
        try:
            c = shape(s["geometry"]).centroid
            return (c.x, c.y)
        except Exception:  # noqa: S112 - fall back to the market centre
            continue
    return tuple(getattr(market_info(d["market"]), "center", (0.0, 0.0)))  # type: ignore[return-value]


# ---------------------------------------------------------------------------- what-if


def _headline(res: dict[str, Any]) -> dict[str, Any]:
    return {
        "land_value": res["land"]["value"],
        "per_gross_m2": res["land"]["per_gross_m2"],
        "pv_today": res["land"]["pv_today"],
        "pv_per_gross_m2": res["land"]["pv_per_gross_m2"],
        "units": res["areas"]["units"],
        "sales": res["money"]["sales"],
        "negative": res["land"]["negative"],
    }


def run_what_if(base: dict[str, Any] | None, items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Run each what-if through the real model on top of the current inputs."""
    out = []
    for it in items[:8]:
        changes = {k: v for k, v in (it.get("changes") or {}).items() if k in WHAT_IF_FIELDS}
        row: dict[str, Any] = {"label": it.get("label"), "changes": changes}
        if not base:
            row["error"] = "sin variables actuales del evaluador"
        else:
            try:
                p = ProjectInputs.from_dict({**base, **changes})
                errs = p.validate()
                if errs:
                    row["error"] = " ".join(errs)
                else:
                    row["result"] = _headline(evaluate(p))
            except (ValueError, TypeError) as exc:
                row["error"] = str(exc)
        out.append(row)
    return out


# ---------------------------------------------------------------------------- turns


def _finish(turn: dict[str, Any], data: dict[str, Any], slug: str, d: dict[str, Any]) -> None:
    """Validate a model answer and compute its drawings and what-ifs into the turn."""
    try:
        ans = Answer.model_validate(data)
    except ValidationError as exc:
        turn.update(status="error", error=f"respuesta de Claude incompleta: {exc.errors()[:2]}")
        return
    info = market_info(d["market"])
    turn["answer"] = ans.model_dump(exclude={"visuals", "what_if"})
    turn["visuals"] = vis.render(
        ans.visuals, layers_for(slug, d), getattr(info, "metric_crs", None), _anchor(d)
    )
    turn["what_if"] = run_what_if((turn.get("context") or {}).get("inputs"), ans.what_if)
    turn["status"] = "done"
    turn["answered_at"] = _now()


def _poll_pending(slug: str, turns: list[dict[str, Any]]) -> bool:
    """Pick up answers written by the assisted mode. True if something changed."""
    pending = [t for t in turns if t.get("status") == "pending"]
    if not pending:
        return False
    inbox = InboxProvider(INBOX)
    d: dict[str, Any] | None = None
    changed = False
    for t in pending:
        try:
            data = inbox.poll(t["task_id"])
        except ProviderError as exc:
            t.update(status="error", error=str(exc))
            changed = True
            continue
        if data is None:
            continue
        d = d or dossiers.get_dossier(slug)
        _finish(t, data, slug, d)
        changed = True
    return changed


class AskIn(BaseModel):
    question: str = Field(..., min_length=1, max_length=4000)
    inputs: dict[str, Any] | None = None
    land_key: str | None = Field(None, max_length=60)


@router.get("/chat/status")
def chat_status() -> dict[str, Any]:
    """Which provider answers the chat on this machine."""
    s = get_settings()
    p = _provider()
    out: dict[str, Any] = {"setting": s.chat_provider, "provider": getattr(p, "name", "off")}
    if isinstance(p, ClaudeCodeCLI):
        out.update(binary=p.binary, available=p.available(), model=s.chat_model or "default")
    elif isinstance(p, InboxProvider):
        out.update(available=True, claude_found=bool(find_claude_bin(s.chat_claude_bin)))
    else:
        out["available"] = False
    return out


@router.get("/dossiers/{slug}/chat")
def get_chat(slug: str) -> dict[str, Any]:
    """The conversation of a project (pending assisted-mode answers are picked up here)."""
    turns = _load(slug)
    if _poll_pending(slug, turns):
        _save(slug, turns)
    return {"turns": turns}


@router.post("/dossiers/{slug}/chat")
def ask(slug: str, body: AskIn) -> dict[str, Any]:
    """Ask a question about the project. Blocks until the local model answers."""
    provider = _provider()
    if provider is None:
        raise HTTPException(400, "El chat está apagado (SIG_CHAT_PROVIDER=off).")
    d = dossiers.get_dossier(slug)
    current: dict[str, Any] | None = None
    if body.inputs:
        try:
            p = ProjectInputs.from_dict(body.inputs)
            res = evaluate(p)
            res["sensitivity"] = sensitivity(p, "ic", "cost_m2")
            land = next((o for o in d.get("land") or [] if o.get("key") == body.land_key), None)
            current = {"land_scope": land, "inputs": res.pop("inputs"), "result": res}
        except (ValueError, TypeError, KeyError) as exc:
            logger.warning("chat: current inputs ignored: %s", exc)
    report_text = None
    if d.get("report"):
        try:
            rp = dossiers.STORE.safe_path(slug, d["report"])
            report_text = rp.read_text(encoding="utf-8", errors="replace") if rp.is_file() else None
        except DossierError:
            pass
    turns = _load(slug)
    layers = layers_for(slug, d)
    prompt = build_prompt(
        d,
        question=body.question,
        current=current,
        report_text=report_text,
        layer_catalog=layers.catalog(),
        history=turns,
        now=_now(),
    )
    turn: dict[str, Any] = {
        "id": uuid.uuid4().hex[:12],
        "asked_at": _now(),
        "question": body.question,
        "context": {
            "land_key": body.land_key,
            "inputs": (current or {}).get("inputs"),
            "report": d.get("report"),
            "prompt_chars": len(prompt),
        },
        "provider": provider.name,
    }
    req = LLMRequest(
        system=SYSTEM,
        prompt=prompt,
        schema=ANSWER_SCHEMA,
        task_id=f"{slug}_{turn['id']}",
        meta={"dossier": slug, "question": body.question},
    )
    try:
        res = provider.ask(req)
    except ProviderError as exc:
        turn.update(status="error", error=str(exc))
    else:
        turn.update(method=res.method, model=res.model, duration_s=res.duration_s)
        if res.status == "pending":
            turn.update(status="pending", task_id=req.task_id, note=res.note)
        else:
            _finish(turn, res.data or {}, slug, d)
    turns.append(turn)
    _save(slug, turns)
    logger.info("chat %s turn %s: %s (%s)", slug, turn["id"], turn["status"], provider.name)
    return turn


@router.delete("/dossiers/{slug}/chat")
def new_conversation(slug: str) -> dict[str, Any]:
    """Start a new conversation; the previous one is archived, not deleted."""
    p = _conv_path(slug)
    if not p.is_file():
        return {"archived": None}
    dest = p.parent / f"conversation_{datetime.now(UTC).strftime('%Y%m%dT%H%M%S')}.json"
    p.replace(dest)
    return {"archived": dest.name}
