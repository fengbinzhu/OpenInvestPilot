"""Measure the first paint from navigation start, including identity requests."""

from collections import Counter

import pytest
import test_browser_synthetic as ui
from test_browser_synthetic import expect
from test_permissions_browser import change_role, register

browser_page = ui.browser_page
workspace = ui.workspace
site = ui.site
pytestmark = pytest.mark.parametrize("site", ["charts"], indirect=True)

# A response is delayed after it arrives, including errors and all /api/me calls.
# The page clock excludes Playwright's IPC costs but includes script loading.
DELAY_ALL = """
(() => {
  const probe=window.startupProbe={requests:[],header:[],delay:900,errors:[]};
  window.addEventListener('unhandledrejection',()=>probe.errors.push('rejected'));
  const fetchApi=window.fetch;
  window.fetch=async(input,opts)=>{
    const url=new URL(input.url||input,location.href);
    if(!url.pathname.startsWith('/api/'))return fetchApi(input,opts);
    const record={path:url.pathname+url.search,start:performance.now(),background:opts?.priority==='low'};
    probe.requests.push(record);
    const response=await fetchApi(input,opts);
    record.network=performance.now();
    if(probe.delay)await new Promise(resolve=>setTimeout(resolve,probe.delay));
    record.end=performance.now();
    return response;
  };
  function watch(){
    const at=performance.now(),nav=document.querySelector('#nav button'),content=document.querySelector('#app>:not(noscript)');
    if(!probe.nav && nav?.getClientRects().length && nav.getBoundingClientRect().bottom>0)probe.nav=at;
    if(!probe.content && content?.getClientRects().length)probe.content=at;
    const shown=[...document.querySelectorAll('#app .oipLoad.visible>div')].find(el=>{
      const r=el.getBoundingClientRect();
      return r.width>0 && r.height>0 && r.top<innerHeight && r.bottom>0;
    });
    if(!probe.visible && shown && getComputedStyle(shown).visibility==='visible'){
      probe.visible=at;probe.kind=shown.parentNode.classList[1];
    }
    const button=document.getElementById('account');
    if(button){
      const cta=document.getElementById('cta');
      if(button.disabled && cta && !probe.neutral){
        const color=getComputedStyle(button).backgroundColor;
        probe.neutral=button.offsetWidth>20 && button.getAttribute('aria-busy')==='true'
          && color===getComputedStyle(cta).backgroundColor && color!=='rgba(0, 0, 0, 0)';
      }
      const state=button.disabled?'pending':button.classList.contains('user')?'user':button.classList.contains('guest')?'login':'other';
      if(probe.header.at(-1)!==state)probe.header.push(state);
    }
    if(at<4000)requestAnimationFrame(watch);
  }
  requestAnimationFrame(watch);
})();
"""
ROUTES = {
    "Home": ("/api/strategies", "/api/daily"),
    "Explore": ("/api/strategies", "/api/daily"),
    "Markets/SH.600036": (
        "/api/markets/SH.600036/bars",
        "/api/markets/SH.600036/related",
    ),
    "Forum": ("/api/posts", "/api/posts/trending", "/api/strategies"),
}


