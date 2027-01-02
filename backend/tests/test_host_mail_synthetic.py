"""Only disposable credential files and a loopback STARTTLS server."""

import base64
import io
import os
import secrets
import socketserver
import ssl
import stat
import sys
import threading
from datetime import UTC, datetime, timedelta
from ipaddress import ip_address

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from test_deployment_host_synthetic import host_module

pytestmark = pytest.mark.skipif(os.name != "posix", reason="Linux host tools")


def save(path, text):
    path.write_text(text)
    path.chmod(0o600)


def sample(port):
    sender = secrets.token_hex(5) + "@example.test"
    secret = secrets.token_hex(6) + " $()#'&;"
    quoted = secret.replace("'", "\\'")
    return "\n".join(
        [
            "OIP_MAIL_HOST=127.0.0.1",
            f"OIP_MAIL_PORT={port}",
            "OIP_MAIL_SECURITY=starttls",
            f"OIP_MAIL_USER={sender}",
            f"OIP_MAIL_FROM={sender}",
            f"OIP_MAIL_PASSWORD='{quoted}'",
            "OIP_MAIL_DAILY=400",
            "OIP_DB_HOST=forbidden.invalid",
            "OIP_SECRET_KEY=" + secrets.token_hex(32),
            "OIP_TURNSTILE_SITE=never_copy",
            "OIP_TURNSTILE_SECRET=never_copy",
        ]
    ) + "\n", secret


def test_only_copy_validated_mail_subset(tmp_path, monkeypatch, capsys):
    helper = host_module("mail_tools")
    source, dest = tmp_path / "service.env", tmp_path / "preview-mail.env"
    monkeypatch.setattr(os, "environ", dict(os.environ))
    monkeypatch.setenv("OIP_MAIL_HOST", "unrelated.invalid")
    helper.configure_preview(tmp_path)
    assert "OIP_MAIL_HOST" not in os.environ
    original = "OIP_TURNSTILE_SITE=local_site\nOIP_TURNSTILE_SECRET=local_secret\n"
    save(dest, original)
    config, secret = sample(587)
    for bad in (
        "",
        config.replace("OIP_MAIL_PASSWORD=", "#"),
        config + "OIP_MAIL_PORT=25\n",
        "OIP_MAIL_HOST='invalid",
        config.replace("OIP_MAIL_DAILY=400", "OIP_MAIL_DAILY=0"),
    ):
        save(source, bad)
        with pytest.raises(ValueError):
            helper.sync(tmp_path)
        assert dest.read_text() == original
    save(source, config)
    source.chmod(0o640)
    with pytest.raises(ValueError):
        helper.sync(tmp_path)
    source.chmod(0o600)
    helper.sync(tmp_path)
    assert stat.S_IMODE(dest.stat().st_mode) == 0o600
    parsed = helper.CHECK["parse"](dest)
    assert set(parsed) == set(helper.MAIL + helper.TURNSTILE)
    assert parsed["OIP_MAIL_PASSWORD"] == secret
    assert original in dest.read_text() and source.read_text() == config
    assert "never_copy" not in dest.read_text()
    with monkeypatch.context() as patch:
        for key in helper.MAIL + helper.TURNSTILE:
            patch.setenv(key, "old")
        helper.configure_preview(tmp_path)
        assert os.environ["OIP_MAIL_PASSWORD"] == secret
        assert os.environ["OIP_TURNSTILE_SITE"] == "local_site"
    dest.chmod(0o644)
    with pytest.raises(ValueError):
        helper.configure_preview(tmp_path)
    dest.unlink()
    dest.symlink_to(source)
    with pytest.raises(OSError):
        helper.configure_preview(tmp_path)
    assert not any(capsys.readouterr())


