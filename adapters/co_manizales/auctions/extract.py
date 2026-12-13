"""Rule-based extraction of Colombian judicial auction notices ("carteles de remate").

``extract(text, published_on)`` returns an ``ExtractedNotice`` with the facts we keep and a
list of ``issues`` (missing or doubtful fields). Personal data never leaves this module:

* parties, curators, sequestration agents, signatories and boundary neighbours are not
  extracted; a plaintiff or sequestration agent is kept only when it is a legal entity;
* ``redact()`` produces the only text that may be stored (ID numbers, phones, personal
  e-mails, party names, signatures and boundary descriptions removed).

Values are taken from the notice text only (e.g. the base % is read, never inferred from the
process type). When a value is computed from other read values it is flagged ``estimated``.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, time, timedelta, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any

from ..address import find_addresses

COT = timezone(timedelta(hours=-5), "America/Bogota")

CALDAS_MUNICIPALITIES = (
    "MANIZALES",
    "AGUADAS",
    "ANSERMA",
    "ARANZAZU",
    "BELALCAZAR",
    "CHINCHINA",
    "FILADELFIA",
    "LA DORADA",
    "LA MERCED",
    "MANZANARES",
    "MARMATO",
    "MARQUETALIA",
    "MARULANDA",
    "NEIRA",
    "NORCASIA",
    "PACORA",
    "PALESTINA",
    "PENSILVANIA",
    "RIOSUCIO",
    "RISARALDA",
    "SALAMINA",
    "SAMANA",
    "SAN JOSE",
    "SUPIA",
    "VICTORIA",
    "VILLAMARIA",
    "VITERBO",
)
MONTHS = {
    "ENERO": 1,
    "FEBRERO": 2,
    "MARZO": 3,
    "ABRIL": 4,
    "MAYO": 5,
    "JUNIO": 6,
    "JULIO": 7,
    "AGOSTO": 8,
    "SEPTIEMBRE": 9,
    "SETIEMBRE": 9,
    "OCTUBRE": 10,
    "NOVIEMBRE": 11,
    "DICIEMBRE": 12,
}
_M = "|".join(MONTHS)
ENTITY_MARKERS = re.compile(
    r"\b(S\.?\s?A\.?\s?S\.?|S\.\s?A\.?|SA|SAS|LTDA\.?|E\.?\s?S\.?\s?P\.?|BANCO|BANCOLOMBIA|"
    r"DAVIVIENDA|COOPERATIVA|COOP\w*|FONDO|CONJUNTO|EDIFICIO|PROPIEDAD\s+HORIZONTAL|"
    r"CORPORACION|FINANCIER\w*|FIDUCIARI\w*|MUNICIPIO|DEPARTAMENTO|INSTITUTO|CAJA|"
    r"CENTRAL\s+DE\s+INVERSIONES|CISA|DIAN|UNIDAD|ASOCIACION|FUNDACION|COMPA[NÑ]IA|"
    r"INVERSIONES|CONSTRUCTORA|URBANIZACION|AGENCIA|SOCIEDAD|NACION|FINANCIERA)\b"
)
REQUIRED_REAL_ESTATE = ("court", "auction_at", "appraisal", "base", "location_key")
REQUIRED_OTHER = ("court", "auction_at")


@dataclass
class ExtractedNotice:
    """Facts extracted from one auction notice (no personal data)."""

    court: str | None = None
    court_municipality: str | None = None
    municipality: str | None = None
    radicado: str | None = None
    process_type: str | None = None
    auction_at: datetime | None = None
    modality: str | None = None
    link: str | None = None
    appraisal: int | None = None
    base_pct: float | None = None
    base_value: int | None = None
    base_value_valuation: str | None = None  # observed | estimated
    deposit_pct: float | None = None
    matriculas: list[str] = field(default_factory=list)
    cadastral_code: str | None = None
    address_raw: str | None = None
    address_norm: str | None = None
    vereda: str | None = None
    property_kind: str | None = None
    is_real_estate: bool = True
    share_pct: float | None = None
    secuestre_entity: str | None = None
    plaintiff_entity: str | None = None
    assets: list[dict[str, Any]] = field(default_factory=list)  # per-asset appraisals
    issues: list[str] = field(default_factory=list)

    def as_json(self) -> dict[str, Any]:
        """JSON-serialisable dict."""
        d = asdict(self)
        d["auction_at"] = self.auction_at.isoformat() if self.auction_at else None
        return d


def _up(text: str) -> str:
    """Uppercase ASCII copy of ``text`` with the SAME length (positions stay valid)."""
    out = []
    for ch in text:
        base = unicodedata.normalize("NFKD", ch)
        base = "".join(c for c in base if not unicodedata.combining(c)) or ch
        out.append(" " if ch in "\u00b0\u00ba" else (base[0].upper() if base else ch))
    return "".join(out)


def parse_money(token: str) -> int | None:
    """'$96.336.500' / '$90.004.860.oo' / '$1.922.495.248,80' / "$2.300'780.000" -> pesos."""
    t = token.strip().upper().rstrip(".")
    t = re.sub(r"[.,](?:OO|\d{1,2})$", "", t)  # centavos
    digits = re.sub(r"\D", "", t)
    return int(digits) if digits else None


_SEP = "[.,'\u00b4\u2019]"  # dot, comma, apostrophe, acute accent, right quote
_MONEY = re.compile(
    rf"\$\s?(\d{{1,3}}(?:{_SEP}\d{{3}})+(?:[.,](?:OO|\d{{1,2}})\b)?|\d{{4,}})", re.I
)


_BARE_MONEY = re.compile(
    rf"(?<![\d$])(\d{{1,3}}(?:{_SEP}\d{{3}}){{2,}}(?:[.,](?:OO|\d{{1,2}})\b)?)"
)


def _money_after(up: str, start: int, span: int = 160, stop: str | None = None) -> int | None:
    window = up[start : start + span]
    if stop:
        cut = re.search(stop, window)
        if cut:
            window = window[: cut.start()]
    m = _MONEY.search(window)
    return parse_money(m.group(1)) if m else None


# --------------------------------------------------------------------------- dates


def _dates(up: str) -> list[tuple[int, date]]:
    found: list[tuple[int, date]] = []
    pats = [
        rf"\(?(\d{{1,2}})\)?\s*(?:\(\d{{1,2}}\))?\s*(?:DE\s+)?({_M})\s+(?:DE|DEL)\s+"
        rf"(?:[A-Z\s]{{3,40}}?\(\s*)?(\d{{4}})",
        rf"\((\d{{1,2}})\)\s*(?:DE\s+)?({_M})\s+(?:DE|DEL)\s+[A-Z\s]{{3,40}}?\(\s*(\d{{4}})\s*\)",
        rf"({_M})\s+(\d{{1,2}})\s*(?:DE|DEL|,)?\s*(\d{{4}})",
    ]
    for k, pat in enumerate(pats):
        for m in re.finditer(pat, up):
            try:
                if k < 2:
                    d = date(int(m[3]), MONTHS[m[2]], int(m[1]))
                else:
                    d = date(int(m[3]), MONTHS[m[1]], int(m[2]))
            except ValueError:
                continue
            found.append((m.end(), d))
    for m in re.finditer(r"\b(\d{1,2})/(\d{1,2})/(\d{4})\b", up):
        try:
            found.append((m.end(), date(int(m[3]), int(m[2]), int(m[1]))))
        except ValueError:
            continue
    return sorted(found)


_DATE_CUE = re.compile(r"FECHA|SENALAD|SENALA|FIJ[AO]|FIJAD|TENGA\s+LUGAR|EL\s+DIA|PROGRAMAD")


def _auction_date(up: str, ref: date) -> tuple[int, date | None, str | None]:
    """(position, date, issue) of the auction date: the earliest date on/after publication.

    Fallbacks, each flagged: a past date announced next to a scheduling cue, or a day-month
    without year (year taken as the next occurrence after publication).
    """
    dates = _dates(up)
    future = [(pos, d) for pos, d in dates if d >= ref]
    if future:

        def score(c: tuple[int, date]) -> tuple[int, date]:
            pos, d = c
            before = up[max(0, pos - 110) : pos]
            s = 2 * bool(_DATE_CUE.search(before)) + bool(_time_after(up, pos))
            s -= 3 * bool(
                re.search(r"DOMINGO|PUBLIC|APROBAD|EXPEDI|ELABORACION|AUTO\s+DE", before[-60:])
            )
            return (-s, d)

        pos, d = min(future, key=score)
        return pos, d, None
    cued = [(pos, d) for pos, d in dates if _DATE_CUE.search(up[max(0, pos - 120) : pos])]
    if cued:
        pos, d = cued[0]
        return pos, d, "auction_date_before_publication"
    for m in re.finditer(rf"\(?(\d{{1,2}})\)?\s*(?:DE\s+)?({_M})\b(?!\s+(?:DE|DEL)\s+\d)", up):
        if not _DATE_CUE.search(up[max(0, m.start() - 120) : m.start()]):
            continue
        for year in (ref.year, ref.year + 1):
            try:
                d = date(year, MONTHS[m[2]], int(m[1]))
            except ValueError:
                break
            if d >= ref:
                return m.end(), d, "auction_year_inferred"
    return 0, None, None


def _time_after(up: str, pos: int) -> time | None:
    window = up[pos : pos + 140]
    m = re.search(
        r"(\d{1,2})\s*(?:[:.]\s*(\d{2}))?\s*\)?\s*(A\.?\s?M\.?|P\.?\s?M\.?|AM\b|PM\b|HORAS|HRS|"
        r"DE\s+LA\s+MANANA|DE\s+LA\s+TARDE|DE\s+LA\s+NOCHE)",
        window,
    )
    if not m:
        return None
    h, mi = int(m[1]), int(m[2] or 0)
    if (m[3].startswith("P") or "TARDE" in m[3] or "NOCHE" in m[3]) and h < 12:
        h += 12
    return time(h, mi) if h < 24 and mi < 60 else None


# --------------------------------------------------------------------------- fields


def _court(up: str, raw: str) -> tuple[str | None, str | None]:
    m = re.search(r"JUZGADO\b", up)
    if not m:
        return None, None
    tail = up[m.start() : m.start() + 160]
    cut = re.search(
        r"\s[-\u2013(]|,|\sANUNCIA|\sAVISA|\sINFORMA|\sHACE\s+SABER|\sQUE\b|\.\s|:|"
        r"\sAVISO\b|\sCARTEL\b|\sEL\s+SECRETARI|\sREPUBLICA\b",
        tail,
    )
    court = re.sub(r"\s+", " ", tail[: cut.start()] if cut else tail[:90]).strip()
    town = None
    for name in sorted(CALDAS_MUNICIPALITIES, key=len, reverse=True):
        if re.search(rf"\b{name}\b", tail[:140]):
            town = name
            break
    return court, town


def _radicado(up: str) -> str | None:
    for m in re.finditer(r"RADICA\w*", up):
        window = up[m.end() : m.end() + 90]
        n = re.search(r"(\d[\d\s\-\u2013.]{14,45}\d)", window)
        if n:
            digits = re.sub(r"\D", "", n.group(1))
            if len(digits) == 23:
                return digits
    for n in re.finditer(r"\b(17\d{3}[\d\s\-\u2013.]{15,40}\d)", up):
        digits = re.sub(r"\D", "", n.group(1))
        if len(digits) == 23:
            return digits
    return None


def _process_kind(window: str) -> str | None:
    if "DIVISORIO" in window or "VENTA DEL BIEN COMUN" in window:
        return "divisorio"
    if ("GARANTIA" in window and "REAL" in window) or "HIPOTEC" in window:
        return "ejecutivo_garantia_real"
    if "EJECUTIV" in window:
        return "ejecutivo"
    if "SUCESI" in window:
        return "sucesion"
    if "LIQUIDACI" in window or "INSOLVENCIA" in window:
        return "liquidacion"
    if "RESTITUCI" in window:
        return "restitucion"
    return None


def _process_type(up: str) -> str | None:
    cues = list(re.finditer(r"PROCESO|CLASE\s*:", up))
    for m in cues:
        kind = _process_kind(up[m.end() : m.end() + 90])
        if kind:
            return kind
    head = _process_kind(up[:1500])
    return head or ("otro" if cues else None)


def _pct(text: str) -> float:
    return float(text.replace(",", "."))


def _base(up: str) -> tuple[float | None, int | None]:
    pat = (
        r"(POSTURA\s+ADMISIBLE|POSTURA\s+MINIMA|OFERTA\s+ADMISIBLE|POSTURA|"
        r"BASE\s+DE\s+LA\s+LICITACION|BASE\s+DEL\s+REMATE|"
        r"BASE\s+PARA\s+(?:LA\s+)?(?:LICITACION|REMATE|POSTURA)|BASE|ADMISIBLE)\b"
    )
    first: tuple[float | None, int | None] = (None, None)
    money_only: int | None = None
    for m in re.finditer(pat, up):
        if re.search(r"(?:HACER|PARA|SU|LA|DE)\s+$", up[max(0, m.start() - 8) : m.start()]) and (
            m.group(1).startswith("POSTURA")
        ):
            continue
        window = up[m.end() : m.end() + 200]
        stop = re.search(r"POSTOR\s+HABIL|CONSIGN|DEPOSIT|PREVIA\s+CONSIG", window)
        if stop:
            window = window[: stop.start()]
        pm = re.search(r"\(?\s*(\d{2,3}(?:[.,]\d+)?)\s?%", window)
        money = _MONEY.search(window) or _BARE_MONEY.search(window)
        if pm and 10 <= _pct(pm.group(1)) <= 100:
            if money:
                return _pct(pm.group(1)), parse_money(money.group(1))
            if first[0] is None:
                first = (_pct(pm.group(1)), None)
        elif money and money_only is None and m.group(1).startswith("BASE"):
            money_only = parse_money(money.group(1))
    if first[0] is None and money_only:
        return None, money_only
    return first


def _deposit(up: str) -> float | None:
    cues = (
        r"POSTOR\s+HABIL",
        r"CONSIGN\w*\s+PREVIAMENTE",
        r"PREVIA\s+CONSIGNACION",
        r"DEBERA\s+CONSIGNAR",
        r"DEPOSITO",
        r"CONSIGNACION",
    )
    for pat in cues:
        for m in re.finditer(pat, up):
            pm = re.search(r"\$?(\d{2,3}(?:[.,]\d+)?)\s?%", up[m.end() : m.end() + 160])
            if pm and 10 <= _pct(pm.group(1)) <= 100:
                return _pct(pm.group(1))
    return None


def _appraisal_hits(up: str) -> list[tuple[int, int]]:
    """(position, value) of every appraisal amount, skipping % of the appraisal and the base."""
    hits = []
    for m in re.finditer(r"AVALU\w*", up):
        if re.search(
            r"%\)?\s*(?:DEL|DE\s+DICHO|DE\s+SU)?\s*(?:VALOR\s+(?:TOTAL\s+)?)?(?:DEL\s+)?$",
            up[max(0, m.start() - 40) : m.start()],
        ) or re.search(r"BASE\s+(?:DEL|DE)\s*$", up[max(0, m.start() - 12) : m.start()]):
            continue
        if re.match(r"\s*\d{2,3}\s?%", up[m.end() : m.end() + 8]):
            continue
        v = _money_after(up, m.end(), 260, stop=r"POSTURA|BASE|POSTOR|\.\s[A-Z]{4,}\s*:")
        if v:
            hits.append((m.start(), v))
    return hits


def _appraisal(up: str) -> tuple[int | None, bool]:
    values = [v for _, v in _appraisal_hits(up)]
    return (values[0] if values else None), len(set(values)) > 1


def _asset_appraisals(up: str, matriculas: list[str]) -> list[dict[str, Any]]:
    """Per-asset appraisals when several registry numbers are auctioned, each with its own value.

    Each appraisal is paired with the closest registry number written before it (and after the
    previous appraisal). Returns ``[]`` unless at least two different registry numbers get
    their own, different amount.
    """
    if len(matriculas) < 2:
        return []
    pattern = re.compile(r"\b(\d{3})\s?[-\u2013]\s?(\d{1,7})\b")
    assets: dict[str, int] = {}
    last = 0
    for pos, value in _appraisal_hits(up):
        found = None
        for n in pattern.finditer(up, last, pos):
            key = f"{n[1]}-{int(n[2])}"
            if key in matriculas:
                found = key
        if found and found not in assets:
            assets[found] = value
        last = pos
    if len(assets) < 2 or len(set(assets.values())) < 2:
        return []
    return [{"matricula": k, "appraisal": v} for k, v in assets.items()]


def _matriculas(up: str) -> list[str]:
    out: list[str] = []
    for m in re.finditer(
        r"MATRICULA|F\.?\s?M\.?\s?I\b|FOLIO|(?:REMATAR|BIEN)\s+INMUEBLE\s*:|INMUEBLE\s*:", up
    ):
        window = up[m.end() : m.end() + 120]
        for n in re.finditer(r"\b(\d{3})\s?[-\u2013]\s?(\d{1,7})\b", window):
            if n[1] == "000":
                continue
            value = f"{n[1]}-{int(n[2])}"
            if value not in out:
                out.append(value)
    return out


def _cadastral(up: str) -> str | None:
    m = re.search(
        r"(?:FICHA|CODIGO|CEDULA|NUMERO|NRO\.?|PREDIO)\s+(?:PREDIAL\s+|CATASTRAL\s*)"
        r"(?:CATASTRAL\s*)?(?:NO\.?|NRO\.?|NUMERO|N\.?\s?°|#|:)?\s*([\d][\d\s\-.]{14,45}\d)",
        up,
    )
    if not m:
        return None
    digits = re.sub(r"\D", "", m.group(1))
    return digits if len(digits) in (15, 20, 25, 30) else None


KIND_RULES = (
    ("apartment", r"\bAPARTAMENTO|\bAPTO\b"),
    ("commercial", r"\bLOCAL\b|\bLOCAL\s+COMERCIAL"),
    ("office", r"\bOFICINA\b|\bCONSULTORIO"),
    ("warehouse", r"\bBODEGA\b"),
    ("house", r"\bCASA\b|\bVIVIENDA\b"),
    ("farm", r"\bFINCA\b|\bPREDIO\s+RURAL|\bVEREDA\b|\bHECTAREA|\bCULTIVO"),
    ("lot", r"\bLOTE\b"),
    ("other", r"\bPARQUEADERO|\bGARAJE|\bINMUEBLE\b"),
)
VEHICLE = r"\bMOTOCICLETA|\bVEHICULO|\bAUTOMOTOR|\bCAMIONETA|\bAUTOMOVIL|\bPLACAS?\s+[A-Z]{3}\s?\d"


def _kind(up: str) -> tuple[str | None, bool]:
    body = up
    body = re.sub(
        r"OFICINA\s+(?:DE\s+)?(?:REGISTRO|JUDICIAL|DE\s+APOYO|DE\s+EJECUCION|DE\s+INSTRUMENTOS|"
        r"DE\s+II\.?\s?PP|DE\s+REGISTRO)|OFICINA\s+\d|OFICINA\s+DE\s+[A-Z]+\s+(?:PUBLICOS|JUDICIALES)",
        " ",
        body,
    )
    if re.search(VEHICLE, body) and not re.search(r"MATRICULA\s+INMOBILIARIA|\bINMUEBLE", body):
        return "vehicle", False
    for kind, pat in KIND_RULES:
        if re.search(pat, body):
            return kind, True
    if re.search(r"BIENES?\s+MUEBLES?|ACCIONES|ESTABLECIMIENTO\s+DE\s+COMERCIO", body):
        return "movable", False
    return None, True


def _share(up: str) -> float | None:
    m = re.search(
        r"(\d{1,3}(?:[.,]\d+)?)\s?%\s*(?:DE\s+LOS\s+|DEL\s+|DE\s+)?(?:DERECHOS?\b|CUOTA|"
        r"DEL\s+INMUEBLE|DEL\s+BIEN\s+INMUEBLE|DE\s+PROPIEDAD)",
        up,
    ) or re.search(r"CUOTA\s+PARTE[^%]{0,60}?(\d{1,3}(?:[.,]\d+)?)\s?%", up)
    if m:
        v = _pct(m.group(1))
        return v if 0 < v < 100 else None
    if re.search(r"(?:LA\s+)?MITAD\s+(?:DEL|DE\s+LOS\s+DERECHOS)", up):
        return 50.0
    return None


_COMPANY = re.compile(
    r"\b(S\.?\s?A\.?\s?S\b\.?|S\.\s?A\b\.?|SAS\b|LTDA\b\.?|E\.?\s?S\.?\s?P\b\.?|"
    r"COOPERATIVA|CORPORACION|FUNDACION|BANCO\b|BANCOLOMBIA|DAVIVIENDA|BANCOOMEVA|FONDO\b|"
    r"FINANCIER\w*|FIDUCIARI\w*|CENTRAL\s+DE\s+INVERSIONES|COMPANIA)"
)
_STOP = re.compile(
    r"\s+(?:CON\s+CORREO|CON\b|A\s+TRAVES|MEDIANTE|QUIEN|REPRESENTAD|IDENTIFICAD|NIT\b|"
    r"C\.?\s?C\.?\b|DIRECCION|TELEFONO|CELULAR|CORREO|EMAIL|UBICAD)|[,;:()]|\s-\s|\.\s"
)


def _entity(segment: str, *, company_only: bool = False) -> str | None:
    """Legal-entity name inside a party clause, or ``None`` (natural persons are dropped).

    ``company_only`` (sequestration agents) accepts companies and banks but not buildings or
    condominiums, which otherwise appear as plaintiffs (unpaid fees).
    """
    seg = re.sub(r"\S+@\S+", " ", segment)
    seg = re.sub(r"^.*?\bPOR\s+(?:EL|LA)?\s*(?=BANCO|COOPERATIVA|CORPORACION|FONDO)", "", seg)
    marker = _COMPANY if company_only else ENTITY_MARKERS
    for piece in re.split(r"\s+Y\s+|\s+-\s+", seg):
        piece = _STOP.split(piece)[0] if not _STOP.match(piece) else ""
        m = marker.search(piece)
        if not m:
            continue
        end = m.end()
        tail = re.match(
            r"[A-Z0-9&.\s]{0,50}?(S\.?\s?A\.?\s?S\b\.?|S\.\s?A\b\.?|SAS\b|LTDA\b\.?)", piece[end:]
        )
        if tail and m.group(0).startswith(
            ("BANCO", "COOP", "CORP", "FUND", "FONDO", "FINAN", "FIDU", "COMPA")
        ):
            end += tail.end()
        name = _redact_name_runs(
            piece[:end] if _COMPANY.match(m.group(0)) and m.start() > 0 else piece
        )
        name = name.split("[PERSONA]")[-1]
        name = re.sub(r"^\s*(?:EL|LA|LOS|LAS)\s+", "", name).strip(" .,;:-\u2013")
        if not name or re.search(r"[\d#@]", name) or len(name) > 80 or len(name.split()) < 1:
            continue
        if not marker.search(name):
            continue
        return re.sub(r"\s+", " ", name)
    return None


def _party_entity(up: str, labels: str) -> str | None:
    m = re.search(
        rf"(?:{labels})\s*:?\s*(.{{3,160}}?)(?=\s(?:DEMANDAD|EJECUTAD|EN\s+CONTRA|"
        rf"CONTRA\b|RADICAD|FECHA|AVALU|PROCESO)|$)",
        up,
    )
    return _entity(m.group(1)) if m else None


def _link(raw: str) -> str | None:
    m = re.search(r"https?://[^\s\"'<>]+", raw)
    if not m:
        return None
    url = m.group(0).rstrip(".,;)")
    host = re.sub(r"^https?://", "", url).split("/")[0].lower()
    ok = ("teams.microsoft.com", "ramajudicial.gov.co", "lifesize", "meet.google.com")
    return url if any(h in host for h in ok) else None


_ADDR_GOOD = re.compile(
    r"\b(?:UBICAD|SITUAD|INMUEBLE|PREDIO|LOTE\b|APARTAMENTO|CASA\b|NOMENCLATURA|BIEN\s+OBJETO|"
    r"LOCAL\b|BODEGA|DIRECCION\s+DEL\s+(?:BIEN|INMUEBLE|PREDIO))"
)
_ADDR_BAD = re.compile(
    r"SECUESTRE|LOCALIZA|PALACIO|JUZGADO|NOTIFICACION|TELEFONO|CORREO|SEDE|CELULAR|LUGAR\s*:|"
    r"REPRESENTANTE|APODERAD|OFICINAS?\s+(?:DE|EN|UBICADA)|DIRECCION\s*:"
)


def _best_address(raw: str) -> tuple[str, str] | None:
    """Address of the property: the candidate with the best context (not the agent's office)."""
    up = _up(raw)
    best: tuple[int, str, str] | None = None
    best_score = -1
    for pos, matched, norm in find_addresses(raw):
        before = up[max(0, pos - 140) : pos]
        score = 2 * bool(_ADDR_GOOD.search(before[-90:]))
        bad = list(_ADDR_BAD.finditer(before))
        good = list(_ADDR_GOOD.finditer(before))
        if bad and (not good or bad[-1].start() > good[-1].start()):
            score -= 3
        if score > best_score:
            best, best_score = (pos, matched, norm), score
    if best is None or best_score < 0:
        return None
    return best[1], best[2]


def _property_municipality(up: str) -> str | None:
    """Municipality named as the property's location ('ubicado ... municipio de X')."""
    names = "|".join(sorted(CALDAS_MUNICIPALITIES, key=len, reverse=True))
    for m in re.finditer(
        rf"(?:MUNICIPIO|AREA\s+URBANA|AREA\s+RURAL)\s+(?:DEL?\s+)?(?:MUNICIPIO\s+DE\s+)?({names})\b",
        up,
    ):
        if not re.search(r"REGISTRO|INSTRUMENTOS|JUZGADO", up[max(0, m.start() - 60) : m.start()]):
            return m.group(1)
    return None


def _location(up: str, raw: str, court_span_end: int) -> tuple[str | None, str | None, str | None]:
    addr = _best_address(raw)
    vereda = None
    vm = re.search(
        r"\bVEREDA\s+([A-Z][A-Z\s]{2,40}?)(?=\s+DEL\b|\s+DE\s+LA\b|,|\.|\s+JURISDICCION)", up
    )
    if vm:
        vereda = re.sub(r"\s+", " ", vm.group(1)).strip()
    town = None
    best = None
    rest = up[court_span_end:]
    for name in CALDAS_MUNICIPALITIES:
        for m in re.finditer(rf"\b(?:MUNICIPIO\s+DE\s+|DE\s+|EN\s+)?{name}\b", rest):
            if best is None or m.start() < best:
                best, town = m.start(), name
            break
    return (addr[1] if addr else None), vereda, town


def extract(text: str, published_on: date | None) -> ExtractedNotice:
    """Extract the facts of one notice."""
    up = _up(text)
    n = ExtractedNotice()
    n.court, n.court_municipality = _court(up, text)
    court_end = up.find("JUZGADO") + len(n.court or "") if n.court else 0
    n.radicado = _radicado(up)
    n.process_type = _process_type(up)

    pos, d, how = _auction_date(up, published_on or date.today())
    if d is not None:
        t = _time_after(up, pos)
        n.auction_at = datetime.combine(d, t or time(0, 0), tzinfo=COT)
        if t is None:
            n.issues.append("auction_time_missing")
        if how:
            n.issues.append(how)
    n.link = _link(text)
    if n.link or re.search(r"\bVIRTUAL|\bLINK\b|TEAMS|LIFESIZE", up):
        n.modality = "virtual"
    elif re.search(r"PRESENCIAL|SEDE\s+DEL\s+JUZGADO|INSTALACIONES\s+DEL", up):
        n.modality = "presencial"

    n.matriculas = _matriculas(up)
    n.appraisal, several = _appraisal(up)
    n.base_pct, n.base_value = _base(up)
    n.assets = _asset_appraisals(up, n.matriculas)
    if n.assets:
        # Several registry numbers auctioned together, each with its own appraisal: the lot's
        # appraisal is their sum; a printed base would refer to one asset only, so it is
        # recomputed from the % and marked estimated.
        n.appraisal = sum(a["appraisal"] for a in n.assets)
        n.issues.append("appraisal_is_sum_of_assets")
        if n.base_pct:
            n.base_value = None
    elif several:
        n.issues.append("several_appraisal_values")
    if n.base_value:
        n.base_value_valuation = "observed"
    elif n.base_pct and n.appraisal:
        n.base_value = round(n.appraisal * n.base_pct / 100)
        n.base_value_valuation = "estimated"
    n.deposit_pct = _deposit(up)
    n.cadastral_code = _cadastral(up)
    n.address_norm, n.vereda, n.municipality = _location(up, text, court_end)
    addr = _best_address(text)
    n.address_raw = addr[0] if addr else None
    n.municipality = _property_municipality(up) or n.court_municipality or n.municipality
    n.property_kind, n.is_real_estate = _kind(up)
    n.share_pct = _share(up)
    sec = re.search(r"SECUESTRE\s*:?\s*(.{3,200})", up)
    n.secuestre_entity = _entity(sec.group(1)[:160], company_only=True) if sec else None
    n.plaintiff_entity = _party_entity(
        up, r"DEMANDANTES?|EJECUTANTES?|INSTAURAD\w*\s+POR|PROMOVID\w*\s+POR|ADELANTAD\w*\s+POR"
    )

    location_key = n.matriculas or n.cadastral_code or n.address_norm or n.vereda
    required = REQUIRED_REAL_ESTATE if n.is_real_estate else REQUIRED_OTHER
    for name in required:
        if name == "location_key":
            value = location_key
        elif name == "base":
            value = n.base_pct or n.base_value
        else:
            value = getattr(n, name)
        if not value:
            n.issues.append(f"missing_{name}")
    if n.is_real_estate and not n.radicado:
        n.issues.append("missing_radicado")
    return n


# --------------------------------------------------------------------------- redaction

_PARTY_LABEL = (
    r"DEMANDANTES?|DEMANDAD[OA]S?|EJECUTANTES?|EJECUTAD[OA]S?|CAUSANTES?|NOMBRE\s+DEL\s+SECUESTRE|"
    r"SECUESTRES?|CURADOR(?:A)?(?:\s+AD\s+LITEM)?|APODERAD[OA]S?|PROPIETARI[OA]S?|LIQUIDADOR(?:A)?|"
    r"DEUDOR(?:A|ES)?|ACREEDOR(?:A|ES)?|TITULAR(?:ES)?"
)


def redact(text: str) -> str:
    """Copy of a notice safe to store: no IDs, phones, personal e-mails, names or boundaries."""
    t = re.sub(r"\s+", " ", text)
    money: list[str] = []

    def keep_money(m: re.Match[str]) -> str:
        money.append(m.group(0))
        return f"\x00{len(money) - 1}\x00"

    t = _MONEY.sub(keep_money, t)
    # boundaries name neighbouring owners
    t = re.sub(
        r"(?i)(?:cuyos\s+|por\s+los\s+siguientes\s+|determinado\s+por\s+los\s+siguientes\s+)?"
        r"linderos.{0,2500}?(?=(?:inmueble\s+identificado|matr[ií]cula|folio|ficha|aval[uú]o|"
        r"c[oó]digo\s+catastral|clase\s*:|proceso\s*:|radicad|$))",
        "[LINDEROS OMITIDOS] ",
        t,
    )
    t = re.sub(r"#[^#]{0,2500}#", "[LINDEROS OMITIDOS]", t)

    def party(m: re.Match[str]) -> str:
        ent = _entity(_up(m.group(2)))
        return f"{m.group(1)}: " + (f"[ENTIDAD] {ent}. " if ent else "[PARTE]. ")

    t = re.sub(
        rf"(?i)\b({_PARTY_LABEL})\s*:\s*(.{{0,220}}?)(?=\s(?:[A-ZÁÉÍÓÚÑ][A-ZÁÉÍÓÚÑ ]{{2,40}}):|$)",
        party,
        t,
    )
    t = re.sub(
        r"(?i)\b(instaurad\w*|promovid\w*|adelantad\w*|iniciad\w*|interpuest\w*)\s+por\s+"
        r".{0,220}?(?=\s+en\s+contra|\s+contra\s|,|\.\s)",
        lambda m: f"{m.group(1)} por [PARTE]",
        t,
    )
    t = re.sub(
        r"(?i)\b(en\s+)?contra\s+(?:de\s+)?.{0,220}?(?=,|\.\s|\s+se\s+ha|\s+radicad|\s+dentro)",
        lambda m: f"{m.group(1) or ''}contra [PARTE]",
        t,
    )
    t = re.sub(
        r"(?i)\b(de\s+propiedad\s+(?:del|de\s+la|de)\s+(?:demandad[oa]|ejecutad[oa]|señor[a]?)?)"
        r"\s*.{0,120}?(?=[,.;]|\s+identificad)",
        lambda m: f"{m.group(1)} [PARTE]",
        t,
    )
    name = r"[A-ZÁÉÍÓÚÑ][A-Za-zÁÉÍÓÚÑáéíóúñ.]+(?:\s+[A-ZÁÉÍÓÚÑ][A-Za-zÁÉÍÓÚÑáéíóúñ.]+){1,4}"
    t = re.sub(
        rf"\b(señor(?:a|es|as)?|Sr\.|Sra\.|doctor(?:a)?|Dr\.|Dra\.)\s+{name}",
        r"\1 [PERSONA]",
        t,
        flags=re.I,
    )
    t = re.sub(rf"(?i)representante\s+legal\s+{name}", "representante legal [PERSONA]", t)
    t = re.sub(r"\(\s*Fdo\.?\s*\).*$", "(Fdo.) [FIRMA]", t, flags=re.I)
    t = re.sub(
        rf"{name}\s*[.,]?\s+(?=(?:Secretari[oa]|Juez|Jueza|Notari[oa]|Oficial\s+Mayor)\b)",
        "[FIRMA] ",
        t,
    )
    # identity numbers, phones, personal e-mails
    t = re.sub(
        r"(?i)\b(c\.?\s?c\.?|c[ée]dula(?:\s+de\s+ciudadan[ií]a)?|cedulad[oa]|nit|n\.i\.t\.?|"
        r"identificad[oa]s?\s+con|t\.?\s?i\.?|pasaporte)\b[^0-9$\x00]{0,40}[\d][\d.\-\s]{4,18}\d",
        lambda m: f"{m.group(1)} [ID]",
        t,
    )
    t = re.sub(r"(?<![\d\x00])\b\d{1,3}(?:\.\d{3}){2,3}(?:-\d)?\b", "[ID]", t)
    # bare 6-10 digit numbers (identity numbers written without dots); keeps registry numbers
    # (ddd-dddd), radicados (23 digits), cadastral codes and judicial accounts (>= 11 digits)
    t = re.sub(r"(?<![\d\-\u2013$.,/\x00])\b\d{6,10}\b(?![\d\-\u2013.,/])", "[ID]", t)
    t = re.sub(r"\b3\d{2}[\s\-]?\d{3}[\s\-]?\d{4}\b", "[TEL]", t)
    t = re.sub(r"\(?\b60\d\)?[\s\-]?\d{3}[\s\-]?\d{4}\b", "[TEL]", t)
    t = re.sub(
        r"[\w.+\-]+@[\w\-]+(?:\.[\w\-]+)+",
        lambda m: m.group(0) if m.group(0).lower().endswith("ramajudicial.gov.co") else "[EMAIL]",
        t,
    )
    t = _redact_name_runs(t)
    t = re.sub(r"\x00(\d+)\x00", lambda m: money[int(m.group(1))], t)
    return re.sub(r"\s+", " ", t).strip()


_VOCAB_FILE = Path(__file__).with_name("common_words.txt")
_CONNECTORS = {"DE", "DEL", "LA", "LAS", "LOS", "Y", "E", "SAN", "SANTA"}
_KEEP = {
    "COLOMBIA",
    "CALDAS",
    "AGRARIO",
    "BOGOTA",
    "MICROSOFT",
    "TEAMS",
    "LIFESIZE",
    "CENDOJ",
    "CGP",
    "ORIP",
    "SAS",
    "LTDA",
    "CIRCUITO",
    "MUNICIPAL",
    "CIVIL",
    "PROMISCUO",
    "FAMILIA",
    "PEQUENAS",
    "CAUSAS",
    "COMPETENCIA",
    "MULTIPLE",
    "EJECUCION",
    "SENTENCIAS",
    "SECRETARIA",
    "SECRETARIO",
    "PRIMERO",
    "SEGUNDO",
    "TERCERO",
    "CUARTO",
    "QUINTO",
    "SEXTO",
    "SEPTIMO",
    "OCTAVO",
    "NOVENO",
    "DECIMO",
    "SINGULAR",
    "EJECUTIVO",
    "HIPOTECARIO",
    "DIVISORIO",
    "MIXTO",
    "MINIMA",
    "CUANTIA",
    "MENOR",
    "MAYOR",
    "REMATE",
    "CARTEL",
    "AVISO",
    "EDICTO",
    "JUZGADO",
    "JUZGADOS",
    "REPUBLICA",
    "CONSEJO",
    "SUPERIOR",
    "JUDICATURA",
    "DISTRITO",
    "LICITACION",
    "APARTAMENTO",
    "PARQUEADERO",
    "GARAJE",
    "URBANIZACION",
    "CONJUNTO",
    "RESIDENCIAL",
    "CERRADO",
    "EDIFICIO",
    "TORRE",
    "BLOQUE",
    "MANZANA",
    "VEREDA",
    "SECTOR",
    "BARRIO",
    "CORREGIMIENTO",
    "KILOMETRO",
    "VIA",
    "AVENIDA",
    "CARRERA",
    "CALLE",
    "DIAGONAL",
    "TRANSVERSAL",
    "MATRICULA",
    "INMOBILIARIA",
    "FOLIO",
    "FICHA",
    "CATASTRAL",
    "AVALUO",
    "POSTURA",
    "ADMISIBLE",
    "POSTOR",
    "HABIL",
    "PROCESO",
    "DEMANDANTE",
    "DEMANDADO",
    "DEMANDADOS",
    "RADICADO",
    "SECUESTRE",
    "FIRMADO",
    "FECHA",
    "HORA",
    "JUEZ",
    "JUEZA",
    "GENERAL",
    "CODIGO",
    "LEY",
    "ARTICULO",
    "REGISTRO",
    "INSTRUMENTOS",
    "PUBLICOS",
    "OFICINA",
    "LUNES",
    "MARTES",
    "MIERCOLES",
    "JUEVES",
    "VIERNES",
    "SABADO",
    "DOMINGO",
    "UNO",
    "UN",
    "DOS",
    "TRES",
    "CUATRO",
    "CINCO",
    "SEIS",
    "SIETE",
    "OCHO",
    "NUEVE",
    "DIEZ",
    "ONCE",
    "DOCE",
    "TRECE",
    "CATORCE",
    "QUINCE",
    "DIECISEIS",
    "DIECISIETE",
    "DIECIOCHO",
    "DIECINUEVE",
    "VEINTE",
    "VEINTIUNO",
    "VEINTIDOS",
    "VEINTITRES",
    "VEINTICUATRO",
    "VEINTICINCO",
    "VEINTISEIS",
    "VEINTISIETE",
    "VEINTIOCHO",
    "VEINTINUEVE",
    "TREINTA",
    "MIL",
}


def _fold(word: str) -> str:
    word = unicodedata.normalize("NFKD", word)
    return "".join(c for c in word if not unicodedata.combining(c)).upper()


@lru_cache(maxsize=1)
def _vocab() -> frozenset[str]:
    words = _VOCAB_FILE.read_text(encoding="utf-8").split()
    towns = {_fold(w) for name in CALDAS_MUNICIPALITIES for w in name.split()}
    return frozenset(words) | frozenset(_KEEP) | towns | frozenset(MONTHS)


_ENTITY_SUFFIXES = {"SA", "SAS", "LTDA", "EU", "ESP", "SCA", "SC"}
_WORD = re.compile(r"[A-Za-zÁÉÍÓÚÑÜáéíóúñü][A-Za-zÁÉÍÓÚÑÜáéíóúñü.]*")


def _redact_name_runs(text: str) -> str:
    """Replace runs of >= 2 capitalised non-vocabulary words (likely person names)."""
    vocab = _vocab()
    out: list[str] = []
    last = 0
    tokens = list(_WORD.finditer(text))
    k = 0
    while k < len(tokens):
        run: list[re.Match[str]] = []
        unknown = 0
        j = k
        while j < len(tokens):
            tok = tokens[j]
            if run and text[run[-1].end() : tok.start()].strip() not in ("", ","):
                break
            word = tok.group(0).rstrip(".")
            folded = _fold(word)
            if folded.replace(".", "") in _ENTITY_SUFFIXES:
                break
            if not word[:1].isupper():
                break
            if folded in _CONNECTORS and run:
                run.append(tok)
                j += 1
                continue
            if folded in vocab or len(folded) < 3:
                break
            run.append(tok)
            unknown += 1
            j += 1
        while run and _fold(run[-1].group(0).rstrip(".")) in _CONNECTORS:
            run.pop()
        if unknown >= 2 and run:
            tail = text[run[-1].end() : run[-1].end() + 12].upper()
            if not re.match(r"\s*,?\s*(S\.?\s?A\.?\s?S|S\.\s?A\b|LTDA|SAS\b|SA\b)", tail):
                out.append(text[last : run[0].start()])
                out.append("[PERSONA]")
                last = run[-1].end()
            k = tokens.index(run[-1]) + 1
        else:
            k = max(j, k + 1)
    out.append(text[last:])
    return "".join(out)
