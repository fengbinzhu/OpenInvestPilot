"""Offline browser smoke test against a real API, worker and synthetic market."""

import csv
import io
import os
import secrets
import socket
import sqlite3
import subprocess
import sys
import time
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory

import httpx
import pytest

playwright = pytest.importorskip("playwright.sync_api")
expect = playwright.expect
sync_playwright = playwright.sync_playwright

ROOT = Path(__file__).resolve().parents[1]


def stop(proc):
    if proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()


@pytest.fixture
def workspace():
    with TemporaryDirectory(prefix="oip-synthetic-browser-") as folder:
        yield Path(folder)


@pytest.fixture
def site(workspace):
    tmp_path = workspace
    env = {k: v for k, v in os.environ.items() if not k.startswith("OIP_")}
    db = tmp_path / "synthetic.db"
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    url = f"http://127.0.0.1:{port}"
    env.update(
        PYTHONPATH=str(ROOT / "backend"),
        PYTHONHASHSEED="0",
        PYTHONUTF8="1",
        OIP_CHILD="1",  # skip the checkout's .env
        DATABASE_URL=f"sqlite+aiosqlite:///{db.as_posix()}",
        OIP_ENV="test",
        OIP_SECRET_KEY=secrets.token_hex(32),
        OIP_COOKIE_SECURE="0",
        OIP_PUBLIC_URL=url,
        OIP_DATA_DIR=str(tmp_path / "synthetic"),
        OIP_STRATEGY_DIR=str(tmp_path / "strategies"),
        OIP_LOG_DIR=str(tmp_path / "logs"),
        OIP_CACHE_DIR=str(tmp_path / "cache"),
        OIP_STANDARD_START="2025-03-03",
        OIP_TIME_START="2025-03-03",
        OIP_ASOF="2025-03-28",
        OIP_DISPATCH="local",
        OIP_GENERATOR_CMD="",
    )

    def run(*args):
        subprocess.run(
            [sys.executable, *args], cwd=ROOT, env=env, check=True, timeout=120
        )

    run("-m", "oip.data.synthetic")
    run("-m", "alembic", "-c", "backend/alembic.ini", "upgrade", "head")
    run("scripts/seed_official.py")
    with sqlite3.connect(db) as conn:
        conn.execute("UPDATE strategies SET hidden=0, code_public=1 WHERE official=1")
    conn.close()

    def daily(day):
        run("-m", "oip.daily", "run", "--date", day)

    daily("2025-03-14")
    with ExitStack() as stack:

        def start(*args):
            proc = subprocess.Popen([sys.executable, "-m", *args], cwd=ROOT, env=env)
            stack.callback(stop, proc)
            return proc

        server = start(
            "uvicorn",
            "oip.app:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--no-access-log",
        )
        worker = start("oip.worker")
        deadline = time.monotonic() + 40
        with httpx.Client(trust_env=False) as client:
            while time.monotonic() < deadline:
                assert server.poll() is None and worker.poll() is None
                try:
                    if client.get(url + "/api/health").status_code == 200:
                        break
                except httpx.ConnectError:
                    continue
            else:
                pytest.fail("API did not become ready")
        yield url, daily
        assert server.poll() is None and worker.poll() is None


@pytest.fixture
def browser_page(site):
    url, _ = site
    errors = []
    with sync_playwright() as driver:
        browser = driver.chromium.launch(
            channel=os.getenv("OIP_UI_BROWSER") or None, headless=True
        )
        try:
            page = browser.new_page(
                viewport={"width": 1440, "height": 950},
                color_scheme="light",
                service_workers="block",
            )
            page.route(
                "**/*",
                lambda route: (
                    route.continue_()
                    if route.request.url.startswith(url + "/")
                    else route.abort()
                ),
            )
            page.on("pageerror", lambda e: errors.append(e.stack or str(e)))
            page.set_default_timeout(9000)
            yield page
        finally:
            browser.close()
            assert not errors, errors


