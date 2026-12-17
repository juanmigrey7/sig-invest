"""FastAPI application: health, registry, geospatial API and the static map viewer."""

from __future__ import annotations

import logging
from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from core import __version__
from core.api.auctions import router as auctions_router
from core.api.chat import router as chat_router
from core.api.dossiers import router as dossiers_router
from core.api.geo import router as geo_router
from core.api.listings import router as listings_router
from core.api.sites import router as sites_router
from core.api.zones import router as zones_router
from core.config import get_settings
from core.db.session import postgis_version
from core.logging import configure_logging
from core.registry import load_adapters, registry

logger = logging.getLogger(__name__)

VIEWER_DIR = Path(__file__).resolve().parents[2] / "viewer"


def create_app() -> FastAPI:
    """Build the API app and load the active market adapters."""
    settings = get_settings()
    configure_logging(settings.log_level)
    if not registry.markets():
        load_adapters(settings.active_markets)
    app = FastAPI(title="SIG Invest", version=__version__)

    @app.get("/health")
    def health() -> dict[str, object]:
        try:
            db = {"ok": True, "postgis": postgis_version()}
        except Exception as exc:  # report, do not crash the health endpoint
            logger.warning("database health check failed: %s", exc)
            db = {"ok": False, "error": type(exc).__name__}
        return {"version": __version__, "markets": registry.markets(), "database": db}

    @app.get("/registry")
    def registry_info() -> list[dict[str, str]]:
        return [{"market": m, "kind": str(k), "name": n} for m, k, n in registry.list()]

    app.include_router(geo_router)
    app.include_router(auctions_router)
    app.include_router(listings_router)
    app.include_router(zones_router)
    app.include_router(sites_router)
    app.include_router(dossiers_router)
    app.include_router(chat_router)
    if VIEWER_DIR.is_dir():  # served last so API routes win
        app.mount("/", StaticFiles(directory=VIEWER_DIR, html=True), name="viewer")
    return app
