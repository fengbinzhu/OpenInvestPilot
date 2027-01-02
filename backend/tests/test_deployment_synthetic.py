"""Deployment boundaries, including requests through an unprivileged real nginx."""

import http.client
import ipaddress
import os
import re
import secrets
import shutil
import socket
import ssl
import subprocess
import sys
import threading
import time
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest
import yaml

DEPLOY = Path(__file__).resolve().parents[2] / "deploy"


def test_compose_exposure_and_logging():
    base = yaml.safe_load((DEPLOY / "docker-compose.yml").read_text())
    services = base["services"]
    for name, service in services.items():
        assert service["logging"] == {
            "driver": "local",
            "options": {"max-size": "10m", "max-file": "3"},
        }
        if name != "nginx":
            assert "ports" not in service
    assert services["nginx"]["ports"][0].startswith("127.0.0.1:")
    prod = (DEPLOY / "production.yml").read_text()
    assert "ports: !override" in prod
    assert (
        "!web/vendor/lightweight-charts-5.4.0/*"
        in (DEPLOY.parent / ".dockerignore").read_text()
    )
    overlay = yaml.safe_load(prod.replace("!override", ""))["services"]
    assert {k for k, v in overlay.items() if "ports" in v} == {"nginx"}
    assert overlay["nginx"]["ports"] == [
        "${OIP_BIND_ADDRESS:-127.0.0.1}:80:8080",
        "${OIP_BIND_ADDRESS:-127.0.0.1}:443:8443",
    ]
    assert overlay["nginx"]["user"] == "101:101"
    assert "network_mode" not in overlay["worker"]
    assert services["worker"]["network_mode"] == "none"
    worker = services["worker"]
    assert not set(worker["environment"]).intersection(
        {"OIP_DB_PASSWORD", "OIP_SECRET_KEY", "OIP_DB_HOST"}
    )
    assert all("strategies:" not in str(v) for v in worker["volumes"])
    assert base["networks"]["private"]["internal"]
    assert {k for k, v in services.items() if "front" in v.get("networks", [])} == {
        "nginx",
        "api",
        "mail",
        "evolve",
    }
    ext = (DEPLOY / "external-mysql.yml").read_text()
    assert "mysql: !reset null" in ext
    clients = yaml.safe_load(ext.replace("!reset", ""))["services"]
    assert clients.pop("mysql") is None
    assert set(clients) == {
        "api",
        "mail",
        "evolve",
        "daily",
        "queue",
        "migrate",
        "backup",
    }
    for client in clients.values():
        assert client["networks"] == ["db_out"]
        assert client["environment"]["OIP_DB_EXTERNAL"] == "1"
        assert client["volumes"][0].endswith(":/run/oip-ca:ro")


def test_automatic_backup_isolated_from_api_and_model_secrets():
    services = yaml.safe_load((DEPLOY / "docker-compose.yml").read_text())["services"]
    prod = yaml.safe_load(
        (DEPLOY / "production.yml").read_text().replace("!override", "")
    )["services"]
    job = services["backup"]
    assert job["profiles"] == ["backup"] and not prod["backup"]["profiles"]
    assert (
        job["environment"]["OIP_BACKUP_STATUS"]
        == prod["api"]["environment"]["OIP_BACKUP_STATUS"]
    )
    assert job["command"] == ["python", "-m", "scripts.online_backup"]
    assert not any(
        k.startswith(("OIP_MAIL_", "OIP_AI_", "OIP_SECRET")) for k in job["environment"]
    )
    assert (
        "strategies:/strategies:ro" in job["volumes"]
        and "backups:/backups" in job["volumes"]
    )
    assert "chart" not in str(job["volumes"])
    assert "oip.backup_status" in job["healthcheck"]["test"]
    key = next(
        v
        for v in job["volumes"]
        if isinstance(v, dict) and v.get("target") == "/run/secrets/oip-backup.key"
    )
    assert key["read_only"] and not key["bind"]["create_host_path"]
    assert all(
        "backup.key" not in str(s.get("volumes", []))
        for k, s in services.items()
        if k != "backup"
    )


