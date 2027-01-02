"""Offline tools against real Alembic schemas, including SQLite to MySQL in CI."""

import json
import os
import secrets
import shutil
import subprocess
import sys
from datetime import date
from decimal import Decimal
from zipfile import ZipFile

import pyrage
import pytest
import sqlalchemy as sa
from oip import db
from oip.config import ROOT
from oip.strategy import fingerprint
from sqlalchemy.ext.asyncio import create_async_engine

from scripts import backup_key, transfer


def sqlite(file):
    return "sqlite+aiosqlite:///" + file.as_posix()


@pytest.fixture(scope="module")
def schema(tmp_path_factory):
    file = tmp_path_factory.mktemp("schema") / "head.db"
    subprocess.run(
        [
            sys.executable,
            "-m",
            "alembic",
            "-c",
            "backend/alembic.ini",
            "upgrade",
            "head",
        ],
        check=True,
        cwd=ROOT,
        env={**os.environ, "DATABASE_URL": sqlite(file)},
    )
    return file


@pytest.fixture
async def sample(schema, tmp_path, monkeypatch):
    source = tmp_path / "source"
    code = source / "example/v1"
    code.mkdir(parents=True)
    (code / "strategy.py").write_text("# Synthetic\n")
    (source / "ignore.lock").touch()
    saved = source / "evolve/e/0"
    saved.mkdir(parents=True)
    (saved / "train.json").write_text('[["2025-01-02",1.0]]')
    shutil.copyfile(code / "strategy.py", saved / "strategy.py")
    (source / "media").mkdir()
    picture = secrets.token_bytes(150000)
    (source / "media/picture").write_bytes(picture)
    (code / "curve.json").write_text('[{"date":"2025-03-04","nav":1.1234567890123457}]')
    for name in ("trades", "positions", "snapshot", "ledger"):
        (code / (name + ".json")).write_text("{}")
    for name in ("source", "target"):
        shutil.copyfile(schema, tmp_path / (name + ".db"))
    src = create_async_engine(sqlite(tmp_path / "source.db"))
    target = create_async_engine(sqlite(tmp_path / "target.db"))
    monkeypatch.setenv("OIP_SOURCE_URL", str(src.url))
    monkeypatch.setenv("OIP_SOURCE_STRATEGY_DIR", str(source))
    monkeypatch.setenv("OIP_STRATEGY_DIR", str(source))
    monkeypatch.setenv("OIP_TRANSFER_DIR", str(tmp_path))
    monkeypatch.setattr(transfer, "engine", src)
    day = date(2025, 3, 4)
    metrics = {"nav": 1.1234567890123457}
    async with src.begin() as conn:

        async def add(model, **values):
            await conn.execute(sa.insert(model), values)

        await add(
            db.User,
            public_id=48203917,
            id="u",
            username="synthetic",
            password_hash="",
            email="transfer@example.test",
            email_verified=db.now(),
            mail_language="zh",
            mail_subscription="sub",
        )
        await add(db.IssuedUID, public_id=48203917)
        await add(db.MailQuota, id=1, day=day, used=4)
        await add(db.TurnstileToken, digest="token-hash", expires=db.now())
        await add(
            db.MailCode,
            purpose="bind",
            email="new@example.test",
            user_id="u",
            digest="code-hash",
            source="source-hash",
            expires=db.now(),
        )
        await add(
            db.RebalanceMail,
            owner="u",
            day=day,
            items=[{"id": "example", "name": "Test", "buys": 2, "sells": 1}],
        )
        await add(db.Identity, provider="sample", subject="external", user_id="u")
        await add(
            db.Wallet, owner="u", initial=100000, cash=50000, rate=Decimal("7.123456")
        )
        await add(db.Project, id="example", name="Test", owner="u", deleted=db.now())
        for id, parent in [("z", None), ("a", "z")]:
            await add(
                db.Version,
                id=id,
                strategy_id="example",
                code_ref="example/v1",
                source_id=parent,
                pool=[],
                limits={},
                params={},
                digest=fingerprint(code),
            )
            await add(db.Post, id=id, parent_id=parent, owner="u", text="reply")
        await add(db.Comment, id="old", owner="u", version_id="a", text="legacy")
        await add(
            db.Media,
            id="picture",
            owner="u",
            post_id="a",
            mime="image/png",
            size=len(picture),
            meta={"width": 10},
        )
        await add(
            db.Job,
            id="j",
            owner="u",
            version_id="a",
            status="succeeded",
            inputs={},
            memo="note",
            favorite=True,
        )
        await add(
            db.Job,
            id="e",
            kind="evolve",
            owner="u",
            version_id="a",
            status="succeeded",
            inputs={},
            snapshot={
                "items": [{"n": 0, "sampled": True}, {"n": 1, "error": "No code"}]
            },
        )
        (code / "metrics.json").write_text(json.dumps(metrics))
        await add(
            db.Result,
            job_id="j",
            metrics=metrics,
            files={
                "curve": "example/v1/curve.json",
                "metrics": "example/v1/metrics.json",
            },
        )
        await add(
            db.Close,
            id="close",
            version_id="a",
            day=day,
            series_ref="example/v1",
            metrics=metrics,
            signal={},
            snapshot={},
            cash=123.45,
        )
        await add(
            db.Paper,
            id="p",
            owner="u",
            version_id="a",
            amount=50000,
            start=day,
            initial_cash=Decimal("3561.73"),
            close_id="close",
            frozen=True,
            closed=day,
            proceeds=50001,
        )
        await add(
            db.SoldInvestment,
            id="gone",
            owner="u",
            name="Erased",
            amount=100,
            start=day,
            closed=day,
            proceeds=122,
            detail={"nav": [metrics["nav"]]},
        )
        await add(db.PendingRemoval, path="evolve/" + "a" * 32)
        await add(db.AICall, owner="u", status="ok", input_tokens=10)
        await add(
            db.Alert, owner="u", key="key", kind="test", strategy_id="example", data={}
        )
    keys = [tmp_path / name for name in ("key", "wrong")]
    for key in keys:
        backup_key.generate(key)

    def use_target(engine=target):
        monkeypatch.setattr(transfer, "engine", engine)
        monkeypatch.setenv("OIP_STRATEGY_DIR", str(tmp_path / "target"))

    try:
        yield tmp_path, keys[0], use_target
    finally:
        for key in keys:
            key.chmod(0o600)
        await src.dispose()
        await target.dispose()


