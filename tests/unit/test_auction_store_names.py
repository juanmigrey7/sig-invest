"""Inbox task file names must be valid on Windows (Rama Judicial codes contain ':')."""

from __future__ import annotations

from core.auctions.store import safe_filename


def test_colon_and_reserved_chars_are_replaced() -> None:
    name = safe_filename("rj:282932452:Aviso remate 1/2?.pdf")
    assert name == "rj_282932452_Aviso remate 1_2_.pdf"
    assert not any(c in name for c in '<>:"/\\|?*')


def test_empty_and_long_names() -> None:
    assert safe_filename("...") == "notice"
    assert len(safe_filename("x" * 500)) == 150
