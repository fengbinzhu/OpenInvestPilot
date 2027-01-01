"""Role transitions, guest execution and ETF creation through the live synthetic UI."""

import secrets
import sqlite3

import pytest
import test_browser_synthetic as ui
from test_browser_synthetic import download, expect, mobile

site = ui.site
browser_page = ui.browser_page
workspace = ui.workspace


def lock(workspace):
    with sqlite3.connect(workspace / "synthetic.db") as conn:
        conn.execute(
            "UPDATE strategy_versions SET locked=1, restricted=1 WHERE strategy_id='trend'"
        )
        conn.execute("UPDATE strategies SET code_public=0 WHERE id='trend'")
        return conn.execute(
            "SELECT id FROM strategy_versions WHERE strategy_id='trend'"
        ).fetchone()[0]


def register(page, url):
    creds = {
        "username": "u" + secrets.token_hex(6),
        "password": secrets.token_urlsafe(18),
    }
    response = page.request.post(
        url + "/api/auth/register",
        headers={"X-OIP": "browser"},
        data=creds,
    )
    assert response.status == 201
    return creds


def change_role(page, url, workspace, creds, enabled):
    role(workspace, creds["username"], enabled)
    assert page.request.get(url + "/api/me").status == 401
    reply = page.request.post(
        url + "/api/auth/login", headers={"X-OIP": "browser"}, data=creds
    )
    assert reply.status == 200


def role(workspace, name, value):
    with sqlite3.connect(workspace / "synthetic.db") as conn:
        changed = conn.execute(
            "UPDATE users SET is_admin=? WHERE username=?", (value, name)
        )
        assert changed.rowcount == 1


@pytest.mark.parametrize("site", [True], indirect=True)
def test_guest_dates_paper_and_exports(site, browser_page, workspace):
    url, _ = site
    page = browser_page
    find = page.locator
    key = lock(workspace)
    with sqlite3.connect(workspace / "synthetic.db") as conn:
        conn.execute(
            "UPDATE strategy_versions SET rebalance_frequency='weekly:last' WHERE strategy_id='trend'"
        )
    page.goto(url + "/#A-Shares/trend")
    expect(find(".signals")).to_be_visible()
    expect(find("#paperForm .nextRebalance")).to_have_text("Next rebalance 2025-03-21")
    expect(find('[aria-label="Make private copy"]')).to_have_count(0)
    shown = page.evaluate("""() => {
        const div=document.createElement('div');
        div.innerHTML=displayQuantity(1234567.891234567);
        const span=div.querySelector('span.quantity');
        return [span.textContent,span.title];
    }""")
    assert shown == ["1,234,568", "1234567.891234567"]
    for kind in ("held", "trades", "metrics", "curve"):
        rows = download(page, kind)
        if kind in ("held", "trades"):
            assert len(rows) > 1 and all(
                row[2].startswith("Synthetic") for row in rows[1:]
            )
            column = rows[0].index("Quantity")
            assert all(float(row[column]) > 0 for row in rows[1:])
        assert rows and "class Trend" not in str(rows) and "self.buy" not in str(rows)
    find('[aria-label="Run backtest"]').first.click()
    expect(find("#paramsForm")).to_be_visible()
    assert page.request.get(url + "/api/me").json()["guest"]
    assert page.request.get(url + "/api/versions/" + key + "/code").status == 404
    expect(find("#chatInput")).to_be_disabled()
    expect(find("#chatInput")).to_have_attribute(
        "placeholder", "Locked code is never sent to AI."
    )
    expect(find(".s-code")).to_have_count(0)
    expect(find('#paramsForm input[type="number"]')).to_have_count(0)
    expect(find('[data-do="panel:code"]')).to_have_count(0)
    find('#paramsForm [name="start"]').fill("2025-03-05")
    find('#paramsForm [name="end"]').fill("2025-03-25")
    with page.expect_response(
        lambda r: r.url.endswith("/api/backtests") and r.status == 202
    ) as job:
        find("#paramsForm .dark").click()
    submitted = job.value.json()
    assert submitted["inputs"]["params"] == {}
    expect(find("#runOutput .factLine")).to_contain_text(
        "Personal backtest", timeout=45000
    )
    assert page.evaluate("activeRun.result.curve[0].date") == "2025-03-05"
    assert page.evaluate("activeRun.result.curve.at(-1).date") == "2025-03-25"
    assert not page.evaluate("document.body.innerText.includes('class Trend')")
    mobile(page)
    page.goto(url + "/#Compare/s:trend,b:" + submitted["id"])
    expect(find("#overlap tbody tr")).to_have_count(1)
    page.goto(url + "/#A-Shares/trend")
    find("#language").select_option("zh-CN")
    find("#themeToggle").click()
    expect(find("html")).to_have_attribute("data-theme", "dark")
    page.set_viewport_size({"width": 390, "height": 844})
    find('[onclick="trialAction(openPaper)"]').click()
    expect(find("#paperPreview")).to_be_visible()
    expect(find("#paperForm .nextRebalance")).to_have_text("下次调仓 2025-03-21")
    expect(
        find('#paperForm [data-tip*="按比例模拟，可能出现不足一手的数量"]')
    ).to_have_count(1)
    find('#paperForm [name="amount"]').fill("1000")
    find("#paperForm .dark").click()
    expect(find("[data-wallet=profit]")).to_be_visible()
    paper = page.request.get(url + "/api/papers").json()[0]
    assert paper["amount"] == 1000 and paper["start"] == "2025-03-17"
    assert paper["next_rebalance"] == "2025-03-21"
    expect(find(".rowItem.waiting .nextRebalance")).to_have_text("下次调仓 2025-03-21")
    find("[data-wallet=held]").click()
    expect(find("[data-pane=held] .nextRebalance")).to_have_text("下次调仓 2025-03-21")
    mobile(page)
    assert page.request.get(url + "/api/me").json()["guest"]

    # Withdrawn legacy projects no longer have a Studio link. Keep the owner's
    # historical run usable on a phone, including a reload and comparison.
    with sqlite3.connect(workspace / "synthetic.db") as conn:
        conn.execute("UPDATE strategies SET withdrawn=1 WHERE id='trend'")
        conn.execute("UPDATE strategy_versions SET engine='akquant' WHERE id=?", (key,))
    page.goto(url + "/#My-Pilot/runs")
    expect(find("#runRows")).to_contain_text("旧引擎，不能再运行")
    find("#runRows .planname").click()
    expect(find("#runOutput .factLine")).to_contain_text("个人历史回测")
    page.reload()
    expect(find("#runOutput")).to_contain_text("旧引擎，不能再运行")
    expect(find("#paramsForm")).to_have_count(0)
    assert page.evaluate("activeRun.result.curve.at(-1).date") == "2025-03-25"
    page.goto(url + "/#Compare/s:rotation,b:" + submitted["id"])
    expect(find("#evenRun")).to_be_disabled()
    expect(find("#compareBody")).to_contain_text("旧引擎，不能再运行")


