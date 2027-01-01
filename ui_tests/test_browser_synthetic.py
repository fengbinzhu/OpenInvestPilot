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
    with TemporaryDirectory(
        prefix="oip-synthetic-browser-", ignore_cleanup_errors=True
    ) as folder:
        yield Path(folder)


@pytest.fixture
def site(workspace, request):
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
        OIP_TEST_USERNAME_REGISTRATION="1",
        OIP_SECRET_KEY=secrets.token_hex(32),
        OIP_COOKIE_SECURE="0",
        OIP_PUBLIC_URL=url,
        OIP_ENGINE_DIR=os.environ["OIP_ENGINE_DIR"],
        OIP_DATA_DIR=str(tmp_path / "synthetic"),
        OIP_STRATEGY_DIR=str(tmp_path / "strategies"),
        OIP_LOG_DIR=str(tmp_path / "logs"),
        OIP_CACHE_DIR=str(tmp_path / "cache"),
        OIP_STANDARD_START="2025-03-03",
        OIP_TIME_START="2025-03-03",
        OIP_ASOF="2025-03-28",
        OIP_DISPATCH="local",
        OIP_DAILY_WORKERS="1",
        OIP_GENERATOR_CMD="",
    )

    if getattr(request, "param", False):
        env["OIP_GUEST_ENABLED"] = "1"

    def run(*args):
        subprocess.run(
            [sys.executable, *args], cwd=ROOT, env=env, check=True, timeout=120
        )

    charts = getattr(request, "param", None) == "charts"
    if charts:
        env["OIP_ASOF"] = "2026-01-07"
        run("-m", "oip.data.synthetic", "--extended")
    else:
        run("-m", "oip.data.synthetic")
    run("-m", "alembic", "-c", "backend/alembic.ini", "upgrade", "head")
    run("scripts/seed_official.py", "--fixtures")
    with sqlite3.connect(db) as conn:
        conn.execute("UPDATE strategies SET hidden=0, code_public=1 WHERE official=1")
    conn.close()

    def daily(day):
        run("-m", "oip.daily", "run", "--date", day)

    daily("2026-01-07" if charts else "2025-03-14")
    if charts:
        env["OIP_CHART_DIR"] = str(tmp_path / "charts")
        run("backend/tests/chart_samples.py", str(tmp_path))
    models = getattr(request, "param", None) == "models"
    if models:
        env.update(
            OIP_AI_URL="https://studio.invalid/v1",
            OIP_AI_KEY=secrets.token_urlsafe(32),
            OIP_AI_VAULT_KEY=secrets.token_urlsafe(32),
            OIP_AI_MODEL="glm-5.3-flash",
            OIP_AI_MODELS="glm-5.3-flash,qwen4:35b",
            OIP_AI_CREDITS_ENABLED="1",
        )
    with ExitStack() as stack:

        def start(*args):
            proc = subprocess.Popen([sys.executable, "-m", *args], cwd=ROOT, env=env)
            stack.callback(stop, proc)
            return proc

        server = start(
            "uvicorn",
            "ui_tests.model_app:app" if models else "oip.app:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--no-access-log",
        )
        worker = start("ui_tests.model_app" if models else "oip.worker")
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
def browser_page(site, request):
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
                **getattr(request, "param", {}),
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


def legacy_credentials(page, url):
    """Provision an existing handle using only the isolated test API."""
    data = {"username": "t_" + secrets.token_hex(8), "password": secrets.token_hex(16)}
    headers = {"X-OIP": "browser"}
    assert (
        page.request.post(url + "/api/auth/register", headers=headers, data=data).status
        == 201
    )
    assert page.request.post(url + "/api/auth/logout", headers=headers).status == 204
    return data


def legacy_login(page, data):
    page.locator("#account").click()
    field = page.get_by_label("Email", exact=True)
    field.fill(data["username"])
    page.locator("#pass").fill(data["password"])
    page.locator("#authSubmit").click()
    expect(page.locator("#modal")).not_to_be_visible()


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


def check_colors(element, positive, negative):
    assert element.evaluate(
        """(el, [positive, negative]) => {
          const style = getComputedStyle(el);
          const color = key => style.getPropertyValue('--' + key).trim();
          return color('pos') === color(positive) && color('neg') === color(negative)
            && color('pos') !== color('neg');
        }""",
        [positive, negative],
    )


def check_plot_labels(page):
    page.wait_for_function(
        """() => {
          const label = document.querySelector('#navPlot text');
          const px = parseFloat(getComputedStyle(label).fontSize) * label.getScreenCTM().d;
          return px >= 12 && px <= 13;
        }"""
    )


