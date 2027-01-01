"""Build web/fonts from pinned npm packs. See web/fonts/README.md."""

import argparse
import csv
import hashlib
import io
import re
import tarfile
from collections import Counter
from copy import deepcopy
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "web/fonts"
MARKET_TITLE_CHARS = ROOT / "scripts/market-title-characters.txt"
# @fontsource-variable package, version and SHA-256 of npm pack's tarball.
SOURCES = {
    "geist": (
        "6.0.1",
        "ec7b58ae4b28fe0e53ffcf805cbeb317bb0dacb2beab67c208b1f98df8948864",
    ),
    "newsreader": (
        "6.0.2",
        "82c71d8afb496d6a772b915a24a6528640a072fb73df31c1ce4f9643f0a9c8b6",
    ),
    "noto-sans-sc": (
        "6.0.1",
        "f4ef66b64803d2ca2386b7cb97c94bafdfcf8e1a9b951c502fb13f684f34c047",
    ),
    "noto-serif-sc": (
        "6.0.1",
        "a5f86f497ea67d3db127632f50e2113a517eb15d2e6d389280d9eaf276c7ce09",
    ),
}
PUNCTUATION = set(map(ord, "“”‘’…—"))


def package(directory, name):
    version, digest = SOURCES[name]
    path = directory / f"fontsource-variable-{name}-{version}.tgz"
    if hashlib.sha256(path.read_bytes()).hexdigest() != digest:
        raise ValueError(f"Unexpected checksum for {path.name}")
    files = {}
    with tarfile.open(path, "r|gz") as archive:
        for member in archive:
            if member.name == "package/LICENSE":
                license_text = archive.extractfile(member).read()
                (OUTPUT / f"OFL-{name}.txt").write_bytes(
                    re.sub(rb"[ \t]+\n", b"\n", license_text)
                )
            elif member.name.endswith(".woff2") and "-normal" in member.name:
                key = member.name.removeprefix(f"package/files/{name}-")
                files[key] = archive.extractfile(member).read()
    return files


def load(data):
    from fontTools.ttLib import TTFont

    return TTFont(io.BytesIO(data), recalcTimestamp=False)


def ranges(points):
    spans = []
    for n in sorted(points):
        if spans and spans[-1][1] + 1 == n:
            spans[-1][1] = n
        else:
            spans.append([n, n])
    return ",".join(f"U+{a:X}-{b:X}" if a != b else f"U+{a:X}" for a, b in spans)


def save(font, family, stem, **axes):
    from fontTools.varLib.instancer import instantiateVariableFont

    instantiateVariableFont(font, axes, inplace=True)
    # Discard upstream family names, including localized and instance PostScript names.
    names = font["name"]
    for name_id in (1, 2, 3, 4, 6, 16, 17, 21, 22, 25):
        names.removeNames(nameID=name_id)
    if "fvar" in font:
        for instance in font["fvar"].instances:
            instance.postscriptNameID = 0xFFFF
    names.removeUnusedNames(font)
    ps = stem.replace("-", "").upper()
    for key, value in {1: family, 2: "Regular", 3: ps, 4: family, 6: ps}.items():
        names.setName(value, key, 3, 1, 0x409)
    out = io.BytesIO()
    font.save(out)
    data = out.getvalue()
    filename = f"{stem}-{hashlib.sha256(data).hexdigest()[:12]}.woff2"
    (OUTPUT / filename).write_bytes(data)
    return filename


def face(family, filename, weight, points):
    return (
        f'@font-face{{font-family:"{family}";font-weight:{weight};font-display:swap;'
        f'src:url("{filename}") format("woff2");unicode-range:{ranges(points)}}}'
    )


def latin(directory, name, family, stem, **axes):
    files = package(directory, name)
    axis = "opsz" if "opsz" in axes else "wght"
    font = load(files[f"latin-{axis}-normal.woff2"])
    if name == "geist":
        # The UI arrows live in Geist Extra. Keep them with Latin so a single
        # arrow on the home page never pulls in a Chinese text shard.
        extra = load(files["extra-wght-normal.woff2"])
        font.ensureDecompiled()
        del font["HVAR"]  # gvar already carries the advance-width deltas.
        for n in map(ord, "←→↗"):
            key = extra.getBestCmap()[n]
            shape, metrics, variations = glyph(extra, key)
            font["glyf"][key] = shape
            font["hmtx"][key] = metrics
            font["gvar"].variations[key] = variations
            for table in font["cmap"].tables:
                table.cmap[n] = key
    filename = save(font, family, stem, **axes)
    points = set(font.getBestCmap())
    weight = "400 600"
    if axis == "opsz":
        # Even in display text, figures belong to the sans face.
        points -= set(range(ord("0"), ord("9") + 1))
        weight = "600"
    return [
        face(family, filename, weight, points),
        face(family + " CN", filename, weight, points - PUNCTUATION),
    ]


def glyph(font, name):
    shape = font["glyf"][name]
    if shape.isComposite():
        raise ValueError(f"Expected independent outlines, found composite {name}")
    return shape, font["hmtx"][name], font["gvar"].variations[name]


def han_font(template, chars):
    from fontTools.fontBuilder import FontBuilder

    # Fontsource splits outlines across many files with the same axes and metrics.
    # Rebuild horizontal text tables by code point, keeping the weight deltas.
    font = load(template)
    for key in ("BASE", "GDEF", "GPOS", "GSUB", "HVAR", "vhea", "vmtx"):
        del font[key]
    cmap = {n: f"uni{n:04X}" for n in sorted(chars)}
    entries = {".notdef": glyph(font, ".notdef")}
    entries.update({name: chars[n] for n, name in cmap.items()})
    builder = FontBuilder(font=font)
    builder.setupGlyphOrder(list(entries))
    builder.setupCharacterMap(cmap)
    builder.setupGlyf({name: row[0] for name, row in entries.items()})
    builder.setupHorizontalMetrics({name: row[1] for name, row in entries.items()})
    builder.setupGvar({name: row[2] for name, row in entries.items()})
    font["OS/2"].recalcUnicodeRanges(font)
    return font


