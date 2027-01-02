"""Model selection, account settings and billing with an offline provider stub."""

import json
import os
import re
import secrets
import sqlite3
from pathlib import Path

import pytest
import test_browser_synthetic as ui
from test_boot_browser import HOLD_SESSION
from test_browser_synthetic import expect
from test_permissions_browser import change_role, register

site = ui.site
browser_page = ui.browser_page
workspace = ui.workspace
pytestmark = pytest.mark.parametrize("site", ["models"], indirect=True)


def shot(p, label, selector):
    folder = os.getenv("OIP_UI_MODEL_SHOTS")
    if folder:
        p.evaluate("document.fonts.ready")
        p.locator(selector).screenshot(
            path=Path(folder) / f"{label}.png", animations="disabled"
        )


def studio(p, url, lang="zh-CN", theme="light", width=1366):
    p.set_viewport_size({"width": width, "height": 860})
    p.add_init_script(
        f"""localStorage.setItem("oip-language","{lang}");localStorage.setItem("oip-theme","{theme}");localStorage.setItem('oip-nav-tip','1')"""
    )
    p.goto(url + "/#Studio")
    expect(p.locator("#modelPick")).to_have_text("GLM-5.3 Flash")
    expect(p.locator(".s-about")).to_contain_text(
        "A-share and A-share ETF daily bars" if lang == "en" else "A股和A股ETF 日线"
    )
    p.wait_for_function("document.querySelector('#modelPick').offsetHeight<35")


def test_model_choice_chat_and_deletion(site, browser_page):
    url, _ = site
    p = browser_page
    find = p.locator
    register(p, url)
    studio(p, url)
    button = find("#modelPick")
    button.focus()
    button.press("ArrowDown")
    expect(find("#modelMenu")).to_contain_text("平台提供")
    expect(find("#modelMenu")).to_contain_text("我的模型")
    expect(find("#modelMenu .modelOption")).to_have_count(2)
    p.keyboard.press("ArrowDown")
    p.keyboard.press("Enter")
    expect(button).to_have_text("Qwen4 35B")
    p.reload()
    expect(button).to_have_text("Qwen4 35B")
    find("#chatInput").fill("Hello")
    find("#chatInput").press("Enter")
    expect(find(".s-ai").last).to_contain_text("Response from qwen4:35b")
    button.click()
    find("[data-manage]").click()
    expect(find(".modelCredit b")).to_have_text("1,993")
    expect(find(".modelRow")).to_have_count(7)
    expect(find(".modelRow").first).to_have_attribute("data-kind", "platform")
    shot(p, "models-zh-light", "#modal")
    openai = find('[data-kind="openai"]')
    openai.locator(".modelHead").press("Enter")
    expect(openai.locator("[data-authorize]")).to_have_count(0)
    key = secrets.token_urlsafe(24)
    field = openai.locator("[data-token]")
    expect(field).to_have_attribute("type", "password")
    field.fill(key)
    openai.locator("[data-connect] button.dark").click()
    expect(openai.locator(".modelLink")).to_be_visible()
    assert key[-4:] in openai.locator(".modelLink").inner_text()
    assert key not in p.content()
    assert not p.evaluate(
        "secret=>JSON.stringify([localStorage,sessionStorage]).includes(secret)", key
    )
    expect(field).to_have_value("")
    openai.locator("select").select_option("example-large")
    confirms = []

    def confirm(dialog):
        confirms.append(dialog.message)
        if len(confirms) == 1:
            dialog.dismiss()
        else:
            dialog.accept()

    p.on("dialog", confirm)
    use = openai.locator("[data-choice] button")
    use.click()
    expect(button).to_have_text("Qwen4 35B")
    use.click()
    expect(button).to_have_text("example-large")
    assert confirms == ["对话内容和你当前打开的代码会发送给所选服务商。"] * 2
    openai.locator("select").select_option("example-chat")
    use.click()
    expect(button).to_have_text("example-chat")
    assert len(confirms) == 2
    p.keyboard.press("Escape")
    find("#chatInput").fill("Hello again")
    find("#chatInput").press("Enter")
    expect(find(".s-ai").last).to_contain_text("Response from example-chat")
    button.click()
    expect(find("#modelMenu [data-use=openai]")).to_have_attribute(
        "aria-pressed", "true"
    )
    find("[data-manage]").click()
    expect(find(".modelCredit b")).to_have_text("1,993")
    openai.locator(".modelHead").click()
    openai.locator("[data-replace]").click()
    second = secrets.token_urlsafe(24)
    field.fill(second)
    openai.locator("[data-connect] button.dark").click()
    expect(openai.locator("span").filter(has_text=second[-4:])).to_be_visible()
    assert len(confirms) == 3
    remove = openai.locator("[data-remove]")
    remove.hover()
    expect(find("#hint")).to_have_text("断开连接")
    remove.click()
    expect(openai.locator(".modelHead")).to_contain_text("未连接")
    assert len(confirms) == 4
    p.keyboard.press("Escape")
    expect(button).to_have_text("example-chat")
    expect(button).to_have_class(re.compile("inactive"))
    find("#chatInput").fill("Hello")
    find("#chatInput").press("Enter")
    expect(find(".s-ai").last).to_contain_text("重新连接")
    button.click()
    find("#modelMenu [data-model='glm-5.3-flash']").click()
    expect(button).to_have_text("GLM-5.3 Flash")