def check_directory(page):
    find = page.locator
    row = find("#pilotRows tr[onclick]").first
    expect(row.locator(".spark")).to_be_visible()
    for theme in ("light", "dark"):
        expect(find("html")).to_have_attribute("data-theme", theme)
        check_colors(find("html"), "green", "red")
        page.wait_for_function(
            """() => [...document.querySelectorAll('#pilotRows tr[onclick]')].every(row => {
              const line = row.querySelector('.spark path[stroke]');
              const number = row.querySelector('.fullReturn');
              return line && getComputedStyle(line).stroke === getComputedStyle(number).color;
            })"""
        )
        find("#themeToggle").click()
    assert page.evaluate(
        """() => [-.04,0,.04].map(change => {
          const box = document.createElement('div');
          box.innerHTML = tinyCurve([1,1+change],change);
          return box.querySelector('path[stroke]').getAttribute('stroke');
        })"""
    ) == ["var(--neg)", "var(--muted)", "var(--pos)"]
    for lang, positive, negative in (("zh-CN", "red", "green"), ("en", "green", "red")):
        page.set_viewport_size({"width": 390, "height": 844})
        find("#language").select_option(lang)
        expect(find('#pilotHead [data-metric="max_drawdown"]')).to_contain_text(
            "最大回撤" if lang == "zh-CN" else "Max drawdown"
        )
        check_colors(find("html"), positive, negative)
        expect(row.locator(".planname")).to_be_visible()
        expect(row.locator(".star")).to_be_visible()
        expect(row.locator(".pick")).to_be_visible()
        expect(find("#pilotHead button:visible")).to_have_count(3)
        for key in ("annualized", "max_drawdown", "sharpe"):
            selector = f'[data-metric="{key}"]'
            cell = row.locator(selector)
            expect(cell).to_be_visible()
            expect(cell).not_to_have_text("—")
            header = find("#pilotHead " + selector)
            assert abs(cell.bounding_box()["x"] - header.bounding_box()["x"]) < 2
        header = find('#pilotHead [data-metric="max_drawdown"]')
        header.locator("button").click()
        expect(header).to_have_attribute("aria-sort", "descending")
        header.locator("button").click()
        expect(header).to_have_attribute("aria-sort", "ascending")
        warning = (
            find("#pilotRows tr")
            .filter(has_text="Moving average")
            .locator(".universe .tip.warn")
            .first
        )
        expect(warning).to_be_visible()
        warning.click()
        expect(find("#hint")).to_contain_text(
            "高成本" if lang == "zh-CN" else "High cost"
        )
        expect(find("#pilotRows")).to_be_visible()
        page.keyboard.press("Escape")
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        assert find("#area-library .scroll").evaluate(
            "el => el.scrollWidth <= el.clientWidth"
        )
        page.set_viewport_size({"width": 1440, "height": 950})
        toggle = find('button[onclick^="toggleColumns"]')
        ranked = find("#pilotRows tr[onclick]").filter(has_text="市场广度与趋势精选")
        expect(ranked.locator('[data-metric="cumulative"]')).to_have_text("104.221%")
        expect(ranked.locator('[data-metric="annual_turnover"]')).to_have_text(
            "3764.584%"
        )
        expect(find("#pilotHead th")).to_have_count(15)
        assert find("#pilotHead th").evaluate_all(
            "cells=>cells.slice(0,3).map(x=>x.dataset.metric)"
        ) == ["name", "signal_type", "rebalance_frequency"]
        assert page.evaluate("Object.values(cadenceNames())") == (
            ["每日", "3 日", "5 日", "每周", "每月"]
            if lang == "zh-CN"
            else ["Daily", "3-day", "5-day", "Weekly", "Monthly"]
        )
        for field in ("signal_type", "rebalance_frequency"):
            cell = find(f'#pilotHead [data-metric="{field}"]')
            cell.locator("button").click()
            expect(cell).to_have_attribute("aria-sort", "ascending")
            cell.locator("button").click()
            expect(cell).to_have_attribute("aria-sort", "descending")
        find('#pilotHead [data-metric="sharpe"] button').click()
        for count in (12, 15):
            expect(find("#pilotHead th:visible")).to_have_count(count)
            expect(find('#pilotHead [data-metric="cost_initial"]')).to_be_visible()
            page.evaluate("document.fonts.ready")
            assert find("#pilotHead .basis").evaluate_all(
                """labels => labels.length === 3 && labels.every(label =>
                  label.getBoundingClientRect().top >=
                  label.previousElementSibling.getBoundingClientRect().bottom)"""
            )
            assert find("#area-library .scroll").evaluate(
                "el => el.scrollWidth <= el.clientWidth"
            )
            assert ranked.locator(".planname").evaluate(
                """el => el.scrollWidth <= el.clientWidth &&
                  el.clientHeight <= Math.ceil(parseFloat(getComputedStyle(el).lineHeight))"""
            )
            toggle.click()


