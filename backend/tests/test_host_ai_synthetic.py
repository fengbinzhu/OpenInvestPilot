"""Exercise the operator tools exclusively on throwaway, owner-only files."""

import base64
import os
import secrets
import shutil
import stat
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
import yaml
from oip.ai import settings
from test_deployment_host_synthetic import HOST, host_module

pytestmark = pytest.mark.skipif(os.name != "posix", reason="Linux host tools")


def save(path, content):
    path.write_bytes(content)
    path.chmod(0o600)


def config():
    return (
        "# Unrelated values must survive edits verbatim.\r\n"
        "OIP_AI_URL=https://platform.example.org/v1\r\n"
        "OIP_AI_MODEL=glm-5.3-flash\r\n"
        f"OIP_SECRET_KEY={secrets.token_urlsafe(32)}\r\n"
        f"OIP_AI_KEY='{secrets.token_urlsafe(20)}$#\\'!'\r\n"
        f"MYSQL_PASSWORD={secrets.token_urlsafe(22)}\r\n"
        "OIP_SHA=placeholder\r\nOIP_IMAGE=placeholder\r\n"
    ).encode()


@pytest.fixture
def host(tmp_path):
    checker = host_module("check-env")
    tools = host_module("ai_tools")
    destination = tmp_path / "service.env"
    save(destination, config())
    return checker, tools, destination, tmp_path / "preview-ai.env"


@pytest.mark.parametrize(
    "ending", [b"", b"OIP_AI_VAULT_KEY=\r\n", b"OIP_AI_VAULT_KEY=''", b"#comment"]
)
def test_append_once_never_overwrite(host, ending, capsys):
    checker, tools, service, dest = host
    before = service.read_bytes()
    save(service, before + ending)
    old = checker.parse(service)
    with ThreadPoolExecutor(max_workers=3) as pool:
        assert sum(pool.map(tools.generate, [service.parent] * 3)) == 1
    fresh = checker.parse(service)
    assert service.read_bytes().startswith(before)
    vault = fresh.pop(tools.VAULT)
    assert len(settings.vault_key({tools.VAULT: vault})) == 32
    old.pop(tools.VAULT, None)
    assert fresh == old and not dest.exists()
    assert stat.S_IMODE(service.stat().st_mode) == 0o600
    original = tools.version(service)
    assert tools.main(["generate"], base=service.parent) == 0
    assert tools.version(service) == original
    text = "".join(capsys.readouterr())
    assert all(v not in text for v in [vault, *fresh.values()])


def test_new_config_host_checker_and_legacy(host):
    checker, tools, service, _ = host
    before = service.read_bytes()
    state = checker.check(service.parent)
    assert state["AI"] == checker.OK and state["AI 选项"] == checker.EMPTY
    options = (
        b"OIP_AI_MODELS='glm-5.3-flash, qwen4:35b'\n"
        b"OIP_AI_CREDITS_ENABLED=1\nOIP_AI_INITIAL_CREDITS=250\n"
        b"OIP_AI_TOKENS_PER_CREDIT=20\nOIP_AI_SITE_DAILY=180\n"
        b"OIP_AI_DAILY=50\nOIP_EVOLVE_DAILY=4\nOIP_EVOLVE_EFFORT=high\n"
    )
    save(service, before + options)
    tools.generate(service.parent)
    assert checker.check(service.parent)["AI 选项"] == checker.OK
    for line in [
        "OIP_AI_MODELS=other",
        "OIP_AI_MODELS=a,a",
        "OIP_AI_CREDITS_ENABLED=2",
        "OIP_AI_TOKENS_PER_CREDIT=0",
        "OIP_AI_SITE_DAILY=-1",
        "OIP_AI_DAILY=0",
        "OIP_EVOLVE_EFFORT=none",
        "OIP_AI_VAULT_KEY=broken",
    ]:
        save(service, before + line.encode())
        assert checker.check(service.parent)["AI 选项"] == checker.BAD
    assert tools.main(["generate"], service.parent) == 2
    assert service.read_bytes().endswith(b"=broken")