async def test_migrate_and_verify(sample):
    root, _, use_target = sample
    mysql = db.engine.dialect.name == "mysql"
    if mysql:
        # Same disposable, seeded test schema as the other integration tests.
        async with db.engine.begin() as conn:
            await conn.execute(sa.delete(db.Version))
            await conn.execute(sa.delete(db.Project))
        use_target(db.engine)
        await transfer.transfer(migrate=True)
    else:
        file = await transfer.backup(root / "out", no_encrypt=True)
        use_target()
        with pytest.raises(ValueError, match="MySQL target"):
            await transfer.transfer(migrate=True)
        await transfer.restore(file, allow_plaintext=True)
    await transfer.transfer()
    assert not (root / "target/ignore.lock").exists()
    assert (root / "target/evolve/e/0/strategy.py").is_file()
    assert (root / "target/evolve/e/0/train.json").read_text() == '[["2025-01-02",1.0]]'
    async with transfer.engine.connect() as conn:
        assert (
            await conn.scalar(
                sa.select(db.Version.source_id).where(db.Version.id == "a")
            )
            == "z"
        )
        assert await conn.scalar(sa.select(db.Comment.text)) == "legacy"
        assert await conn.scalar(sa.select(db.User.public_id)) == 48203917
        assert await conn.scalar(sa.select(db.IssuedUID.public_id)) == 48203917
        assert await conn.scalar(sa.select(db.User.email)) == "transfer@example.test"
        assert await conn.scalar(sa.select(db.User.email_verified))
        assert await conn.scalar(sa.select(db.User.mail_subscription)) == "sub"
        assert await conn.scalar(sa.select(db.User.mail_language)) == "zh"
        assert await conn.scalar(sa.select(db.MailQuota.used)) == 4
        assert await conn.scalar(sa.select(db.MailCode.digest)) == "code-hash"
        assert await conn.scalar(sa.select(db.TurnstileToken.digest)) == "token-hash"
        assert (await conn.scalar(sa.select(db.RebalanceMail.items)))[0]["buys"] == 2
        assert await conn.scalar(sa.select(db.Project.deleted))
        assert await conn.scalar(sa.select(db.Paper.proceeds)) == 50001
        assert await conn.scalar(sa.select(db.SoldInvestment.proceeds)) == 122
    copied = root / "target/media/picture"
    copied.write_bytes(b"changed")
    with pytest.raises(ValueError, match="file mismatch.*media/picture"):
        await transfer.transfer()
    copied.unlink()
    with pytest.raises(ValueError, match="file mismatch.*media/picture"):
        await transfer.transfer()


