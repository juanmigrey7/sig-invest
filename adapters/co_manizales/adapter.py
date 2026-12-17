"""Manizales (Colombia) market adapter: registration entry point."""

from __future__ import annotations

from pathlib import Path

from core.interfaces import ProviderKind
from core.registry import Registry

MARKET = "co_manizales"


class MarketInfo:
    """Static facts about the market used by the core."""

    source_id = "co_manizales.meta"
    enabled = True
    country = "CO"
    currency = "COP"
    storage_crs = "EPSG:4326"
    metric_crs = "EPSG:9377"  # MAGNA-SIRGAS / Origen-Nacional
    metric_srid = 9377
    timezone = "America/Bogota"
    center = (-75.5138, 5.0689)
    bbox_wgs84 = (-75.65, 4.95, -75.35, 5.15)
    identifier_kinds = ("npn", "cadastral_code", "ficha", "nro_ficha", "id_ph2", "matricula")
    legend_file = Path(__file__).with_name("legend.yaml")
    interpretation_file = Path(__file__).with_name("interpretation.yaml")
    zones_file = Path(__file__).with_name("zones.yaml")
    valuation_file = Path(__file__).with_name("valuation.yaml")
    survey_file = Path(__file__).with_name("survey.yaml")


def _zoning():  # factories: providers are built lazily (no network at import time)
    from .zoning import ManizalesZoning

    return ManizalesZoning()


def _parcels():
    from .parcels import ManizalesParcels

    return ManizalesParcels()


def _rasters():
    from .rasters import ManizalesRasterSampler

    return ManizalesRasterSampler()


def _auctions():
    from .auctions.source import LaPatriaAuctionSource

    return LaPatriaAuctionSource()


def _rama_judicial():
    from .auctions.rama_judicial import RamaJudicialAuctionSource

    return RamaJudicialAuctionSource()


def _manual_notices():
    from .auctions.manual_notices import ManualNoticesSource

    return ManualNoticesSource()


def _auction_locator():
    from .auctions.locate import ManizalesAuctionLocator

    return ManizalesAuctionLocator()


def _manual_listings():
    from .listings.manual_csv import ManualCsvListings

    return ManualCsvListings()


def _listing_locator():
    from .listings.locate import ManizalesListingLocator

    return ManizalesListingLocator()


def _site_context():
    from .site_context import ManizalesSiteContext

    return ManizalesSiteContext()


def register(reg: Registry) -> None:
    """Register this market's providers in ``reg``."""
    reg.register(MARKET, ProviderKind.MARKET_INFO, "meta", MarketInfo())
    reg.register(MARKET, ProviderKind.ZONING, "pot", _zoning)
    reg.register(MARKET, ProviderKind.PARCEL_SOURCE, "cadastre", _parcels)
    reg.register(MARKET, ProviderKind.RASTER_SAMPLER, "landslide", _rasters)
    reg.register(MARKET, ProviderKind.AUCTION_SOURCE, "la_patria", _auctions)
    reg.register(MARKET, ProviderKind.AUCTION_SOURCE, "rama_judicial", _rama_judicial)
    reg.register(MARKET, ProviderKind.AUCTION_SOURCE, "avisos_manual", _manual_notices)
    reg.register(MARKET, ProviderKind.GEOCODER, "auction_locator", _auction_locator)
    reg.register(MARKET, ProviderKind.LISTING_SOURCE, "manual_csv", _manual_listings)
    reg.register(MARKET, ProviderKind.GEOCODER, "listing_locator", _listing_locator)
    reg.register(MARKET, ProviderKind.SITE_CONTEXT, "arcgis", _site_context)