def test_real_ip_only_trusts_cloudflare():
    config = (DEPLOY / "nginx-tls.conf").read_text()
    networks = re.findall(r"(?m)^\s*set_real_ip_from\s+([^;]+);", config)
    expected = [
        "173.245.48.0/20",
        "103.21.244.0/22",
        "103.22.200.0/22",
        "103.31.4.0/22",
        "141.101.64.0/18",
        "108.162.192.0/18",
        "190.93.240.0/20",
        "188.114.96.0/20",
        "197.234.240.0/22",
        "198.41.128.0/17",
        "162.158.0.0/15",
        "104.16.0.0/13",
        "104.24.0.0/14",
        "172.64.0.0/13",
        "131.0.72.0/22",
        "2400:cb00::/32",
        "2606:4700::/32",
        "2803:f800::/32",
        "2405:b500::/32",
        "2405:8100::/32",
        "2a06:98c0::/29",
        "2c0f:f248::/32",
    ]
    assert sorted(networks) == sorted(expected)
    assert all(ipaddress.ip_network(net).is_global for net in networks)
    assert "real_ip_header CF-Connecting-IP;" in config
    assert "real_ip_recursive off;" in config


class EchoVisitor(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(401 if self.path == "/api/me" else 200)
        self.send_header("X-Synthetic-URI", self.path)
        if self.path.startswith("/api/mail/unsubscribe"):
            self.send_header(
                "Content-Security-Policy", "form-action 'self'; frame-ancestors 'none'"
            )
            self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Length", "0")
        for name in ("X-Forwarded-For", "X-Real-IP", "CF-Connecting-IP"):
            self.send_header(name, self.headers.get(name, "missing"))
        self.end_headers()

    def log_message(self, *args):
        pass


@contextmanager
def nginx(tmp_path, tls):
    exe = os.environ.get("OIP_TEST_NGINX") or shutil.which("nginx")
    if not exe:
        pytest.skip("Set OIP_TEST_NGINX to run the local reverse-proxy tests")
    types = os.environ.get("OIP_TEST_MIME_TYPES", "/etc/nginx/mime.types")
    http_port, https_port = (_unused_port() for _ in range(2))
    with HTTPServer(("127.0.0.1", 0), EchoVisitor) as upstream:
        cfg = (DEPLOY / ("nginx-tls.conf" if tls else "nginx.conf")).read_text()
        cfg = (
            cfg.replace("/tmp/", f"{tmp_path}/")
            .replace("/dev/stdout", f"{tmp_path}/access.log")
            .replace("/dev/stderr", f"{tmp_path}/error.log")
            .replace("/etc/nginx/mime.types", types)
            .replace("/usr/share/nginx/html", str(DEPLOY.parent))
            .replace("/certs/", f"{tmp_path}/")
            .replace("api:8000", f"127.0.0.1:{upstream.server_port}")
            .replace("listen 8080", f"listen 127.0.0.1:{http_port}")
            .replace("listen 8443", f"listen 127.0.0.1:{https_port}")
        )
        if tls:
            subprocess.run(
                [
                    "openssl",
                    "req",
                    "-x509",
                    "-newkey",
                    "rsa:2048",
                    "-nodes",
                    "-days",
                    "1",
                    "-subj",
                    "/CN=localhost",
                    "-addext",
                    "subjectAltName=IP:127.0.0.1",
                    "-keyout",
                    "privkey.pem",
                    "-out",
                    "fullchain.pem",
                ],
                cwd=tmp_path,
                check=True,
                stderr=subprocess.DEVNULL,
            )
        config = tmp_path / "nginx.conf"
        config.write_text(cfg)
        command = [exe, "-p", str(tmp_path), "-e", "stderr", "-c", str(config)]
        subprocess.run([*command, "-t"], check=True)
        if tls:
            # Simulate a trusted edge on a second loopback address, in this copy only.
            config.write_text(
                cfg.replace(
                    "real_ip_header CF-Connecting-IP;",
                    "set_real_ip_from 127.0.0.2/32;\n    real_ip_header CF-Connecting-IP;",
                )
            )
        thread = threading.Thread(target=upstream.serve_forever, daemon=True)
        thread.start()
        proc = subprocess.Popen([*command, "-g", "daemon off;"])
        try:
            for _ in range(150):
                assert proc.poll() is None
                try:
                    with socket.create_connection(("127.0.0.1", http_port), timeout=1):
                        break
                except ConnectionRefusedError:
                    time.sleep(0.02)
            else:
                pytest.fail("nginx did not start")
            yield http_port, https_port
        finally:
            proc.terminate()
            proc.wait(timeout=5)
            upstream.shutdown()
            thread.join(timeout=2)


def _unused_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def test_nginx_plain_loopback(tmp_path):
    with nginx(tmp_path, False) as (port, _):
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=3)
        try:
            conn.request("GET", "/api/health", headers={"X-Forwarded-For": "192.0.2.1"})
            response = conn.getresponse()
            assert response.status == 200
            assert response.headers["X-Forwarded-For"] == "127.0.0.1"
        finally:
            conn.close()