@pytest.mark.parametrize(
    "browser_page", [{}, {"is_mobile": True, "has_touch": True}], indirect=True
)
def test_public_boot_with_slow_api(site, browser_page):
    url, _ = site
    p = browser_page
    phone = p.evaluate("navigator.maxTouchPoints > 0")
    width = 390 if phone else 1440
    p.set_viewport_size({"width": width, "height": 844 if phone else 950})
    p.add_init_script(DELAY_ALL)
    for identity in ("anonymous", "member", "guest"):
        p.context.clear_cookies()
        if identity == "member":
            register(p, url)
        if identity == "guest":
            r = p.request.post(url + "/api/auth/guest", headers={"X-OIP": "browser"})
            assert r.status == 201
        for path, expected in ROUTES.items():
            target = "/?entry=" + identity + "-" + str(width) + "-" + path.split("/")[0]
            p.goto(
                url + target + ("#" + path if path != "Home" else ""),
                wait_until="domcontentloaded",
            )
            p.wait_for_function("startupProbe.nav && startupProbe.visible")
            first = p.evaluate("startupProbe")
            assert first["nav"] < 200 and first["content"] < 200, (
                identity,
                width,
                path,
                first,
            )
            assert first["visible"] < 400, (identity, width, path, first)
            assert first["header"] == ["pending"] and first["neutral"]
            expect(p.locator("#account")).to_be_disabled()
            expect(p.locator("#account")).to_be_empty()
            if path == "Home":
                assert p.locator("#askForm").evaluate(
                    "el=>getComputedStyle(el).animationName==='none'"
                )
            elif path == "Explore":
                # Edit while both directory and identity are still in flight.
                p.locator("#pilotSearch").fill(" ")
            expect(
                p.locator("#app [aria-pressed].star, #myName, #profileForm, .compose")
            ).to_have_count(0)
            p.wait_for_function(
                "!document.querySelector('#account').disabled && startupProbe.header.length>1"
            )
            if path == "Home":
                expect(p.locator("#homeStrategies .card").first).to_be_visible()
            elif path == "Explore":
                expect(p.locator("#pilotRows .planname").first).to_be_visible()
                expect(p.locator("#pilotSearch")).to_have_value(" ")
                expect(p.locator("#pilotSearch")).to_be_focused()
            elif path == "Forum":
                if identity == "member":
                    expect(p.locator(".compose")).to_be_visible()
                else:
                    expect(p.locator(".compose,#myName")).to_have_count(0)
                    if identity == "anonymous":
                        expect(p.locator("#modal")).to_be_visible()
                expect(p.locator("#feedList .oipLoad")).to_have_count(0)
            else:
                expect(p.locator("#mkFigure")).to_have_attribute(
                    "data-symbol", "SH.600036"
                )
            info = p.evaluate("startupProbe")
            assert info["header"] == [
                "pending",
                "login" if identity == "anonymous" else "user",
            ]
            assert not info["errors"]
            if identity == "guest":
                expect(p.locator("#account")).to_contain_text("Guest")
            calls = info["requests"]
            paths = Counter(r["path"] for r in calls)
            assert paths["/api/me"] == 1 and max(paths.values()) == 1, paths
            me = next(r for r in calls if r["path"] == "/api/me")
            assert me["end"] - me["network"] >= 899
            for endpoint in expected:
                req = next(r for r in calls if r["path"].split("?")[0] == endpoint)
                assert req["start"] < me["end"] and req["start"] < 400, (path, calls)
            assert all(
                r["start"] >= me["end"] and identity == "member"
                for r in calls
                if r["path"] == "/api/posts/mine"
            )
            assert p.evaluate("document.documentElement.scrollWidth<=innerWidth")


# Let every public request finish before releasing the session result.
HOLD_SESSION = """
  const direct=window.fetch;
  window.bootCalls=[];
  window.fetch=async (input,opts)=>{
    const url=new URL(input,location.href);
    if(!url.pathname.startsWith('/api/'))return direct(input,opts);
    bootCalls.push(url.pathname+url.search);
    const r=await direct(input,opts);
    if(url.pathname==='/api/me')await new Promise(release=>window.letMeFinish=release);
    return r;
  };
"""


def test_identity_can_finish_after_the_public_view(site, browser_page):
    url, _ = site
    p = browser_page
    register(p, url)
    assert p.request.post(
        url + "/api/strategies/trend/follow",
        headers={"X-OIP": "browser"},
        data={"following": True},
    ).ok
    p.add_init_script(HOLD_SESSION)
    p.emulate_media(reduced_motion="reduce")
    f = p.locator
    for route, field, selector in [
        ("Home", "#askInput", "#heroCard"),
        ("Explore", "#pilotSearch", "#pilotRows .planname"),
        ("Markets/SH.600036", "#marketQuery", "#mkCanvas canvas"),
    ]:
        p.goto(url + "/?late=" + field[1:] + ("" if route == "Home" else "#" + route))
        p.wait_for_function("!!window.letMeFinish")
        expect(f(selector).first).to_be_visible()
        expect(f("#account")).to_be_disabled()
        if route == "Explore":
            text = p.evaluate("pilotCatalog.find(v=>v.id==='trend').name")
        elif route == "Home":
            text = "My unsent idea"
        else:
            text = "600036"
        f(field).fill(text)
        if route == "Markets/SH.600036":
            expect(f(".mkSymbol")).to_have_count(1)
        else:
            expect(f("[data-pending-follow]").first).to_be_attached()
            expect(f(".star")).to_have_count(0)
        p.evaluate("document.fonts.ready")
        p.evaluate(
            """([field,selector])=>{
          const node=document.querySelector(field);
          node.setSelectionRange(1,3);
          scrollTo({top:320,behavior:'instant'});
          window.beforeIdentity={input:node,paint:document.querySelector(selector),
            nav:document.querySelector('#nav button'),y:scrollY,view:viewSerial};
        }""",
            [field, selector],
        )
        if route == "Home":
            assert p.evaluate("scrollY") > 0
        p.evaluate("letMeFinish()")
        expect(f("#account")).to_be_enabled()
        expect(f(field)).to_be_focused()
        expect(f(field)).to_have_value(text)
        assert p.evaluate(
            """([field,selector])=>{
          const previous=beforeIdentity;
          return previous.input===document.querySelector(field)&&previous.paint===document.querySelector(selector)
            &&previous.nav===document.querySelector('#nav button')&&previous.view===viewSerial
            &&Math.abs(previous.y-scrollY)<1&&previous.input.selectionStart===1&&previous.input.selectionEnd===3;
        }""",
            [field, selector],
        )
        if route == "Explore":
            expect(f("#pilotRows .star.chosen")).to_have_attribute(
                "aria-pressed", "true"
            )
        paths = p.evaluate("bootCalls")
        for key in ("/api/me", *ROUTES[route]):
            if key.endswith("/bars"):
                key += "?interval=1d&limit=480"
            assert paths.count(key) == 1, (route, key, paths)


