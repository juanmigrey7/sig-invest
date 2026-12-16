"""Manual drop folder for OneDrive notices, and the not-a-notice filter (synthetic data)."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

from adapters.co_manizales.auctions import rama_judicial as rj
from adapters.co_manizales.auctions.manual_notices import ManualNoticesSource, row_from_name
from tests.unit.test_rama_judicial import LIST_HTML, NOTICE_LINES, SP1, make_pdf

RAD = "17001400300120240096800"
GUIDE_LINES = [
    "ABC del Ciudadano - Portal de la Rama Judicial",
    "Donde puedo consultar la informacion publicada en los micrositios?",
    "En la seccion de publicaciones procesales de cada despacho.",
]


def test_has_auction_cue_variants() -> None:
    assert rj.has_auction_cue("AVISO DE REMATE")
    assert rj.has_auction_cue("se llevará a cabo la diligencia de remate")
    assert rj.has_auction_cue("Fecha del remate: 14 de enero")
    assert rj.has_auction_cue("BASE DE LA LICITACIÓN: 70%")
    assert not rj.has_auction_cue("\n".join(GUIDE_LINES))


def test_is_notice_filters_portal_guides() -> None:
    pub = rj.parse_list(LIST_HTML)[0][0]
    guide = "\n".join(GUIDE_LINES)
    rec = rj.to_record(guide, pub, "UTDI_Portales_ABC.pdf", "https://x/doc.pdf")
    assert not rj.is_notice(guide, rec)
    # no cue words but a radicado: still kept (could be a terse notice)
    terse = f"Proceso {RAD} avaluo $100.000.000"
    assert rj.is_notice(terse, rj.to_record(terse, pub, "t.pdf", "https://x/t.pdf"))
    notice = "\n".join(NOTICE_LINES)
    assert rj.is_notice(notice, rj.to_record(notice, pub, "n.pdf", "https://x/n.pdf"))


def test_row_from_name_uses_queue_year_or_nearest_future() -> None:
    queue = {RAD: rj.IndexRow(date(2027, 1, 14), RAD)}
    assert row_from_name(f"0114-{RAD}", queue, date(2026, 12, 14)) == queue[RAD]
    other = "17001400300820250027700"
    assert row_from_name(f"0119-{other}", {}, date(2026, 12, 14)) == rj.IndexRow(
        date(2027, 1, 19), other
    )
    assert row_from_name(f"1220-{other}", {}, date(2026, 12, 14)).auction_on == date(2026, 12, 20)
    assert row_from_name("aviso escaneado", {}, date(2026, 12, 14)) is None
    assert row_from_name(f"1340-{other}", {}, date(2026, 12, 14)) is None


def test_manual_folder_end_to_end(tmp_path: Path) -> None:
    folder, inbox = tmp_path / "avisos_manual", tmp_path / "inbox"
    folder.mkdir()
    inbox.mkdir()
    queue = [
        {
            "publication": "187162765",
            "document": "1202-Remates.pdf",
            "url": SP1,
            "reason": rj.MANUAL_REASON,
            "radicado": RAD,
            "auction_on": "2027-01-14",
            "save_as": f"0114-{RAD}.pdf",
        }
    ]
    (inbox / "unreadable_rj_pubproc_20261214.json").write_text(json.dumps(queue), "utf-8")
    # the notice without a radicado line: the file name supplies it
    lines = [ln for ln in NOTICE_LINES if not ln.startswith("RADICADO")]
    (folder / f"0114-{RAD}.pdf").write_bytes(make_pdf(lines))
    (folder / "guia.pdf").write_bytes(make_pdf(GUIDE_LINES))
    (folder / "roto.pdf").write_bytes(b"<html>not a pdf</html>")

    src = ManualNoticesSource(folder=folder, inbox=inbox, today=date(2026, 12, 14))
    records = src.collect()
    assert len(records) == 1
    rec = records[0]
    assert rec.radicado == RAD
    assert rec.auction_at is not None and rec.auction_at.date() == date(2027, 1, 14)
    assert rec.notice_url == SP1
    assert rec.dedup_key == f"rad:{RAD}|100-52780"
    for secret in ("PEDRO", "PEREZ", "MARIA", "99999999", "88888888"):
        assert secret not in (rec.notice_text_redacted + str(rec.details)).upper()
    assert src.skipped_not_notice == 1
    assert [u.document for u in src.unreadable] == ["roto.pdf"]

    moved = src.on_stored()
    assert sorted(p.name for p in moved) == [f"0114-{RAD}.pdf", "guia.pdf"]
    assert sorted(p.name for p in folder.glob("*.pdf")) == ["roto.pdf"]
    assert (folder / "procesados" / f"0114-{RAD}.pdf").exists()
    # a second run finds nothing new
    assert src.collect() == [] and src.on_stored() == []
