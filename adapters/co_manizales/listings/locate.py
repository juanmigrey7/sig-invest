"""Place listings with the auction locator (cadastral address -> same block -> municipal seat)."""

from __future__ import annotations

from sqlalchemy import Connection

from adapters.co_manizales.auctions.locate import ManizalesAuctionLocator
from core.auctions.records import LocatedRecord
from core.listings.records import ListingRecord


class ManizalesListingLocator:
    """Locator for listings; Villamaría and other towns fall back to the municipal seat."""

    def __init__(self) -> None:
        self._inner = ManizalesAuctionLocator()

    def locate(self, conn: Connection, record: ListingRecord) -> LocatedRecord:
        """Best available location of ``record``."""
        return self._inner.locate(conn, record)  # type: ignore[arg-type]
