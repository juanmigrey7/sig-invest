"""Project dossiers and the interactive project evaluator.

A dossier is a folder per lot (see ``core.dossier.store``) with its documents (CAD plans,
PDFs, reports, photos), the areas analysed on the map that belong to it, the land options to
compare and saved scenarios. The evaluator runs ``core.dossier.model`` on any set of inputs.
"""

from __future__ import annotations

import json
import logging
from dataclasses import asdict
from pathlib import Path
from typing import Any

import yaml
from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from core.api.geo import default_market, market_info
from core.db.session import get_engine
from core.dossier import cad
from core.dossier.model import ProjectInputs, evaluate, presets, sensitivity
from core.dossier.store import (
    MAX_UPLOAD_BYTES,
    DossierError,
    DossierStore,
    Fact,
    LandOption,
    now,
)
from core.site import store as site_store
from core.site.inputs import SiteInputError
from core.site.valuation import load_valuation_config

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/dossiers", tags=["dossiers"])
STORE = DossierStore()


def _bad(exc: Exception) -> HTTPException:
    code = 404 if "not found" in str(exc) else 400
    return HTTPException(code, str(exc))


def _valuation(market: str) -> Any:
    path = getattr(market_info(market), "valuation_file", None)
    return load_valuation_config(Path(path)) if path and Path(path).is_file() else None


def _survey_cfg(market: str) -> dict[str, Any]:
    path = getattr(market_info(market), "survey_file", None)
    if not path or not Path(path).is_file():
        raise HTTPException(400, f"El mercado {market} no tiene configuración de planos")
    return yaml.safe_load(Path(path).read_text(encoding="utf-8"))


def _site_block(site_id: str) -> dict[str, Any] | None:
    """Boundary, free land and summary of a linked map area (None if missing/unreachable)."""
    try:
        with get_engine().connect() as conn:
            site = site_store.get_site(conn, site_id)
            rep = site_store.latest_analysis(conn, site_id) if site else None
    except (SiteInputError, Exception) as exc:  # DB down must not break the dossier page
        logger.warning("dossier: site %s not available: %s", site_id, exc)
        return None
    if not site:
        return None
    areas = (rep or {}).get("areas") or {}
    geom = areas.get("geometry") or {}
    return {
        "id": site_id,
        "name": site.get("name"),
        "geometry": site["geometry"],
        "free": geom.get("free_private") or geom.get("free"),
        "restricted": geom.get("restricted"),
        "analysis_id": (rep or {}).get("analysis_id"),
        "analysed_at": (rep or {}).get("created_at"),
        "site_m2": areas.get("site_m2"),
        "free_m2": areas.get("free_private_m2", areas.get("free_m2")),
        "restricted_m2": areas.get("restricted_m2"),
        "summary": (rep or {}).get("summary"),
        "survey": (rep or {}).get("survey"),
    }


def _plan_summaries(slug: str) -> list[dict[str, Any]]:
    out = []
    for f in STORE.files(slug):
        if f["kind"] != "cad":
            continue
        p = STORE.derived_dir(slug, f["path"]) / "summary.json"
        if p.is_file():
            out.append({"path": f["path"], **json.loads(p.read_text(encoding="utf-8"))})
    return out


