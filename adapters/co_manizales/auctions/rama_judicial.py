"""Rama Judicial "Publicaciones Procesales": official auction notices (Avisos de Remate).

Route (explored 2026-12-14 from the owner's browser in Colombia; the cloud sandbox cannot
reach these hosts):

1. List. ``publicacionesprocesales.ramajudicial.gov.co`` is a Liferay portal. The list of
   one publication type is a plain GET on ``/web/publicaciones-procesales/inicio`` with the
   portlet parameters ``action=filterStructures``, ``idStructure=6098997`` (= "Remates"),
   ``idDepto=17`` (Caldas), optional ``idMuni`` (17001 = Manizales), ``cur`` (page) and
   ``delta`` (page size, 50 works). Each result is a ``div.efecto`` card with title,
   categories (``span.categoria-ep``: department, municipality, entity, speciality,
   ``Despacho: <12-digit code> - <name>``), ``p.publish-date`` and a "VER DETALLE" link
   carrying ``articleId``. Caldas had 504 "Remates" publications (Manizales 167) between
   2024-05-14 (portal start) and 2026-12-14.
2. Detail. ``jspPage=/META-INF/resources/detail.jsp`` + ``articleId`` lists the attached
   documents (``/documents/<group>/<folder>/<name>.pdf/<uuid>`` and
   ``/c/document_library/get_file?uuid=..&groupId=..``).
3. Documents. Most courts attach one PDF per auction notice. The Oficina de Ejecucion Civil
   Municipal de Manizales (despacho 170014303000, OECM) instead keeps ONE rolling index PDF
   ("Remates", e.g. ``1202-Remates.pdf``, Word-generated, text-based): a table of auction
   date + 23-digit radicado whose icons link to each notice PDF on the office's OneDrive
   (``etbcsj-my.sharepoint.com/:b:/g/personal/ofejcmma_cendoj_ramajudicial_gov_co/...``,
   anonymous share links). Notice files are named ``MMDD-<radicado>.pdf`` and are labelled
   forms (RADICADO, PROCESO, FECHA DEL REMATE, HORA, BASE DEL REMATE, AVALUO DEL BIEN,
   MATRICULA INMOBILIARIA, DESCRIPCION DEL BIEN, SECUESTRE ...).

The office's own site (``manizales.ramajudicial.gov.co/publicaciones/``, formerly
``190.217.24.112``) shows the case files ("Visualizar expedientes para remate") only after
login with a user the office issues on request; it is NOT automated here (personal account).

robots.txt (2026-12-14): publicacionesprocesales allows everything (``Disallow:`` empty);
etbcsj-my.sharepoint.com answers ``User-Agent: * / Disallow: /``, so the OneDrive notices
are NEVER downloaded by this code: each one goes to the manual queue (``unreadable``) with
its radicado, auction date and the file name to save it as; the owner downloads it in a
browser into ``data/avisos_manual/`` and ``manual_notices.ManualNoticesSource`` reads it.
Politeness: ``PoliteFetcher`` (>= 10 s between
requests, cache under ``data/raw/web/``, stop on 403/429/captcha). Notices carry personal
data (parties' names and ID numbers, sequestration agents' phones): the raw PDF stays in the
local cache only; records keep company plaintiffs and redacted text (see ``extract.redact``).
"""

from __future__ import annotations

import html
import logging
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date
from urllib.parse import urlencode, urljoin, urlsplit

from core.auctions.records import AuctionRecord
from core.extract.pdf import PdfText, is_pdf, pdf_text
from core.harvest.web import HarvestBlockedError, HarvestError, PoliteFetcher
from core.schemas.canonical import Source

from .extract import ExtractedNotice, extract, redact

logger = logging.getLogger(__name__)

PORTAL = "https://publicacionesprocesales.ramajudicial.gov.co"
INICIO = f"{PORTAL}/web/publicaciones-procesales/inicio"
PORTLET = (
    "co_com_avanti_efectosProcesales_PublicacionesEfectosProcesalesPortletV2_INSTANCE_BIyXQFHVaYaq"
)
REMATES_STRUCTURE = "6098997"
OECM_DESPACHO = "170014303000"
SHAREPOINT_HOST = "etbcsj-my.sharepoint.com"