@pytest.mark.parametrize(
    "browser_page", [{"is_mobile": True, "has_touch": True}], indirect=True
)
def test_model_account_mobile_and_manual(site, browser_page):
    url, _ = site
    p = browser_page
    find = p.locator
    register(p, url)
    studio(p, url, "en", "dark", 360)
    find("#evolveSwitch").click()
    assert p.evaluate("""()=>{
      const items=[...document.querySelectorAll('.s-bar button')].filter(el=>el.offsetWidth&& !el.closest('#modelMenu')).map(el=>el.getBoundingClientRect())
      return items.length===4 && items.every((r,i)=>r.right<=innerWidth&&(!i||r.left>=items[i-1].right))
    }""")
    find("#modelPick").tap()
    expect(find("#modelMenu")).to_be_visible()
    assert p.evaluate(
        """()=>{const r=modelMenu.getBoundingClientRect();return r.left>=0&&r.right<=innerWidth&&r.top>=0&&r.bottom<=innerHeight}"""
    )
    shot(p, "models-compact-360", "#modelMenu")
    find("[data-manage]").tap()
    expect(find(".modelHead").first).to_contain_text("In use")
    router = find("[data-kind=openrouter]")
    router.locator(".modelHead").tap()
    expect(router.locator("[data-authorize]")).to_be_visible()
    expect(find("[data-authorize]")).to_have_count(1)
    shot(p, "models-en-dark-360", "#modal")
    assert p.evaluate("modal.scrollWidth<=modal.clientWidth")
    custom = find("[data-kind=custom]")
    custom.locator(".modelHead").tap()
    custom.locator("[name=address]").fill("https://127.0.0.1/v1")
    custom.locator("[data-token]").fill(secrets.token_urlsafe(24))
    custom.locator("[name=model]").fill("example-chat")
    custom.locator("button.dark").tap()
    expect(custom.locator("[role=alert]")).to_contain_text("public HTTPS")
    expect(custom.locator("[data-token]")).to_have_value("")
    kimi = find("[data-kind=kimi_cn]")
    kimi.locator(".modelHead").tap()
    kimi.locator("[data-token]").fill(secrets.token_urlsafe(24))
    kimi.locator("button.dark").tap()
    expect(kimi.locator("[role=alert]")).to_contain_text("unverified")
    kimi.locator("[name=model]").fill("manual-chat")
    kimi.locator("button.dark").tap()
    expect(kimi.locator(".modelLink")).to_contain_text("Unverified")
    expect(find("[data-kind=kimi_global] .modelHead")).to_contain_text("Not connected")
    assert p.evaluate("modal.scrollWidth<=modal.clientWidth")
    expect(find(".modelAdmin")).to_have_count(0)