def test_nginx_edge_and_direct_clients(tmp_path):
    with nginx(tmp_path, True) as (plain, tls):
        context = ssl.create_default_context(cafile=str(tmp_path / "fullchain.pem"))

        def request(
            peer, visitor, path="/api/health", host="openinvestpilot.ai", secure=True
        ):
            args = {"source_address": (peer, 0), "timeout": 3}
            if secure:
                conn = http.client.HTTPSConnection(
                    "127.0.0.1", tls, context=context, **args
                )
            else:
                conn = http.client.HTTPConnection("127.0.0.1", plain, **args)
            try:
                conn.request(
                    "GET",
                    path,
                    headers={
                        "Host": host,
                        "CF-Connecting-IP": visitor,
                        "X-Real-IP": "203.0.113.1",
                        "X-Forwarded-For": "203.0.113.2",
                    },
                )
                res = conn.getresponse()
                res.read()
                assert res.headers["Server"] == "nginx"
                assert res.headers["X-Frame-Options"] == "DENY"
                assert "frame-ancestors 'none'" in res.headers.get_all(
                    "Content-Security-Policy"
                )
                expected = (
                    "no-referrer"
                    if path.startswith("/api/")
                    else "strict-origin-when-cross-origin"
                )
                assert res.headers.get_all("Referrer-Policy") == [expected]
                assert res.headers["X-Content-Type-Options"] == "nosniff"
                if secure:
                    assert (
                        res.headers["Strict-Transport-Security"] == "max-age=31536000"
                    )
                return res
            finally:
                conn.close()

        for peer, visitor, actual in [
            ("127.0.0.2", "198.51.100.4", "198.51.100.4"),
            ("127.0.0.2", "2001:db8::42", "2001:db8::42"),
            ("127.0.0.2", "not-an-address", "127.0.0.2"),
            ("127.0.0.1", "198.51.100.4", "127.0.0.1"),
        ]:
            for route in ["/api/health", "/api/media/test", "/api/auth/register"]:
                res = request(peer, visitor, route)
                assert res.status == 200
                for name in ("X-Forwarded-For", "CF-Connecting-IP", "X-Real-IP"):
                    assert res.headers[name] == actual

        for secure in (False, True):
            res = request(
                "127.0.0.1",
                "192.0.2.1",
                "/hello?demo=1",
                "www.openinvestpilot.ai",
                secure,
            )
            assert res.status == 308
            assert res.headers["Location"] == "https://openinvestpilot.ai/hello?demo=1"
        for path, code in [
            ("/", 200),
            ("/privacy", 200),
            ("/terms", 200),
            ("/web/main.js", 200),
            ("/web/unknown", 404),
            ("/api/me", 401),
        ]:
            response = request("127.0.0.1", "192.0.2.11", path)
            assert response.status == code
            if path == "/":
                assert response.headers.get_all("Content-Security-Policy") == [
                    "frame-ancestors 'none'"
                ]
        for path in [
            "/api/auth/google/callback?state=demo%2B1",
            "/api/ai/openrouter/callback?state=demo%2B1",
            "/api/mail/unsubscribe?token=demo%2B1",
        ]:
            response = request("127.0.0.1", "192.0.2.11", path)
            assert (
                response.status == 200 and response.headers["X-Synthetic-URI"] == path
            )
            if "unsubscribe" in path:
                assert any(
                    "form-action 'self'" in csp
                    for csp in response.headers.get_all("Content-Security-Policy")
                )
        login = "/api/auth/login"
        assert request("127.0.0.2", "192.0.2.9", login).status == 200
        for i in range(18):
            direct = request("127.0.0.1", f"198.51.100.{i + 10}", login)
            edge = request("127.0.0.2", "192.0.2.9", login)
        assert direct.status == edge.status == 429
        assert request("127.0.0.2", "192.0.2.10", login).status == 200
    log = (tmp_path / "access.log").read_text()
    assert "demo=1" not in log and "demo%2B1" not in log
    assert "198.51.100.4 [" in log and "127.0.0.1 [" in log


