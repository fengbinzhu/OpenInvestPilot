"""Real account dialogs with the local-only SMTP and verification fixtures."""

import os
import re
import secrets
import socket
import subprocess
import sys
import time
from email import policy
from email.parser import BytesParser

import httpx
import pytest
import test_browser_synthetic as ui
from test_browser_synthetic import ROOT, expect, stop

browser_page = ui.browser_page
workspace = ui.workspace


@pytest.fixture
def site(workspace):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    url = f"http://127.0.0.1:{port}"
    process = subprocess.Popen(
        [
            sys.executable,
            "scripts/account_preview.py",
            "--directory",
            str(workspace),
            "--port",
            str(port),
        ],
        cwd=ROOT,
        env={**os.environ, "OIP_CHILD": "1"},
    )
    try:
        deadline = time.monotonic() + 60
        with httpx.Client(trust_env=False) as c:
            while time.monotonic() < deadline:
                assert process.poll() is None
                try:
                    if c.get(url + "/api/health").status_code == 200:
                        break
                except httpx.ConnectError:
                    time.sleep(0.1)
            else:
                pytest.fail("Account preview unavailable")
        yield url, workspace / "mail"
    finally:
        stop(process)


def code_for(folder, address):
    for _ in range(100):
        for path in sorted(folder.glob("*.eml"), reverse=True):
            msg = BytesParser(policy=policy.default).parsebytes(path.read_bytes())
            if msg["To"] == address:
                m = re.search(r"\b\d{6}\b", msg.get_body(("plain",)).get_content())
                if m:
                    return m[0]
        time.sleep(0.05)
    pytest.fail("Local message not received")


def test_account_dialogs(site, browser_page):
    url, mail = site
    page = browser_page
    find = page.locator
    page.set_viewport_size({"width": 390, "height": 844})
    page.add_init_script(
        "localStorage.setItem('oip-language','zh-CN');localStorage.setItem('oip-theme','dark')"
    )
    page.goto(url + "/#A-Shares/trend")
    expect(find(".factLine")).to_be_visible()
    assert not page.evaluate("!!window.turnstile")
    page.click("#account")
    expect(find("#username")).to_have_accessible_name("邮箱")
    expect(find("#username")).to_have_attribute("placeholder", "请输入邮箱")
    expect(find(".challenge")).to_have_attribute("data-theme", "dark")
    expect(find(".challenge")).to_have_attribute("data-language", "zh-cn")
    expect(find("#providers")).to_have_count(0)
    wechat = find('.soonLogins [aria-label^="微信"]')
    wechat.focus()
    expect(find("#hint")).to_contain_text("即将开放")
    page.fill("#pass", "temporary")
    page.click("#reveal")
    expect(find("#pass")).to_have_attribute("type", "text")
    page.keyboard.press("Escape")
    page.click("#account")
    expect(find("#pass")).to_have_value("")
    page.click("#authBack")
    address = "new+user@example.test"
    expect(find("#email")).to_have_accessible_name("邮箱")
    expect(find("#username,#nickname,#code,#pass")).to_have_count(0)
    page.fill("#email", address)
    page.click("#authSubmit")
    expect(find("#code")).to_have_attribute("autocomplete", "one-time-code")
    expect(find("#resend")).to_be_disabled()
    expect(find(".challenge")).to_have_attribute("data-action", "register")
    page.set_viewport_size({"width": 390, "height": 380})
    assert find("#modal").evaluate(
        "d=>d.scrollWidth<=d.clientWidth&&d.scrollHeight>d.clientHeight"
    )
    find("#authSubmit").scroll_into_view_if_needed()
    expect(find("#authSubmit")).to_be_in_viewport()
    code = code_for(mail, address)
    password = secrets.token_hex(12)
    expect(find("#username")).to_have_count(0)
    page.fill("#nickname", "小雨")
    page.fill("#pass", password)
    page.fill("#code", "000000" if code != "000000" else "111111")
    page.click("#authSubmit")
    expect(find("#codeError")).to_contain_text("验证码")
    expect(find("#code")).to_be_focused()
    expect(find("#nickname")).to_have_value("小雨")
    assert find("#pass").input_value() == password
    page.fill("#code", code)
    page.click("#authSubmit")
    expect(find("#modal")).not_to_be_visible()
    expect(find("#account")).to_contain_text("小雨")
    expect(page).to_have_url(url + "/#A-Shares/trend")
    page.set_viewport_size({"width": 390, "height": 844})
    page.click("#account")
    expect(find("#mailSwitch")).to_have_attribute("aria-checked", "false")
    page.click("#mailSwitch")
    expect(find("#mailSwitch")).to_have_attribute("aria-checked", "true")
    expect(find("#removeEmail")).to_have_count(0)
    page.click("#bindEmail")
    new = "replacement@example.test"
    page.fill("#email", new)
    page.click("#authSubmit")
    expect(find("#code")).to_be_visible()
    page.fill("#code", code_for(mail, new))
    page.fill("#pass", password)
    page.click("#authSubmit")
    expect(find(".mailbox")).to_contain_text(new)
    page.click('[onclick="logout()"]')
    page.click("#account")
    page.click("#forgot")
    page.fill("#email", "unknown@example.test")
    page.click("#authSubmit")
    expect(find("#code")).to_be_visible()
    expect(find("#modal")).to_contain_text("垃圾邮件")
    assert find("#modal").evaluate("d=>d.scrollWidth<=d.clientWidth")