def test_model_account_entry_admin_and_oauth_result(site, browser_page, workspace):
    url, _ = site
    p = browser_page
    find = p.locator
    change_role(p, url, workspace, register(p, url), True)
    p.add_init_script("localStorage.setItem('oip-language','zh-CN')")
    p.goto(url + "/?model_connect=cancelled")
    expect(find(".modelFeedback")).to_contain_text("取消")
    expect(find("[data-authorize]")).to_be_visible()
    assert "model_connect" not in p.url
    p.keyboard.press("Escape")
    find("#account").click()
    find("#manageModels").click()
    expect(find("#accountTitle")).to_contain_text("模型")
    find(".modelAdmin summary").click()
    ref = p.request.get(url + "/api/ai/models").json()["credits"]["reference"]
    assert ref == p.request.get(url + "/api/me").json()["public_id"]
    p.context.grant_permissions(["clipboard-read", "clipboard-write"])
    expect(find("[data-reference]")).to_have_text("复制 UID")
    find("[data-reference]").click()
    p.wait_for_function(
        "async expected=>await navigator.clipboard.readText()===expected", arg=ref
    )
    find("[data-admin] [name=reference]").fill(ref)
    find("[data-admin] [name=delta]").fill("-6")
    p.once("dialog", lambda d: d.accept())
    find("[data-admin] button").click()
    expect(find("[data-ledger] tbody tr")).to_have_count(2)
    expect(find(".modelCredit b")).to_have_text("1,994")
    find(".modelPanel .bar button").first.click()
    expect(find("#manageModels")).to_be_visible()


def test_chat_and_evolve_share_selection_without_requiring_editor(site, browser_page):
    url, _ = site
    p = browser_page
    find = p.locator
    register(p, url)
    studio(p, url)
    headers = {"X-OIP": "browser"}
    reply = p.request.post(url + "/api/strategies/trend/copy", headers=headers)
    assert reply.status in (200, 201)
    v = reply.json()
    find("#modelPick").click()
    find("#modelMenu [data-model='qwen4:35b']").click()
    expect(find("#modelPick")).to_have_text("Qwen4 35B")
    data = p.request.get(url + "/api/ai/models").json()
    revisions = []
    requests = []

    def job_start(route):
        params = route.request.post_data_json
        revisions.append(params["selection"])
        route.fulfill(
            status=202,
            json={
                "id": "f" * 32,
                "version_id": v["version_id"],
                "status": "failed",
                "stopped": "credits",
                "error": "Platform credits exhausted. Switch to your own model.",
                "model": data["selected"],
                "train": params["train"],
                "test": params["test"],
                "rounds": 10,
                "items": [],
            },
        )

    p.route("**/api/versions/*/evolve", job_start)
    p.on("request", lambda request: requests.append(request.url.split("?")[0]))
    # Reopen this private route from a cold page. Do not mount the editor
    # or fetch its model selection before the account has been confirmed.
    p.add_init_script(HOLD_SESSION)
    p.goto(url + "/?entry=evolve#Studio/" + v["id"])
    p.wait_for_function("!!window.letMeFinish")
    expect(find("#account")).to_be_disabled()
    expect(find("#modelPick,#studio")).to_have_count(0)
    expect(find("#modal")).not_to_be_visible()
    assert p.evaluate("bootCalls") == ["/api/me"]
    p.evaluate("letMeFinish()")
    expect(find("#modelPick")).to_have_text("Qwen4 35B")
    p.wait_for_function("!!ws.evolve.info")
    find("#evolveSwitch").click()
    find(".s-send").click()
    expect(find(".s-evo .modelName")).to_have_text("Qwen4 35B")
    expect(find(".s-evo .bad")).to_have_text("剩余额度不足以完成这一轮进化。")
    switch = find(".s-evo").get_by_role("button", name="改用自己的模型")
    switch.press("Enter")
    expect(find("#modelPanel [data-kind=openai] .modelHead")).to_be_focused()
    p.keyboard.press("Escape")
    expect(find("#modelPick")).to_have_text("Qwen4 35B")
    assert revisions == [data["revision"]]
    assert not any(req.endswith("/code") for req in requests)
    find("#chatInput").fill("Explain this file.")
    find(".s-send").click()
    expect(find(".s-ai").last).to_contain_text("Response from qwen4:35b")
    assert any(req.endswith("/code") for req in requests)