def _land_options(slug: str, sites: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """One option per analysed map area (with slope shares if any), then the saved options."""
    d = STORE.get(slug)
    saved = [o.model_dump() for o in d.land_options]
    opts: list[dict[str, Any]] = []
    plans = _plan_summaries(slug)
    for s in sites:
        if not s.get("site_m2"):
            continue
        opt: dict[str, Any] = {
            "key": f"site:{s['id'][:8]}",
            "label": f"Área del mapa: {s.get('name') or s['id'][:8]}",
            "gross_m2": s["site_m2"],
            "free_m2": s.get("free_m2") or 0,
            "status": "estimated",
            "source": f"site analysis {s.get('analysis_id')} ({s.get('analysed_at')})",
        }
        survey = s.get("survey") or {}
        free_m2 = opt["free_m2"]
        if survey.get("free_below_max_slope_m2") is not None and free_m2:
            usable = survey["free_below_max_slope_m2"]
            gentle = survey.get("free_below_costly_slope_m2", usable)
            opt["usable_share"] = round(min(1.0, usable / free_m2), 3)
            opt["steep_share"] = round(max(0.0, (usable - gentle) / usable), 3) if usable else 0
            opt["source"] += "; slopes from the topographic survey"
        else:
            for pl in plans:
                fr = pl.get("free")
                if fr and "usable_share" in fr:
                    opt["usable_share"] = fr["usable_share"]
                    opt["steep_share"] = fr["steep_share"]
                    opt["source"] += f"; slopes from plan {pl['file']}"
                    break
        opts.append(opt)
    return opts + saved  # map areas first: they carry measured restrictions and slopes


# ---------------------------------------------------------------------------- dossiers


class DossierIn(BaseModel):
    name: str = Field(..., min_length=1, max_length=160)
    market: str | None = None
    slug: str | None = Field(None, max_length=63)


class DossierPatch(BaseModel):
    name: str | None = Field(None, max_length=160)
    location: str | None = Field(None, max_length=300)
    summary: str | None = Field(None, max_length=4000)
    report: str | None = None
    site_ids: list[str] | None = None
    land_options: list[LandOption] | None = None
    facts: list[Fact] | None = None
    questions: list[str] | None = None
    defaults: dict[str, Any] | None = None
    file_notes: dict[str, str] | None = None


@router.get("")
def list_dossiers() -> list[dict[str, Any]]:
    """All dossiers with a short summary."""
    out = []
    for d in STORE.list():
        files = STORE.files(d.slug)
        out.append(
            {
                "slug": d.slug,
                "name": d.name,
                "market": d.market,
                "location": d.location,
                "files": len(files),
                "plans": sum(1 for f in files if f["kind"] == "cad"),
                "sites": len(d.site_ids),
                "updated_at": d.updated_at,
            }
        )
    return out


@router.post("")
def create_dossier(body: DossierIn) -> dict[str, Any]:
    market = body.market or default_market()
    info = market_info(market)
    try:
        d = STORE.create(body.name, market, getattr(info, "currency", ""), body.slug)
    except DossierError as exc:
        raise _bad(exc) from exc
    return d.model_dump()


@router.get("/{slug}")
def get_dossier(slug: str) -> dict[str, Any]:
    """Everything the evaluator page needs except file contents."""
    try:
        d = STORE.get(slug)
        files = STORE.files(slug)
    except DossierError as exc:
        raise _bad(exc) from exc
    sites = [s for s in (_site_block(i) for i in d.site_ids) if s]
    land = _land_options(slug, sites)
    cfg = _valuation(d.market)
    base_land = land[0] if land else {"gross_m2": 10000, "free_m2": 5000}
    pres = (
        presets(cfg, {"gross_m2": base_land["gross_m2"], "free_m2": base_land["free_m2"]})
        if cfg
        else {}
    )
    return {
        **d.model_dump(),
        "files": files,
        "layers": STORE.layers(slug),
        "plans": _plan_summaries(slug),
        "sites": [{k: v for k, v in s.items() if k != "survey"} for s in sites],
        "land": land,
        "presets": pres,
        "survey_defaults": _survey_defaults(d.market),
    }


def _survey_defaults(market: str) -> dict[str, Any]:
    try:
        cfg = _survey_cfg(market)
    except HTTPException:
        return {}
    return {"steep_premium": cfg.get("steep_cost_premium")}


@router.patch("/{slug}")
def patch_dossier(slug: str, body: DossierPatch) -> dict[str, Any]:
    try:
        d = STORE.get(slug)
        for k, v in body.model_dump(exclude_unset=True).items():
            if k == "land_options":
                v = [LandOption(**o) for o in v]
            if k == "facts":
                v = [Fact(**o) for o in v]
            if k == "report" and v:
                STORE.safe_path(slug, v)
            setattr(d, k, v)
        STORE.save(d)
    except DossierError as exc:
        raise _bad(exc) from exc
    return d.model_dump()


# ---------------------------------------------------------------------------- files


@router.post("/{slug}/files")
async def upload(
    slug: str, request: Request, filename: str = Query(..., max_length=200)
) -> dict[str, Any]:
    """Upload one document (raw request body) into the dossier's ``docs/`` folder."""
    body = await request.body()
    if len(body) > MAX_UPLOAD_BYTES:
        raise HTTPException(413, "archivo demasiado grande (máx. 200 MB)")
    try:
        return STORE.add_file(slug, filename, body)
    except DossierError as exc:
        raise _bad(exc) from exc


@router.get("/{slug}/files/{path:path}")
def download(slug: str, path: str, download: bool = False) -> FileResponse:
    """A document or a derived file (served inline unless ``download``)."""
    try:
        p = STORE.safe_path(slug, path)
    except DossierError as exc:
        raise _bad(exc) from exc
    if not p.is_file():
        raise HTTPException(404, "archivo no encontrado")
    return FileResponse(
        p, filename=p.name, content_disposition_type="attachment" if download else "inline"
    )


class ProcessIn(BaseModel):
    crs: str | None = Field(None, max_length=20, pattern=r"^EPSG:\d{4,6}$")


@router.post("/{slug}/plans/{path:path}")
def process_plan(slug: str, path: str, body: ProcessIn | None = None) -> dict[str, Any]:
    """Convert a DWG/DXF plan and compute slopes inside the dossier's lot and free land."""
    try:
        d = STORE.get(slug)
        src = STORE.safe_path(slug, path)
    except DossierError as exc:
        raise _bad(exc) from exc
    if not src.is_file() or src.suffix.lower() not in (".dwg", ".dxf"):
        raise HTTPException(400, "solo planos .dwg o .dxf")
    site = next((s for s in (_site_block(i) for i in d.site_ids) if s), None)
    try:
        return cad.process_plan(
            src,
            STORE.derived_dir(slug, path),
            _survey_cfg(d.market),
            boundary_wgs84=site["geometry"] if site else None,
            free_wgs84=site["free"] if site else None,
            crs=body.crs if body else None,
        )
    except (cad.CadError, ValueError) as exc:
        raise HTTPException(400, f"No se pudo procesar el plano: {exc}") from exc


@router.get("/{slug}/plans/{path:path}/boundary/{index}")
def plan_boundary(slug: str, path: str, index: int) -> dict[str, Any]:
    """One closed shape of a processed plan as GeoJSON (to create a map area from it)."""
    try:
        return cad.boundary_feature(STORE.derived_dir(slug, path), index)
    except (DossierError, cad.CadError) as exc:
        raise _bad(exc) from exc


# ---------------------------------------------------------------------------- evaluator


class EvaluateIn(BaseModel):
    inputs: dict[str, Any]
    sensitivity_row: str = "ic"
    sensitivity_col: str = "cost_m2"


@router.post("/{slug}/evaluate")
def evaluate_project(slug: str, body: EvaluateIn) -> dict[str, Any]:
    """Run the project model on the given inputs (nothing is stored)."""
    try:
        p = ProjectInputs.from_dict(body.inputs)
    except (ValueError, TypeError) as exc:
        raise HTTPException(400, str(exc)) from exc
    errs = p.validate()
    if errs:
        raise HTTPException(400, " ".join(errs))
    out = evaluate(p)
    try:
        out["sensitivity"] = sensitivity(p, body.sensitivity_row, body.sensitivity_col)
    except KeyError as exc:
        raise HTTPException(400, f"eje de sensibilidad desconocido: {exc}") from exc
    return out


class ScenarioIn(BaseModel):
    name: str = Field(..., min_length=1, max_length=80)
    inputs: dict[str, Any]
    note: str = Field("", max_length=600)
    land_key: str | None = Field(None, max_length=60)


@router.post("/{slug}/scenarios")
def save_scenario(slug: str, body: ScenarioIn) -> dict[str, Any]:
    """Save (or replace) a named set of inputs with its headline result."""
    try:
        p = ProjectInputs.from_dict(body.inputs)
        d = STORE.get(slug)
    except (DossierError, ValueError) as exc:
        raise _bad(exc) from exc
    res = evaluate(p)
    d.scenarios[body.name] = {
        "inputs": asdict(p),
        "land_key": body.land_key,
        "note": body.note,
        "saved_at": now(),
        "result": {
            "land_value": res["land"]["value"],
            "pv_today": res["land"]["pv_today"],
            "units": res["areas"]["units"],
            "sales": res["money"]["sales"],
        },
    }
    STORE.save(d)
    return d.scenarios[body.name]


@router.delete("/{slug}/scenarios/{name}")
def delete_scenario(slug: str, name: str) -> dict[str, Any]:
    try:
        d = STORE.get(slug)
    except DossierError as exc:
        raise _bad(exc) from exc
    removed = d.scenarios.pop(name, None) is not None
    if removed:
        STORE.save(d)
    return {"removed": removed}
