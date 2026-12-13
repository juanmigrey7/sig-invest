"""Listing routes prepared but not active (they need the owner's accounts or a decision).

- ``EmailAlertListings``: parse saved-search alert e-mails (Fincaraíz / Properati /
  Metrocuadrado) from a dedicated free mailbox over IMAP. Needs: the owner creates the
  mailbox and the saved searches, and puts the IMAP app password in ``.env``
  (``SIG_ALERTS_IMAP_*``). User-initiated alerts: low legal risk.
- ``ProperatiHistorical``: one-off import of the public Properati Colombia dataset
  (2020-2021, Kaggle / BigQuery). Needs a Kaggle or Google account of the owner; licence
  UNVERIFIED until read.
- Fincaraíz automated reading: NOT built: its terms forbid scraping/bots (docs/SOURCES.md).
"""

from __future__ import annotations

from core.listings.records import ListingRecord


class EmailAlertListings:
    """Stub: IMAP reader of portal alert e-mails (not configured)."""

    source_id = "email_alerts"

    def collect(self) -> list[ListingRecord]:
        """Not active yet: see the module docstring for what the owner must provide."""
        raise NotImplementedError("e-mail alerts need a dedicated mailbox (docs/SOURCES.md)")


class ProperatiHistorical:
    """Stub: one-off import of the Properati 2020-21 dataset (not downloaded)."""

    source_id = "properati_dump"

    def collect(self) -> list[ListingRecord]:
        """Not active yet: see the module docstring for what the owner must provide."""
        raise NotImplementedError("Properati dataset needs the owner's Kaggle/BigQuery access")
