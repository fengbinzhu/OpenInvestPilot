#!/usr/bin/python3 -IB
"""Export a local commit and expose only reviewed files to bind-mount users."""

import argparse
import hashlib
import json
import os
import re
import stat
import subprocess
import tarfile
import tempfile
from pathlib import Path

BASE = Path("/pan1/web")
PRIVATE_CONTENT = re.compile(
    rb"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----|AGE-SECRET-KEY-1[A-Z0-9]+"
    rb"|sk-[A-Za-z0-9_-]{20,}|gh[pousr]_[A-Za-z0-9]{24,}|AKIA[A-Z0-9]{16}"
    rb"|[a-z]+://[^ /:]+:[a-zA-Z0-9#%_+~$]{12,}@"
    rb"""|(?:SECRET(?:_KEY)?|PASSWORD|TOKEN|API_KEY)["']?\s*[:=]\s*["'][A-Za-z0-9_!+/=-]{24,}["']"""
)
BLOCKED = {
    ".git",
    ".env",
    "preview-account.txt",
    "production-admin.txt",
    "id_rsa",
    "id_ed25519",
    ".netrc",
    "credentials",
}


def require(value, message):
    if not value:
        raise ValueError(message)


def private_dir(path):
    require(
        path.resolve(strict=True) == path
        and path.is_dir()
        and path.stat().st_uid == os.getuid()
        and stat.S_IMODE(path.stat().st_mode) == 0o700,
        "上级目录必须是当前用户独占的真实目录",
    )


def review(path):
    files = {}
    for item in [path, *path.rglob("*")]:
        info = item.lstat()
        require(
            info.st_uid == os.getuid() and not info.st_mode & 0o022,
            "目录或文件权限异常",
        )
        require(
            item.name.lower() not in BLOCKED
            and (
                not item.name.lower().startswith(".env.") or item.name == ".env.example"
            )
            and not item.name.lower().endswith(
                (
                    ".key",
                    ".pem",
                    ".pfx",
                    ".p12",
                    ".env",
                    ".db",
                    ".sqlite",
                    ".sqlite3",
                    ".agekey",
                )
            ),
            "发现不应随版本公开的文件",
        )
        if stat.S_ISDIR(info.st_mode):
            continue
        require(
            stat.S_ISREG(info.st_mode) and info.st_nlink == 1, "版本含链接或非普通文件"
        )
        data = item.read_bytes()
        require(not PRIVATE_CONTENT.search(data), "疑似含凭据，拒绝开放读取权限")
        files[item.relative_to(path).as_posix()] = hashlib.sha256(data).hexdigest()
    return files


def check_engine(path):
    private_dir(path.parent)
    files = review(path)
    require(files.pop("bundle.json", None) == path.name, "引擎哈希不匹配")
    manifest = json.loads((path / "bundle.json").read_bytes())
    require(
        files == manifest["files"]
        and manifest["abi"] == "cp313"
        and manifest["format"] == 1,
        "引擎文件不完整、被改动或版本错误",
    )
    return len(files) + 1


def expose(path):
    for item in [*path.rglob("*"), path]:
        mode = stat.S_IMODE(item.stat().st_mode)
        wanted = mode | (0o555 if item.is_dir() or mode & 0o111 else 0o444)
        if mode != wanted:
            item.chmod(wanted)


def export(base, commit, engine_hash):
    require(
        re.fullmatch("[0-9a-f]{7,40}", commit)
        and re.fullmatch("[0-9a-f]{64}", engine_hash),
        "请传入提交号和完整引擎哈希",
    )
    repo = base / "OpenInvestPilot"
    root = base / "releases"
    engine = base / "engine" / engine_hash
    private_dir(base)
    private_dir(repo)
    root.mkdir(mode=0o700, exist_ok=True)
    private_dir(root)
    git = ["git", "-C", str(repo)]
    sha = subprocess.check_output(
        [*git, "rev-parse", "--verify", commit + "^{commit}"],
        text=True,
        stderr=subprocess.DEVNULL,
    ).strip()
    require(re.fullmatch("[0-9a-f]{40}", sha), "提交号无效")
    target = root / sha
    with tempfile.TemporaryDirectory(dir=root) as tmp:
        stage = Path(tmp) / "tree"
        stage.mkdir(mode=0o700)
        with tempfile.TemporaryFile(dir=root) as f:
            subprocess.run([*git, "archive", "--format=tar", sha], stdout=f, check=True)
            f.seek(0)
            with tarfile.open(fileobj=f, mode="r:") as archive:
                require(
                    all(
                        (m.isfile() or m.isdir())
                        and not Path(m.name).is_absolute()
                        and ".." not in Path(m.name).parts
                        for m in archive
                    ),
                    "拒绝链接或越界归档",
                )
                archive.extractall(stage, filter="data")
        files = review(stage)
        require(
            "deploy/docker-compose.yml" in files and "index.html" in files,
            "发布目录不完整",
        )
        count = check_engine(engine)
        require(not target.is_symlink(), "版本路径是链接")
        if target.exists():
            require(files == review(target), "已有同名版本内容被修改，拒绝覆盖")
        else:
            stage.rename(target)
        expose(target)
        expose(engine)
    return sha, len(files), count


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser()
    parser.add_argument("commit")
    parser.add_argument("engine_hash")
    args = parser.parse_args()
    try:
        sha, total, engine_count = export(BASE, args.commit, args.engine_hash)
    except (
        OSError,
        KeyError,
        ValueError,
        tarfile.TarError,
        subprocess.CalledProcessError,
    ):
        raise SystemExit(
            "发布检查未通过，已停止。请复核权限、归档、凭据扫描和引擎清单。"
        ) from None
    print(f"{sha} 版本文件 {total}，引擎文件 {engine_count}，检查及授权完成。")


if __name__ == "__main__":
    main()