def test_workflow(site, browser_page):
    url, daily = site
    p = browser_page
    find = p.locator

    def visit(route):
        p.goto(url + "/#" + route)

    def directory_data(route):
        strategies = route.fetch().json()
        trend = next(item for item in strategies if item["id"] == "trend")
        trend["shared"]["metrics"]["cost_initial"] = 0.12
        rotation = next(item for item in strategies if item["id"] == "rotation")
        rotation["name"] = "市场广度与趋势精选"
        metrics = rotation["shared"]["metrics"]
        metrics.update(
            annual_turnover=37.64584,
            oos_start="2025-03-04",
            min_oos_observations=5,
            oos=dict(
                metrics["full"],
                start="2025-03-05",
                end="2025-03-14",
                observations=8,
                cumulative=1.04221,
            ),
        )
        route.fulfill(json=strategies)

    opened = []
    p.on("request", lambda r: opened.append(r.url.split("?")[0].split("/")[-1]))
    p.route("**/api/strategies", directory_data)
    visit("Explore")
    trend = find("tr[onclick]").filter(has_text="Moving average")
    expect(trend).to_be_visible(timeout=15000)
    check_directory(p)
    assert "shared" not in opened and "code" not in opened
    p.unroute("**/api/strategies", directory_data)
    existing = legacy_credentials(p, url)
    for first in (True, False):
        legacy_login(p, existing)
        if first:
            find("#account").click()
            find('[onclick="logout()"]').click()
            expect(find("#modal")).not_to_be_visible()
    trend.click()
    expect(find(".factLine")).to_be_visible()
    check_plot_labels(p)
    expect(find(".detailTop .strategyBadges")).to_contain_text("Daily")
    expect(find('#runOutput [data-range="3Y"]')).to_have_count(0)
    expect(find("#runOutput .presets button")).to_have_count(1)
    expect(find(".signals")).to_contain_text("2025-03-14")
    find(".signals .tip").focus()
    expect(find("#hint")).to_contain_text("not today’s signal")
    find(".topMetrics .metricHint").nth(3).click()
    expect(find("#hint")).to_contain_text("100,000 at the peak")
    shared = download(p, "curve")
    assert shared[0][:2] == ["Date", "NAV"] and shared[-1][0] == "2025-03-14"
    assert "sz.000001" in download(p, "held")[1]
    find('[onclick="trialAction(openPaper)"]').click()
    expect(find("#paperPreview")).to_contain_text("Historical max drawdown")
    assert p.evaluate(
        "Number($('paperForm').dataset.drawdown) === activeRun.result.metrics.full.max_drawdown"
    )
    find("#paperForm").evaluate("form => form.dataset.drawdown = '-0.18'")
    find('#paperForm [name="amount"]').fill("50000")
    expect(find("#paperPreview")).to_contain_text(
        "18.0%, about $9,000 on a market value of $50,000"
    )
    find('#paperForm [name="amount"]').fill("100000")
    expect(find("#paperPreview")).to_contain_text("about $18,000")
    find("#paperForm").evaluate(
        "form => {form.dataset.drawdown = '-0.33053'; form.oninput()}"
    )
    expect(find("#paperPreview")).to_contain_text("about $33,100")
    find("#paperForm").evaluate(
        "form => {delete form.dataset.drawdown; form.oninput()}"
    )
    expect(find("#paperPreview")).not_to_contain_text("Historical max drawdown")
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
    assert p.evaluate("""()=>{
        const row=document.createElement('td');
        row.innerHTML=instrument('sz.000001', {'sz.000001': 'A'});
        const link=row.querySelector('a');
        return [row.textContent,link.dataset.instrument,link.hash];
    }""") == ["000001 A", "SZ.000001", "#Markets/SZ.000001"]
    assert "<a" not in p.evaluate("instrument('sh.000300')")
    find("#overlap select").select_option(index=1)
    expect(find("#overlap")).not_to_have_attribute("aria-busy", "true")
    assert len(download(p, "curve")[0]) == 4
    assert download(p, "metrics")[0][0] == "Metric"
    mobile(p)
    visit("A-Shares/trend")
    find('[aria-label="Make private copy"]').first.click()
    expect(find(".s-row [aria-current=true]:visible")).to_be_visible()
    assert "code" not in opened
    find('[data-do="mode:dev"]').click()
    editor = find("textarea.s-code")
    editor.fill(editor.input_value() + "\n# synthetic edit\n")
    assert opened.count("code") == 1
    find(".s-memo").fill("synthetic revision")
    find('[data-do="saveRun"]:visible').first.click()
    expect(find("#modal")).not_to_be_visible()
    expect(find("#runOutput .factLine")).to_contain_text(
        "Personal backtest", timeout=45000
    )
    expect(find("#runLabel b")).to_have_text("v2")
    find('[data-do="panel:test"]:visible').first.click()
    expect(find("#runOutput .factLine")).to_be_visible()
    check_plot_labels(p)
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


def check_saved_comparison(page):
    find = page.locator
    strategy, job = page.evaluate("[ws.v.id, ws.last.key]")
    page.evaluate("id => openCompare(['b:' + id, 's:rotation'])", job)
    expect(find("#evenRun")).to_be_visible()
    versions = page.evaluate("compareView.data.items.map(item => item.version_id)")
    submitted = []

    def repeat(route):
        submitted.append(route.request.post_data_json["version_id"])
        route.fulfill(status=202, json={"id": f"repeat-{len(submitted)}"})

    page.route("**/api/backtests", repeat)
    page.route(
        "**/api/backtests/repeat-1",
        lambda route: route.fulfill(json={"status": "succeeded"}),
    )
    page.route(
        "**/api/backtests/repeat-2",
        lambda route: route.fulfill(json={"status": "running"}),
    )
    page.route("**/api/backtests/repeat-2", lambda route: route.abort(), times=1)
    find("#evenRun").click()
    expect(find("#modal")).not_to_be_visible()
    expect(find("#evenState")).to_contain_text("Reconnecting")
    page.evaluate("window.dispatchEvent(new Event('online'))")
    expect(find("#evenState")).to_have_text(
        "1 / 2 · you can leave, the runs are kept in the history"
    )
    assert submitted == versions
    page.unroute("**/api/backtests", repeat)

    def running(route):
        detail = route.fetch().json()
        detail["latest"]["status"] = "running"
        route.fulfill(json=detail)

    page.route(f"**/api/strategies/{strategy}", running, times=1)
    page.route(f"**/api/backtests/{job}", lambda route: route.abort(), times=1)
    find(".comparedItem .planname").first.click()
    progress = find("#runProgress")
    expect(progress).to_contain_text("Reconnecting")
    expect(progress).not_to_contain_text("Elapsed")
    page.evaluate("window.dispatchEvent(new Event('online'))")
    expect(progress).to_contain_text("Done")
    expect(progress).not_to_contain_text("Took")
    expect(find("#runLabel b")).to_have_text("v2")


