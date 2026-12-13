"""Colombian urban address normalisation (Manizales usage).

``normalize_address("CARRERA 3B No. 47-60 APTO 301")`` -> ``"KR 3B 47 60"``. Only the street
part (type, main number, cross number, plate) is kept, so a notice address and a cadastral
address compare equal. Returns ``None`` when no Colombian street pattern is found.
"""

from __future__ import annotations

import re
import unicodedata

STREET_TYPES = {
    "CALLE": "CL",
    "CLL": "CL",
    "CL": "CL",
    "CALL": "CL",
    "CARRERA": "KR",
    "CRA": "KR",
    "CR": "KR",
    "KR": "KR",
    "KRA": "KR",
    "CARRERRA": "KR",
    "K": "KR",
    "AVENIDA": "AV",
    "AV": "AV",
    "AVDA": "AV",
    "AVE": "AV",
    "DIAGONAL": "DG",
    "DG": "DG",
    "DIAG": "DG",
    "TRANSVERSAL": "TV",
    "TV": "TV",
    "TR": "TV",
    "TRANSV": "TV",
    "TRV": "TV",
    "AUTOPISTA": "AU",
    "VIA": "VIA",
}

_DASHES = "\u2013|\u2014"  # en dash, em dash
_TYPES = "|".join(sorted(STREET_TYPES, key=len, reverse=True))
_NUM = r"\d{1,3}\s?(?:[A-Z](?![A-Z]))?(?:\s?BIS)?(?:\s?[A-Z](?![A-Z]))?"
_ADDRESS = re.compile(
    rf"\b(?P<type>{_TYPES})\.?\s*(?P<main>{_NUM})\s*"
    rf"(?:NO\.?|NRO\.?|NUMERO|N\s?°|N°|#|N\.)?\s*(?P<cross>{_NUM})\s*"
    rf"(?:-|{_DASHES}|\s)\s*(?P<plate>\d{{1,3}})\b"
)


def _ascii_upper(text: str) -> str:
    text = unicodedata.normalize("NFKD", text)
    text = "".join(c for c in text if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", text.upper()).strip()


def _num(token: str) -> str:
    return re.sub(r"\s+", "", token).replace("BIS", " BIS ").strip().replace("  ", " ")


def _norm(m: re.Match[str]) -> str:
    norm = " ".join(
        [STREET_TYPES[m["type"]], _num(m["main"]), _num(m["cross"]), str(int(m["plate"]))]
    )
    return re.sub(r"\s+", " ", norm)


def find_addresses(text: str) -> list[tuple[int, str, str]]:
    """All street addresses in ``text``: (position, raw matched text, normalised form).

    Positions refer to the upper-cased ASCII copy, which keeps the length for usual text.
    """
    up = _ascii_upper(text)
    return [(m.start(), m.group(0), _norm(m)) for m in _ADDRESS.finditer(up)]


def find_address(text: str) -> tuple[str, str] | None:
    """First street address in ``text``: (raw matched text, normalised form)."""
    found = find_addresses(text)
    return (found[0][1], found[0][2]) if found else None


_CADASTRAL_PREFIX = {"C": "CALLE", "D": "DIAGONAL", "T": "TRANSVERSAL", "A": "AVENIDA"}


def normalize_address(text: str | None, *, cadastral: bool = False) -> str | None:
    """Normalised street address or ``None``.

    ``cadastral=True`` also accepts the one-letter street types of the Manizales cadastre
    (``C 49 29 10`` = Calle 49 # 29-10), only at the start of the string.
    """
    if not text:
        return None
    if cadastral:
        m = re.match(r"\s*([CDTA])\s+(?=\d)", text.upper())
        if m:
            text = _CADASTRAL_PREFIX[m.group(1)] + " " + text[m.end() :]
    found = find_address(text)
    return found[1] if found else None