async def test_encrypted_roundtrip_and_nonempty_target(sample, monkeypatch):
    root, key, use_target = sample
    out = root / "out"
    with pytest.raises(ValueError, match="read-only"):
        await transfer.backup(out, root / "absent")
    with pytest.raises(FileExistsError):
        backup_key.generate(key)
    encrypt = pyrage.encrypt_io

    def observe(reader, writer, recipients):
        assert [p.suffix for p in out.iterdir()] == [".partial"]
        assert writer.tell() == 0
        encrypt(reader, writer, recipients)

    monkeypatch.setattr(pyrage, "encrypt_io", observe)
    file = await transfer.backup(out, key)
    assert list(out.iterdir()) == [file] and file.suffix == ".age"
    with file.open("rb") as f:
        assert f.read(21) == b"age-encryption.org/v1"
    use_target()
    await transfer.restore(file, key)
    await transfer.transfer()
    with pytest.raises(ValueError, match="directory must be empty"):
        await transfer.restore(file, key)
    monkeypatch.setenv("OIP_STRATEGY_DIR", str(root / "fresh"))
    with pytest.raises(ValueError, match="Target must be empty"):
        await transfer.restore(file, key)
    assert not (root / "fresh").exists()


async def test_authenticate_before_touching_target(sample):
    root, key, use_target = sample
    file = await transfer.backup(root / "out", key)
    use_target()
    db_file = root / "target.db"
    before = transfer.digest(db_file)
    with pytest.raises(pyrage.DecryptError):
        await transfer.restore(file, root / "wrong")
    with file.open("r+b") as f:
        f.seek(-100, os.SEEK_END)
        value = f.read(1)
        f.seek(-1, os.SEEK_CUR)
        f.write(bytes([value[0] ^ 1]))
    with pytest.raises((pyrage.DecryptError, OSError)):
        await transfer.restore(file, key)
    with file.open("r+b") as f:
        f.truncate(file.stat().st_size - 200)
    with pytest.raises((pyrage.DecryptError, OSError)):
        await transfer.restore(file, key)
    assert not (root / "target").exists()
    assert before == transfer.digest(db_file)


