from __future__ import annotations

import pytest

from core.interfaces import ProviderKind
from core.registry import Registry, RegistryError, load_adapters


def test_register_and_get() -> None:
    reg = Registry()
    sentinel = object()
    reg.register("xx_test", ProviderKind.GEOCODER, "dummy", sentinel)
    assert reg.get("xx_test", ProviderKind.GEOCODER, "dummy") is sentinel
    assert reg.markets() == ["xx_test"]


def test_duplicate_registration_fails() -> None:
    reg = Registry()
    reg.register("xx_test", ProviderKind.GEOCODER, "dummy", object())
    with pytest.raises(RegistryError):
        reg.register("xx_test", ProviderKind.GEOCODER, "dummy", object())


def test_missing_provider_fails() -> None:
    with pytest.raises(RegistryError):
        Registry().get("nowhere", ProviderKind.ZONING, "none")


def test_list_filters_by_market_and_kind() -> None:
    reg = Registry()
    reg.register("a", ProviderKind.ZONING, "z", object())
    reg.register("b", ProviderKind.NOTIFIER, "n", object())
    assert reg.list(market="a") == [("a", ProviderKind.ZONING, "z")]
    assert reg.list(kind=ProviderKind.NOTIFIER) == [("b", ProviderKind.NOTIFIER, "n")]


def test_entry_point_adapters_load() -> None:
    reg = Registry()
    loaded = load_adapters(["co_manizales", "ae_dubai"], target=reg)
    assert set(loaded) == {"co_manizales", "ae_dubai"}
    assert "co_manizales" in reg.markets()


def test_unknown_adapter_is_reported() -> None:
    with pytest.raises(RegistryError):
        load_adapters(["zz_nowhere"], target=Registry())
