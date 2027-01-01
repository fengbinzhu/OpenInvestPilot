"""The local bundle and its attribution are the pinned upstream artifacts."""

import base64
import hashlib
import json
from pathlib import Path


def test_lightweight_charts_package():
    directory = (
        Path(__file__).resolve().parents[2] / "web/vendor/lightweight-charts-5.4.0"
    )
    manifest = json.loads((directory / "integrity.json").read_text())
    assert manifest["package"] == "lightweight-charts@5.4.0"
    assert manifest["integrity"] == (
        "sha512-DElrN5H4pUYve0///f+BlhfIZpR9jrBuFp/ti+sawcJZld/0Jy3ydlBg2iDExfYUKP7qyeAkrQtlDuhlMd8LKw=="
    )
    hashes = manifest["sha256"]
    assert set(hashes) == {
        "lightweight-charts.standalone.production.js",
        "NOTICE",
        "LICENSE",
    }
    assert hashes["lightweight-charts.standalone.production.js"] == (
        "c46c8cf0ece6dbb2c827220ac3c4f530b839766b3f87ec604c6e4a4587f48cbd"
    )
    sri = base64.b64encode(
        bytes.fromhex(hashes["lightweight-charts.standalone.production.js"])
    ).decode()
    page = (directory.parents[1] / "markets.js").read_text()
    # The navigation can warm this exact bundle before the Markets module mounts.
    loader = (directory.parents[1] / "router.js").read_text()
    path = f"/web/vendor/{directory.name}/lightweight-charts.standalone.production.js"
    assert path in loader and f"sha256-{sri}" in loader
    assert "chartLibrary()" in page
    assert path not in (directory.parents[2] / "index.html").read_text()
    assert 'href="https://www.tradingview.com/"' in page
    for name, digest in hashes.items():
        assert hashlib.sha256((directory / name).read_bytes()).hexdigest() == digest
    assert "https://www.tradingview.com/" in (directory / "NOTICE").read_text()
    assert "Apache License" in (directory / "LICENSE").read_text()
