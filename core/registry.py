"""Plugin registry: adapters register providers here; the core looks them up.

Adapters are discovered through the ``sig_invest.adapters`` entry-point group
(see ``pyproject.toml``) or registered explicitly in tests.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from importlib.metadata import entry_points
from typing import Any

from core.interfaces import ProviderKind

logger = logging.getLogger(__name__)

ENTRY_POINT_GROUP = "sig_invest.adapters"


class RegistryError(LookupError):
    """Raised on duplicate registration or missing provider."""


class Registry:
    """In-memory map of ``(market, kind, name) -> provider``."""

    def __init__(self) -> None:
        self._providers: dict[tuple[str, ProviderKind, str], Any] = {}

    def register(self, market: str, kind: ProviderKind, name: str, provider: Any) -> None:
        """Register ``provider`` under ``market``/``kind``/``name``; duplicates are an error."""
        key = (market, ProviderKind(kind), name)
        if key in self._providers:
            raise RegistryError(f"Provider already registered: {key}")
        self._providers[key] = provider
        logger.debug("registered provider market=%s kind=%s name=%s", *key)

    def unregister(self, market: str, kind: ProviderKind, name: str) -> None:
        """Remove one provider if present (used by tests and adapter reloads)."""
        self._providers.pop((market, ProviderKind(kind), name), None)

    def get(self, market: str, kind: ProviderKind, name: str) -> Any:
        """Return one provider or raise :class:`RegistryError`."""
        try:
            return self._providers[(market, ProviderKind(kind), name)]
        except KeyError as exc:
            raise RegistryError(
                f"No provider {name!r} of kind {kind} for market {market!r}"
            ) from exc

    def list(
        self, market: str | None = None, kind: ProviderKind | None = None
    ) -> list[tuple[str, ProviderKind, str]]:
        """List registered keys, optionally filtered."""
        return sorted(
            k
            for k in self._providers
            if (market is None or k[0] == market) and (kind is None or k[1] == ProviderKind(kind))
        )

    def markets(self) -> list[str]:
        """Names of markets with at least one provider."""
        return sorted({k[0] for k in self._providers})


registry = Registry()


def load_adapters(markets: list[str] | None = None, target: Registry | None = None) -> list[str]:
    """Load adapter plugins from entry points; return the names loaded.

    ``markets`` limits loading to those names (None = all installed adapters).
    """
    reg = target or registry
    loaded: list[str] = []
    for ep in entry_points(group=ENTRY_POINT_GROUP):
        if markets is not None and ep.name not in markets:
            continue
        register_fn: Callable[[Registry], None] = ep.load()
        register_fn(reg)
        loaded.append(ep.name)
    if markets:
        missing = set(markets) - set(loaded)
        if missing:
            raise RegistryError(f"Adapters not installed: {sorted(missing)}")
    return loaded