def test_backtest_recovery_and_drafts(site, browser_page):
    url, _ = site
    page = browser_page
    find = page.locator
    page.goto(url + "/#Explore")
    expect(find("#pilotRows .planname").first).to_be_visible(timeout=15000)
    legacy_login(page, legacy_credentials(page, url))
    page.goto(url + "/#A-Shares/rotation")
    find('[aria-label="Make private copy"]').first.click()
    find('[data-do="mode:dev"]').click()
    editor = find("textarea.s-code")
    draft = editor.input_value() + "\n# keep this draft\n"
    editor.fill(draft + "(")
    find(".s-row [aria-current=true]:visible").click(button="right")
    page.get_by_role("menuitem", name="Run backtest").click()
    expect(find("#versionChoice .dark")).to_be_disabled()
    expect(find('#versionChoice [value="saved"]')).to_be_focused()
    expect(find("#modal .bad")).to_contain_text("Bracket")
    find("#modal .ib").click()
    editor.fill(draft)
    page.evaluate("studioActions.run()")
    expect(find("#versionChoice .dark")).to_be_enabled()
    expect(find("#versionChoice .dark")).to_be_focused()
    page.keyboard.press("Escape")
    find('[data-do="panel:test"]:visible').first.click()
    find('[data-do="compare"]').click()
    expect(find("#versionChoice")).to_be_visible()
    find("#modal .ib").click()
    assert page.evaluate("(async () => (await api('/backtests')).items.length)()") == 0
    find('#paramsForm [name="start"]').fill("2025-03-05")
    find('#paramsForm [name="count"]').fill("2")
    button = find("#paramsForm button.dark")
    posts, polls, lookups, reads = [], [], [], []

    def disconnect(route):
        request = route.request
        path = request.url.removeprefix(url + "/api/")
        if request.method == "POST":
            posts.append(request.post_data_json)
            if len(posts) == 2:
                return route.abort()
            if len(posts) == 3:
                assert route.fetch().status == 202
                return route.abort()
        elif path == "backtests":
            lookups.append(path)
        elif path.endswith("/result"):
            reads.append(path)
            if len(reads) == 1:
                return route.fulfill(status=503, json={"detail": "Unavailable"})
        elif "?" not in path:
            polls.append(path)
            if len(polls) == 1:
                return route.abort()
            if len(polls) == 2:
                return route.fulfill(status=502, body="Bad gateway")
        route.continue_()

    page.route("**/api/backtests**", disconnect)
    button.click()
    find('#versionChoice [value="saved"]').click()
    expect(find("#runProgress")).to_contain_text("Reconnecting")
    expect(find("#runProgress")).to_contain_text("Elapsed")
    expect(button).to_be_disabled()
    page.evaluate("window.dispatchEvent(new Event('online'))")
    expect(find("#runProgress")).to_contain_text(
        "temporarily unavailable", timeout=45000
    )
    assert len(polls) >= 3 and len(set(polls)) == 1
    find("#runProgress button").click()
    expect(find("#runOutput .factLine")).to_be_visible()
    assert len(posts) == 1 and reads == [polls[0] + "/result"] * 2
    assert posts[0]["start"] == "2025-03-05" and posts[0]["params"] == {"count": 2}
    expect(editor).to_have_value(draft)
    assert page.evaluate("dirty()")

    button.click()
    find('#versionChoice [value="saved"]').click()
    expect(find("#runProgress")).to_contain_text("not submitted")
    expect(button).to_be_enabled()
    assert len(lookups) == 1 and len(posts) == 2
    assert (
        page.evaluate("(async () => (await api('/backtests?q=')).items.length)()") == 1
    )

    button.click()
    find("#versionChoice .dark").click()
    expect(find("#runLabel b")).to_have_text("v2", timeout=45000)
    assert len(lookups) == 2 and len(posts) == 3
    assert posts[2]["version_id"] != posts[0]["version_id"]
    for key in ("start", "end", "params"):
        assert posts[2][key] == posts[0][key]
    assert not page.evaluate("dirty()")
    assert (
        page.evaluate("(async () => (await api('/backtests?q=')).items.length)()") == 2
    )

    find('[data-do="panel:code"]:visible').first.click()
    new_draft = editor.input_value() + "\n# still editing\n"
    editor.fill(new_draft)
    page.unroute("**/api/backtests**", disconnect)
    check_saved_comparison(page)
    expect(editor).to_have_value(new_draft)
    page.route(
        "**/api/backtests",
        lambda route: route.fulfill(status=401, json={"detail": "Sign in again"}),
    )
    button.click()
    find('#versionChoice [value="saved"]').click()
    expect(find("#runProgress")).to_contain_text("Sign in again")
    expect(find("#runProgress button")).to_have_text("Log in")
    expect(editor).to_have_value(new_draft)
    assert page.evaluate("dirty()")