@pytest.mark.parametrize(
    ("lang", "width", "message", "label"),
    [
        ("zh-CN", 390, "剩余额度不足以完成这次对话。", "改用自己的模型"),
        (
            "en",
            1440,
            "Your remaining credits are insufficient for this conversation.",
            "Use your own model",
        ),
    ],
)
def test_low_credits_offer_model_settings_without_switching(
    site, browser_page, workspace, lang, width, message, label
):
    url, _ = site
    p = browser_page
    change_role(p, url, workspace, register(p, url), True)
    f = p.locator
    account = url + "/api/ai/models"
    ref = p.request.get(account).json()["credits"]["reference"]

    def adjust(amount):
        response = p.request.post(
            url + "/api/ai/credits",
            headers={"X-OIP": "browser"},
            data={"reference": ref, "delta": amount},
        )
        assert response.ok

    adjust(-1990)
    studio(p, url, lang=lang, width=width)
    # A small positive balance fails in-stream. Zero fails before streaming.
    for available in (100, 0):
        if not available:
            adjust(-10)
        f("#chatInput").fill("A new strategy")
        with p.expect_response(lambda r: r.url.endswith("/api/chat")) as response:
            f("#chatInput").press("Enter")
        assert response.value.status == (200 if available else 429)
        reply = f(".s-ai").last
        expect(reply.locator(".bad")).to_have_text(message)
        action = reply.get_by_role("button", name=label)
        action.press("Enter")
        expect(f("#modelPanel .modelCredit b")).to_have_text(str(available // 10))
        expect(f("#modelPanel [data-kind=openai] .modelHead")).to_be_focused()
        p.keyboard.press("Escape")
        expect(f("#modelPick")).to_have_text("GLM-5.3 Flash")
        assert p.request.get(account).json()["credits"]["balance"] == available


@pytest.mark.parametrize(
    "width,lang,theme",
    [
        (1440, "zh-CN", "light"),
        (390, "en", "dark"),
        (360, "zh-CN", "light"),
        (1366, "en", "dark"),
    ],
)
def test_evolution_round_comparison(site, browser_page, width, lang, theme):
    url, _ = site
    p = browser_page
    register(p, url)
    studio(p, url, lang, theme, width)
    v = p.request.post(
        url + "/api/strategies/trend/copy", headers={"X-OIP": "browser"}
    ).json()
    ident = "a" * 32
    state = {
        "id": ident,
        "version_id": v["version_id"],
        "train": ["2019-01-01", "2022-12-31"],
        "test": ["2023-01-01", "2024-12-31"],
        "rounds": 6,
        "best": 1,
        "status": "running",
        "step": "testing",
        "items": [],
        "checks": {},
    }

    def add(n):
        state["items"].append(
            {
                "n": n,
                "parent": max(n - 1, 0),
                "note": "",
                "trades": n + 10,
                "sharpe": 1 + n / 10,
                "annualized": 0.06 + n / 100,
                "max_drawdown": -0.22,
                "cumulative": 0.13 + n / 100,
                "error": None,
                "score": 0.00019 * n,
            }
        )

    for n in range(3):
        add(n)

    def list_jobs(route):
        data = route.fetch().json()
        data["jobs"] = [state]
        data["estimate"] = {
            "tokens_per_round": 1000,
            "tokens_per_credit": 10,
            "seconds_per_round": 75,
            "remaining_tests": 50,
        }
        route.fulfill(json=data)

    def detail(route):
        route.fulfill(json=state)

    def file(route):
        n = int(route.request.url.split("/rounds/")[1].split("/")[0])
        if route.request.url.endswith("/curve"):
            route.fulfill(
                json={
                    "curve": [
                        [f"2020-01-{i:02d}", 1 + (i + n) * (1 + i % 3) / 300]
                        for i in range(1, 24)
                    ]
                }
            )
        else:
            lines = [f"# line {i}" for i in range(23)]
            lines[10] = f"# Round {n}"
            route.fulfill(json={"code": "\n".join(lines)})

    p.route("**/api/evolutions?strategy=*", list_jobs)
    p.route("**/api/evolutions/" + ident, detail)
    p.route("**/api/evolutions/" + ident + "/rounds/**", file)
    p.goto(url + "/#Studio/" + v["id"])
    find = p.locator
    expect(find(".s-evo")).to_be_visible()
    expect(find(".roundSummary")).to_contain_text(
        "Round 2" if lang == "en" else "第 2 轮"
    )
    find("#evolveSwitch").click()
    find("#evolveSettings").click()
    slider = find("#evolveForm [name=rounds]")
    expect(slider).to_have_value("10")
    slider.press("End")
    expect(find("#roundNumber")).to_have_text("20")
    expect(find("#planEstimate")).to_contain_text("2000 credit")
    find("#evolveForm button.dark").click()
    estimate = find("#roundEstimate")
    expect(estimate).to_contain_text(
        "About 25 minutes" if lang == "en" else "约 25 分钟"
    )
    expect(estimate).not_to_contain_text("credit")
    assert "2000 credit" in estimate.locator("[data-tip]").get_attribute("data-tip")
    assert p.evaluate("estimateTime(10800)") == (
        "About 3 hours" if lang == "en" else "约 3 小时"
    )
    assert (
        "0.1" in p.evaluate("roundScore(0.05)")
        and p.evaluate("roundScore(1.26)") == "1.3"
    )
    assert p.evaluate("""() => {
        const a=ws.evolve.info.estimate;
        const b=roundEstimate(20);
        const billing=ws.evolve.billing;ws.evolve.billing={tokens_per_credit:10,remaining_tokens:1};a.remaining_tests=1;
        const insufficient=roundEstimate(20);
        ws.evolve.billing=billing;a.remaining_tests=50;
        return !b.includes('class="bad"')&&insufficient.includes('class="bad"')
    }""")
    find('[data-do^="evo:compare"]').click()
    expect(find("#roundResults")).to_be_visible()
    expect(find("#roundResults")).to_contain_text("2019-01-01")
    expect(find("#roundNav svg")).to_be_visible()

    def snap(stage):
        dest = os.getenv("OIP_ROUND_SHOTS")
        if dest:
            p.evaluate("document.fonts.ready")
            p.evaluate(
                "document.querySelector('#roundResults').scrollIntoView({block:'start'})"
            )
            p.screenshot(
                path=Path(dest) / f"{width}-{lang}-{theme}-{stage}.png",
                animations="disabled",
            )

    if width > 1000:
        assert (
            find("#roundResults").bounding_box()["x"]
            > find(".s-evo").bounding_box()["x"]
        )
    snap("running")
    for n in range(3, 7):
        add(n)
    state["items"][4]["error"] = "No change"
    state["best"] = 6
    state["status"] = "succeeded"
    state["items"][0]["cumulative"] = -0.1811
    state["items"][6]["cumulative"] = -0.1028
    state["test_result"] = {
        "base": {
            "cumulative": 0.50,
            "annualized": 0.21,
            "max_drawdown": -0.1,
            "sharpe": 1.2,
        },
        "best": {
            "cumulative": 0.55,
            "annualized": 0.19,
            "max_drawdown": -0.22,
            "sharpe": 1.2,
        },
    }
    expect(find('[data-round="6"]')).to_be_visible(timeout=8500)
    expect(find('[data-round="6"]')).to_have_attribute("aria-pressed", "true")
    expect(find(".roundFailure.muted")).to_be_visible()
    expect(find(".roundSummary")).to_contain_text(
        "Recommended: round 6 -10.28%, original -18.11%"
        if lang == "en"
        else "推荐第 6 轮 -10.28%，原策略 -18.11%"
    )
    expect(find(".roundWarning")).to_have_text(
        "Worse than the original in the test period: Annualized, Max drawdown. It may only fit past data."
        if lang == "en"
        else "检验区间里不如原策略：年化、最大回撤，可能只是贴合了过去的行情。"
    )
    assert not p.evaluate("roundWarning({sharpe:1},{sharpe:1.1})")
    assert p.evaluate("roundWarning({sharpe:1},{sharpe:0.9})")
    assert p.evaluate("roundSummary({status:'succeeded',items:[{n:0}],best:0})") == (
        "No round beat the original." if lang == "en" else "没有哪一轮超过原策略"
    )
    expect(
        find(".roundTable").first.locator("tbody tr").first.locator("td").last
    ).to_have_text("<0.1")
    assert (
        find(".roundTable")
        .first.locator("tr")
        .last.evaluate(
            "r=>new Set([...r.children].map(c=>getComputedStyle(c).borderBottom)).size"
        )
        == 1
    )
    snap("failed-round")
    find('[data-round="2"]').click()
    expect(find("#roundCode")).to_contain_text("- # Round 0")
    expect(find("#roundCode details")).to_have_count(2)
    assert find("#roundCode").evaluate(
        "el=>[...el.querySelectorAll(':scope > span')].map(s=>s.textContent.trim())"
    ) == [
        "# line 7",
        "# line 8",
        "# line 9",
        "- # Round 0",
        "+ # Round 2",
        "# line 11",
        "# line 12",
        "# line 13",
    ]
    find("#roundCode summary").first.click()
    expect(find("#roundCode details").first).to_have_attribute("open", "")
    find('[data-mode="parent"]').click()
    expect(find("#roundCode")).to_contain_text("- # Round 1")
    find('[data-mode="code"]').click()
    expect(find("#roundCode")).to_contain_text("# Round 2")
    expect(find("#roundCode")).to_contain_text("# line 22")
    expect(find("#roundCode details")).to_have_count(0)
    expect(find('[data-choice="test"]')).to_be_visible()
    for n in [1, 2, 3]:
        find(f'[data-pick-round="{n}"]').check()
    expect(find('[data-pick-round="5"]')).to_be_disabled()
    expect(find("#roundNav path")).to_have_count(4)
    chart = find("#roundNav svg")
    expect(find("#roundNav path").first).to_have_attribute("stroke-dasharray", "5 4")
    assert (
        find("#roundNav path").evaluate_all(
            "ls=>new Set(ls.map(l=>getComputedStyle(l).stroke)).size"
        )
        == 4
    )
    chart.scroll_into_view_if_needed()
    if width > 1000:
        chart.hover()
    else:
        rect = chart.bounding_box()
        session = p.context.new_cdp_session(p)
        session.send(
            "Input.dispatchTouchEvent",
            {
                "type": "touchStart",
                "touchPoints": [
                    {
                        "x": rect["x"] + rect["width"] / 2,
                        "y": rect["y"] + rect["height"] / 2,
                    }
                ],
            },
        )
    expect(find(".roundPopup")).to_be_visible()
    expect(find(".roundPopup strong")).to_have_count(4)
    assert find(".roundPopup").bounding_box()["height"] < chart.bounding_box()["height"]
    assert find(".roundPopup").evaluate(
        "el=>el.getBoundingClientRect().bottom<el.parentElement.getBoundingClientRect().bottom"
    )
    expect(find(".roundPopup b")).to_contain_text("2020-01-")
    if dest := os.getenv("OIP_ROUND_SHOTS"):
        find("#roundNav").screenshot(
            path=Path(dest) / f"{width}-{lang}-{theme}-nav.png"
        )
    if width <= 1000:
        session.send(
            "Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []}
        )
        expect(find(".roundPopup")).not_to_be_visible()
    find('[data-metric="score"]').click()
    expect(find('[data-metric="score"]')).to_have_attribute("aria-pressed", "true")
    assert p.evaluate("document.documentElement.scrollWidth<=innerWidth")
    state["items"][4]["error"] = None
    p.reload()
    find('[data-do^="evo:compare"]').click()
    expect(find("#roundNav svg")).to_be_visible()
    expect(find('[data-round="6"]')).to_have_attribute("aria-pressed", "true")
    snap("complete")


def test_save_selected_round_live_api(site, workspace, browser_page):
    """Only seed the finished job. Click through both writes against the real API."""
    url, _ = site
    p = browser_page
    register(p, url)
    studio(p, url)
    v = p.request.post(
        url + "/api/strategies/trend/copy", headers={"X-OIP": "browser"}
    ).json()
    ident = secrets.token_hex(16)
    state = {
        "items": [],
        "status": "succeeded",
        "train": ["2025-03-03", "2025-03-20"],
        "test": ["2025-03-21", "2025-03-28"],
        "rounds": 3,
        "best": 2,
        "step": None,
    }
    root = workspace / "strategies"
    with sqlite3.connect(workspace / "synthetic.db") as db:
        owner, ref = db.execute(
            "select s.owner,v.code_ref from strategies s join strategy_versions v on v.strategy_id=s.id where v.id=?",
            (v["version_id"],),
        ).fetchone()
        template = (root / ref / "strategy.py").read_text()
        for n in range(4):
            state["items"].append(
                {
                    "n": n,
                    "score": [0.1, 0.4, 0.9, 0.6][n],
                    "note": "",
                    "error": None,
                    "parent": 0,
                }
            )
            d = root / "evolve" / ident / str(n)
            d.mkdir(parents=True)
            (d / "strategy.py").write_text(template + f"\n# test revision {n}\n")
        db.execute(
            """insert into jobs(id,owner,version_id,kind,status,inputs,snapshot,created,started,finished,favorite)
        values(?,?,?,'evolve','succeeded',?,?,current_timestamp,current_timestamp,current_timestamp,0)""",
            (
                ident,
                owner,
                v["version_id"],
                json.dumps({"goal": "", "lang": "zh"}),
                json.dumps(state),
            ),
        )
    find = p.locator
    p.goto(url + "/#Studio/" + v["id"])
    find('[data-do^="evo:compare"]').click()
    expect(find("#roundNav")).to_contain_text("未保存曲线")
    expect(find('[data-round="2"]')).to_have_attribute("aria-pressed", "true")
    with p.expect_response("**/api/evolutions/*/adopt") as saving:
        find('[data-choice="save"]').click()
    assert saving.value.status == 201
    version = saving.value.json()
    assert version["id"] == v["id"] and version["revision"] == 2
    expect(find("#studio .s-head")).to_contain_text("v2")
    expect(find(".roundDetail")).to_contain_text("已保存 · v2")
    expect(find('[data-choice="save"]')).to_have_count(0)
    find('[data-round="1"]').click()
    with p.expect_response("**/api/evolutions/*/adopt") as copying:
        find('[data-choice="copy"]').click()
    assert copying.value.status == 201
    copy = copying.value.json()
    assert copy["id"] != v["id"] and copy["mine"]
    expect(find(".roundDetail")).to_contain_text("已保存")
    expect(find('.s-rail [data-strategy="' + copy["id"] + '"]')).to_be_visible()
    expect(find('[data-choice="copy"]')).to_have_count(0)
    expect(find("#studio .s-head")).to_contain_text("v2")
    p.reload()
    find('[data-do^="evo:compare"]').click()
    find('[data-round="3"]').click()
    find('[data-choice="save"]').click()
    expect(find('#modal [data-pick="copy"]')).to_be_visible()
    p.keyboard.press("Escape")
    find('[data-round="1"]').click()
    find('.roundDetail [data-do^="open:"]').click()
    expect(p).to_have_url(re.compile("#Studio/" + copy["id"] + "$"))
    expect(find("#studio .s-head .strategyName")).to_have_text(copy["name"])
    expect(find("#studio .s-head")).to_contain_text("v" + str(copy["revision"]))
    expect(find("#roundResults")).not_to_be_visible()
