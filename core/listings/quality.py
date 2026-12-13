"""Parser-break detection: warn when fields that are normally filled suddenly go missing."""

from __future__ import annotations

import logging
from collections.abc import Iterable
from typing import Any

logger = logging.getLogger(__name__)

EXPECTED_FIELDS = ("price", "kind", "area_m2", "municipality")


def fill_rates(records: Iterable[Any], fields: tuple[str, ...] = EXPECTED_FIELDS) -> dict:
    """Share (0..1) of records where each field has a value."""
    rows = list(records)
    if not rows:
        return {f: None for f in fields}
    return {
        f: sum(1 for r in rows if getattr(r, f) not in (None, "", [])) / len(rows) for f in fields
    }


def broken_fields(rates: dict[str, float | None], minimum: float = 0.5) -> list[str]:
    """Fields whose fill rate fell under ``minimum`` (likely a changed page or export format)."""
    bad = [f for f, r in rates.items() if r is not None and r < minimum]
    if bad:
        logger.warning("parser-break check: fields below %.0f%% filled: %s", minimum * 100, bad)
    return bad