def download(page, kind):
    page.locator('[onclick^="downloadMenu"]:visible').first.click()
    with page.expect_download() as event:
        page.locator(f'[data-csv="{kind}"]').click()
    data = event.value.path().read_bytes()
    assert data.startswith(b"\xef\xbb\xbf")
    rows = list(csv.reader(io.StringIO(data.decode("utf-8-sig"))))
    assert all(len(row) == len(rows[0]) for row in rows)
    return rows


def mobile(page):
    page.set_viewport_size({"width": 390, "height": 844})
    page.wait_for_function("document.documentElement.scrollWidth <= innerWidth")
    page.set_viewport_size({"width": 1440, "height": 950})


def test_workflow(site, browser_page):
    url, daily = site
    p = browser_page
    find = p.locator

    def visit(route):
        p.goto(url + "/#" + route)

    visit("Explore")
    trend = find("tr[onclick]").filter(has_text="Moving average")
    expect(trend).to_be_visible(timeout=15000)
    password = secrets.token_hex(10)
    for create in (True, False):
        find("#account").click()
        if create:
            p.get_by_role("button", name="Register", exact=True).click()
        find("#username").fill("synthetic_user")
        find("#pass").fill(password)
        find("#loginForm .dark").click()
        expect(find("#modal")).not_to_be_visible()
        if create:
            find("#account").click()
            find('[onclick="logout()"]').click()
            expect(find("#modal")).not_to_be_visible()
    trend.click()
    expect(find(".factLine")).to_be_visible()
    shared = download(p, "curve")
    assert shared[0][:2] == ["Date", "NAV"] and shared[-1][0] == "2025-03-14"
    assert "sz.000001" in download(p, "held")[1]
    find('[onclick="backendAction(openPaper)"]').click()
    find("#paperForm .dark").click()
    expect(find("[data-wallet=profit]")).to_be_visible()
    daily("2025-03-17")
    p.reload()
    find("[data-wallet=profit]").click()
    find('[data-period="2025-03-17"]').click()
    expect(find("#pnlSplit .strategyName")).to_contain_text("Moving average")
    expect(find('[data-period="2025-03-17"] b')).to_have_text("$0.00")
    expect(find(".calBlank").filter(has_text="Market closed").first).to_be_visible()
    expect(find(".calBlank").filter(has_text="No data").first).to_be_visible()
    # Gains and losses must keep their colors, also on the selected day.
    colors = p.evaluate(
        """() => {
          const day = document.querySelector('[data-period="2025-03-17"]');
          const root = document.createElement('i');
          day.parentNode.append(root);
          const color = (item, value) => {
            if (value) item.style.color = value;
            return getComputedStyle(item).color;
          };
          const found = ['pos', 'neg'].map(name => {
            day.style.transition = 'none';
            day.classList.add(name);
            const pair = [color(day), color(root, `var(--${name})`)];
            day.classList.remove(name);
            return pair;
          });
          root.remove();
          return found;
        }"""
    )
    assert all(shown == wanted for shown, wanted in colors), colors
    assert colors[0] != colors[1]
    p.set_viewport_size({"width": 390, "height": 844})
    grid = "getComputedStyle(document.querySelector('.pnlGrid'))"
    assert len(p.evaluate(grid + ".gridTemplateColumns").split()) == 7
    mobile(p)
    find('[data-monthly="1"]').click()
    expect(find('[data-period="2025-03"]')).to_be_visible()
    find("#language").select_option("zh-CN")
    expect(find("#profitCalendar h3")).to_contain_text("盈亏日历")
    find("#themeToggle").click()
    expect(find("html")).to_have_attribute("data-theme", "dark")
    rows = download(p, "curve")
    assert rows[0][0] == "日期" and rows[-1][0] == "2025-03-17"
    assert "USD" in rows[0][1] and float(rows[-1][2]) == 0
    download(p, "held")
    download(p, "trades")
    mobile(p)
    find("#language").select_option("en")
    visit("Compare/s:trend,s:rotation")
    expect(find("#overlap tbody tr")).to_have_count(1)
    assert p.evaluate("instrument('sz.000001', {'sz.000001': 'A'})") == "000001 A"
    find("#overlap select").select_option(index=1)
    expect(find("#overlap")).not_to_have_attribute("aria-busy", "true")
    assert len(download(p, "curve")[0]) == 4
    assert download(p, "metrics")[0][0] == "Metric"
    mobile(p)
    visit("A-Shares/trend")
    find('[aria-label="Make private copy"]').first.click()
    expect(find(".s-row [aria-current=true]:visible")).to_be_visible()
    find('[data-do="mode:dev"]').click()
    editor = find("textarea.s-code")
    editor.fill(editor.input_value() + "\n# synthetic edit\n")
    find(".s-memo").fill("synthetic revision")
    find('[data-do="saveRun"]:visible').first.click()
    expect(find("#runOutput .factLine")).to_contain_text(
        "Personal backtest", timeout=45000
    )
    find('[data-do="panel:test"]:visible').first.click()
    expect(find("#runOutput .factLine")).to_be_visible()
    assert "sz.000001" in download(p, "held")[1]
    assert "sz.000001" in download(p, "trades")[1]
    assert len(download(p, "metrics")) > 2
    find("#runsFold summary").click()
    expect(find("#runsFold .runNotes")).to_be_visible()
    assert not p.evaluate(
        "['=1','+a','-a','@b','\\tfoo','\\rfoo'].some(x=>!csvCell(x).startsWith('\"\\''))"
    )
    assert p.evaluate("csvCell(-123.5)") == "-123.5"
    studio = p.url
    visit("My-Pilot/runs")
    find('.runNotes [aria-label="Favorite"]').click()
    expect(find(".runNotes .starred")).to_be_visible()
    find('.runNotes [aria-label="Private note"]').click()
    note = "<synthetic> note"
    find("#modal textarea").fill(note)
    find("#modal .dark").click()
    expect(find(".runNotes span")).to_have_text(note)
    find("#onlyStars").click()
    with p.expect_response(lambda r: "/backtests?q=synthetic&favorite=true" in r.url):
        find("#runSearch").fill("synthetic")
    expect(find(".runNotes span")).to_have_text(note)
    mobile(p)
    p.goto(studio)
    find('[data-do="mode:agent"]').click()

    def menu(action):
        find(".s-row [aria-current=true]:visible").click(button="right")
        p.get_by_role("menuitem", name=action).click()

    menu("Rename")
    find("#renameForm input").fill("Synthetic renamed")
    find("#renameForm .dark").click()
    expect(find(".s-row [aria-current=true]:visible")).to_contain_text(
        "Synthetic renamed"
    )
    for restore in (True, False):
        menu("Delete")
        find("#dropStrategy").click()
        find("[data-do=bin]:visible").click()
        if restore:
            find("[data-back]").click()
            expect(find(".s-row [aria-current=true]:visible")).to_contain_text(
                "Synthetic renamed"
            )
        else:
            find('[aria-label="Delete forever"]').click()
            find("#purgeCancel").click()
            expect(find("[data-back]")).to_be_visible()
            find('[aria-label="Delete forever"]').click()
            find("#purgeConfirm").click()
            expect(find("#modal")).not_to_be_visible()
            expect(find("[data-do=bin]")).to_have_count(0)
    visit("A-Shares/rotation")
    find('[aria-label="Make private copy"]').first.click()
    expect(find(".s-row [aria-current=true]:visible")).to_contain_text(
        "Momentum rotation"
    )
    menu("Delete")
    find("#dropStrategy").click()
    find("[data-do=bin]:visible").click()
    p.get_by_role("button", name="Empty trash").click()
    find("#purgeConfirm").click()
    expect(find("#modal")).not_to_be_visible()
    expect(find("[data-do=bin]")).to_have_count(0)
    visit("Forum")
    find("textarea[aria-label='Your post']").fill("Hello synthetic forum")
    find(".compose .dark").first.click()
    expect(p.get_by_text("Hello synthetic forum", exact=True).first).to_be_visible()
    find(".feedMe button").filter(has_text="My posts").click()
    expect(find("#area-posts")).to_contain_text("Hello synthetic forum")
    mobile(p)