_CARD_SPLIT = re.compile(r'<div[^>]*class="[^"]*\befecto\b[^"]*"', re.I)
_TAG = re.compile(r"<[^>]+>")
_DATE_ISO = re.compile(r"(\d{4})-(\d{2})-(\d{2})")
_DESPACHO = re.compile(r"Despacho\s*:\s*(\d{12})\s*-\s*([^<]+)", re.I)
_MUNI = re.compile(r"Municipio\s*:\s*([^<]+)", re.I)
_ARTICLE = re.compile(r"articleId=(\d+)")
_TOTAL = re.compile(r"de\s+([\d.]+)\s+resultados", re.I)
_DOC_LINK = re.compile(
    r'href="((?:https?://[^"/]+)?/(?:documents/\d+/\d+/[^"]+|c/document_library/get_file\?[^"]+))"',
    re.I,
)
_INDEX_ROW = re.compile(r"\b(\d{2})/(\d{2})/(\d{4})\s+(\d{23})\b")


def _text(fragment: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(_TAG.sub(" ", fragment))).strip()


def portlet_url(**params: str) -> str:
    """Portal URL with namespaced portlet parameters."""
    q = {"p_p_id": PORTLET, "p_p_lifecycle": "0", "p_p_state": "normal", "p_p_mode": "view"}
    q.update({f"_{PORTLET}_{k}": v for k, v in params.items()})
    return f"{INICIO}?{urlencode(q)}"


def list_url(
    depto: str,
    page: int,
    *,
    muni: str | None = None,
    despacho: str | None = None,
    delta: int = 50,
) -> str:
    """One page of "Remates" publications of a department (optionally a town / court)."""
    params = {
        "idStructure": REMATES_STRUCTURE,
        "action": "filterStructures",
        "idDepto": depto,
        "verTotales": "false",
        "cur": str(page),
        "delta": str(delta),
    }
    if muni:
        params["idMuni"] = muni
    if despacho:  # UNVERIFIED with filterStructures (verified with action=busqueda)
        params["idDespacho"] = despacho
    return portlet_url(**params)


def detail_url(article_id: str) -> str:
    """Detail page of one publication (documents table)."""
    return portlet_url(jspPage="/META-INF/resources/detail.jsp", articleId=article_id)


@dataclass(frozen=True)
class Publication:
    """One "Remates" publication on the portal."""

    article_id: str
    title: str
    published_on: date | None
    despacho_code: str | None
    despacho: str | None
    municipality: str | None

    @property
    def url(self) -> str:
        """Public URL of the publication's detail page."""
        return detail_url(self.article_id)

    @property
    def is_oecm_index(self) -> bool:
        """True for the OECM rolling index publication."""
        return self.despacho_code == OECM_DESPACHO


@dataclass(frozen=True)
class Document:
    """A file attached to a publication."""

    name: str
    url: str


def parse_list(page_html: str) -> tuple[list[Publication], int | None]:
    """Publications on one list page, plus the total result count when shown."""
    pubs: list[Publication] = []
    for card in _CARD_SPLIT.split(page_html)[1:]:
        art = _ARTICLE.search(card)
        if not art:
            continue
        title_m = re.search(r"titulo-publicacion[^>]*>(.*?)</div>", card, re.S | re.I)
        title = _text(title_m.group(1)) if title_m else ""
        text = html.unescape(card)
        dsp = _DESPACHO.search(text)
        muni = _MUNI.search(text)
        date_m = re.search(r"publish-date.*?</p>", card, re.S | re.I)
        iso = _DATE_ISO.search(_text(date_m.group(0))) if date_m else None
        pubs.append(
            Publication(
                article_id=art.group(1),
                title=title,
                published_on=date(int(iso[1]), int(iso[2]), int(iso[3])) if iso else None,
                despacho_code=dsp.group(1) if dsp else None,
                despacho=_text(dsp.group(2)) if dsp else None,
                municipality=_text(muni.group(1)) if muni else None,
            )
        )
    total = _TOTAL.search(_text(page_html))
    return pubs, (int(total.group(1).replace(".", "")) if total else None)


def parse_detail(page_html: str) -> list[Document]:
    """PDF documents attached to a publication (one entry per file name)."""
    docs: dict[str, Document] = {}
    for m in _DOC_LINK.finditer(page_html):
        href = html.unescape(m.group(1))
        url = urljoin(PORTAL, href)
        tail = page_html[m.end() : m.end() + 400]
        label = _text(tail.split("</a>")[0].split(">", 1)[-1]) if "</a>" in tail else ""
        path_name = urlsplit(url).path.rstrip("/").split("/")
        name = label or next((p for p in reversed(path_name) if p.lower().endswith(".pdf")), "")
        if not name.lower().endswith(".pdf"):
            name = next((p for p in reversed(path_name) if p.lower().endswith(".pdf")), name)
        if not name:
            continue
        # prefer the stable /documents/ path over get_file when both exist
        if name not in docs or "/documents/" in url:
            docs[name] = Document(html.unescape(name), url)
    return list(docs.values())