class FakeSMTP(socketserver.StreamRequestHandler):
    def handle(self):
        self.connection.settimeout(4)
        self.wfile.write(b"220 local\r\n")
        secure = False
        while line := self.rfile.readline(8192):
            verb = line.split()[0].upper()
            if verb == b"EHLO":
                reply = (
                    b"250-local\r\n250 AUTH PLAIN"
                    if secure
                    else b"250-local\r\n250 STARTTLS"
                )
            elif verb == b"STARTTLS":
                self.wfile.write(b"220 ready\r\n")
                try:
                    sock = self.server.tls.wrap_socket(
                        self.connection, server_side=True
                    )
                except ssl.SSLError:
                    return
                self.rfile = sock.makefile("rb")
                self.wfile = sock.makefile("wb", buffering=0)
                secure = True
                continue
            elif verb == b"AUTH":
                self.server.auth_ok = (
                    secure
                    and base64.b64decode(line.split()[2]).split(b"\0")[-1]
                    == self.server.expected
                )
                reply = (
                    b"535 rejected"
                    if self.server.fail == "auth"
                    else b"235 authenticated"
                )
            elif verb == b"RCPT" and self.server.fail == "recipient":
                reply = b"550 refused"
            elif verb == b"DATA":
                self.wfile.write(b"354 proceed\r\n")
                while (part := self.rfile.readline(8192)) not in (b".\r\n", b""):
                    if part.startswith(b"To: "):
                        self.server.recipient = part[4:].strip()
                reply = b"250 accepted"
            elif verb == b"QUIT":
                self.wfile.write(b"221 bye\r\n")
                break
            else:
                reply = b"250 ok"
            self.wfile.write(reply + b"\r\n")


def server_cert(tmp_path, dns=None):
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "local")])
    now = datetime.now(UTC)
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .serial_number(x509.random_serial_number())
        .public_key(key.public_key())
        .not_valid_before(now - timedelta(hours=1))
        .not_valid_after(now + timedelta(hours=1))
        .add_extension(
            x509.SubjectAlternativeName(
                [x509.DNSName(dns) if dns else x509.IPAddress(ip_address("127.0.0.1"))]
            ),
            critical=False,
        )
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .sign(key, hashes.SHA256())
    )
    pub = tmp_path / "test.pem"
    pub.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    priv = tmp_path / "test.key"
    priv.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(pub, priv)
    return ctx, pub


def test_local_mail_trial(tmp_path, monkeypatch, capsys):
    helper = host_module("mail_tools")
    recipient = secrets.token_hex(10) + "@example.invalid"
    ctx, pub = server_cert(tmp_path)
    with socketserver.TCPServer(("127.0.0.1", 0), FakeSMTP) as server:
        server.tls = ctx
        config, secret = sample(server.server_address[1])
        server.expected = secret.encode()
        save(tmp_path / helper.SERVICE, config)
        save(tmp_path / helper.PREVIEW, config)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            for failure, label in [
                ("cert", "证书失败"),
                ("auth", "认证失败"),
                ("recipient", "被拒收"),
                ("", "SMTP 已接受"),
            ]:
                server.fail = failure
                with monkeypatch.context() as patch:
                    patch.setattr(sys, "stdin", io.StringIO(recipient + "\n"))
                    if failure != "cert":
                        patch.setenv("SSL_CERT_FILE", str(pub))
                    patch.setattr(os, "environ", dict(os.environ))
                    result = helper.main(
                        ["test"] if failure else ["test", helper.PREVIEW], tmp_path
                    )
                output = "".join(capsys.readouterr())
                assert (result == 0) == (not failure)
                assert label in output
                assert recipient not in output and secret not in output
            assert server.auth_ok and server.recipient == recipient.encode()
        finally:
            server.shutdown()
            thread.join()
    monkeypatch.setattr(sys, "stdin", io.StringIO(recipient + "\n"))
    monkeypatch.setattr(os, "environ", dict(os.environ))
    assert helper.main(["test"], tmp_path) == 1
    assert "连接失败" in capsys.readouterr().err
