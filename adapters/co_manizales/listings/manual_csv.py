"""Manual listings: facts the owner copies from portals into a CSV (no automated reading).

File: ``data/listings/manual.csv`` (gitignored); columns as in ``manual_template.csv`` next to
this module. One row per sighting: re-listing the same ``url``/``listing_id`` on a later
``seen_on`` builds the asking-price history. Never write the seller's name or phone, photos
or the description: only the columns of the template are read.
"""

from __future__ import annotations

import csv
import logging
from datetime import date
from pathlib import Path

from adapters.co_manizales.address import normalize_address
from adapters.co_manizales.listings import normalize as nz
from core.listings.records import ListingRecord
from core.schemas.canonical import Source

logger = logging.getLogger(__name__)
ROOT = Path(__file__).resolve().parents[3]
DEFAULT_FILE = ROOT / "data" / "listings" / "manual.csv"
TEMPLATE = Path(__file__).resolve().parent / "manual_template.csv"
COLUMNS = (
    "seen_on", "portal", "url", "listing_id", "type", "operation", "price", "admin_fee",
    "area_built_m2", "area_land_m2", "rooms", "baths", "parking", "estrato", "barrio",
    "municipality", "address", "lat", "lon", "advertiser_company", "available",
)  # fmt: skip


def _int(text: str | None) -> int | None:
    value = nz.number(text)
    return int(value) if value is not None else None


def parse_row(row: dict[str, str], line: int) -> ListingRecord | None:
    """One CSV row -> ``ListingRecord`` (``None`` for blank rows)."""
    row = {k.strip().lower(): (v or "").strip() for k, v in row.items() if k}
    if not any(row.values()):
        return None
    issues: list[str] = []
    try:
        seen = date.fromisoformat(row.get("seen_on", ""))
    except ValueError:
        seen = date.today()
        issues.append("bad_seen_on")
    kind = nz.kind_of(row.get("type"))
    price = nz.money(row.get("price"))
    municipality = nz.municipality_of(row.get("municipality") or "Manizales")
    address = nz.strip_unit(row.get("address"))
    lat, lon = nz.number(row.get("lat")), nz.number(row.get("lon"))
    if lat is not None and not (4.0 < lat < 6.5 and -76.5 < (lon or 0) < -74.5):
        lat = lon = None
        issues.append("point_outside_caldas")
    rec = ListingRecord(
        portal=(row.get("portal") or "manual").lower(),
        listing_id=row.get("listing_id") or None,
        url=row.get("url") or None,
        seen_on=seen,
        kind=kind or "other",
        price=price,
        operation="rent" if nz.fold(row.get("operation")).startswith("ARR") else "sale",
        admin_fee=nz.money(row.get("admin_fee")),
        area_built_m2=nz.number(row.get("area_built_m2")),
        area_land_m2=nz.number(row.get("area_land_m2")),
        rooms=_int(row.get("rooms")),
        baths=_int(row.get("baths")),
        parking=_int(row.get("parking")),
        estrato=_int(row.get("estrato")),
        barrio=nz.fold(row.get("barrio")) or None,
        municipality=municipality,
        address_raw=address,
        address_norm=normalize_address(address) if address else None,
        lat=lat,
        lon=lon,
        advertiser_company=nz.company_or_none(row.get("advertiser_company")),
        available=nz.fold(row.get("available") or "SI") not in ("NO", "N", "FALSE", "0"),
    )
    if rec.estrato is not None and not 1 <= rec.estrato <= 6:
        rec.estrato = None
        issues.append("bad_estrato")
    for name, value in (("price", price), ("type", kind), ("municipality", municipality)):
        if not value:
            issues.append(f"missing_{name}")
    if not rec.url and not rec.listing_id:
        issues.append("missing_url_or_id")
    if not rec.area_m2:
        issues.append("missing_area")
    rec.issues = issues
    if issues:
        logger.info("manual listing line %d: %s", line, issues)
    return rec


class ManualCsvListings:
    """ListingSource over the owner's CSV."""

    source_id = "manual_listings"
    source = Source(
        id=source_id,
        name="Manual listings (copied by the owner from portals)",
        kind="listings",
        url=None,
        access_method="manual CSV (data/listings/manual.csv)",
        terms_status="manual consultation by a person; no automated access",
        risk="low",
        market="co_manizales",
    )

    def __init__(self, path: Path = DEFAULT_FILE) -> None:
        self.path = path

    def collect(self) -> list[ListingRecord]:
        """All rows of the CSV (UTF-8, comma or semicolon separated)."""
        if not self.path.exists():
            raise FileNotFoundError(
                f"{self.path} not found: copy {TEMPLATE.name} there and fill it in"
            )
        raw = self.path.read_text(encoding="utf-8-sig")
        dialect = csv.Sniffer().sniff(raw.splitlines()[0], delimiters=",;")
        out = []
        for i, row in enumerate(csv.DictReader(raw.splitlines(), dialect=dialect), start=2):
            rec = parse_row(row, i)
            if rec:
                out.append(rec)
        return out
