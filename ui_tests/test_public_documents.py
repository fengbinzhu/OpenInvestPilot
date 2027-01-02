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
    assert p.goto(url + "/missing/noscript").status == 404
    for lang, text in (("en", "Back to home"), ("zh", "返回首页")):
        expect(p.locator(f"article#{lang} a")).to_have_text(text)
    p.locator("article#zh a").click()
    expect(p.locator(".basicHome")).to_be_visible()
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


@pytest.mark.parametrize(
    ("browser_page", "initial", "choice"),
    [
        ({"locale": "zh-CN"}, "zh-CN", "en"),
        ({"locale": "zh-TW"}, "zh-CN", "en"),
        ({"locale": "fr-FR"}, "en", "zh-CN"),
    ],
    indirect=["browser_page"],
)
def test_preference_and_first_visible_language(site, browser_page, initial, choice):
    p = browser_page
    url, _ = site
    p.add_init_script("""
        window.paints=[];
        function check() {
          const root=document.documentElement,select=document.getElementById('language');
          const visible=e=>e&&getComputedStyle(e).visibility==='visible'&&e.getClientRects().length;
          const home=document.querySelector('#nav button');
          const article=[...document.querySelectorAll('article.publicDoc')].filter(visible);
          if(visible(select)||visible(home)||article.length)paints.push([
            root.lang,visible(select)?select.value:root.lang,
            visible(home)?home.textContent.trim():'',article.map(v=>v.lang)
          ]);
          if(paints.length<20)requestAnimationFrame(check);
        }
        requestAnimationFrame(check);
    """)

    def painted(expected, document=False):
        p.wait_for_function("paints.length>1")
        home = "首页" if expected == "zh-CN" else "Home"
        for root, selected, first, articles in p.evaluate("paints"):
            assert root == selected == expected
            if first:
                assert first == home
            if document:
                assert articles == [expected]

    p.goto(url + "/#Explore")
    painted(initial)
    assert p.evaluate("localStorage.getItem('oip-language')") is None
    p.goto(url + "/privacy")
    painted(initial, True)
    assert p.evaluate("localStorage.getItem('oip-language')") is None
    p.goto(url + "/#Explore")
    p.select_option("#language", choice)
    p.reload()
    painted(choice)
    assert p.evaluate("localStorage.getItem('oip-language')") == choice
    p.goto(url + "/terms")
    painted(choice, True)
    p.goto(url + "/terms#" + ("zh" if initial == "zh-CN" else "en"))
    expect(p.locator("article:visible")).to_have_attribute("lang", initial)
    p.goto(url + "/")
    painted(initial)


def test_titles_and_not_found_follow_language(site, browser_page):
    url, _ = site
    p = browser_page
    p.goto(url + "/#Explore")
    for lang, slug, title, description in [
        ("en", "Explore", "Explore", "Explore A-share"),
        ("zh-CN", "Markets/SH.600036", "行情", "历史数据"),
        ("en", "Markets/SH.600036", "Markets", "Explore A-share"),
        ("zh-CN", "missing", "页面不存在", "历史数据"),
    ]:
        p.goto(url + "/#" + slug)
        p.select_option("#language", lang)
        expected = title + " · OpenInvestPilot"
        expect(p).to_have_title(expected)
        expect(p.locator('meta[property="og:title"]')).to_have_attribute(
            "content", expected
        )
        assert description in p.locator('meta[name="description"]').get_attribute(
            "content"
        )
    expect(p.locator("#app .missingPage a")).to_be_visible()
    p.set_viewport_size({"width": 360, "height": 800})
    assert p.goto(url + "/missing").status == 404
    expect(p.locator(".missingPage:visible a")).to_have_text("返回首页")
    p.locator('a[href="#en"]').click()
    expect(p).to_have_title("Page not found · OpenInvestPilot")
    assert p.evaluate("document.documentElement.scrollWidth<=innerWidth")
    p.locator(".missingPage:visible a").focus()
    p.keyboard.press("Enter")
    expect(p).to_have_title("Home · OpenInvestPilot")


def test_home_institution_images_are_local(site, browser_page):
    url, _ = site
    p = browser_page
    requests = []
    p.on("request", lambda request: requests.append(request.url))
    p.goto(url + "/")
    grid = p.locator(".home .logos")
    grid.scroll_into_view_if_needed()
    images = grid.locator("img")
    expect(images).to_have_count(24)
    paths = images.evaluate_all("""async images=>{
       for(const img of images)img.loading="eager";
       await Promise.all(images.map(img=>img.decode()));
       return images.map(img=>img.naturalWidth>0 && img.naturalHeight>0 && img.currentSrc);
    }""")
    assert len(set(paths)) == 12 and all(
        path and path.startswith(url + "/web/institutions/") for path in paths
    )
    assert set(paths) <= set(requests)
    assert not any(
        "openfinarena.com" in r or "wikimedia.org" in r or "google.com" in r
        for r in requests
    )


def test_slogan_and_first_view(site, browser_page):
    import os
    from pathlib import Path

    p = browser_page
    p.emulate_media(reduced_motion="reduce")
    p.goto(site[0] + "/")
    dev = p.context.new_cdp_session(p)
    dev.send("DOM.enable")
    dev.send("CSS.enable")
    for lang, headline, subtitle in [
        ("zh-CN", "为每个人打造专属的 AI 原生投资助手", "从投资机会平权到投资收益平权"),
        (
            "en",
            "Your Personal AI-Native Investment Pilot",
            "From Democratizing Investment Access to Democratizing Investment Outcomes.",
        ),
    ]:
        p.select_option("#language", lang)
        expect(p.locator(".hero h1")).to_have_text(headline)
        expect(p.locator(".heroSubtitle")).to_have_text(subtitle)
        expect(p.locator('meta[property="og:description"]')).to_have_attribute(
            "content", headline + " · " + subtitle
        )
        for width, height in [
            (1440, 900),
            (1366, 768),
            (768, 1024),
            (390, 844),
            (360, 740),
        ]:
            p.set_viewport_size({"width": width, "height": height})
            for theme in ("light", "dark"):
                p.evaluate("theme=>document.documentElement.dataset.theme=theme", theme)
                p.evaluate("document.fonts.ready")
                assert p.evaluate("""()=>{
                  const el=s=>document.querySelector(s),r=s=>el(s).getBoundingClientRect();
                  const rows=[...document.querySelectorAll('.hero h1 span')];
                  return rows.length===2 && rows.every(e=>e.scrollWidth<=e.clientWidth+1)
                    && document.documentElement.scrollWidth<=innerWidth
                    && r('.heroSubtitle').bottom<r('#askInput').top
                    && r('.quick').bottom<r('.heroFoot').top
                    && r('#field').bottom<=innerHeight+1 && r('.heroFoot').bottom<=innerHeight+1;
                }"""), (lang, width, theme)
                if directory := os.getenv("OIP_HOME_SHOTS"):
                    p.screenshot(
                        path=str(Path(directory) / f"{width}-{lang}-{theme}.png")
                    )
        doc = dev.send("DOM.getDocument")
        for selector in (
            ".hero h1 span:first-child",
            ".hero h1 span:last-child",
            ".heroSubtitle",
        ):
            node = dev.send(
                "DOM.querySelector",
                {"nodeId": doc["root"]["nodeId"], "selector": selector},
            )
            fonts = dev.send("CSS.getPlatformFontsForNode", node)["fonts"]
            assert fonts and all(f["isCustomFont"] for f in fonts), fonts