async def test_mismatch_and_missing_sources(sample):
    root, key, use_target = sample
    src = transfer.engine
    code = root / "source/example/v1/strategy.py"
    original = code.read_bytes()
    code.write_bytes(b"# changed")
    with pytest.raises(ValueError, match="fingerprint.*example/v1"):
        await transfer.backup(root / "out", key)
    code.write_bytes(original)
    curve = root / "source/example/v1/curve.json"
    original = curve.read_bytes()
    curve.write_text('[{"date":"2025-03-04","nav":0}]')
    with pytest.raises(ValueError, match="Backtest NAV.*job_id=j"):
        await transfer.backup(root / "out", key)
    curve.write_bytes(original)
    saved = root / "source/evolve/e/0/strategy.py"
    saved.unlink()
    with pytest.raises(
        ValueError, match=r"Missing referenced.*evolve/e/0/strategy\.py"
    ):
        await transfer.backup(root / "out", key)
    shutil.copyfile(code, saved)
    report = root / "source/example/v1/metrics.json"
    original = report.read_bytes()
    report.write_text('{"nav":0}')
    with pytest.raises(ValueError, match="Backtest NAV.*job_id=j"):
        await transfer.backup(root / "out", key)
    report.write_bytes(original)
    media = root / "source/media/picture"
    media.write_bytes(b"short")
    with pytest.raises(ValueError, match="Media size.*media/picture"):
        await transfer.backup(root / "out", key)
    media.unlink()
    with pytest.raises(ValueError, match="Missing referenced.*media/picture"):
        await transfer.backup(root / "out", key)
    async with src.begin() as conn:
        await conn.execute(sa.text("UPDATE alembic_version SET version_num='previous'"))
    with pytest.raises(ValueError, match=f"source=previous, target={transfer.head()}"):
        await transfer.backup(root / "out", key)
    use_target()
    with pytest.raises(ValueError, match=f"source=previous, target={transfer.head()}"):
        await transfer.transfer()
    assert not list((root / "out").iterdir())


async def test_target_revision_and_schema_drift(sample):
    root, key, use_target = sample
    file = await transfer.backup(root / "out", key)
    use_target()
    stamp = sa.text("UPDATE alembic_version SET version_num=:revision")
    async with transfer.engine.begin() as conn:
        await conn.execute(stamp, {"revision": "other"})
    expected = f"source={transfer.head()}, target=other, head={transfer.head()}"
    with pytest.raises(ValueError, match=expected):
        await transfer.transfer()
    with pytest.raises(ValueError, match=expected):
        await transfer.restore(file, key)
    async with transfer.engine.begin() as conn:
        await conn.execute(stamp, {"revision": transfer.head()})
        await conn.execute(sa.text("ALTER TABLE users ADD COLUMN untracked TEXT"))
    with pytest.raises(ValueError, match="table mismatch: users"):
        await transfer.restore(file, key)
    assert not (root / "target").exists()


@pytest.mark.parametrize(
    "fault", ["revision", "table", "missing", "checksum", "unsafe"]
)
async def test_archive_preflight(sample, fault):
    root, _, use_target = sample
    plain = await transfer.backup(root / "out", no_encrypt=True)
    altered = root / "out/bad.zip"
    with ZipFile(plain) as src, ZipFile(altered, "w") as dst:
        manifest = json.loads(src.read("manifest.json"))
        if fault == "revision":
            manifest["revision"] = "old"
        if fault == "unsafe":
            manifest["files"]["../outside"] = "no"
        dst.writestr("manifest.json", json.dumps(manifest))
        for name in src.namelist():
            if name == "manifest.json":
                continue
            if fault == "missing" and name == "files/media/picture":
                continue
            if fault == "revision" and name == "db/alerts.jsonl":
                # Older releases also lack tables added by later migrations.
                continue
            data = src.read(name)
            if (fault == "checksum" and name == "files/media/picture") or (
                fault == "table" and name == "db/users.jsonl"
            ):
                data += b"!"
            dst.writestr(name, data)
    use_target()
    before = transfer.digest(root / "target.db")
    message = {
        "revision": f"source=old, target={transfer.head()}, head={transfer.head()}",
        "missing": "Missing.*files/media/picture",
        "checksum": "file mismatch.*media/picture",
        "table": "table mismatch.*users",
        "unsafe": "Unsafe",
    }[fault]
    with pytest.raises(ValueError, match=message):
        await transfer.restore(altered, allow_plaintext=True)
    assert not (root / "target").exists()
    assert not (root / "outside").exists()
    assert transfer.digest(root / "target.db") == before