def test_widget_can_retry_and_providers_are_ordered(site, browser_page):
    url, _ = site
    page = browser_page
    page.route(
        "**/api/auth/providers",
        lambda r: r.fulfill(json={"github": True, "google": True}),
    )
    page.route("**/local-turnstile.js", lambda r: r.abort(), times=1)
    page.goto(url + "/#Explore")
    page.click("#account")
    expect(page.locator("#providers button").first).to_contain_text("Google")
    expect(page.locator("#providers button")).to_have_count(2)
    expect(page.locator(".verification")).to_contain_text("could not load")
    expect(page.locator("#authSubmit")).to_be_enabled()
    page.get_by_role("button", name="Retry", exact=True).click()
    expect(page.locator(".challenge")).to_have_attribute("data-action", "login")
    page.click("#authBack")
    expect(page.locator(".challenge")).to_have_attribute("data-action", "send_code")


def test_registration_closed_does_not_close_login(site, browser_page):
    url, _ = site
    page = browser_page
    page.route(
        "**/api/auth/settings",
        lambda route: route.fulfill(json={"registration": False, "mail": False}),
    )
    page.goto(url + "/#Explore")
    page.select_option("#language", "zh-CN")
    page.click("#account")
    expect(page.locator("#loginForm")).to_be_visible()
    expect(page.locator(".authNav")).to_contain_text("注册暂未开放")
    expect(page.locator("#authBack")).to_have_count(0)
    expect(page.locator("#username")).to_be_visible()
    expect(page.locator("#pass")).to_be_visible()
    expect(page.locator("#authSubmit")).to_be_enabled()


def test_email_login_and_optional_nickname_with_mail_enabled(site, browser_page):
    import secrets

    url, mail = site
    p = browser_page
    f = p.locator
    p.goto(url + "/#Explore")
    f("#account").click()
    email = p.get_by_role("textbox", name="Email", exact=True)
    expect(email).to_have_attribute("placeholder", "Enter your email")
    expect(f("#forgot")).to_be_visible()
    f("#authBack").click()
    expect(f("#email")).to_have_accessible_name("Email")
    expect(f("#username,#pass,#code,#nickname")).to_have_count(0)
    address = secrets.token_hex(8) + "@example.test"
    email.fill(address)
    f("#authSubmit").click()
    expect(f("#code")).to_be_visible()
    expect(f("#username,#email")).to_have_count(0)
    expect(f("#nickname")).to_have_accessible_name("Nickname (optional)")
    f("#code").fill(code_for(mail, address))
    password = secrets.token_hex(12)
    f("#pass").fill(password)
    f("#authSubmit").click()
    expect(f("#account.user")).to_be_visible()
    assert address.partition("@")[0] not in f("#account").inner_text()
    p.evaluate("logout()")
    expect(f("#account.guest")).to_be_visible()
    f("#account").click()
    email.fill(address.upper())
    f("#pass").fill(secrets.token_hex(10))
    f("#authSubmit").click()
    expect(f("#passError")).to_have_text("Incorrect email or password.")
    f("#pass").fill(password)
    f("#authSubmit").click()
    expect(f("#account.user")).to_be_visible()


def test_google_account_redirects_explain_next_step_without_an_address(
    site, browser_page
):
    import secrets

    url, mailbox = site
    page = browser_page
    page.goto(url + "/?login=email_login")
    notice = page.locator("#loginForm > [role=status], .accountBox > [role=status]")
    expect(notice).to_contain_text("Sign in with your email first")
    expect(page.locator("#username")).to_have_value("")
    assert "login=" not in page.url
    page.keyboard.press("Escape")
    page.select_option("#language", "zh-CN")
    page.goto(url + "/?login=google_conflict")
    expect(notice).to_contain_text("此账号已绑定另一个 Google 账号")
    expect(page.locator("#loginForm")).to_be_visible()
    assert "login=" not in page.url
    # Establish a real test session so background requests see the same identity.
    page.locator("#authBack").click()
    address = secrets.token_hex(8) + "@example.test"
    page.locator("#email").fill(address)
    page.locator("#authSubmit").click()
    expect(page.locator("#code")).to_be_visible()
    page.locator("#code").fill(code_for(mailbox, address))
    page.locator("#pass").fill(secrets.token_hex(12))
    page.locator("#authSubmit").click()
    expect(page.locator("#account.user")).to_be_visible()
    page.goto(url + "/?login=verify_email")
    expect(notice).to_have_text("请到账户设置中验证并绑定邮箱。")
    expect(page.locator(".accountBox")).to_be_visible()
    assert "login=" not in page.url and "@" not in notice.inner_text()