@pytest.mark.parametrize("site", [True], indirect=True)
def test_guest_can_align_shared_dates(site, browser_page, workspace):
    url, publish = site
    page = browser_page
    lock(workspace)
    with sqlite3.connect(workspace / "synthetic.db") as conn:
        conn.execute(
            "UPDATE strategy_versions SET standard_start='2025-03-05' WHERE strategy_id='rotation'"
        )
    publish("2025-03-14")
    page.goto(url + "/#Compare/s:trend,s:rotation")
    page.locator("#evenRun").click()
    page.wait_for_function(
        "compareKeys.length===2 && compareKeys.every(key=>key.startsWith('b:'))",
        timeout=45000,
    )
    expect(page.locator("#overlap tbody tr")).to_have_count(1)
    assert page.request.get(url + "/api/me").json()["guest"]
    jobs = page.request.get(url + "/api/backtests").json()["items"]
    assert len(jobs) == 2
    assert all(
        job["inputs"]["start"] == "2025-03-05" and job["status"] == "succeeded"
        for job in jobs
    )


def test_admin_readonly_copy_and_revocation(site, browser_page, workspace):
    url, _ = site
    page = browser_page
    find = page.locator
    key = lock(workspace)
    credentials = register(page, url)
    page.goto(url + "/#Studio/trend")
    expect(find("#paramsForm")).to_be_visible()
    expect(find(".s-code")).to_have_count(0)
    assert page.request.get(url + "/api/versions/" + key + "/code").status == 404
    change_role(page, url, workspace, credentials, True)
    page.reload()
    find('[data-do="mode:dev"]').click()
    editor = find("textarea.s-code")
    expect(editor).to_be_visible()
    assert "class Trend" in editor.input_value()
    assert editor.evaluate("el=>el.readOnly")
    assert page.evaluate("ws.v.locked && !ws.v.ai_allowed")
    expect(find("#chatInput")).to_be_disabled()
    find('[data-do="copy"]:visible').first.click()
    page.wait_for_function("ws.v?.mine && ws.v.locked && ws.src?.editable")
    expect(editor).to_be_editable()
    assert page.evaluate("!ws.v.code_public && !ws.v.ai_allowed")
    copied = page.evaluate("ws.v.version_id")
    editor.fill(editor.input_value() + "\n# private browser edit\n")
    expect(find(".s-memo")).to_be_visible()
    change_role(page, url, workspace, credentials, False)
    page.evaluate("window.dispatchEvent(new Event('focus'))")
    page.wait_for_function("!feed.admin && !ws.src && !ws.v?.readable")
    expect(find(".s-code")).to_have_count(0)
    assert page.evaluate("!ws.draft && !ws.saved && !ws.drafts.size")
    for version in (key, copied):
        assert (
            page.request.get(url + "/api/versions/" + version + "/code").status == 404
        )
    assert "private browser edit" not in page.content()
    assert "class Trend" not in page.content()