def test_preserve_separate_preview_material_and_quoted_key(host, capsys):
    checker, tools, service, dest = host
    save(
        service,
        service.read_bytes()
        + b"OIP_AI_MODELS=glm-5.3-flash,qwen4:35b\nOIP_AI_SITE_DAILY=72\n",
    )
    assert tools.generate(service.parent)
    before = service.read_bytes()
    source = checker.parse(service)
    assert tools.main(["sync"], service.parent) == 0
    assert before == service.read_bytes()
    assert stat.S_IMODE(dest.stat().st_mode) == 0o600
    values = tools.preview(dest)
    assert values["OIP_AI_KEY"].endswith("$#'!")
    assert set(values) <= set(tools.FIELDS)
    assert values == {
        **{k: v for k, v in source.items() if k in tools.FIELDS},
        tools.VAULT: values[tools.VAULT],
    }
    assert settings.vault_key(values) != settings.vault_key(source)
    save(service, before.replace(b"DAILY=72", b"DAILY=48"))
    assert tools.main(["sync"], service.parent) == 0
    after = tools.preview(dest)
    assert after[tools.VAULT] == values[tools.VAULT]
    assert after["OIP_AI_SITE_DAILY"] == "48"
    output = "".join(capsys.readouterr())
    assert all(v not in output for v in [*source.values(), values[tools.VAULT]])
    for bad in [
        b"",
        b"OIP_AI_MODEL=broken",
        before.replace(b"MODEL=glm", b"MODEL=other"),
        before + b"OIP_NEW=4\n",
    ]:
        save(service, bad)
        with pytest.raises(ValueError):
            tools.sync(service.parent)
        assert tools.preview(dest) == after
    # Two encodings of one raw secret are still the same vault.
    key = settings.vault_key(values).hex().upper()
    save(service, before.replace(source[tools.VAULT].encode(), key.encode()))
    with pytest.raises(ValueError):
        tools.sync(service.parent)
    assert tools.preview(dest) == after


def test_malformed_symlinks_permissions_and_conflicts(host, monkeypatch):
    _, tools, service, dest = host
    before = service.read_bytes()
    service.chmod(0o640)
    for action in ("generate", "sync"):
        assert tools.main([action], service.parent) == 2
    assert service.read_bytes() == before and not dest.exists()
    service.chmod(0o600)
    dest.symlink_to(service)
    assert tools.main(["sync"], service.parent) == 2
    assert service.read_bytes() == before and dest.is_symlink()
    dest.unlink()
    save(dest, b"OIP_DB_NAME=ignored")
    with pytest.raises(ValueError):
        tools.sync(service.parent)
    assert dest.read_bytes() == b"OIP_DB_NAME=ignored"
    save(dest, b"")
    dest.chmod(0o644)
    with pytest.raises(ValueError):
        tools.sync(service.parent)
    original = tools.publish

    def conflict(path, *args):
        path.write_bytes(before + b"# concurrent edit")
        original(path, *args)

    monkeypatch.setattr(tools, "publish", conflict)
    assert tools.main(["generate"], service.parent) == 2
    assert service.read_bytes() == before + b"# concurrent edit"
    assert not list(service.parent.glob(".ai-*"))


def test_preview_only_file_and_process_boundaries(host, monkeypatch):
    _, tools, service, dest = host
    for k in tools.FIELDS:
        monkeypatch.setenv(k, "ignore")
    calls = []

    def inspect(exe, args):
        calls.append(args)
        raise SystemExit

    monkeypatch.setattr(os, "execv", inspect)
    for role in ("preview-api", "preview-worker"):
        with pytest.raises(SystemExit):
            tools.main([role], service.parent)
        assert all(name not in os.environ for name in tools.FIELDS)
    tools.sync(service.parent)
    service.chmod(0o000)
    expected = tools.preview(dest)
    for role in ("preview-api", "preview-worker"):
        with pytest.raises(SystemExit):
            tools.main([role], service.parent)
        assert all(os.getenv(k) == v for k, v in expected.items())
    assert not any(expected[k] in repr(calls) for k in ("OIP_AI_KEY", tools.VAULT))
    assert calls[-1][-1] == "oip.worker" and calls[-2][-1] == "preview-api"
    dest.chmod(0o640)
    with pytest.raises(ValueError):
        tools.configure_preview(service.parent)


def test_host_validator_as_installed(host):
    import runpy

    _, tools, service, _ = host
    saved = service.parent / "tools"
    saved.mkdir()
    shutil.copy2(HOST / "check-env.py", saved)
    shutil.copy2(Path(settings.__file__), saved / "ai_settings.py")
    isolated = runpy.run_path(str(saved / "check-env.py"))
    tools.generate(service.parent)
    env = isolated["parse"](service)
    isolated["validate_ai"](env)
    raw = settings.vault_key(env)
    for same in [raw.hex().upper(), base64.urlsafe_b64encode(raw).decode()]:
        with pytest.raises(ValueError):
            isolated["validate_ai"]({**env, "OIP_SECRET_KEY": same})


def test_platform_role_isolation_in_compose():
    data = yaml.safe_load((HOST.parent / "docker-compose.yml").read_text())
    required = set(settings.OPTIONS) | {
        "OIP_AI_MODELS",
        "OIP_AI_MODEL",
        "OIP_AI_KEY",
        "OIP_AI_URL",
        "OIP_AI_VAULT_KEY",
        "OIP_AI_CREDITS_ENABLED",
    }
    for name, service in data["services"].items():
        fields = set(service.get("environment", {}))
        if name in ("api", "evolve"):
            assert required <= fields
        else:
            assert not fields & required
