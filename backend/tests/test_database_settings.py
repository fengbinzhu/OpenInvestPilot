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


@pytest.mark.asyncio
@pytest.mark.parametrize("bundled", [False, True])
async def test_database_tls_accepts_legacy_ca_but_checks_issuer_and_hostname(
    tmp_path, monkeypatch, bundled
):
    import asyncio
    from datetime import UTC, datetime, timedelta

    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec

    now = datetime.now(UTC)
    domain = "mysql" if bundled else "db.example.invalid"

    def issue(name, issuer=None):
        key = ec.generate_private_key(ec.SECP256R1())
        subject = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, name)])
        cert = (
            x509.CertificateBuilder()
            .subject_name(subject)
            .issuer_name(issuer[1].subject if issuer else subject)
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(hours=1))
            .not_valid_after(now + timedelta(days=1))
            .add_extension(
                x509.BasicConstraints(ca=issuer is None, path_length=None),
                critical=False,
            )
        )
        if issuer:
            cert = cert.add_extension(
                x509.SubjectAlternativeName([x509.DNSName(domain)]), critical=False
            )
        result = cert.sign(issuer[0] if issuer else key, hashes.SHA256())
        path = tmp_path / (name + ".pem")
        path.write_bytes(result.public_bytes(serialization.Encoding.PEM))
        return key, result, path

    ca = issue("local-authority")
    other = issue("wrong-authority")
    key, _, leaf = issue(domain, ca)
    private = tmp_path / "server.key"
    private.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    server_ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server_ctx.load_cert_chain(leaf, private)

    async def reply(reader, writer):
        writer.write(b"ok")
        await writer.drain()
        writer.close()
        await writer.wait_closed()

    server = await asyncio.start_server(reply, "127.0.0.1", 0, ssl=server_ctx)
    port = server.sockets[0].getsockname()[1]
    monkeypatch.setenv("OIP_DB_HOST", "")
    monkeypatch.setenv("OIP_ENV", "production")
    monkeypatch.setenv("DATABASE_URL", f"mysql+asyncmy://{domain}/test")

    async def verify(path, hostname, source=False):
        prefix = "OIP_SOURCE_DB_" if source else "OIP_DB_"
        monkeypatch.setenv(prefix + "TLS", "bundled" if bundled else "verify_identity")
        monkeypatch.setenv(prefix + "CA", str(path))
        _, args = database_settings(
            f"mysql+asyncmy://{domain}/test" if source else None
        )
        ctx = args["ssl"]
        assert ctx.verify_mode == ssl.CERT_REQUIRED and ctx.check_hostname
        assert not ctx.verify_flags & ssl.VERIFY_X509_STRICT
        reader, writer = await asyncio.open_connection(
            "127.0.0.1", port, ssl=ctx, server_hostname=hostname
        )
        assert await reader.read() == b"ok"
        writer.close()
        await writer.wait_closed()

    original = ssl.create_default_context().verify_flags
    async with server:
        for source in (False,) if bundled else (False, True):
            await verify(ca[2], domain, source)
            with pytest.raises(ssl.SSLCertVerificationError):
                await verify(other[2], domain, source)
            with pytest.raises(ssl.SSLCertVerificationError, match="hostname|Hostname"):
                await verify(ca[2], "wrong.example.invalid", source)
    assert ssl.create_default_context().verify_flags == original
