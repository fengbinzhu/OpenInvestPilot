"""Render the existing site mark, wordmark and resting home scene, fully offline."""

import os
import struct
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
ORIGIN = "http://site.invalid"


def local(route):
    parts = urlsplit(route.request.url)
    if parts.netloc == "site.invalid":
        path = (ROOT / (parts.path.lstrip("/") or "index.html")).resolve()
        if (path == ROOT / "index.html" or path.is_relative_to(WEB)) and path.is_file():
            route.fulfill(path=path)
            return
    route.fulfill(status=401 if parts.path == "/api/me" else 404, json={})


def render_mark(page):
    page.set_content(
        '<style>body{margin:0}img{display:block}</style><img src="/web/favicon.svg">'
    )
    icon = page.locator("img")
    icon.evaluate("async img => await img.decode()")

    def png(size):
        icon.evaluate("(img,size)=>{img.width=size;img.height=size}", size)
        return icon.screenshot(omit_background=True)

    images = [(size, png(size)) for size in (16, 32, 48)]
    offset = 6 + len(images) * 16
    directory = bytearray(struct.pack("<HHH", 0, 1, len(images)))
    for size, data in images:
        directory.extend(
            struct.pack("<BBBBHHII", size, size, 0, 0, 1, 32, len(data), offset)
        )
        offset += len(data)
    (WEB / "favicon.ico").write_bytes(directory + b"".join(data for _, data in images))
    page.evaluate("document.body.style.background='#141413'")
    (WEB / "apple-touch-icon.png").write_bytes(png(180))


def render_card(page):
    page.wait_for_function("typeof scene !== 'undefined' && !!scene")
    page.evaluate("""async () => {
        const frame = document.createElement('div');
        frame.style.cssText='position:fixed;inset:0;z-index:2147483647;background:var(--bg);isolation:isolate;text-align:center;color:var(--ink)';
        document.body.append(frame);
        const logo=document.querySelector('header .logo').cloneNode(true);
        logo.style.cssText='width:680px;display:block;margin:112px auto 25px';
        const topic=document.createElement('div');
        topic.style.cssText='font:500 33px/1.5 var(--sans);letter-spacing:-.02em;color:var(--blue)';
        topic.textContent='Research strategies · Backtest · Simulate';
        const zh=document.createElement('div');
        zh.style.cssText='font:400 25px/1.65 var(--sans);color:var(--fg)';
        zh.textContent='策略研究 · 历史回测 · 模拟投资';
        frame.append(document.getElementById('field'),logo,topic,zh);
        await document.fonts.ready;
        terrain();
    }""")
    assert not page.locator(":popover-open,dialog[open]").count()
    page.screenshot(path=WEB / "share.png", animations="disabled")


def main():
    with sync_playwright() as driver:
        browser = driver.chromium.launch(channel=os.getenv("OIP_UI_BROWSER") or None)
        page = browser.new_page(
            viewport={"width": 1200, "height": 630},
            color_scheme="light",
            reduced_motion="reduce",
            service_workers="block",
        )
        page.route("**/*", local)
        page.goto(ORIGIN)
        render_card(page)
        page.goto(ORIGIN + "/empty")
        render_mark(page)
        browser.close()


if __name__ == "__main__":
    main()