def test_acceptance_matches_rds_version_without_production_data():
    raw = (DEPLOY / "acceptance.yml").read_text()
    overlay = yaml.safe_load(raw.replace("!override", ""))["services"]
    assert overlay["mysql"]["image"] == "mysql:8.0.36"
    assert all(port.startswith("127.0.0.1:") for port in overlay["mysql"]["ports"])
    assert "--fixtures" in overlay["migrate"]["command"][-1]
    assert "/pan1/AShare" not in raw
    for service in ("migrate", "api", "queue", "daily", "evolve", "worker"):
        assert any(
            "OIP_DATA_DIR" in str(mount) and ":/market:ro" in str(mount)
            for mount in overlay[service]["volumes"]
        )


def test_mysql_pool_budget_without_connecting():
    # Load the same engine configuration as the services in a fresh interpreter.
    # The deliberately nonexistent hostname is never resolved or connected to.
    check = subprocess.run(
        [
            sys.executable,
            "-c",
            (
                "from oip.db import engine; p=engine.pool; "
                "print(p.size(), p._max_overflow, p.checkedout())"
            ),
        ],
        env={
            **os.environ,
            "OIP_ENV": "production",
            "OIP_DB_EXTERNAL": "1",
            "OIP_DB_HOST": "db.example.invalid",
            "OIP_DB_PORT": "3306",
            "OIP_DB_NAME": "example",
            "OIP_DB_USER": "example",
            "OIP_DB_PASSWORD": secrets.token_hex(16),
            "OIP_DB_TLS": "verify_identity",
            "OIP_DB_CA": "",
        },
        text=True,
        capture_output=True,
        check=True,
    )
    size, overflow, opened = map(int, check.stdout.split())
    assert opened == 0 and size > 0 and overflow >= 0
    services = yaml.safe_load((DEPLOY / "docker-compose.yml").read_text())["services"]
    concurrency = services["api"]["environment"]["WEB_CONCURRENCY"]
    count = int(re.fullmatch(r"\$\{OIP_API_WORKERS:-(\d+)\}", concurrency)[1])
    assert count == 2
    clients = {
        key
        for key, service in services.items()
        if "OIP_DB_HOST" in service.get("environment", {})
    }
    assert clients == {"api", "mail", "queue", "daily", "evolve", "migrate", "backup"}
    assert services["backup"]["environment"]["OIP_BACKUP_SERVICE"] == "1"
    one = subprocess.run(
        check.args,
        env={
            **os.environ,
            "OIP_ENV": "production",
            "OIP_DB_EXTERNAL": "1",
            "OIP_DB_HOST": "db.example.invalid",
            "OIP_DB_PORT": "3306",
            "OIP_DB_NAME": "example",
            "OIP_DB_USER": "example",
            "OIP_DB_PASSWORD": secrets.token_hex(16),
            "OIP_DB_TLS": "verify_identity",
            "OIP_DB_CA": "",
            "OIP_BACKUP_SERVICE": "1",
        },
        text=True,
        capture_output=True,
        check=True,
    )
    assert list(map(int, one.stdout.split())) == [1, 0, 0]
    steady = count + len(clients - {"api", "migrate", "backup"})
    assert steady * size <= 30
    assert steady * (size + overflow) <= 90
    # Migrate runs Alembic and seed sequentially. Even if it overlapped with all
    # serving processes and a backup, at least 80% of the 600 slots stay free.
    assert steady * (size + overflow) + 1 <= 91
    assert (steady + 1) * (size + overflow) + 1 <= 120


def test_chart_mounts_are_read_only_outside_the_daily_publisher():
    config = yaml.safe_load((DEPLOY / "docker-compose.yml").read_text())
    assert config["volumes"]["charts"]["driver_opts"]["device"].endswith("/charts")
    for name, service in config["services"].items():
        volumes = service.get("volumes", [])
        indexes = [
            v
            for v in volumes
            if isinstance(v, dict) and v["target"].endswith("/raw/index")
        ]
        assert len(indexes) == int(name == "daily")
        if indexes:
            assert (
                indexes[0]["read_only"] and not indexes[0]["bind"]["create_host_path"]
            )
        factors = [
            v
            for v in volumes
            if isinstance(v, dict) and v["target"].endswith("/adjust_factor")
        ]
        charts = [v for v in volumes if isinstance(v, str) and ":/charts" in v]
        assert all(
            x["read_only"] and not x["bind"]["create_host_path"] for x in factors
        )
        assert len(factors) == (2 if name == "daily" else 0)
        if name in ("api", "daily"):
            assert service["environment"]["OIP_CHART_DIR"] == "/charts"
            assert charts == [
                "charts:/charts:ro" if name == "api" else "charts:/charts"
            ]
        else:
            assert not charts