@dataclass(frozen=True)
class IndexRow:
    """One line of the OECM index: auction date and process number."""

    auction_on: date
    radicado: str


def parse_oecm_index(text: str) -> list[IndexRow]:
    """Rows ``dd/mm/yyyy  <23-digit radicado>`` of the OECM index PDF."""
    rows: list[IndexRow] = []
    for d, mth, y, rad in _INDEX_ROW.findall(text):
        try:
            row = IndexRow(date(int(y), int(mth), int(d)), rad)
        except ValueError:
            continue
        if row not in rows:
            rows.append(row)
    return rows


def notice_links(links: list[str]) -> list[str]:
    """OneDrive/SharePoint links to individual notice PDFs, in document order."""
    out: list[str] = []
    for url in links:
        host = urlsplit(url).netloc.lower()
        if host == SHAREPOINT_HOST and "/:b:/" in url and url not in out:
            out.append(url)
    return out


MANUAL_DIR = "data/avisos_manual"
MANUAL_REASON = (
    f"download manually into {MANUAL_DIR} "
    f"(robots.txt of {SHAREPOINT_HOST} disallows automated access)"
)


def manual_file_name(row: IndexRow) -> str:
    """Name to save an OECM notice as: ``MMDD-<radicado>.pdf`` (the office's own scheme)."""
    return f"{row.auction_on:%m%d}-{row.radicado}.pdf"


# Wording that only an auction notice carries (matched on accent-free uppercase text).
_AUCTION_CUE = re.compile(
    r"\b(?:AVISO|AVISOS|CARTEL|DILIGENCIA|AUDIENCIA|LICITACION)\s+(?:PUBLICA\s+)?DE\s+REMATE\b"
    r"|\bFECHA\s+(?:Y\s+HORA\s+)?DE(?:L|\s+LA)?\s+(?:DILIGENCIA\s+DE\s+)?REMATE\b"
    r"|\bBASE\s+(?:DEL|DE\s+LA|PARA\s+EL)\s+(?:REMATE|LICITACION)\b"
)


def _fold(text: str) -> str:
    return "".join(
        c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c)
    ).upper()


def has_auction_cue(text: str) -> bool:
    """True when the text uses auction-notice wording (AVISO DE REMATE, FECHA DEL REMATE...)."""
    return bool(_AUCTION_CUE.search(_fold(text)))


def is_notice(text: str, rec: AuctionRecord) -> bool:
    """Keep a document only if it reads like a notice or yields a radicado/appraisal/date.

    Portal guides and infographics attached to publications have none of these and would
    otherwise become empty records.
    """
    return (
        has_auction_cue(text)
        or bool(rec.radicado)
        or rec.appraisal is not None
        or rec.auction_at is not None
    )


# ------------------------------------------------------------------------------- source


@dataclass
class Unreadable:
    """A notice file that could not be read automatically (goes to the manual queue)."""

    publication: str
    document: str
    url: str
    reason: str
    radicado: str | None = None
    auction_on: str | None = None
    save_as: str | None = None  # file name to use in data/avisos_manual/


def dedup_key(n: ExtractedNotice, fallback: str) -> str:
    """Same identity scheme as La Patria, so both sources merge into one property."""
    mat = sorted(n.matriculas)[0] if n.matriculas else None
    if n.radicado:
        return f"rad:{n.radicado}|{mat or n.address_norm or n.cadastral_code or '-'}"
    place = mat or n.cadastral_code or n.address_norm
    if place:
        return f"loc:{n.municipality or '-'}|{place}"
    return f"notice:{fallback}"