async def test_reference_diagnostics(sample):
    root, key, _ = sample
    async with transfer.engine.begin() as conn:
        await conn.execute(sa.update(db.Close).values(metrics={"nav": 98765.4321}))
    (root / "source/media/picture").unlink()
    (root / "source/example/v1/ledger.json").unlink()
    with pytest.raises(ValueError) as error:
        await transfer.backup(root / "out", key)
    message = str(error.value)
    assert "media/picture" in message and "example/v1/ledger.json" in message
    assert "Close NAV" in message and "close_id=close" in message
    assert str(root) not in message and "98765.4321" not in message
    assert "synthetic" not in message and "1.1234567890123457" not in message


@pytest.mark.parametrize("archived", [False, True])
async def test_invalid_results_report_paths(sample, archived):
    root, _, _ = sample
    source = root / "source"
    folder = source / "example/v1"
    (folder / "metrics.json").write_text('{"private":12345}')
    (folder / "curve.json").write_text('[{"private":12345')
    with ZipFile(root / "results.zip", "w") as archive:
        if archived:
            for path in source.rglob("*"):
                if path.is_file():
                    archive.writestr(
                        path.relative_to(source).as_posix(), path.read_bytes()
                    )
        async with transfer.engine.connect() as conn:
            with pytest.raises(ValueError) as error:
                await transfer.verify_refs(
                    conn, transfer.ZipPath(archive) if archived else source
                )
    message = str(error.value)
    assert "Invalid result file: example/v1/metrics.json" in message
    assert "Invalid result file: example/v1/curve.json" in message
    assert "private" not in message and "12345" not in message
    assert str(root) not in message


@pytest.mark.parametrize("curve", [b"[]", b"[{}]", b'[{"nav":1}]', b"\xff"])
async def test_invalid_curve_shape(sample, curve):
    root, key, _ = sample
    (root / "source/example/v1/curve.json").write_bytes(curve)
    with pytest.raises(
        ValueError, match=r"Invalid result file: example/v1/curve\.json"
    ):
        await transfer.backup(root / "out", key)


async def test_missing_reference_limit(sample):
    root, key, _ = sample
    async with transfer.engine.begin() as conn:
        await conn.execute(
            sa.update(db.Job)
            .where(db.Job.id == "e")
            .values(snapshot={"items": [{"n": n} for n in range(1, 14)]})
        )
    (root / "source/example/v1/metrics.json").write_text("{")
    with pytest.raises(ValueError) as error:
        await transfer.backup(root / "out", key)
    message = str(error.value)
    assert message.count("evolve/e/") == 10
    assert "evolve/e/10/strategy.py" in message
    assert "evolve/e/11/" not in message and "4 more" in message
    assert "metrics.json" not in message


@pytest.mark.parametrize("count", [10, 13])
def test_compare_limits_and_hides_values(count):
    paths = [f"media/item-{n:02}" for n in range(count)]
    expected = dict.fromkeys(reversed(paths), "private-digest")
    actual = dict.fromkeys(paths, "other-digest")
    with pytest.raises(ValueError) as error:
        transfer.compare(expected, actual, "file")
    message = str(error.value)
    assert all(path in message for path in paths[:10])
    assert all(path not in message for path in paths[10:])
    assert ("3 more" in message) if count > 10 else ("more" not in message)
    assert "digest" not in message


def test_archive_member_diagnostics(tmp_path):
    with ZipFile(tmp_path / "broken.zip", "w") as archive:
        for table in transfer.TABLES:
            archive.writestr(transfer.member(table), b"")
        archive.writestr("manifest.json", b"{}")
        with pytest.warns(UserWarning, match="Duplicate name"):
            archive.writestr("manifest.json", b"{}")
        for n in range(11):
            archive.writestr(f"files/extra-{n:02}", b"private-content")
        with pytest.raises(ValueError) as error:
            transfer.verify_archive(archive, {"files": {"missing": "private-hash"}})
    message = str(error.value)
    assert "Missing archive member: files/missing" in message
    assert "Duplicate archive member: manifest.json" in message
    assert "Unexpected archive member: files/extra-07" in message
    assert "files/extra-08" not in message and "3 more" in message
    assert "private" not in message and str(tmp_path) not in message