def test_official_release_confirmation(site, browser_page, workspace):
    url, _ = site
    page = browser_page
    lock(workspace)
    folder = str(workspace / "strategy/library/trend")
    with sqlite3.connect(workspace / "synthetic.db") as conn:
        conn.execute(
            "UPDATE strategy_versions SET library_path=? WHERE strategy_id='trend'",
            (folder,),
        )
    credentials = register(page, url)
    page.goto(url + "/#A-Shares/trend")
    expect(page.locator("#navPlot")).to_be_visible()
    toggle = page.locator("#releaseSource")
    expect(toggle).to_have_count(0)
    path = page.locator(".libraryPath code")
    expect(path).to_have_count(0)
    change_role(page, url, workspace, credentials, True)
    page.reload()
    page.locator("details.editor summary").click()
    expect(toggle).not_to_be_checked()
    expect(path).to_have_text(folder)
    questions = []

    def decide(dialog):
        questions.append(dialog.message)
        if len(questions) == 1:
            dialog.dismiss()
        else:
            dialog.accept()

    page.on("dialog", decide)
    toggle.click()
    expect(toggle).not_to_be_checked()
    assert "cannot be undone" in questions[0]
    toggle.click()
    expect(toggle).to_be_checked()
    expect(toggle).to_be_disabled()
    change_role(page, url, workspace, credentials, False)
    page.evaluate("refreshRole()")
    expect(path).to_have_count(0)
    page.reload()
    expect(page.locator('[aria-label="Make private copy"]').first).to_be_visible()
    expect(toggle).to_have_count(0)


def test_etf_wizard_and_filter(site, browser_page):
    url, _ = site
    page = browser_page
    find = page.locator
    register(page, url)
    page.goto(url + "/#Explore")
    expect(find("#marketFilter")).to_be_visible()
    expect(find("#pilotRows")).to_contain_text("Full-period metrics")
    expect(find('#marketFilter option[value="AShareETF"]')).to_have_text("A-share ETF")
    find("#marketFilter").select_option("AShareETF")
    expect(find("#pilotRows .planname")).to_have_count(0)
    find("#marketFilter").select_option("AShare")
    expect(find("#pilotRows .planname")).to_have_count(2)
    page.goto(url + "/#Studio/trend")
    find('[data-do="mode:dev"]').click()
    find('[data-do="generate"]:visible').first.click()
    form = find("#generateForm")
    expect(form).to_be_visible()
    expect(form.locator('option[value="AShareETF"]')).to_have_text("A-share ETF")
    form.locator('[name="market"]').select_option("AShareETF")
    form.locator('[name="kind"]').select_option("cross")
    group = form.locator('[name="universe"]')
    assert group.locator("option").count() > 1
    group.select_option(index=1)
    expect(find("#instrumentPicker")).not_to_be_visible()
    group.select_option("")
    expect(find("#instrumentPicker")).to_be_visible()
    pool = form.locator('[name="pool"]')
    choices = pool.locator("option").evaluate_all(
        "rows=>rows.slice(0,2).map(r=>r.value)"
    )
    assert len(choices) == 2
    form.locator('[name="filter"]').fill(choices[0])
    assert pool.locator("option:not([hidden])").count() == 1
    form.locator('[name="filter"]').fill("")
    pool.select_option(choices)
    with page.expect_response(
        lambda r: r.url.endswith("/api/generations") and r.status == 202
    ) as sent:
        form.locator(".dark").click()
    body = sent.value.request.post_data_json
    assert body["pool"] == choices and body["market"] == "AShareETF"
    generated = find('#jobs [onclick^="modal.close"]')
    expect(generated).to_be_visible(timeout=45000)
    generated.first.click()
    page.wait_for_function("ws.v?.mine && ws.v.market==='AShareETF'")
    assert page.evaluate("ws.v.pool") == choices
    expect(find("#runOutput .factLine")).to_contain_text(
        "Personal backtest", timeout=45000
    )
    mobile(page)


