"""The "Copiar anuncio a SIG" bookmarklet builds a manual.csv row from schema.org JSON-LD."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from adapters.co_manizales.listings.manual_csv import COLUMNS

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "viewer" / "tools" / "listing_row.js"
LD = [
    {
        "@context": "https://schema.org",
        "@type": "Product",
        "name": "Apartamento en venta",
        "offers": {
            "@type": "Offer",
            "price": "320.000.000",
            "priceCurrency": "COP",
            "itemOffered": {
                "@type": "Apartment",
                "numberOfRooms": 3,
                "numberOfBathroomsTotal": 2,
                "floorSize": {"@type": "QuantitativeValue", "value": "85", "unitCode": "MTK"},
                "address": {
                    "@type": "PostalAddress",
                    "streetAddress": "Calle 65 # 23-40",
                    "addressLocality": "Manizales",
                },
                "geo": {"@type": "GeoCoordinates", "latitude": 5.06, "longitude": -75.49},
            },
        },
    }
]


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
def test_bookmarklet_row_matches_template() -> None:
    page = {
        "url": "https://www.fincaraiz.com.co/apartamento-en-venta/192837465?x=1",
        "host": "www.fincaraiz.com.co",
        "title": "Apartamento en Venta, Palermo, Manizales - estrato 4",
        "h1": "",
        "today": "2026-12-14",
    }
    js = (
        f"require({json.dumps(str(SCRIPT))});"
        f"process.stdout.write(JSON.stringify([SigListingRow.COLS,"
        f"SigListingRow.buildRow({json.dumps(LD)},{json.dumps(page)})]));"
    )
    out = subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True)
    cols, row = json.loads(out.stdout)
    assert tuple(cols) == COLUMNS
    assert row == (
        "2026-12-14,fincaraiz,https://www.fincaraiz.com.co/apartamento-en-venta/192837465,"
        "192837465,apartamento,venta,320000000,,85,,3,2,,4,,Manizales,Calle 65 # 23-40,"
        "5.06,-75.49,,si"
    )