def market_title_chars(data_dir=None):
    """Use a reproducible character set, without shipping security metadata."""
    if data_dir is not None:
        counts = Counter()
        for name, filename in [
            ("AShare", "stock_basic.csv"),
            ("AShareETF", "etf_basic.csv"),
        ]:
            with (data_dir / name / "data/raw" / filename).open(
                encoding="utf-8-sig", newline=""
            ) as stream:
                for row in csv.DictReader(stream):
                    counts.update(re.findall(r"[\u3400-\u9fff]", row["name"]))
        ordered = "".join(sorted(counts, key=lambda char: (-counts[char], char)))
        MARKET_TITLE_CHARS.write_text(
            "".join(ordered[i : i + 64] + "\n" for i in range(0, len(ordered), 64)),
            encoding="utf-8",
        )
    return list(
        map(ord, "".join(MARKET_TITLE_CHARS.read_text(encoding="utf-8").split()))
    )


def chinese(directory, name, family, stem, ui, weight, titles=()):
    files = package(directory, name)
    template = files["latin-wght-normal.woff2"]
    common = {}
    title_points = [n for n in titles if n not in ui]
    required = ui.union(title_points)
    parts = []
    seen = set()
    for key, data in files.items():
        # This aggregate duplicates part of the numbered and extra shards.
        if key == "chinese-simplified-wght-normal.woff2":
            continue
        font = load(data)
        cmap = font.getBestCmap()
        for n in (required & cmap.keys()) - common.keys():
            common[n] = deepcopy(glyph(font, cmap[n]))
        if weight == 600:
            continue
        # Keep the frequency-based shards. Split the large "extra" pack too.
        points = sorted(cmap.keys() - seen)
        seen.update(points)
        for start in range(0, len(points), 256):
            group = points[start : start + 256]
            part = {n: glyph(font, cmap[n]) for n in group}
            file = save(
                han_font(template, part), family, f"{stem}-{len(parts):03}", wght=weight
            )
            # FontFaceSet.check/load considers every matching range, even when
            # the last face wins during layout. Keep UI characters unambiguous.
            parts.append(face(family, file, "400 600", part.keys() - ui))
    missing = required - common.keys()
    if missing:
        raise ValueError(f"{name} lacks {ranges(missing)}")
    # Keep rarely-used company names out of the eagerly used interface font.
    # Group by frequency to share one small face between many chart titles.
    for start in range(0, len(title_points), 128):
        group = {n: common.pop(n) for n in title_points[start : start + 128]}
        file = save(
            han_font(template, group),
            family,
            f"{stem}-names-{start // 128:03}",
            wght=weight,
        )
        parts.append(face(family, file, "600", group.keys()))
    file = save(han_font(template, common), family, f"{stem}-ui", wght=weight)
    parts.append(face(family, file, "600" if weight == 600 else "400 600", ui))
    return parts


def interface_chars():
    sources = [
        ROOT / "index.html",
        *(ROOT / "web").glob("*.js"),
        *(ROOT / "web").glob("*.html"),
    ]
    text = "".join(p.read_text(encoding="utf-8") for p in sources)
    return PUNCTUATION | set(
        map(
            ord,
            re.findall(
                r"[\u2e80-\u9fff\uf900-\ufaff\uff01-\uff60\U00020000-\U000323af]", text
            ),
        )
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "directory", type=Path, help="directory holding the four npm packs"
    )
    parser.add_argument(
        "--market-data-dir",
        type=Path,
        help="Refresh the pinned chart title alphabet from the two basic name CSVs",
    )
    args = parser.parse_args()
    directory = args.directory
    titles = market_title_chars(args.market_data_dir)
    OUTPUT.mkdir(parents=True, exist_ok=True)
    ui = interface_chars()
    print(f"{len(ui)} interface characters", flush=True)
    rules = latin(directory, "geist", "OIP Sans", "oip-sans", wght=(400, 600))
    rules += latin(directory, "newsreader", "OIP Serif", "oip-serif", wght=450, opsz=72)
    rules += chinese(
        directory, "noto-serif-sc", "OIP Han Serif", "oip-han-serif", ui, 600, titles
    )
    rules += chinese(
        directory, "noto-sans-sc", "OIP Han Sans", "oip-han-sans", ui, (400, 600)
    )
    css = "/* Generated by scripts/build_fonts.py */\n" + "\n".join(rules) + "\n"
    page = ROOT / "index.html"
    preload = re.search(r"oip-sans-[0-9a-f]{12}\.woff2", css)[0]
    html = page.read_text(encoding="utf-8")
    updated = re.sub(r"oip-sans-[0-9a-f]{12}\.woff2", preload, html)
    if html != updated:
        page.write_text(updated, encoding="utf-8", newline="\n")
    sheet = OUTPUT / "fonts.css"
    old = sheet.read_text(encoding="utf-8") if sheet.exists() else ""
    sheet.write_text(css, encoding="utf-8", newline="\n")
    for filename in re.findall(r'url\("(oip-[a-z0-9-]+-[a-f0-9]{12}\.woff2)"\)', old):
        if filename not in css:
            (OUTPUT / filename).unlink(missing_ok=True)


if __name__ == "__main__":
    main()
