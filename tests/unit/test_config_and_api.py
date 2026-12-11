from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from core.config import Settings


def test_llm_cost_cap_defaults_to_zero(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SIG_LLM_DAILY_COST_CAP_USD", raising=False)
    assert Settings(_env_file=None).llm_daily_cost_cap_usd == 0.0


def test_negative_cost_cap_rejected() -> None:
    with pytest.raises(ValueError):
        Settings(_env_file=None, llm_daily_cost_cap_usd=-1)


def test_health_reports_db_failure_without_crashing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SIG_DATABASE_URL", "postgresql+psycopg://x:x@127.0.0.1:1/none")
    from core.config import get_settings
    from core.db import session

    get_settings.cache_clear()
    session.get_engine.cache_clear()
    from core.api.app import create_app

    body = TestClient(create_app()).get("/health").json()
    assert body["database"]["ok"] is False
    assert "co_manizales" in body["markets"]
    get_settings.cache_clear()
    session.get_engine.cache_clear()
