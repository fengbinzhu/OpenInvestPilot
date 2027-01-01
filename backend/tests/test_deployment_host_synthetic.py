"""Host-side deployment checks use only disposable files and unprivileged processes."""

import hashlib
import importlib.util
import json
import os
import secrets
import stat
import subprocess
from pathlib import Path

import pytest

HOST = Path(__file__).resolve().parents[2] / "deploy/host"
pytestmark = pytest.mark.skipif(os.name != "posix", reason="Linux host tools")


def host_module(name):
    spec = importlib.util.spec_from_file_location(name, HOST / (name + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def bundle(root):
    manifest = json.dumps(
        {
            "files": {"module.so": hashlib.sha256(b"test").hexdigest()},
            "abi": "cp313",
            "format": 1,
        }
    ).encode()
    engine = root / "engine" / hashlib.sha256(manifest).hexdigest()
    engine.mkdir(parents=True)
    engine.parent.chmod(0o700)
    (engine / "module.so").write_bytes(b"test")
    (engine / "bundle.json").write_bytes(manifest)
    return engine


def test_release_integrity_and_permissions(tmp_path):
    tool = host_module("prepare-release")
    engine = bundle(tmp_path)
    other = engine.parent / "other"
    other.mkdir(mode=0o700)
    assert tool.check_engine(engine) == 2
    tool.expose(engine)
    assert stat.S_IMODE(engine.parent.stat().st_mode) == 0o700
    assert stat.S_IMODE(other.stat().st_mode) == 0o700
    assert stat.S_IMODE(engine.stat().st_mode) == 0o755
    assert stat.S_IMODE((engine / "module.so").stat().st_mode) == 0o644
    (engine / "extra").write_text("unexpected")
    with pytest.raises(ValueError):
        tool.check_engine(engine)
    (engine / "extra").unlink()
    (engine / "module.so").write_bytes(b"changed")
    with pytest.raises(ValueError):
        tool.check_engine(engine)


def test_release_denies_links_and_secrets(tmp_path):
    tool = host_module("prepare-release")
    here = tmp_path / "version"
    here.mkdir(mode=0o700)
    link = here / "link"
    link.symlink_to(tmp_path)
    with pytest.raises(ValueError):
        tool.review(here)
    link.unlink()
    key = here / "unrelated.py"
    key.write_text('OIP_SECRET_KEY="' + secrets.token_hex(32) + '"')
    with pytest.raises(ValueError):
        tool.review(here)
    key.unlink()
    (here / ".env.local").touch()
    with pytest.raises(ValueError):
        tool.review(here)


def make_ca(path):
    subprocess.run(
        [
            "openssl",
            "req",
            "-x509",
            "-nodes",
            "-newkey",
            "rsa:2048",
            "-keyout",
            str(path.with_suffix(".key")),
            "-out",
            str(path),
            "-days",
            "1",
            "-subj",
            "/CN=Example Test CA",
            "-addext",
            "basicConstraints=critical,CA:TRUE",
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    path.chmod(0o644)


def test_env_status_redaction(tmp_path, monkeypatch, capsys):
    tool = host_module("check-env")
    monkeypatch.setattr(tool, "BASE", tmp_path)
    path = tmp_path / "service.env"
    ca = tmp_path / "test.pem"
    make_ca(ca)
    sha = "a" * 40
    production = tmp_path / "releases" / sha / "deploy" / "production.yml"
    production.parent.mkdir(parents=True)
    production.touch()
    env = {
        **tool.FIXED,
        "OIP_SHA": sha,
        "OIP_IMAGE": "oip-release:" + sha,
        "OIP_ENGINE_HASH": bundle(tmp_path).name,
        "OIP_SECRET_KEY": secrets.token_hex(32),
        "OIP_DB_HOST": "db.example.invalid",
        "OIP_DB_PORT": "3306",
        "OIP_DB_NAME": "example",
        "OIP_DB_USER": "example_business",
        "MYSQL_PASSWORD": "'" + secrets.token_hex(24) + "$# mixed'",
        "OIP_DB_MIGRATE_USER": "example_owner",
        "MYSQL_MIGRATE_PASSWORD": secrets.token_hex(24),
        "OIP_DB_CA_FILE": str(ca),
    }

    def write(values):
        path.write_text("\n".join(f"{k}={v}" for k, v in values.items()) + "\n")
        path.chmod(0o600)

    def check(valid):
        assert tool.main() == (0 if valid else 1)
        out, err = capsys.readouterr()
        assert not err
        allowed = set(tool.GROUPS) | {"配置文件"}
        for line in out.splitlines():
            group, status = line.rsplit(" ", 1)
            assert group in allowed
            assert status in {tool.EMPTY, tool.OK, tool.BAD}
        assert out and not any(
            env[k].strip("'") in out
            for k in (
                "OIP_SECRET_KEY",
                "MYSQL_PASSWORD",
                "MYSQL_MIGRATE_PASSWORD",
                "OIP_DB_USER",
            )
        )
        return out

    check(False)
    write({**env, "OIP_DB_NAME": ""})
    pending = check(False)
    assert "数据库地址和端口 已填" in pending and "数据库名称 未填" in pending
    write(env)
    result = check(True)
    assert all(k + " " + tool.EMPTY in result for k in tool.OPTIONAL)
    write({**env, "OIP_BACKTEST_DAILY": "25"})
    assert "回测限量 已填" in check(True)
    for key, value in [
        ("OIP_BACKTEST_DAILY", "-1"),
        ("OIP_BACKTEST_ACTIVE", "1.5"),
        ("OIP_DB_TLS", "disabled"),
        ("OIP_GUEST_ENABLED", "1"),
        ("OIP_COOKIE_SECURE", "0"),
        ("MYSQL_PASSWORD", ""),
        ("OIP_DB_HOST", "127.0.0.1"),
        ("OIP_DB_PORT", "99999"),
        ("OIP_DB_MIGRATE_USER", env["OIP_DB_USER"]),
        ("OIP_AI_URL", "https://ai.invalid"),
        ("OIP_TURNSTILE_SITE", secrets.token_hex(16)),
        ("OIP_GOOGLE_ID", "example"),
        ("OIP_MAIL_HOST", "example.invalid"),
        ("OIP_DB_CA_FILE", str(ca.with_suffix(".key"))),
        ("OIP_SECRET_KEY", "$UNSET"),
        ("OIP_IMAGE", "different"),
    ]:
        write({**env, key: value})
        check(False)
    write(env)
    path.chmod(0o644)
    check(False)
    write(env)
    with path.open("a") as f:
        f.write("OIP_ENV=production\n")
    check(False)
    write(
        {
            **env,
            "OIP_MAIL_HOST": "smtp.example.invalid",
            "OIP_MAIL_FROM": "test@example.invalid",
            "OIP_GOOGLE_ID": "demo.apps.googleusercontent.com",
            "OIP_GOOGLE_SECRET": secrets.token_hex(16),
            "OIP_TURNSTILE_SITE": secrets.token_hex(16),
            "OIP_TURNSTILE_SECRET": secrets.token_hex(32),
            "OIP_AI_KEY": secrets.token_hex(16),
            "OIP_AI_MODEL": "example",
            "OIP_AI_URL": "https://ai.example.invalid/v1",
        }
    )
    check(True)
    ca.chmod(0o600)
    check(False)


def test_address_pool_collision(tmp_path):
    # Exercise the exact route guard with a synthetic iproute2 response.
    script = (HOST / "install-docker.sh").read_text()
    guard = script.split("check_routes() {", 1)[1].split("\n}\n", 1)[0]
    ip = tmp_path / "ip"
    ip.write_text('#!/bin/sh\nprintf "%s\\n" "$TEST_ROUTES"\n')
    ip.chmod(0o700)
    for dst, dev, managed, ok in [
        ("default", "eth0", 0, True),
        ("172.25.0.0/20", "eth0", 0, True),
        ("10.0.0.0/8", "eth0", 0, False),
        ("10.245.0.2", "eth0", 1, False),
        ("10.246.1.0/24", "eth1", 1, False),
        ("10.245.0.0/24", "docker0", 1, True),
        ("10.246.1.0/24", "br-0123456789ab", 1, True),
        ("10.246.1.0/24", "br-0123456789ab", 0, False),
    ]:
        run = subprocess.run(
            ["bash", "-c", guard, "guard", str(managed)],
            env={
                "PATH": str(tmp_path) + ":" + os.environ["PATH"],
                "TEST_ROUTES": json.dumps([{"dst": dst, "dev": dev}]),
            },
            capture_output=True,
            check=False,
        )
        assert (run.returncode == 0) is ok


def test_fstab_verify_rollback(tmp_path):
    text = (HOST / "install-docker.sh").read_text()
    body = text.split("ensure_mount() {", 1)[1].split("\n}\n", 1)[0]
    # All file operands must refer to the fixture. Never invoke a mount operation.
    assert not any(cmd in body for cmd in (" mount ", "umount", "remount"))
    assert "/etc/" in body
    body = body.replace("/etc/", str(tmp_path) + "/")
    assert "/etc/" not in body
    original = b"# fixture\n"
    fstab = tmp_path / "fstab"
    for failure in ("candidate", "installed", "none"):
        fstab.write_bytes(original)
        script = (
            r"""
set -eu
boot=add
fs=ext4
uuid=aaaa-bbbb
die() { exit 1; }
findmnt() {
  [[ $1 == --verify && $2 == --tab-file ]] || exit 2
  if [[ $3 == */fstab ]]; then [[ $FAIL != installed ]]; else [[ $FAIL != candidate ]]; fi
}
"""
            + "test_mount() {\n"
            + body
            + "\n}\ntest_mount\n"
        )
        job = subprocess.run(
            ["bash", "-c", script],
            env={"PATH": os.environ["PATH"], "FAIL": failure},
            capture_output=True,
            check=False,
        )
        if failure == "none":
            assert job.returncode == 0
            assert (
                fstab.read_bytes()
                == original
                + b"\n# OpenInvestPilot data volume\nUUID=aaaa-bbbb /pan1 ext4 defaults,nofail 0 2\n"
            )
        else:
            assert job.returncode == 1 and fstab.read_bytes() == original
        assert all(p.read_bytes() == original for p in tmp_path.glob("fstab.oip.*"))


def test_certificate_pair_and_both_domains(tmp_path):
    # Invoke the real validation function without touching Docker or privileged paths.
    text = (HOST / "install-cert.sh").read_text()
    validation = text[text.index("validate_pair() {") : text.index("select_pair() {")]
    script = (
        """
set -eu -o pipefail
work=$PWD
names=(openinvestpilot.ai www.openinvestpilot.ai)
trust=$PWD/fullchain.pem
die() { exit 1; }
"""
        + validation
        + 'validate_pair "$PWD"\n'
    )

    def issue(domains):
        subprocess.run(
            [
                "openssl",
                "req",
                "-x509",
                "-nodes",
                "-newkey",
                "rsa:2048",
                "-keyout",
                "privkey.pem",
                "-out",
                "fullchain.pem",
                "-days",
                "1",
                "-subj",
                "/CN=openinvestpilot.ai",
                "-addext",
                f"subjectAltName={domains}",
                "-addext",
                "basicConstraints=critical,CA:FALSE",
                "-addext",
                "extendedKeyUsage=serverAuth",
            ],
            cwd=tmp_path,
            check=True,
            capture_output=True,
        )

    def validate(ok):
        result = subprocess.run(
            ["bash", "-c", script], cwd=tmp_path, check=False, capture_output=True
        )
        assert (result.returncode == 0) is ok
        assert not result.stdout and not result.stderr

    issue("DNS:openinvestpilot.ai")
    validate(False)
    (tmp_path / "privkey.pem").rename(tmp_path / "other.pem")
    issue("DNS:openinvestpilot.ai,DNS:www.openinvestpilot.ai")
    validate(True)
    (tmp_path / "other.pem").replace(tmp_path / "privkey.pem")
    validate(False)