@pytest.mark.parametrize("browser_page", [{"has_touch": True}], indirect=True)
def test_range_race_and_home_disclosure(site, browser_page):
    url, _ = site
    page = browser_page
    find = page.locator
    paths = []
    page.on("request", lambda r: paths.append(r.url.split("?")[0].split("/")[-1]))
    page.route("**/api/daily", lambda route: route.fulfill(json={"ai": True}))
    page.goto(url)
    check_colors(find("#demoBacktest"), "green", "red")
    expect(find("#homeStrategies .thumb svg").first).to_be_visible()
    assert "shared" not in paths and "code" not in paths
    order, labels = page.evaluate("""() => {
        const candidates=Array.from({length:8},(_,i)=>({
            id:'p'+i, name:'Z'+i, official:true, kind:'cross',
            category:i%2?'Market timing':'Asset allocation',
            featured_rank:i<2?null:8-i
        }));
        const chosen=homeSelection(candidates);
        const tag=v=>{
            const node=document.createElement('div');
            node.innerHTML=identity(v);
            return node.querySelector('small').textContent;
        };
        return [chosen.map(v=>v.id),chosen.map(tag)];
    }""")
    assert order == ["p7", "p6", "p5", "p4", "p3", "p2"]
    assert labels == ["Official · Market timing", "Official · Asset allocation"] * 3
    expect(find("#askForm button")).to_have_attribute("aria-label", "Generate strategy")
    expect(find("#askInput")).to_have_attribute(
        "placeholder", "Describe an idea for an AI draft"
    )
    find("#askForm button").hover()
    expect(find("#hint")).to_contain_text("AI service")
    mobile(page)
    page.unroute("**/api/daily")
    page.goto(url + "/#A-Shares/trend")
    expect(find(".topMetrics")).to_be_visible()
    page.set_viewport_size({"width": 390, "height": 844})
    drawdown = find(".topMetrics .metricHint").nth(3)
    drawdown.evaluate("el => el.scrollIntoView({block:'center',behavior:'instant'})")
    drawdown.tap()
    hint = find("#hint")
    expect(hint).to_contain_text("100,000 at the peak")
    moved = page.evaluate(
        """() => new Promise(resolve => {
          const before = scrollY;
          window.scrollBy({top:24,behavior:'instant'});
          requestAnimationFrame(() => requestAnimationFrame(() => resolve(scrollY - before)));
        })"""
    )
    assert moved == 24
    expect(hint).to_be_visible()
    assert drawdown.evaluate(
        """el => {
          const box = document.getElementById('hint');
          return Math.abs(el.getBoundingClientRect().top - parseFloat(box.style.top)
            - box.offsetHeight - 8) < 2;
        }"""
    )
    page.keyboard.press("Escape")
    expect(hint).to_have_count(0)
    page.set_viewport_size({"width": 1440, "height": 950})
    page.evaluate(
        """() => {
          const {id,result} = activeRun;
          const earlier = ['2024-10-01','2024-12-13','2025-02-14'].map(date =>
            ({...result.curve[0],date}));
          paintResult(id,{...result,curve:[...earlier,...result.curve]});
        }"""
    )
    pending = []
    page.route("**/shared?start=*", lambda route: pending.append(route))
    top = find(".topMetrics")
    original = top.inner_text()
    with page.expect_request("**/shared?start=2025-02-14"):
        find('[data-range="1M"]').click()
    expect(top).to_have_attribute("aria-busy", "true")
    assert top.inner_text() == original
    find('[data-range="All"]').click()
    with page.expect_response("**/shared?start=2025-02-14"):
        pending.pop().fulfill(
            json={"range": {"start": "2025-02-14", "end": "2025-03-14"}}
        )
    expect(find(".presets .on")).to_have_text("All")
    with page.expect_request("**/shared?start=2024-12-14"):
        find('[data-range="3M"]').click()
    expect(top).to_have_attribute("aria-busy", "true")
    pending.pop().fulfill(status=503, json={})
    expect(find(".presets .on")).to_have_text("All")
    assert top.inner_text() == original
    with page.expect_request("**/shared?start=2024-12-14"):
        find('[data-range="3M"]').click()
    expect(top).to_have_attribute("aria-busy", "true")
    pending.pop().fulfill(
        json={
            "range": {
                "start": "2024-12-13",
                "end": "2025-03-14",
                "cumulative": 0.05,
                "benchmark_return": 0.02,
                "excess": 0.03,
                "max_drawdown": -0.18,
                "sharpe": 1.25,
            }
        }
    )
    expect(find(".factLine")).to_contain_text("2024-12-13 — 2025-03-14")
    expect(top).not_to_contain_text("Annualized")
    expect(top.locator("b")).to_have_text(
        ["+5.00%", "+2.00%", "+3.00%", "-18.00%", "1.25"]
    )
    expect(find(".periodTable")).to_contain_text("Annualized")


