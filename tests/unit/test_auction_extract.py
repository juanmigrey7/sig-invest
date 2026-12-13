"""Auction-notice extraction, redaction (no personal data) and segmentation.

All notices here are synthetic: names and ID numbers are invented for the test.
"""

from __future__ import annotations

import json
from dataclasses import asdict
from datetime import date

import pytest

from adapters.co_manizales.address import normalize_address
from adapters.co_manizales.auctions.extract import extract, parse_money, redact
from adapters.co_manizales.auctions.la_patria import Issue, LaPatriaEdictos, parse_title_date
from adapters.co_manizales.auctions.source import to_record

FAKE_PEOPLE = ["PEDRO ANTONIO ZULUAGA QUINTERO", "Marcela Ospina Arango", "JHON FREDY CARDONA"]
FAKE_IDS = ["10.234.567", "1053789456", "24.361.370", "3104567890"]

NOTICE = (
    "CARTEL DE REMATE EL JUZGADO TERCERO CIVIL MUNICIPAL DE MANIZALES - (CALDAS) ANUNCIA Que "
    "dentro del proceso que a continuación se cita, se llevará a cabo la diligencia de remate "
    "del bien inmueble embargado, secuestrado y avaluado: PROCESO: EJECUTIVO HIPOTECARIO. "
    "RADICADO: 17001-40-03-003-2024-00123-00. DEMANDANTE: BANCO DAVIVIENDA S.A. NIT "
    "860.034.313-7. DEMANDADO: PEDRO ANTONIO ZULUAGA QUINTERO C.C. 10.234.567. "
    "AVALÚO: $320.500.000. FECHA DE REMATE: 22 DE ENERO DE 2027. HORA: 9:00 a.m. "
    "POSTURA ADMISIBLE: 70% DEL AVALÚO, ESTO ES, $224.350.000. POSTOR HÁBIL: Quien consigne "
    "el 40% del avalúo. LINK: https://teams.microsoft.com/l/meetup-join/abc . "
    "BIEN: APARTAMENTO 302 UBICADO EN LA CARRERA 23 No. 64A-25 DEL MUNICIPIO DE MANIZALES, "
    "con matrícula inmobiliaria No. 100-123456 y ficha catastral 0102000001230004000000000, "
    "cuyos linderos son: por el norte con predio de Marcela Ospina Arango, por el sur con "
    "la calle. SECUESTRE: JHON FREDY CARDONA cédula 1053789456 celular 3104567890 correo "
    "jhon.cardona@gmail.com, dirección Calle 20 No. 22-27 oficina 402. "
    "LUZ ELENA GIRALDO SECRETARIA."
)
PUBLISHED = date(2026, 12, 13)


def test_extracts_core_fields() -> None:
    n = extract(NOTICE, PUBLISHED)
    assert n.court == "JUZGADO TERCERO CIVIL MUNICIPAL DE MANIZALES"
    assert n.municipality == "MANIZALES"
    assert n.radicado == "17001400300320240012300"
    assert n.process_type == "ejecutivo_garantia_real"
    assert n.auction_at is not None
    assert n.auction_at.isoformat() == "2027-01-22T09:00:00-05:00"
    assert n.modality == "virtual"
    assert n.appraisal == 320_500_000
    assert (n.base_pct, n.base_value, n.base_value_valuation) == (70.0, 224_350_000, "observed")
    assert n.deposit_pct == 40.0
    assert n.matriculas == ["100-123456"]
    assert n.cadastral_code == "0102000001230004000000000"
    assert n.address_norm == "KR 23 64A 25"  # the property, not the agent's office
    assert n.property_kind == "apartment"
    assert n.is_real_estate
    assert n.plaintiff_entity is not None and "DAVIVIENDA" in n.plaintiff_entity
    assert n.secuestre_entity is None  # a natural person: never kept
    assert n.issues == []


def test_base_is_read_not_inferred() -> None:
    n = extract(
        NOTICE.replace("POSTURA ADMISIBLE: 70% DEL AVALÚO, ESTO ES, $224.350.000. ", ""), PUBLISHED
    )
    assert n.base_pct is None and n.base_value is None
    assert "missing_base" in n.issues


def test_base_value_computed_is_flagged_estimated() -> None:
    n = extract(NOTICE.replace(", ESTO ES, $224.350.000", ""), PUBLISHED)
    assert n.base_pct == 70.0
    assert n.base_value == 224_350_000
    assert n.base_value_valuation == "estimated"


def test_vehicle_is_not_real_estate() -> None:
    text = (
        "CARTEL REMATE JUZGADO CUARTO PROMISCUO MUNICIPAL DE LA DORADA ANUNCIA: remate del bien "
        "mueble consistente en una motocicleta marca X placas ABC12D. FECHA Y HORA DEL REMATE: "
        "DOS (02) DE FEBRERO DE 2027 A LAS 9:00 A.M. AVALÚO DEL BIEN: $6.800.000."
    )
    n = extract(text, PUBLISHED)
    assert not n.is_real_estate
    assert n.property_kind == "vehicle"
    assert n.auction_at is not None and n.auction_at.date() == date(2027, 2, 2)