def test_private_routes_wait_and_ignore_superseded_views(site, browser_page, workspace):
    url, _ = site
    p = browser_page
    change_role(p, url, workspace, register(p, url), True)
    p.add_init_script(HOLD_SESSION)
    f = p.locator
    for target, ready in [
        ("Studio", "#studio"),
        ("My-Pilot", "#area-papers"),
        ("A-Shares/trend", "#profileForm"),
        ("Notifications", "#inboxList"),
    ]:
        p.goto(url + "/?private=" + target.split("/")[0] + "#" + target)
        p.wait_for_function("!!window.letMeFinish")
        expect(f("#app .oipLoad.visible")).to_be_visible()
        assert p.url.endswith("#" + target)
        expect(f("#nav")).to_be_visible()
        expect(f("#modal")).not_to_be_visible()
        expect(f("#studio,#area-papers,#profileForm,#inboxList")).to_have_count(0)
        assert p.evaluate("bootCalls") == ["/api/me"]
        p.evaluate("letMeFinish()")
        expect(f(ready)).to_be_attached()
        expect(f("#modal")).not_to_be_visible()
    p.goto(url + "/?left=1#My-Pilot")
    p.wait_for_function("!!window.letMeFinish")
    p.evaluate("go('Markets')")
    expect(f("#mkFigure")).to_have_attribute("data-symbol", "SH.600036")
    p.evaluate("letMeFinish()")
    expect(f("#account")).to_be_enabled()
    expect(f("#mkFigure")).to_have_attribute("data-symbol", "SH.600036")
    assert "/api/portfolio" not in p.evaluate("bootCalls")


def test_startup_retry_authorization_and_oauth_routes(site, browser_page):
    url, _ = site
    p = browser_page
    f = p.locator
    register(p, url)
    p.add_init_script("""
        const direct=window.fetch;
        let attempt=0;
        window.bootCalls=[];
        window.fetch=(input,opts)=>{
          const path=new URL(input,location.href).pathname;
          bootCalls.push(path+new URL(input,location.href).search);
          if(path==='/api/me'&&location.search.includes('fault')){
            attempt++;
            if(attempt===1)return Promise.resolve(new Response('',{status:503}));
            if(attempt===2)return Promise.reject(new TypeError('offline'));
          }
          return direct(input,opts)
        };
    """)
    p.goto(url + "/?fault=1#Explore")
    expect(f("#pilotSearch")).to_be_visible()
    f("#pilotSearch").fill("keep this text")
    retry = f("#account[data-pending]")
    expect(retry).to_have_text("Retry")
    retry.click()
    p.wait_for_function("bootCalls.filter(k=>k==='/api/me').length===2&&identityFailed")
    expect(f("#modal")).not_to_be_visible()
    p.evaluate("window.dispatchEvent(new Event('online'))")
    expect(f("#account.user")).to_be_visible()
    expect(f("#pilotSearch")).to_have_value("keep this text")
    assert p.evaluate("bootCalls.filter(k=>k==='/api/strategies').length") == 1
    p.goto(url + "/?fault=2#Studio")
    expect(retry).to_be_enabled()
    assert p.url.endswith("#Studio")
    expect(f("#modal")).not_to_be_visible()
    retry.click()
    p.wait_for_function("bootCalls.filter(k=>k==='/api/me').length===2&&identityFailed")
    retry.click()
    expect(f("#studio")).to_be_visible()
    p.evaluate("sessionStorage.setItem('oip-return','#Markets/SH.600036')")
    p.goto(url + "/?login=new")
    expect(f("#mkFigure")).to_have_attribute("data-symbol", "SH.600036")
    expect(f("#account.user")).to_be_visible()
    assert p.url.endswith("/#Markets/SH.600036")
    assert p.evaluate("!sessionStorage.getItem('oip-return')")
    assert (
        p.evaluate(
            "bootCalls.filter(k=>k.endsWith('/SH.600036/bars?interval=1d&limit=480')).length"
        )
        == 1
    )
    p.goto(url + "/?login=ok")
    expect(f("#pilotSearch")).to_be_visible()
    assert p.url.endswith("/#Explore")
    assert p.evaluate("bootCalls.filter(k=>k==='/api/strategies').length") == 1
    p.context.clear_cookies()
    p.goto(url + "/?login=expired")
    expect(f("#loginForm")).to_be_visible()
    expect(f("#modal")).to_contain_text("Sign-in expired")
    assert "login=" not in p.url
    p.add_init_script(HOLD_SESSION)
    p.goto(url + "/?route=unauth#Studio")
    p.wait_for_function("!!window.letMeFinish")
    assert p.url.endswith("#Studio")
    expect(f("#modal")).not_to_be_visible()
    p.evaluate("letMeFinish()")
    expect(f("#loginForm")).to_be_visible()
    expect(f("#studio")).to_have_count(0)


