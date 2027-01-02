"""Check the shipped font manifest without requiring a font compiler."""

import hashlib
import re

from scripts.build_fonts import OUTPUT, interface_chars, market_title_chars


def test_interface_fonts():
    css = (OUTPUT / "fonts.css").read_text(encoding="utf-8")
    urls = set(re.findall(r'url\("([^"]+)"\)', css))
    assert urls == {p.name for p in OUTPUT.glob("*.woff2")}
    for name in urls:
        font = (OUTPUT / name).read_bytes()
        assert font.startswith(b"wOF2")
        assert name.endswith(f"-{hashlib.sha256(font).hexdigest()[:12]}.woff2")

    expected = interface_chars()
    for style in ("sans", "serif"):
        line = next(s for s in css.splitlines() if f"oip-han-{style}-ui-" in s)
        covered = set()
        for first, last in re.findall(r"U\+([0-9A-F]+)(?:-([0-9A-F]+))?", line):
            covered.update(range(int(first, 16), int(last or first, 16) + 1))
        missing = "".join(map(chr, sorted(expected - covered)))
        assert not missing, (
            f"Missing {style} interface glyphs: {missing}. "
            "Run python scripts/build_fonts.py <npm-pack-directory>"
        )


def test_security_titles_do_not_enlarge_the_shared_interface_font():
    sheet = (OUTPUT / "fonts.css").read_text(encoding="utf-8")
    ranges = [s for s in sheet.splitlines() if "oip-han-serif-names-" in s]
    missing = set(market_title_chars()) - interface_chars()
    assert ranges and missing
    found = set()
    for line in ranges:
        group = set()
        for a, b in re.findall(r"U\+([0-9A-F]+)(?:-([0-9A-F]+))?", line):
            group.update(range(int(a, 16), int(b or a, 16) + 1))
        assert len(group) <= 128 and not group.intersection(found)
        found.update(group)
    assert found == missing
    assert set(map(ord, "招商银行汇通控股贵州茅台")).issubset(found | interface_chars())