def to_record(
    text: str,
    pub: Publication,
    doc_name: str,
    doc_url: str,
    *,
    index_row: IndexRow | None = None,
) -> AuctionRecord:
    """Extract one notice's text into a canonical, redacted record."""
    n = extract(text, pub.published_on)
    if index_row is not None:
        if not n.radicado:
            n.radicado = index_row.radicado
            n.issues = [i for i in n.issues if i != "missing_radicado"]
        elif n.radicado != index_row.radicado:
            n.issues.append("radicado_differs_from_index")
        if n.auction_at is not None and n.auction_at.date() != index_row.auction_on:
            n.issues.append("auction_date_differs_from_index")
    if not n.court and pub.despacho:
        n.court = pub.despacho
        n.issues = [i for i in n.issues if i != "missing_court"]
    code = f"rj:{pub.article_id}:{doc_name}"
    identifiers: dict[str, object] = {}
    if n.radicado:
        identifiers["radicado"] = n.radicado
    if n.matriculas:
        identifiers["matriculas"] = n.matriculas
    if n.cadastral_code:
        identifiers["cadastral_code"] = n.cadastral_code
    details = {
        k: v
        for k, v in {
            "court_municipality": n.court_municipality,
            "vereda": n.vereda,
            "secuestre_entity": n.secuestre_entity,
            "plaintiff_entity": n.plaintiff_entity,
            "assets": n.assets or None,
            "rj_article_id": pub.article_id,
            "rj_despacho_code": pub.despacho_code,
            "rj_document": doc_name,
            "document_url": doc_url,
            "extractor": "co_manizales.auctions.extract (rule-based v1) via rama_judicial",
        }.items()
        if v is not None
    }
    return AuctionRecord(
        dedup_key=dedup_key(n, code),
        notice_code=code,
        notice_url=pub.url,
        published_on=pub.published_on or date.today(),
        is_real_estate=n.is_real_estate,
        kind=n.property_kind,
        court=n.court,
        radicado=n.radicado,
        process_type=n.process_type,
        auction_at=n.auction_at,
        modality=n.modality,
        link=n.link,
        appraisal=n.appraisal,
        base_pct=n.base_pct,
        base_value=n.base_value,
        base_value_valuation=n.base_value_valuation,
        deposit_pct=n.deposit_pct,
        share_pct=n.share_pct,
        municipality=n.municipality,
        address_raw=n.address_raw,
        address_norm=n.address_norm,
        identifiers=identifiers,
        details=details,
        issues=list(n.issues),
        notice_text_redacted=redact(text),
    )


def split_notices(text: str) -> list[str]:
    """Split a PDF that holds several notices (one per "AVISO DE REMATE" heading)."""
    cuts = [m.start() for m in re.finditer(r"(?i)aviso\s+de\s+remate", text)]
    if len(cuts) <= 1:
        return [text]
    parts = [text[a:b] for a, b in zip(cuts, [*cuts[1:], len(text)], strict=True)]
    # headings repeated inside one notice (page headers) produce tiny parts: merge them back
    merged: list[str] = []
    for p in parts:
        if merged and len(p) < 400:
            merged[-1] += p
        else:
            merged.append(p)
    if merged and cuts[0] > 200:
        merged[0] = text[: cuts[0]] + merged[0]
    return merged