def test_switch_between_public_pages_while_booting(site, browser_page):
    url, _ = site
    p = browser_page
    p.add_init_script(DELAY_ALL)
    p.goto(url + "/", wait_until="domcontentloaded")
    p.wait_for_function("startupProbe.requests.length>=3")
    p.evaluate("go('Explore')")
    p.locator("#pilotSearch").fill("preserve this")
    expect(p.locator("#pilotWait")).to_have_count(0)
    expect(p.locator("#pilotSearch")).to_have_value("preserve this")
    expect(p.locator("#account.guest")).to_be_visible()
    calls = p.evaluate("startupProbe.requests.map(r=>r.path)")
    assert (
        calls.count("/api/me")
        == calls.count("/api/daily")
        == calls.count("/api/strategies")
        == 1
    )
    expect(p.locator(".home")).to_have_count(0)


def test_chinese_home_can_use_the_navigation_font_before_serif(site, browser_page):
    """Title glyphs remain available on a device without local CJK fonts."""
    origin, _ = site
    p = browser_page
    p.set_viewport_size({"width": 390, "height": 844})
    p.add_init_script("localStorage.setItem('oip-language','zh-CN')")
    p.route("**/oip-han-serif-ui-*.woff2", lambda route: route.abort())
    devtools = p.context.new_cdp_session(p)
    devtools.send("DOM.enable")
    devtools.send("CSS.enable")
    p.goto(origin + "/")
    expect(p.locator(".hero h1")).to_be_visible()
    p.evaluate("document.fonts.ready")
    doc = devtools.send("DOM.getDocument")
    node = devtools.send(
        "DOM.querySelector",
        {"nodeId": doc["root"]["nodeId"], "selector": ".hero h1 span"},
    )
    fonts = devtools.send("CSS.getPlatformFontsForNode", node)["fonts"]
    assert fonts and all(face["isCustomFont"] for face in fonts), fonts
    assert (
        p.evaluate("""performance.getEntriesByType('resource')
        .filter(f=>f.name.includes('/oip-han-sans-ui-')).length""")
        == 1
    )


def test_model_callback_uses_the_confirmed_account_and_preserves_chart(
    site, browser_page
):
    url, _ = site
    p = browser_page
    p.add_init_script(HOLD_SESSION)
    for kind in ("member", "guest", "anonymous"):
        p.context.clear_cookies()
        if kind == "member":
            register(p, url)
        elif kind == "guest":
            reply = p.request.post(
                url + "/api/auth/guest", headers={"X-OIP": "browser"}
            )
            assert reply.status == 201
        p.goto(url + "/?model_connect=cancelled#Markets/SH.600036")
        p.wait_for_function("!!window.letMeFinish")
        expect(p.locator("#mkFigure")).to_have_attribute("data-symbol", "SH.600036")
        assert p.url.endswith("/#Markets/SH.600036")
        expect(p.locator("#modal")).not_to_be_visible()
        assert not p.evaluate("bootCalls.some(path=>path.startsWith('/api/ai/'))")
        p.evaluate(
            "window.callbackCanvas=document.querySelector('#mkCanvas canvas');letMeFinish()"
        )
        expect(p.locator("#account")).to_be_enabled()
        if kind == "member":
            expect(p.locator("#modelPanel .modelFeedback")).to_contain_text("cancelled")
        else:
            expect(p.locator("#modal")).not_to_be_visible()
            assert not p.evaluate("bootCalls.some(path=>path.startsWith('/api/ai/'))")
        assert p.evaluate(
            "callbackCanvas && callbackCanvas===document.querySelector('#mkCanvas canvas')"
        )
        assert (
            p.evaluate(
                "bootCalls.filter(path=>path.startsWith('/api/markets/SH.600036/bars?interval=1d&')).length"
            )
            == 1
        )