def test_guest_disabled_keeps_browsing_and_opens_login(site, browser_page, workspace):
    url, _ = site
    page = browser_page
    lock(workspace)
    attempts = []
    page.on(
        "request",
        lambda r: (
            attempts.append(r.method) if r.url.endswith("/api/auth/guest") else None
        ),
    )
    assert not page.request.get(url + "/api/daily").json()["guest_enabled"]
    page.goto(url + "/#A-Shares/trend")
    expect(page.locator(".signals")).to_be_visible()
    expect(page.locator("#loginForm")).to_have_count(0)
    page.locator('[aria-label="Run backtest"]').first.click()
    expect(page.locator("#loginForm")).to_be_visible()
    expect(page.locator("#accountTitle")).to_contain_text("Log in")
    page.keyboard.press("Escape")
    expect(page.locator("#loginForm")).not_to_be_visible()
    page.locator("#language").select_option("zh-CN")
    mobile(page)
    page.locator('[onclick="trialAction(openPaper)"]').click()
    expect(page.locator("#loginForm")).to_be_visible()
    expect(page.locator("#accountTitle")).to_contain_text("登录")
    expect(page.locator("#paperForm")).not_to_be_visible()
    assert attempts == []
    assert page.request.get(url + "/api/me").status == 401


@pytest.mark.parametrize(
    ("lang", "admin", "width"), [("zh-CN", True, 390), ("en", False, 1440)]
)
def test_closed_registration_and_legacy_sign_in(
    site, browser_page, workspace, lang, admin, width
):
    url, _ = site
    p = browser_page
    zh = lang == "zh-CN"
    p.set_viewport_size({"width": width, "height": 844})
    p.add_init_script(f"localStorage.setItem('oip-language','{lang}')")
    auth = ui.legacy_credentials(p, url)
    role(workspace, auth["username"], admin)
    p.goto(url + "/#Explore")
    p.locator("#account").click()
    f = p.locator
    expect(f(".authNav")).to_have_text(
        "注册暂未开放" if zh else "Registration is not available yet"
    )
    expect(f("#authBack,#forgot,#nickname,#email")).to_have_count(0)
    # Even an old client requesting registration lands on email sign-in.
    p.evaluate("auth(true)")
    label = "邮箱" if zh else "Email"
    prompt = "请输入邮箱" if zh else "Enter your email"
    field = p.get_by_role("textbox", name=label, exact=True)
    expect(field).to_have_attribute("placeholder", prompt)
    expect(field).to_have_attribute("inputmode", "email")
    expect(field).to_have_attribute("autocomplete", "username")
    expect(f("#authBack")).to_have_count(0)
    expect(f("#loginForm")).not_to_contain_text("用户名" if zh else "Username")
    f("#authSubmit").click()
    expect(field).to_be_focused()
    expect(field).to_have_accessible_description(prompt)
    field.fill("unknown@example.test")
    f("#pass").fill(auth["password"])
    f("#authSubmit").click()
    message = "邮箱或密码不正确。" if zh else "Incorrect email or password."
    expect(f("#passError")).to_have_text(message)
    expect(f("#pass")).to_have_accessible_description(message)
    field.fill(auth["username"])
    f("#authSubmit").click()
    expect(f("#modal")).not_to_be_visible()
    expect(f("#account.user")).to_be_visible()
    assert p.request.get(url + "/api/me").ok
    assert bool(p.request.get(url + "/api/daily").json().get("admin")) == admin