@pytest.mark.parametrize(
    ("token", "value"),
    [
        ("$96.336.500", 96_336_500),
        ("$90.004.860.oo", 90_004_860),
        ("$1.922.495.248,80", 1_922_495_248),
        ("$2.300\u00b4780.000,00", 2_300_780_000),
    ],
)
def test_parse_money(token: str, value: int) -> None:
    assert parse_money(token.lstrip("$")) == value


def test_redaction_removes_people_and_ids() -> None:
    out = redact(NOTICE)
    for name in [*FAKE_PEOPLE, "LUZ ELENA GIRALDO"]:
        for part in name.split():
            assert part.upper() not in out.upper(), part
    for number in FAKE_IDS:
        assert number not in out
    assert "gmail" not in out
    assert "linderos" not in out.lower() or "[LINDEROS OMITIDOS]" in out
    # facts survive
    assert "$320.500.000" in out
    assert "100-123456" in out
    assert "DAVIVIENDA" in out


def test_record_has_no_personal_data() -> None:
    issue = Issue("99999", "EDICTOS 13 DE DICIEMBRE DE 2026", PUBLISHED)
    from adapters.co_manizales.auctions.la_patria import RawNotice

    rec = to_record(RawNotice("13-XII-26-H1", NOTICE, issue, 0), extract(NOTICE, PUBLISHED))
    dump = json.dumps(asdict(rec), default=str, ensure_ascii=False).upper()
    for name in FAKE_PEOPLE:
        for part in name.upper().split():
            assert part not in dump, part
    for number in FAKE_IDS:
        assert number not in dump
    assert rec.dedup_key == "rad:17001400300320240012300|100-123456"


def test_title_dates() -> None:
    assert parse_title_date("EDICTOS 13 DE DICIEMBRE DE 2026") == date(2026, 12, 13)
    assert parse_title_date("Edictos domingo 6 de diciembre de 2026") == date(2026, 12, 6)
    assert parse_title_date("EDICTOS 22 DE NOVIEMBREDE 2026") == date(2026, 11, 22)
    assert parse_title_date("Edictos julio 31 2026") == date(2026, 7, 31)
    assert parse_title_date("EDICTOS") is None


def test_segmentation_keeps_only_auctions() -> None:
    html = (
        "<html><body><h1>EDICTOS 13 DE DICIEMBRE DE 2026</h1><p>EMPLAZAMIENTOS</p>"
        "<p>EMPLAZA a herederos de alguien. 13-XII-26-H100001</p><p>REMATES</p>"
        f"<p>{NOTICE} 13-XII-26-H100002</p>"
        "<p>AVISO DE REMATE otro inmueble lote. 13-XII-26-H100003</p>"
        "<p>Ver todos los edictos</p></body></html>"
    )
    issue = Issue("1", "EDICTOS 13 DE DICIEMBRE DE 2026", PUBLISHED)
    notices = LaPatriaEdictos.segment(issue, html)
    assert [n.code for n in notices] == ["13-XII-26-H100002", "13-XII-26-H100003"]


@pytest.mark.parametrize(
    ("raw", "norm"),
    [
        ("CARRERA 3B No. 47-60, MANZANA 2", "KR 3B 47 60"),
        ("carrera 4 número 22 \u2013 10, Lote 15", "KR 4 22 10"),
        ("K 23 # 64 A - 25", "KR 23 64A 25"),
        ("Cra. 23 No 70A-12 apto 301", "KR 23 70A 12"),
        ("CALLE 48 BIS # 15-20", "CL 48 BIS 15 20"),
        ("Vereda San Isidro", None),
    ],
)
def test_normalize_address(raw: str, norm: str | None) -> None:
    assert normalize_address(raw) == norm


def test_normalize_cadastral_one_letter_types() -> None:
    assert normalize_address("C 66 8A 33", cadastral=True) == "CL 66 8A 33"
    assert normalize_address("D 30 31 22", cadastral=True) == "DG 30 31 22"
    assert normalize_address("C 66 8A 33") is None


MULTI_ASSET = """JUZGADO SEGUNDO CIVIL DEL CIRCUITO DE MANIZALES. AVISO DE REMATE. Radicado
17001310300220190001100. Se fija el veinte (20) de enero de dos mil veintisiete (2027) a las
nueve de la mañana (9:00 a.m.) para el remate de los inmuebles con folios de matrícula
inmobiliaria números 100-1111 y 100-2222. Se tendrá como valor de los bienes las siguientes
sumas: inmueble 100-1111, avalúo $300.000.000; inmueble 100-2222, avalúo $20.000.000. Será
postura admisible la que cubra el 70% del avalúo, previa consignación del 40%."""


def test_multi_asset_appraisals_are_kept_per_asset_and_summed() -> None:
    n = extract(MULTI_ASSET, date(2026, 12, 13))
    assert n.assets == [
        {"matricula": "100-1111", "appraisal": 300_000_000},
        {"matricula": "100-2222", "appraisal": 20_000_000},
    ]
    assert n.appraisal == 320_000_000
    assert n.base_value == 224_000_000 and n.base_value_valuation == "estimated"
    assert "appraisal_is_sum_of_assets" in n.issues
    assert "several_appraisal_values" not in n.issues
