"""Dubai adapter stub: proves the core/adapter boundary. No providers yet."""

from __future__ import annotations

from core.registry import Registry

MARKET = "ae_dubai"


def register(reg: Registry) -> None:
    """Intentionally registers nothing until the Dubai phase is approved."""
    return None