def test_reserved_nickname_and_forum_admin_label(site, browser_page, workspace):
    url, _ = site
    p = browser_page
    creds = register(p, url)
    p.goto(url + "/#Forum")
    p.locator("#account").click()
    p.locator("#modal .setting").filter(has_text="Nickname").locator(".rename").click()
    p.fill("#nickname", "oPen Ｉnvest Pilot")
    p.locator("#nameForm button").click()
    expect(p.locator("#nameErr")).to_contain_text("reserved")
    change_role(p, url, workspace, creds, True)
    headers = {"X-OIP": "browser"}
    assert (
        p.request.post(
            url + "/api/me/name", headers=headers, data={"name": "平台管理员"}
        ).status
        == 200
    )
    post = p.request.post(
        url + "/api/posts", headers=headers, data={"text": "Hello"}
    ).json()["id"]
    assert (
        p.request.post(
            url + "/api/posts", headers=headers, data={"text": "Hi", "parent_id": post}
        ).status
        == 201
    )
    p.goto(url + "/#Forum/" + post)
    p.reload()
    badges = p.locator(".by .adminBadge")
    expect(badges).to_have_text(["Admin", "Admin"])
    p.set_viewport_size({"width": 360, "height": 800})
    p.select_option("#language", "zh-CN")
    expect(badges).to_have_text(["管理员", "管理员"])
    assert p.evaluate("document.documentElement.scrollWidth<=innerWidth")
    change_role(p, url, workspace, creds, False)
    p.reload()
    expect(p.locator(".by")).to_have_count(2)
    expect(p.locator(".post").first).not_to_contain_text("平台管理员")
    expect(badges).to_have_count(0)


def test_public_uid_copy_profiles_and_feedback(site, browser_page, workspace):
    url, _ = site
    p = browser_page
    f = p.locator
    p.context.grant_permissions(["clipboard-read", "clipboard-write"])
    creds = register(p, url)
    headers = {"X-OIP": "browser"}
    me = p.request.get(url + "/api/me").json()
    number = me["public_id"]
    assert len(number) == 8 and number.isdecimal() and not number.startswith("0")
    assert (
        p.request.post(
            url + "/api/feedback",
            headers=headers,
            data={"kind": "idea", "text": "Trial feedback"},
        ).status
        == 201
    )
    post = p.request.post(
        url + "/api/posts", headers=headers, data={"text": "Trial post"}
    ).json()["id"]
    assert (
        p.request.post(
            url + "/api/posts",
            headers=headers,
            data={"text": "Trial reply", "parent_id": post},
        ).status
        == 201
    )
    p.goto(url + "/#Forum/" + post)
    expect(f(".feedMe .uidLine")).to_have_text("UID " + number)
    for locale, name in [
        ("en", "User " + number[-4:]),
        ("zh-CN", "用户" + number[-4:]),
    ]:
        p.select_option("#language", locale)
        expect(f("#account .username")).to_have_text(name)
        expect(f(".postAuthor")).to_have_text([name, name])
        expect(f(".post .uidLine")).to_have_count(0)
        assert number not in f(".post").first.inner_text()
        f(".postAuthor").last.focus()
        p.keyboard.press("Enter")
        expect(f(".forumProfile .uidLine")).to_have_text("UID " + number)
        expect(f(".forumProfile .username")).to_have_text(name)
        p.keyboard.press("Escape")
        f("#account").click()
        expect(f(".accountBox .uidLine")).to_have_text("UID " + number)
        f(".accountBox [data-copy-uid]").click()
        p.wait_for_function(
            "async expected=>await navigator.clipboard.readText()===expected",
            arg=number,
        )
        p.locator("#modal .setting").first.locator(".rename").click()
        expect(f("#nickname")).to_have_value("")
        p.keyboard.press("Escape")
        p.set_viewport_size({"width": 360, "height": 820})
    p.goto(url + "/#Notifications")
    expect(f(".inboxMain>.username")).to_have_text("用户" + number[-4:])
    p.goto(url + "/#Feedback")
    expect(f("#feedbackList")).to_contain_text("Trial feedback")
    expect(f("#feedbackList .uidLine")).to_have_count(0)
    change_role(p, url, workspace, creds, True)
    p.reload()
    expect(f("#feedbackList .uidLine")).to_have_text("UID " + number)
    assert p.evaluate("document.documentElement.scrollWidth<=innerWidth")