def test_strategy_posts_and_images(site, browser_page):
    url, _ = site
    page = browser_page
    find = page.locator
    page.goto(url + "/#A-Shares/trend")
    expect(find(".topMetrics")).to_be_visible()
    box = find("#strategyPosts")
    expect(box).to_have_count(0)

    def post(path, body):
        response = page.request.post(
            url + "/api/" + path, data=body, headers={"X-OIP": "browser"}
        )
        assert response.status == 201
        return response.json()

    post("auth/register", {"username": "reader", "password": secrets.token_hex(12)})
    name = page.request.get(url + "/api/strategies/trend").json()["name"]
    post("posts", {"text": f"@{name} First post", "strategies": ["trend"]})
    pending = []
    hot = "**/api/posts?sort=hot&limit=3&strategy=trend"
    latest = "**/api/posts?sort=new&limit=3&strategy=trend"
    page.route(hot, pending.append)
    page.reload()
    expect(find(".topMetrics")).to_be_visible()
    popular = box.get_by_role("button", name="Popular")
    expect(popular).to_have_attribute("aria-pressed", "true")
    mobile(page)
    # The entrance transform changes the scroll anchor when it ends.
    find("#app").evaluate("el => Promise.all(el.getAnimations().map(a => a.finished))")
    page.evaluate("document.fonts.ready")
    metrics = find(".topMetrics").element_handle()
    box.evaluate("el => el.scrollIntoView({behavior:'instant',block:'center'})")
    y = page.evaluate("scrollY")
    box.get_by_role("button", name="Latest").click()
    expect(box).to_contain_text("First post")
    with page.expect_response(hot):
        pending.pop().fulfill(json={"items": [], "next": None})
    expect(box).to_contain_text("First post")
    assert metrics.evaluate("el => el.isConnected") and page.evaluate("scrollY") == y

    page.unroute(hot)
    page.route(latest, lambda route: route.fulfill(status=503, json={}), times=1)
    with page.expect_response(hot):
        popular.click()
    box.get_by_role("button", name="Latest").click()
    box.get_by_role("button", name="Retry").click()
    expect(box).to_contain_text("First post")
    assert metrics.evaluate("el => el.isConnected")
    box.get_by_role("button", name="View all").click()
    expect(find("#feedTitle")).to_have_text(name)
    expect(find(".feedHead [data-sort=new]")).to_have_attribute("aria-pressed", "true")
    expect(find("#feedList")).to_contain_text("First post")

    form = find(".compose")
    fault = form.locator(".fault")
    expect(form.locator("[data-tool=video], [data-tool=audio]")).to_have_count(0)
    form.locator("input[type=file]").set_input_files(
        {"name": "clip.mp4", "mimeType": "video/mp4", "buffer": b"clip"}
    )
    expect(fault).to_have_text("Only images can be attached")
    find("#feedList [data-reply]").first.click()
    expect(form.locator("textarea")).to_have_attribute("aria-label", "Your reply")
    expect(form.locator("[data-tool=video], [data-tool=audio]")).to_have_count(0)
    for event in ("drop", "paste"):
        form.locator("textarea").fill(event)
        expect(fault).to_be_empty()
        form.locator("textarea").evaluate(
            """(area, event) => {
              const data = new DataTransfer();
              data.items.add(new File(['audio'], 'clip.mp3', {type:'audio/mpeg'}));
              area.dispatchEvent(event === 'drop'
                ? new DragEvent('drop', {dataTransfer:data, bubbles:true})
                : new ClipboardEvent('paste', {clipboardData:data}));
            }""",
            event,
        )
        expect(fault).to_have_text("Only images can be attached")

    with page.expect_response("**/api/media") as upload:
        form.locator("textarea").evaluate(
            """area => {
              const canvas = document.createElement('canvas');
              canvas.width = 2048;
              canvas.toBlob(blob => {
                const data = new DataTransfer();
                data.items.add(new File([blob], 'chart.png', {type:'image/png'}));
                area.dispatchEvent(new ClipboardEvent('paste', {clipboardData:data}));
              });
            }"""
        )
    assert upload.value.status == 201 and upload.value.json()["width"] == 1920
    form.locator(".dark").click()
    expect(find("#feedList .shots img")).to_be_visible()

    page.goto(url + "/#Forum")
    title = find("#feedTitle")
    expect(title).to_have_text("Forum")
    expect(title).to_have_css("font-size", "24px")
    assert title.evaluate(
        "el => el.getBoundingClientRect().left - el.parentElement.getBoundingClientRect().left >= 20"
    )


