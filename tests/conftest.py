"""Shared pytest fixtures."""

from __future__ import annotations

import os

import pytest


@pytest.fixture(scope="session")
def database_url() -> str:
    """URL of a PostGIS test database; integration tests skip when unset."""
    url = os.environ.get("SIG_TEST_DATABASE_URL")
    if not url:
        pytest.skip("SIG_TEST_DATABASE_URL not set")
    return url
