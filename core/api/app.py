"""FastAPI application. Phase 0 exposes only health and registry info."""

from __future__ import annotations

import logging

from fastapi import FastAPI

from core import __version__
from core.config import get_settings
from core.db.session import postgis_version
from core.logging import configure_logging
from core.registry import load_adapters, registry

logger = logging.getLogger(__name__)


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

    return app
