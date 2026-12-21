"""Release checks on synthetic data only."""

import pytest
from oip.api.system import attempts
from oip.runtime import validate
from test_api import client


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("OIP_DATA_DIR", ""),
        ("OIP_SECRET_KEY", ""),
        ("OIP_ENV", "production"),
        ("DATABASE_URL", "wrong"),
        ("OIP_AUTH_LIMIT", "zero"),
        ("OIP_STANDARD_START", "bad"),
        ("OIP_TIMEOUT", "0"),
        ("OIP_EQUITY_TOLERANCE", "inf"),
        ("OIP_DAILY_WORKERS", "1.2"),
        ("OIP_GENERATOR_CMD", "{}"),
        ("OIP_COLUMNS", "[]"),
    ],
)
def test_invalid_settings(monkeypatch, key, value):
    monkeypatch.setenv(key, value)
    with pytest.raises(ValueError):
        validate("api")


async def test_system_endpoints(monkeypatch, tmp_path):
    async with client() as c:
        monkeypatch.setenv("OIP_SHA", "a" * 40)
        assert (await c.get("/api/version")).json() == {
            "version": "1.0.0-rc1",
            "sha": "a" * 40,
        }
        assert (await c.get("/api/health")).status_code == 200
        monkeypatch.setenv("OIP_DATA_DIR", str(tmp_path))
        assert (await c.get("/api/health")).status_code == 503


@pytest.mark.parametrize("route", ["register", "login"])
async def test_auth_rate_limit(monkeypatch, route):
    attempts.clear()
    monkeypatch.setenv("OIP_AUTH_LIMIT", "1")
    try:
        async with client() as c:
            path = "/api/auth/" + route
            assert (await c.post(path, json={})).status_code == 400
            assert (await c.post(path, json={})).status_code == 429
    finally:
        attempts.clear()
