"""The public pages can be read by a reviewer without a script engine."""

import pytest
import test_browser_synthetic as ui
from test_browser_synthetic import expect

site = ui.site
browser_page = ui.browser_page
workspace = ui.workspace


@pytest.mark.parametrize(
    "browser_page", [{"java_script_enabled": False}], indirect=True
)
def test_policies_and_home_without_javascript(site, browser_page):
    url, _ = site
    p = browser_page
    p.set_viewport_size({"width": 360, "height": 820})
    requests = []
    p.on("request", lambda r: requests.append(r.url))
    assert p.goto(url + "/").status == 200
    expect(p.locator(".basicHome")).to_contain_text("量化投资策略")
    expect(p.locator(".basicHome")).to_contain_text("historical backtests")
    expect(p.locator("footer")).to_contain_text("© 2027 OpenInvestPilot.")
    expect(p.locator("#footLinks a[href='/privacy']")).to_be_visible()
    p.locator("#footLinks a[href='/privacy']").click()
    expect(p).to_have_url(url + "/privacy")
    for path, english, chinese in (
        ("privacy", "Gmail messages", "不读取 Gmail 邮件"),
        ("terms", "Simulation only", "不构成投资建议"),
    ):
        assert p.goto(url + "/" + path).status == 200
        expect(p.locator("article#en")).to_be_visible()
        expect(p.locator("article#en")).to_contain_text(english)
        p.locator('a[href="#zh"]').click()
        expect(p.locator("article#zh")).to_be_visible()
        expect(p.locator("article#zh")).to_contain_text(chinese)
        expect(p.locator("article#zh time")).to_be_visible()
        assert p.evaluate("document.documentElement.scrollWidth<=innerWidth")
    assert not any("/api/" in r for r in requests)
    assert not p.context.cookies()


def test_public_and_legacy_text_is_identical(site, browser_page):
    url, _ = site
    p = browser_page
    p.goto(url + "/")
    expect(p.locator("#nav button").first).to_be_visible()
    expect(p.locator("footer")).to_contain_text("© 2027 OpenInvestPilot.")
    expect(p.locator("#footLinks a[href='/privacy']")).to_be_visible()
    for name in ("Privacy", "Terms"):
        standalone = url + "/" + name.lower()
        content = {}
        assert p.goto(standalone).status == 200
        for value, lang in (("zh", "zh-CN"), ("en", "en")):
            p.locator('a[href="#' + value + '"]').click()
            article = p.locator("article.publicDoc:visible")
            expect(article).to_have_count(1)
            expect(article).to_have_attribute("lang", lang)
            content[lang] = article.text_content()
        p.goto(url + "/#" + name)
        for lang in ("en", "zh-CN"):
            p.select_option("#language", lang)
            article = p.locator("article.publicDoc")
            expect(article).to_have_attribute("lang", lang)
            assert article.text_content() == content[lang]
        p.locator("#themeToggle").click()
        assert p.goto(standalone).status == 200
        expect(p.locator('article[lang="zh-CN"]')).to_be_visible()
        assert p.evaluate(
            "document.documentElement.dataset.theme===localStorage.getItem('oip-theme')"
        )