@dataclass
class RamaJudicialAuctionSource:
    """``AuctionSource`` over the Rama Judicial "Publicaciones Procesales" portal."""

    fetcher: PoliteFetcher = field(default_factory=lambda: PoliteFetcher(min_interval=10.0))
    depto: str = "17"
    muni: str | None = None
    max_pages: int = 6
    delta: int = 50
    unreadable: list[Unreadable] = field(default_factory=list)
    skipped_not_notice: int = 0

    source_id = "rj_pubproc"
    enabled = True
    source = Source(
        id="rj_pubproc",
        name="Rama Judicial - Publicaciones Procesales (avisos de remate)",
        kind="auction_notices",
        url=INICIO,
        access_method=(
            "html list + PDF documents (robots-checked, >= 10 s between requests, cached); "
            "OECM notices on OneDrive are listed for manual download (robots disallows bots)"
        ),
        terms_status=(
            "official public notices (publicity of judicial acts); portal robots.txt allows "
            "all, etbcsj-my.sharepoint.com disallows all (checked 2026-12-14); personal data "
            "dropped at parse time"
        ),
        risk="low",
        market="co_manizales",
    )

    # -- discovery -----------------------------------------------------------------------
    def publications(self, since: date, *, refresh: bool = True) -> list[Publication]:
        """ "Remates" publications published on or after ``since`` (newest first)."""
        out: list[Publication] = []
        for page in range(1, self.max_pages + 1):
            url = list_url(self.depto, page, muni=self.muni, delta=self.delta)
            pubs, total = parse_list(self.fetcher.get(url, use_cache=not refresh).text)
            if page == 1 and not pubs:
                raise ParserBreakError(f"no publications parsed from {url} (layout changed?)")
            logger.info("rj list page=%s items=%s total=%s", page, len(pubs), total)
            fresh = [p for p in pubs if p.published_on is None or p.published_on >= since]
            out.extend(fresh)
            if len(fresh) < len(pubs) or len(pubs) < self.delta:
                break
        # The OECM index is ONE rolling publication whose date may be older than ``since``
        # while its PDF keeps changing: always include its latest version.
        if not any(p.is_oecm_index for p in out):
            url = list_url(self.depto, 1, muni="17001", despacho=OECM_DESPACHO, delta=10)
            pubs, _ = parse_list(self.fetcher.get(url, use_cache=not refresh).text)
            oecm = [p for p in pubs if p.is_oecm_index]
            if oecm:
                out.append(oecm[0])
            else:
                logger.warning("OECM index publication not found")
        return out

    def documents(self, pub: Publication) -> list[Document]:
        """PDFs attached to a publication (detail page re-fetched: documents get replaced)."""
        page = self.fetcher.get(pub.url, use_cache=False)
        return [d for d in parse_detail(page.text) if d.name.lower().endswith(".pdf")]

    def _read(self, url: str) -> PdfText | str:
        """PDF text, or a reason string when the file is not a readable PDF."""
        try:
            f = self.fetcher.get_bytes(url)
        except HarvestBlockedError:
            raise  # 403/429/captcha: stop the whole run, never work around it
        except HarvestError as exc:
            return f"download failed: {exc}"
        if not is_pdf(f.content):
            return f"not a PDF ({f.content_type or 'unknown type'})"
        pt = pdf_text(f.content)
        if pt.error:
            return f"PDF error: {pt.error}"
        if pt.is_scanned:
            return "scanned PDF (no text layer): needs OCR or manual reading"
        return pt

    # -- extraction ----------------------------------------------------------------------
    def _from_oecm(self, pub: Publication, doc: Document, pt: PdfText) -> list[AuctionRecord]:
        rows = parse_oecm_index(pt.text)
        links = notice_links(pt.links)
        logger.info("OECM index %s: %s rows, %s notice links", doc.name, len(rows), len(links))
        # The notices live on OneDrive, whose robots.txt disallows bots: never fetched here.
        # Each link goes to the manual queue with what the owner needs to download it.
        for k, link in enumerate(links):
            row = rows[k] if k < len(rows) and len(rows) == len(links) else None
            self.unreadable.append(
                Unreadable(
                    pub.article_id,
                    doc.name,
                    link,
                    MANUAL_REASON,
                    row.radicado if row else None,
                    row.auction_on.isoformat() if row else None,
                    manual_file_name(row) if row else None,
                )
            )
        # rows without a matching link (counts differ): still list them for manual download
        if len(rows) != len(links):
            for row in rows:
                self.unreadable.append(
                    Unreadable(
                        pub.article_id,
                        doc.name,
                        doc.url,
                        MANUAL_REASON + "; link not paired, find it in the index PDF",
                        row.radicado,
                        row.auction_on.isoformat(),
                        manual_file_name(row),
                    )
                )
        return []

    def _keep(self, text: str, rec: AuctionRecord, out: list[AuctionRecord]) -> None:
        if is_notice(text, rec):
            out.append(rec)
        else:
            self.skipped_not_notice += 1

    def collect(self, since: date, *, refresh: bool = True) -> list[AuctionRecord]:
        """Extracted, redacted records of the notices published since ``since``."""
        self.unreadable = []
        self.skipped_not_notice = 0
        records: list[AuctionRecord] = []
        for pub in self.publications(since, refresh=refresh):
            for doc in self.documents(pub):
                read = self._read(doc.url)
                if isinstance(read, str):
                    self.unreadable.append(Unreadable(pub.article_id, doc.name, doc.url, read))
                    continue
                if pub.is_oecm_index or notice_links(read.links):
                    records.extend(self._from_oecm(pub, doc, read))
                    continue
                parts = split_notices(read.text)
                for k, part in enumerate(parts):
                    name = doc.name if len(parts) == 1 else f"{doc.name}#{k + 1}"
                    self._keep(part, to_record(part, pub, name, doc.url), records)
        logger.info(
            "rj collected records=%s unreadable=%s skipped_not_notice=%s",
            len(records),
            len(self.unreadable),
            self.skipped_not_notice,
        )
        return records


class ParserBreakError(RuntimeError):
    """The portal's layout no longer matches the parser."""
