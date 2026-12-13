"""Colombian listing vocabulary: property types, municipalities, money, unit numbers."""

from __future__ import annotations

import re
import unicodedata

from adapters.co_manizales.auctions.locate import municipal_seats

KINDS = (
    ("apartment", r"APARTA|APTO|APARTAESTUDIO|PENTHOUSE|DUPLEX|LOFT"),
    ("farm", r"FINCA|CHALET|CASA\s+CAMPESTRE|CASA\s+FINCA|PARCELA|HACIENDA"),
    ("house", r"CASA"),
    ("lot", r"LOTE|TERRENO"),
    ("commercial", r"LOCAL|CONSULTORIO"),
    ("office", r"OFICINA"),
    ("warehouse", r"BODEGA"),
)
ALIASES = {"VILLA MARIA": "VILLAMARIA", "MZL": "MANIZALES", "MANIZALEZ": "MANIZALES"}
# unit inside a building/condominium: dropped from addresses (CLAUDE.md data minimisation)
_UNIT = re.compile(
    r"[\s,\-]*\b(?:APTO|APARTAMENTO|APT|AP|INTERIOR|INT|TORRE|BLOQUE|BLQ|CASA|OFICINA|OF|"
    r"LOCAL|LC|PISO|UNIDAD)\b\.?\s*(?:NO\.?|N°|#)?\s*[A-Z]?\d+[A-Z]?\b.*$"
)
_COMPANY = re.compile(
    r"INMOBILIARI|CONSTRUCTOR|PROPIEDAD\s+RAIZ|BIENES\s+RAICES|ASESORES|S\.?\s?A\.?\s?S\b|"
    r"\bLTDA\b|\bS\.\s?A\b|\bSAS\b|GRUPO|INVERSIONES|ARRENDAMIENTOS|ADMINISTRADORA"
)


def fold(text: str | None) -> str:
    """Uppercase, accents removed, single spaces."""
    if not text:
        return ""
    base = unicodedata.normalize("NFKD", text)
    base = "".join(c for c in base if not unicodedata.combining(c)).upper()
    return re.sub(r"\s+", " ", base).strip()


def kind_of(text: str | None) -> str | None:
    """Canonical property kind from a portal's type label."""
    t = fold(text)
    for kind, pattern in KINDS:
        if re.search(pattern, t):
            return kind
    return "other" if t else None


def municipality_of(text: str | None) -> str | None:
    """Caldas municipality name as in DANE DIVIPOLA, or ``None`` when unknown."""
    t = fold(text).replace(", CALDAS", "").replace(" CALDAS", "").strip()
    t = ALIASES.get(t, t)
    return t if t in municipal_seats()["municipalities"] else None


def money(text: str | None) -> int | None:
    """COP amount from '$ 350.000.000', '350000000', '350 millones', '350M'."""
    t = fold(text)
    if not t:
        return None
    m = re.match(r"^\$?\s*([\d.,']+)\s*(MILLONES|MILLON|MM|M)?$", t)
    if not m:
        return None
    digits = re.sub(r"[.,']", "", m.group(1))
    if not digits.isdigit():
        return None
    value = int(digits)
    return value * 1_000_000 if m.group(2) else value


def number(text: str | None) -> float | None:
    """Decimal number accepting a comma as decimal separator ('85,5')."""
    t = fold(text).replace("M2", "").strip()
    if not t:
        return None
    t = t.replace(".", "").replace(",", ".") if re.search(r",\d{1,2}$", t) else t.replace(",", "")
    try:
        return float(t)
    except ValueError:
        return None


def strip_unit(address: str | None) -> str | None:
    """Address without apartment/unit/tower numbers."""
    t = fold(address)
    return _UNIT.sub("", t).strip(" ,-") or None if t else None


def company_or_none(name: str | None) -> str | None:
    """Advertiser kept only when it is a company (private sellers are never stored)."""
    t = fold(name)
    return t if t and _COMPANY.search(t) else None
