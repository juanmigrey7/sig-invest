# ruff: noqa: E501  (HTML fixtures mirror the live markup)
"""Rama Judicial "Publicaciones Procesales" auction source (no network: mocked portal).

The HTML snippets mirror the structure seen on the live portal on 2026-12-14; the notice text
mirrors the OECM labelled form with FICTITIOUS names and numbers (no real personal data).
"""

from __future__ import annotations

from datetime import date
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import httpx

from adapters.co_manizales.auctions import rama_judicial as rj
from core.extract.pdf import is_pdf, pdf_text
from core.harvest.web import PoliteFetcher


def make_pdf(lines: list[str], links: list[str] | None = None) -> bytes:
    """Minimal one-page text PDF (Helvetica) with optional URI link annotations."""
    esc = [ln.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)") for ln in lines]
    stream = "BT /F1 10 Tf 50 780 Td 14 TL " + " ".join(f"({t}) Tj T*" for t in esc) + " ET"
    links = links or []
    objs: list[str] = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        "",  # page, filled below
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        f"<< /Length {len(stream)} >>\nstream\n{stream}\nendstream",
    ]
    annot_ids = []
    for k, url in enumerate(links):
        objs.append(
            f"<< /Type /Annot /Subtype /Link /Rect [50 {700 - 20 * k} 150 {715 - 20 * k}] "
            f"/A << /S /URI /URI ({url}) >> >>"
        )
        annot_ids.append(len(objs))
    annots = f"/Annots [{' '.join(f'{i} 0 R' for i in annot_ids)}]" if annot_ids else ""
    objs[2] = (
        "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 842] "
        f"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R {annots} >>"
    )
    out = b"%PDF-1.4\n"
    offsets = []
    for i, body in enumerate(objs, start=1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n{body}\nendobj\n".encode("latin-1")
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
    for off in offsets:
        out += f"{off:010d} 00000 n \n".encode()
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF".encode()
    return out


def card(article: str, title: str, despacho: str, muni: str, published: str) -> str:
    return f"""
<div class="efecto">
  <div class="titulo-publicacion fa fa-thin fa-hand-point-right"><a href="#">{title}</a></div>
  <div class="categorias-resumen"><b>Categor&iacute;as</b>
    <span class="categoria-ep">Tipo de publicaci&oacute;n:Remates</span>
    <span class="categoria-ep">Departamento: CALDAS</span>
    <span class="categoria-ep">Municipio:{muni}</span>
    <span class="categoria-ep">Entidad:JUZGADO DE CIRCUITO</span>
    <span class="categoria-ep">Especialidad:CIVIL</span>
    <span class="categoria-ep">Despacho:{despacho}</span>
  </div>
  <div class="fecha-pub"><p class="publish-date"><i></i>Fecha de Publicaci&oacute;n: {published}</p></div>
  <div class="row"><div class="boton-detalle col-md-12">
    <a class="btn btn-round btn-high" href="{rj.INICIO}?p_p_id={rj.PORTLET}&amp;_{rj.PORTLET}_jspPage=%2FMETA-INF%2Fresources%2Fdetail.jsp&amp;_{rj.PORTLET}_articleId={article}">VER DETALLE</a>
  </div></div>
</div>"""


LIST_HTML = (
    "<html><body>"
    + card(
        "290150384",
        "Remate 30 De Marzo De 2027",
        "170013103005 - JUZGADO 005 CIVIL DEL CIRCUITO DE MANIZALES",
        "MANIZALES",
        "2026-12-09",
    )
    + card(
        "187162765",
        "REMATES",
        "170014303000 - OFICINA DE EJECUCI&Oacute;N CIVIL MUNICIPAL DE MANIZALES",
        "MANIZALES",
        "2026-12-02",
    )
    + card(
        "100000001",
        "Remate viejo",
        "170013103001 - JUZGADO 001 CIVIL DEL CIRCUITO DE MANIZALES",
        "MANIZALES",
        "2026-10-01",
    )
    + "<p>Mostrando el intervalo 1 - 3 de 3 resultados.</p></body></html>"
)


def detail_html(name: str, path: str) -> str:
    return f"""<html><body><h2>Publicaci&oacute;n</h2>
<table><tr><td><a href="/c/document_library/get_file?uuid=abc&amp;groupId=1">{name}</a></td>
<td>09-dic-2026 10:28:51</td></tr></table>
<a href="{path}?t=1">VER REMATES</a></body></html>"""


SP1 = "https://etbcsj-my.sharepoint.com/:b:/g/personal/ofejcmma_cendoj_ramajudicial_gov_co/AAA?e=x1"
SP2 = "https://etbcsj-my.sharepoint.com/:b:/g/personal/ofejcmma_cendoj_ramajudicial_gov_co/BBB?e=x2"
INDEX_LINES = [
    "AVISOS DE REMATE",
    "JUZGADOS 1 Y 2 DE EJECUCION CIVIL MUNICIPAL MANIZALES",
    "FECHA RADICADO AVISO DE REMATE",
    "ENERO 2027",
    "14/01/2027 17001400300120240096800",
    "19/01/2027 17001400300820250027700",
]
NOTICE_LINES = [
    "AVISO DE REMATE",
    "JUZGADO SEGUNDO DE EJECUCION CIVIL MUNICIPAL DE MANIZALES",
    "AVISA:",
    "Que dentro del proceso que se relaciona a continuacion, se llevara a cabo la diligencia",
    "de remate sobre los bienes embargados, secuestrados y avaluados:",
    "RADICADO: 17001400300120240096800",
    "PROCESO: Ejecutivo con Titulo Hipotecario",
    "DEMANDANTE: PEDRO PEREZ GOMEZ",
    "NIT/CEDULA: 99999999",
    "DEMANDADOS: MARIA RODRIGUEZ LOPEZ",
    "NIT/CEDULA: 88888888",
    "FECHA DEL REMATE: 14 enero de 2027",
    "HORA: 9:00 A.M",
    "LINK DE INGRESO A LA DILIGENCIA DE REMATE: https://n9.cl/abcde",
    "BASE DEL REMATE: 70% DEL AVALUO DEL BIEN",
    "POSTOR HABIL: QUIEN CONSIGNE PREVIAMENTE EL 40% DEL VALOR TOTAL DEL AVALUO",
    "DURACION: UNA HORA",
    "AVALUO DEL BIEN: $132.914.805",
    "MATRICULA INMOBILIARIA: 100-52780",
    "DESCRIPCION DEL BIEN OBJETO DE REMATE: Se trata de un inmueble ubicado cra 36 No 60-25",
    "del municipio de Manizales, las demas especificaciones en el certificado de tradicion.",
    "SECUESTRE: Juan Ejemplo - Administraciones Ejemplo SAS con correo ejemplo@gmail.com",
    "y numero telefonico 300 000 0000",
]


def test_parse_list_and_urls() -> None:
    pubs, total = rj.parse_list(LIST_HTML)
    assert total == 3
    assert [p.article_id for p in pubs] == ["290150384", "187162765", "100000001"]
    oecm = pubs[1]
    assert oecm.is_oecm_index and oecm.published_on == date(2026, 12, 2)
    assert oecm.despacho == "OFICINA DE EJECUCIÓN CIVIL MUNICIPAL DE MANIZALES"
    assert pubs[0].municipality == "MANIZALES"
    q = parse_qs(urlsplit(rj.list_url("17", 2, muni="17001")).query)
    assert q[f"_{rj.PORTLET}_idStructure"] == ["6098997"]
    assert q[f"_{rj.PORTLET}_cur"] == ["2"] and q[f"_{rj.PORTLET}_idMuni"] == ["17001"]
    assert "articleId=187162765" in oecm.url


def test_parse_detail_prefers_documents_path() -> None:
    docs = rj.parse_detail(
        detail_html("1202-Remates.pdf", "/documents/6098902/8649160/1202-Remates.pdf/uuid-1")
    )
    assert len(docs) == 1
    assert docs[0].name == "1202-Remates.pdf"
    assert docs[0].url.startswith(rj.PORTAL + "/documents/6098902/")


def test_index_rows_links_and_manual_name() -> None:
    rows = rj.parse_oecm_index("\n".join(INDEX_LINES))
    assert rows == [
        rj.IndexRow(date(2027, 1, 14), "17001400300120240096800"),
        rj.IndexRow(date(2027, 1, 19), "17001400300820250027700"),
    ]
    links = rj.notice_links(["https://manizales.ramajudicial.gov.co/publicaciones/", SP1, SP2, SP1])
    assert links == [SP1, SP2]
    assert rj.manual_file_name(rows[0]) == "0114-17001400300120240096800.pdf"


def test_pdf_text_reads_text_and_links() -> None:
    pdf = make_pdf(INDEX_LINES, [SP1, SP2])
    assert is_pdf(pdf)
    pt = pdf_text(pdf)
    assert pt.error is None and not pt.is_scanned
    assert "17001400300120240096800" in pt.text
    assert pt.links == [SP1, SP2]
    broken = pdf_text(b"%PDF-1.4 garbage")
    assert broken.error or broken.is_scanned


def test_notice_record_drops_personal_data() -> None:
    pub = rj.parse_list(LIST_HTML)[0][1]
    row = rj.IndexRow(date(2027, 1, 14), "17001400300120240096800")
    rec = rj.to_record("\n".join(NOTICE_LINES), pub, "1202-Remates.pdf#1", SP1, index_row=row)
    assert rec.radicado == "17001400300120240096800"
    assert rec.identifiers["matriculas"] == ["100-52780"]
    assert rec.appraisal == 132_914_805
    assert rec.base_pct == 70.0
    assert rec.base_value == round(132_914_805 * 0.7)
    assert rec.base_value_valuation == "estimated"
    assert rec.auction_at is not None and rec.auction_at.date() == date(2027, 1, 14)
    assert rec.auction_at.hour == 9
    assert rec.dedup_key == "rad:17001400300120240096800|100-52780"
    assert "auction_date_differs_from_index" not in rec.issues
    blob = rec.notice_text_redacted + str(rec.details)
    for secret in ("PEDRO", "PEREZ", "MARIA", "RODRIGUEZ", "99999999", "88888888", "300 000"):
        assert secret not in blob.upper()


def test_collect_end_to_end_with_mocked_portal(tmp_path: Path) -> None:
    index_pdf = make_pdf(INDEX_LINES, [SP1, SP2])
    notice_pdf = make_pdf(NOTICE_LINES)
    court_pdf = make_pdf(
        [
            ln.replace("SEGUNDO DE EJECUCION CIVIL MUNICIPAL", "QUINTO CIVIL DEL CIRCUITO")
            .replace("17001400300120240096800", "17001310300520190015000")
            .replace("100-52780", "100-12345")
            for ln in NOTICE_LINES
        ]
    )
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        seen.append(url)
        path = request.url.path
        if path == "/robots.txt":
            return httpx.Response(
                404 if "sharepoint" in url else 200, text="User-Agent: *\nDisallow:\n"
            )
        if "sharepoint" in url:
            if "AAA" in url:
                assert "download=1" in url
                return httpx.Response(
                    200, content=notice_pdf, headers={"content-type": "application/pdf"}
                )
            return httpx.Response(
                200, text="<html>viewer</html>" + "x" * 30000, headers={"content-type": "text/html"}
            )
        if path.endswith("/inicio"):
            q = request.url.params
            aid = q.get(f"_{rj.PORTLET}_articleId")
            if aid == "187162765":
                return httpx.Response(
                    200, text=detail_html("1202-Remates.pdf", "/documents/1/2/1202-Remates.pdf/u1")
                )
            if aid == "290150384":
                return httpx.Response(
                    200, text=detail_html("2019-150.pdf", "/documents/1/3/2019-150.pdf/u2")
                )
            return httpx.Response(200, text=LIST_HTML)
        if path.startswith("/documents/1/2/"):
            return httpx.Response(
                200, content=index_pdf, headers={"content-type": "application/pdf"}
            )
        if path.startswith("/documents/1/3/"):
            return httpx.Response(
                200, content=court_pdf, headers={"content-type": "application/pdf"}
            )
        return httpx.Response(404)

    fetcher = PoliteFetcher(
        cache_dir=tmp_path,
        min_interval=10.0,
        transport=httpx.MockTransport(handler),
        sleep=lambda s: None,
    )
    src = rj.RamaJudicialAuctionSource(fetcher=fetcher, max_pages=1)
    records = src.collect(date(2026, 11, 30))
    # OneDrive notices are never downloaded (robots.txt disallows): manual queue only
    assert [r.dedup_key for r in records] == ["rad:17001310300520190015000|100-12345"]
    assert not any("sharepoint" in s for s in seen)
    assert [(u.url, u.radicado, u.save_as) for u in src.unreadable] == [
        (SP1, "17001400300120240096800", "0114-17001400300120240096800.pdf"),
        (SP2, "17001400300820250027700", "0119-17001400300820250027700.pdf"),
    ]
    assert all(
        u.reason.startswith("download manually into data/avisos_manual") for u in src.unreadable
    )
    assert src.skipped_not_notice == 0
    # the October publication is older than ``since``: its detail page was never requested
    assert not any("100000001" in s for s in seen)
