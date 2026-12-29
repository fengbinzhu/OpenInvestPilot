"""Connection policy used by both migrations and the long-running services."""

import secrets
import ssl

import pytest
from oip.config import database_settings
from oip.isolation import environment


def test_disposable_database_selection():
    import os

    from oip.db import engine
    from sqlalchemy.engine import make_url

    assert not os.getenv("OIP_DB_HOST")
    assert engine.url == make_url(os.environ["DATABASE_URL"])


def test_structured_connection(monkeypatch):
    password = secrets.token_hex(16) + "@:#/?$%&+ '\\"
    settings = {
        "OIP_DB_HOST": "db.example.invalid",
        "OIP_DB_PORT": "3307",
        "OIP_DB_USER": "client",
        "OIP_DB_PASSWORD": password,
        "OIP_DB_NAME": "app",
        "OIP_ENV": "production",
        "OIP_DB_TLS": "verify_identity",
    }
    for key, value in settings.items():
        monkeypatch.setenv(key, value)
    url, args = database_settings()
    assert (url.username, url.host, url.port, url.database) == (
        "client",
        "db.example.invalid",
        3307,
        "app",
    )
    assert url.password == password
    assert args["ssl"].verify_mode == ssl.CERT_REQUIRED
    assert args["ssl"].check_hostname
    assert "OIP_DB_PASSWORD" not in environment()
    monkeypatch.setenv("OIP_DB_CA", "missing-test-ca.pem")
    with pytest.raises(FileNotFoundError):
        database_settings()
    monkeypatch.setenv("OIP_DB_PORT", "invalid")
    with pytest.raises(ValueError, match="Invalid") as error:
        database_settings()
    assert password not in str(error.value)


@pytest.mark.parametrize("mode", ["", "disabled", "required", "verify_ca", "bundled"])
def test_external_production_requires_verification(monkeypatch, mode):
    monkeypatch.setenv("OIP_ENV", "production")
    monkeypatch.setenv("DATABASE_URL", "mysql+asyncmy://db.example.invalid/app")
    monkeypatch.setenv("OIP_DB_TLS", mode)
    with pytest.raises(ValueError, match="verify_identity"):
        database_settings()
    monkeypatch.setenv("DATABASE_URL", "mysql+asyncmy://mysql/app")
    monkeypatch.setenv("OIP_DB_EXTERNAL", "1")
    with pytest.raises(ValueError, match="verify_identity"):
        database_settings()


def test_internal_and_transfer_connections(monkeypatch):
    monkeypatch.setenv("OIP_ENV", "production")
    monkeypatch.setenv("DATABASE_URL", "mysql+asyncmy://mysql/app")
    assert not database_settings()[1]
    assert not database_settings("sqlite+aiosqlite:///:memory:")[1]
    source = "mysql+asyncmy://source.example.invalid/app"
    with pytest.raises(ValueError, match="OIP_SOURCE_DB_TLS"):
        database_settings(source)
    monkeypatch.setenv("OIP_SOURCE_DB_TLS", "verify_identity")
    assert database_settings(source)[1]["ssl"].check_hostname
