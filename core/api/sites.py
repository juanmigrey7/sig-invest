"""Area ("site") endpoints: import a Google Earth KML/KMZ or a drawn polygon, analyse it,
export it back to KML, and hand it to Claude in assisted mode (no API cost)."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml
from fastapi import APIRouter, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field

from core.api.geo import _resolve_parcel_id, default_market, market_info, metric_srid
from core.db.session import get_engine
from core.interfaces import ProviderKind
from core.interpret import load_config
from core.registry import RegistryError, registry
from core.site import store
from core.site.analysis import DEFAULT_MAX_POINTS, SiteAnalyzer
from core.site.inputs import MAX_FILE_BYTES, SiteInputError, parse_upload, to_kml
from core.site.valuation import load_valuation_config

router = APIRouter(prefix="/sites", tags=["sites"])

INBOX = Path(__file__).resolve().parents[2] / "inbox"
ASSIST_SCHEMA = {
    "verdict": "one paragraph in Spanish: is this a good opportunity and under which conditions",
    "suggestions": [
        {
            "title": "short Spanish title",
            "text": "Spanish, 1-3 sentences",
            "based_on": ["fact keys or report sections used"],
        }
    ],
    "questions_for_owner": ["Spanish questions whose answers would change the verdict"],
    "unverified": ["claims that still need an official source"],
}


class SiteIn(BaseModel):
    """A new area: a GeoJSON polygon, or cadastral codes to assemble ("englobe")."""

    name: str = Field("", max_length=120)
    origin: str = Field("drawn", pattern="^(drawn|kml|geojson|parcels)$")
    geometry: dict[str, Any] | None = None
    parcel_codes: list[str] = Field(default_factory=list, max_length=50)
    source_ref: str | None = Field(None, max_length=300)


def _bad(exc: Exception) -> HTTPException:
    return HTTPException(400, str(exc))


@lru_cache(maxsize=8)
def _yaml(path: str) -> dict[str, Any]:
    return yaml.safe_load(Path(path).read_text(encoding="utf-8"))


def _optional(market: str, kind: ProviderKind, name: str) -> Any:
    try:
        return registry.get(market, kind, name)()
    except RegistryError:
        return None


def build_analyzer(market: str, live: bool) -> SiteAnalyzer:
    """Assemble the analyzer from the market adapter (rules, valuation, live providers)."""
    info = market_info(market)
    interp = getattr(info, "interpretation_file", None)
    val = getattr(info, "valuation_file", None)
    has_val = bool(val and Path(val).is_file())
    return SiteAnalyzer(
        market=market,
        srid=metric_srid(market),
        currency=getattr(info, "currency", ""),
        interpretation=load_config(Path(interp)) if interp and Path(interp).is_file() else None,
        valuation=load_valuation_config(Path(val)) if has_val else None,
        comparables=(_yaml(str(val)).get("comparables") or {}) if has_val else {},
        raster_sampler=_optional(market, ProviderKind.RASTER_SAMPLER, "landslide")
        if live
        else None,
        context_provider=_optional(market, ProviderKind.SITE_CONTEXT, "arcgis") if live else None,
    )


@router.post("/parse")
async def parse_file(request: Request, filename: str = Query(..., max_length=200)) -> dict:
    """Read the polygons of an uploaded KML / KMZ / GeoJSON (raw request body). Stores nothing."""
    body = await request.body()
    if len(body) > MAX_FILE_BYTES:
        raise HTTPException(413, "archivo demasiado grande (máx. 5 MB)")
    try:
        areas = parse_upload(filename, body)
    except SiteInputError as exc:
        raise _bad(exc) from exc
    return {
        "filename": filename,
        "areas": [{"name": a.name, "geometry": a.geometry, "notes": a.notes} for a in areas],
    }


@router.post("")
def create(site: SiteIn, market: str | None = None) -> dict[str, Any]:
    """Store an area (drawn, imported or assembled from parcels) and return it."""
    market = market or default_market()
    info = market_info(market)
    srid = metric_srid(market)
    try:
        with get_engine().begin() as conn:
            geometry = site.geometry
            codes = [c.strip() for c in site.parcel_codes if c.strip()]
            if codes:
                ids = [_resolve_parcel_id(conn, market, c) for c in codes]
                geometry = store.parcels_geometry(conn, ids)
            if not geometry:
                raise SiteInputError("falta el polígono o la lista de predios")
            sid = store.create_site(
                conn,
                market=market,
                name=site.name,
                origin="parcels" if codes and not site.geometry else site.origin,
                geometry=geometry,
                srid=srid,
                bbox=getattr(info, "bbox_wgs84", None),
                source_ref=site.source_ref,
                parcel_codes=codes,
            )
            row = store.get_site(conn, sid)
    except SiteInputError as exc:
        raise _bad(exc) from exc
    return _feature(row)


def _feature(row: dict[str, Any] | None) -> dict[str, Any]:
    if not row:
        raise HTTPException(404, "área no encontrada")
    geometry = row.pop("geometry")
    props = {k: (v.isoformat() if hasattr(v, "isoformat") else v) for k, v in row.items()}
    props["id"] = str(props["id"])
    return {"type": "Feature", "id": props["id"], "geometry": geometry, "properties": props}


@router.get("")
def list_all(market: str | None = None, limit: int = Query(100, ge=1, le=500)) -> list[dict]:
    """Saved areas, most recent first, with the summary of their last analysis."""
    market = market or default_market()
    with get_engine().connect() as conn:
        rows = store.list_sites(conn, market, limit)
    return json.loads(json.dumps(rows, default=str))


@router.get("/{site_id}")
def get_one(site_id: str) -> dict[str, Any]:
    """One area as a GeoJSON Feature."""
    try:
        with get_engine().connect() as conn:
            return _feature(store.get_site(conn, site_id))
    except SiteInputError as exc:
        raise _bad(exc) from exc


@router.delete("/{site_id}")
def archive(site_id: str) -> dict[str, Any]:
    """Hide an area from the list (kept in the database and the audit log)."""
    try:
        with get_engine().begin() as conn:
            return {"archived": store.archive_site(conn, site_id)}
    except SiteInputError as exc:
        raise _bad(exc) from exc


@router.post("/{site_id}/analyze")
def analyze(
    site_id: str,
    live: bool = Query(False, description="also query the market's servers (slope, context)"),
    max_points: int = Query(DEFAULT_MAX_POINTS, ge=5, le=200),
) -> dict[str, Any]:
    """Run the full analysis, store it and return the report."""
    try:
        with get_engine().begin() as conn:
            site = store.get_site(conn, site_id)
            if not site:
                raise HTTPException(404, "área no encontrada")
            analyzer = build_analyzer(site["market"], live)
            report = analyzer.analyze(conn, site, live=live, max_points=max_points)
            report["analysis_id"] = store.save_analysis(
                conn, site_id, report, {"live": live, "max_points": max_points}
            )
    except SiteInputError as exc:
        raise _bad(exc) from exc
    return json.loads(json.dumps(report, default=str))


@router.get("/{site_id}/analysis")
def latest(site_id: str) -> dict[str, Any]:
    """Most recent stored report of an area."""
    try:
        with get_engine().connect() as conn:
            rep = store.latest_analysis(conn, site_id)
    except SiteInputError as exc:
        raise _bad(exc) from exc
    if not rep:
        raise HTTPException(404, "esta área todavía no se ha analizado")
    return json.loads(json.dumps(rep, default=str))


@router.get("/{site_id}/kml")
def kml(site_id: str) -> Response:
    """KML for Google Earth: the area, plus its free and restricted parts when analysed."""
    try:
        with get_engine().connect() as conn:
            site = store.get_site(conn, site_id)
            rep = store.latest_analysis(conn, site_id) if site else None
    except SiteInputError as exc:
        raise _bad(exc) from exc
    if not site:
        raise HTTPException(404, "área no encontrada")
    geo = ((rep or {}).get("areas") or {}).get("geometry") or {}
    body = to_kml(
        site["name"],
        [
            (f"{site['name']} (trazado)", site["geometry"], "40ff6f1f"),
            ("Área libre de restricciones (estimada)", geo.get("free"), "6050c878"),
            ("Restricciones de riesgo y protección", geo.get("restricted"), "602626dc"),
        ],
    )
    safe = "".join(c if c.isalnum() else "_" for c in site["name"])[:60] or "area"
    return Response(
        body,
        media_type="application/vnd.google-earth.kml+xml",
        headers={"Content-Disposition": f'attachment; filename="{safe}.kml"'},
    )


def _assist_paths(site_id: str) -> tuple[Path, Path]:
    return INBOX / f"site_{site_id}.json", INBOX / "done" / f"site_{site_id}.json"


@router.post("/{site_id}/assist")
def assist(site_id: str) -> dict[str, Any]:
    """Write an assisted-mode task for Claude Code (inbox/), from the latest report."""
    try:
        with get_engine().connect() as conn:
            rep = store.latest_analysis(conn, site_id)
    except SiteInputError as exc:
        raise _bad(exc) from exc
    if not rep:
        raise HTTPException(404, "analice el área antes de pedir sugerencias")
    task_path, done_path = _assist_paths(site_id)
    interp = rep.get("interpretation") or {}
    slim = {k: v for k, v in rep.items() if k not in ("site", "areas", "comparables")}
    slim["site"] = {k: v for k, v in rep["site"].items() if k != "geometry"}
    slim["areas"] = {k: v for k, v in rep["areas"].items() if k != "geometry"}
    slim["comparables"] = {k: v for k, v in rep["comparables"].items() if k != "items"}
    slim["comparables"]["nearest"] = rep["comparables"]["items"][:15]
    task = {
        "task": "site_suggestions",
        "created_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "site_id": site_id,
        "instructions": (
            "You are reviewing an automatic real-estate land analysis for the owner. Read the "
            "report below and write, IN SPANISH, plain-language suggestions: a verdict, the "
            "cheapest actions that remove the biggest uncertainties, negotiation angles, and "
            "risks. Use ONLY facts present in the report or in project files you can cite; "
            "label anything else UNVERIFIED. Do not invent prices, indices or legal articles. "
            f"Write the answer as JSON matching 'output_schema' to: {done_path.as_posix()}"
        ),
        "output_schema": ASSIST_SCHEMA,
        "facts": interp.get("facts", []),
        "report": slim,
    }
    INBOX.mkdir(exist_ok=True)
    task_path.write_text(json.dumps(task, ensure_ascii=False, indent=1, default=str), "utf-8")
    return {
        "status": "pending",
        "task_file": str(task_path),
        "how": (
            "Abra Claude Code en la carpeta del proyecto y escriba: 'procesa las tareas de "
            "inbox'. Cuando termine, vuelva a pulsar 'Ver sugerencias'."
        ),
    }


@router.get("/{site_id}/assist")
def assist_result(site_id: str) -> dict[str, Any]:
    """Suggestions written by Claude for this area, once the inbox task was processed."""
    store.check_site_id(site_id)
    task_path, done_path = _assist_paths(site_id)
    if not done_path.is_file():
        return {"status": "pending" if task_path.is_file() else "none"}
    try:
        data = json.loads(done_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise HTTPException(500, f"respuesta de Claude ilegible: {exc}") from exc
    if not isinstance(data, dict) or "verdict" not in data:
        raise HTTPException(500, "respuesta de Claude sin 'verdict'")
    return {"status": "done", "method": "assisted (Claude Code, owner session)", **data}