def test_local_fonts_and_print(site, browser_page):
    url, _ = site
    page = browser_page
    page.emulate_media(reduced_motion="reduce")
    page.add_init_script(
        """localStorage.setItem('oip-language', 'zh-CN');
        window.print = () => window.printed = document.fonts.status;"""
    )
    pending = []
    page.route("**/web/fonts/oip-sans-*.woff2", pending.append)
    page.goto(url, wait_until="domcontentloaded")
    expect(page.locator("#heroCard")).to_be_visible()
    page.evaluate("() => { window.print() }")
    assert not page.evaluate("window.printed")
    assert len(pending) == 1
    pending.pop().continue_()
    page.wait_for_function("window.printed === 'loaded'")
    urls = page.evaluate(
        """performance.getEntriesByType('resource').filter(e => e.name.endsWith('.woff2'))
           .map(e => e.name.replace(location.origin, ''))"""
    )
    assert len(urls) == 4, urls
    assert all(path.startswith("/web/fonts/") for path in urls)
    assert page.evaluate("""document.fonts.check('600 42px "OIP Han Serif"', '策略')""")
    assert page.evaluate("""document.fonts.check('400 14px "OIP Han Sans"', '广场')""")
    assert "OIP Sans" in page.evaluate(
        "document.querySelector('#field').getContext('2d').font"
    )
    page.locator("#language").select_option("en")
    page.evaluate("document.fonts.ready")
    expect(page.locator(".hero h1")).to_have_css("font-weight", "600")
    assert page.evaluate("""document.fonts.check('600 42px "OIP Serif"', 'Every')""")


def test_scope_filters_and_navigation(site, browser_page):
    url, _ = site
    p = browser_page
    p.goto(url + "/#Explore")
    find = p.locator
    expect(find("#pilotRows .planname")).to_have_count(2)
    p.select_option("#language", "zh-CN")
    expect(find('#marketFilter option[value="AShareETF"]')).to_have_text("A股ETF")
    assert p.evaluate("tagLabel('ETF')") == "A股ETF"
    p.select_option("#language", "en")
    expect(find('#marketFilter option[value="AShareETF"]')).to_have_text("A-share ETF")
    p.select_option("#marketFilter", "AShare")
    p.select_option("#sourceFilter", "official")
    row = find("#pilotRows tr[onclick]").first
    decided = p.evaluate(
        "pilotCatalog.find(v=>v.signal_type && v.official && !v.hidden)"
    )
    assert decided
    p.select_option("#signalTypeFilter", decided["signal_type"])
    p.select_option("#frequencyFilter", decided["rebalance_frequency"])
    find("#pilotSearch").fill(decided["name"])
    expect(find("#pilotRows .planname")).to_have_count(1)
    label = row.locator('td[data-metric="signal_type"] span')
    label.focus()
    expect(find("#hint")).to_be_visible()
    p.keyboard.press("Escape")
    row.locator(".planname").click()
    expect(find(".detailTop .strategyBadges")).to_be_visible()
    find(".detailTop button").first.click()
    expect(find("#pilotSearch")).to_have_value(decided["name"])
    expect(find("#pilotRows .planname")).to_have_count(1)
    p.set_viewport_size({"width": 390, "height": 844})
    expect(find("#filterCount")).to_have_text("4")
    expect(find("#marketFilter")).not_to_be_visible()
    find("#filterToggle").click()
    expect(find("#marketFilter")).to_be_visible()
    p.select_option("#marketFilter", "AShareETF")
    expect(find("#pilotRows .planname")).to_have_count(0)
    find("#clearPilotFilters").click()
    expect(find("#pilotSearch")).to_have_value("")
    expect(find("#clearPilotFilters")).to_be_hidden()
    expect(find("#pilotRows .planname")).to_have_count(2)
    assert p.evaluate("document.documentElement.scrollWidth<=innerWidth")


def test_rebalance_descriptions(site, browser_page):
    url, _ = site
    page = browser_page
    page.goto(url + "/#Explore")
    expect(page.locator("#pilotRows .planname").first).to_be_visible()
    descriptions = [
        ("1d", "每个交易日开盘时调仓", "open of every trading day"),
        ("3d", "资金分成3份，每天调一份，3日调仓", "3 equal parts"),
        ("5d", "资金分成5份，每天调一份，5日调仓", "5 equal parts"),
        (
            "weekly:last",
            "每周最后一个交易日收盘后计算，次日开盘调仓",
            "last trading day of each week",
        ),
        (
            "monthly:last",
            "每月最后一个交易日收盘后计算，次日开盘调仓",
            "last trading day of each month",
        ),
        ("1d", "每个交易日检查一次，需要买卖时在次日开盘调仓", "only when needed"),
    ]
    for lang in ("en", "zh-CN"):
        page.select_option("#language", lang)
        expect(page.locator("#pilotRows .planname").first).to_be_visible()
        for i, (key, cn, en) in enumerate(descriptions):
            sample = {
                "official": True,
                "id": "single_broad_timing_510500" if i == 5 else "sample",
                "rebalance_frequency": key,
                "tags": [],
            }
            hint, badge, profile = page.evaluate(
                "v => [cadenceHint(v), cadenceTag(v), plainProfile(v)]", sample
            )
            assert hint == cn if lang == "zh-CN" else en in hint
            assert hint in badge and hint in profile
            assert (
                page.evaluate("v => cadenceHint({...v,official:false})", sample) == ""
            )


def test_oos_cohorts_and_markers(site, browser_page):
    url, _ = site
    p = browser_page
    cutoff = "2025-03-04"

    def update(item):
        metrics = item["metrics"]
        metrics.update(
            oos_start=cutoff,
            min_oos_observations=1,
            oos=dict(metrics["full"], start=cutoff, observations=8),
        )

    def listing(route):
        data = route.fetch().json()
        for index, item in enumerate(data):
            result = item["shared"]
            update(result)
            result["snapshot"]["benchmark"] = f"distinct-{index}"
            result["snapshot"]["market_sha256"] = str(index)
        route.fulfill(json=data)

    def shared(route):
        data = route.fetch().json()
        update(data)
        route.fulfill(json=data)

    def compare(route):
        data = route.fetch().json()
        data["oos_start"] = cutoff
        route.fulfill(json=data)

    p.route("**/api/strategies", listing)
    p.route("**/api/strategies/*/shared", shared)
    p.route("**/api/comparison?*", compare)
    p.goto(url + "/#Explore")
    section = p.locator("#pilotRows .cohort")
    expect(section).to_have_count(1)
    expect(section).to_contain_text(cutoff)
    section.locator("[data-tip]").focus()
    expect(p.locator("#hint")).to_contain_text("own benchmark")
    expect(p.locator(".miniCell .oosMark")).to_have_count(2)
    p.evaluate(
        "pilotCatalog[0].shared.metrics.initial_cash+=100; $('pilotSearch').dispatchEvent(new Event('input'))"
    )
    expect(section).to_have_count(2)
    p.goto(url + "/#A-Shares/trend")
    expect(p.locator("#navPlot .oosMark")).to_have_count(1)
    p.goto(url + "/#Compare/s:trend,s:rotation")
    expect(p.locator("#compareChart .oosMark")).to_have_count(1)
    expect(p.locator("#compareChart")).to_contain_text(cutoff)


def test_pixiu_smile_sizes_and_motion(site, browser_page):
    url, _ = site
    page = browser_page
    page.goto(url + "/#Explore")
    expect(page.locator("#pilotRows .planname").first).to_be_visible()
    page.emulate_media(reduced_motion="no-preference")
    page.evaluate("""() => {
        document.querySelector('#app').innerHTML = '<div class="busy" id="pets">'+
        [40,46,112].map(n=>`<span style="--pet:${n}px">${pixiu()}</span>`).join('')+'</div>';
    }""")
    for theme in ("light", "dark"):
        page.evaluate("v=>document.documentElement.dataset.theme=v", theme)
        for index, side in enumerate([40, 46, 112]):
            icon = page.locator("#pets svg.pixiu").nth(index)
            expect(icon.locator(".teeth")).to_have_count(0)
            mouth = icon.locator(".cut.smile")
            expect(mouth).to_have_attribute(
                "d", "M31 138H48V154H66V169H134V154H152V138H169"
            )
            assert round(icon.bounding_box()["width"]) == side
            assert mouth.evaluate("""mouth=>{
                const style=getComputedStyle(mouth),matrix=new DOMMatrix(style.transform);
                return style.stroke!==getComputedStyle(mouth.closest('svg').querySelector('.stone')).fill &&
                  style.animationName==='petSmile' && matrix.a===1 && matrix.d===1 && Math.abs(matrix.f)<=1.51;
            }""")
    page.emulate_media(reduced_motion="reduce")
    expect(page.locator("#pets .smile").first).to_have_css("animation-name", "none")


def test_backtest_limit_messages_and_five_result_batch(site, browser_page):
    page = browser_page
    url, _ = site
    page.goto(url + "/#Explore")
    expect(page.locator("#pilotSearch")).to_be_visible()
    queued = set()
    submitted = []
    simultaneous = []

    def serve(route):
        if route.request.method == "POST":
            if len(queued) >= 2:
                route.fulfill(
                    status=429,
                    json={
                        "code": "backtest_active",
                        "limit": 2,
                        "detail": "Up to 2 queued or running backtests at once.",
                        "detail_zh": "排队和运行中的回测合计最多 2 个。",
                    },
                )
                return
            job = route.request.post_data_json["version_id"]
            submitted.append(job)
            queued.add(job)
            simultaneous.append(len(queued))
            route.fulfill(status=202, json={"id": job})
        else:
            job = route.request.url.split("/")[-1]
            queued.discard(job)
            route.fulfill(json={"id": job, "status": "succeeded"})

    page.route("**/api/backtests**", serve)
    batch = """async()=> (await runBatch(Array.from({length:5},(_,n)=>({version_id:'v'+n})),new AbortController().signal,()=>{})).map(j=>j.id)"""
    assert page.evaluate(batch) == submitted == [f"v{i}" for i in range(5)]
    assert max(simultaneous) == 2 and not queued
    queued.update(["other", "busy"])
    submit = """async()=>{try{await submitJob({version_id:'extra'},new AbortController().signal,()=>{})}catch(e){return [e.status,e.message]}}"""
    assert page.evaluate(submit) == [
        429,
        "Up to 2 queued or running backtests at once.",
    ]
    page.select_option("#language", "zh-CN")
    assert page.evaluate(submit) == [429, "排队和运行中的回测合计最多 2 个。"]
