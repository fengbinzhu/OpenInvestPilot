"""The same delayed loading affordance follows navigation and inline requests."""

import re
import secrets

import test_browser_synthetic as ui
from test_browser_synthetic import expect

browser_page = ui.browser_page
workspace = ui.workspace
site = ui.site


def test_shared_loading_timing_cancellation_and_motion(site, browser_page):
    url, _ = site
    p = browser_page
    p.goto(url + "/#Explore")
    expect(p.locator("#pilotRows .planname").first).to_be_visible()
    p.emulate_media(reduced_motion="reduce")
    timing = p.evaluate("""async()=>{
        const sleep=t=>new Promise(r=>setTimeout(r,t));
        const sample=document.createElement('div');
        document.body.append(sample);
        const fast=loadingState(sample);
        const starts=sample.getAttribute('aria-busy')==='true'&&
            !!sample.querySelector('.oipReader[role=status]')&&!sample.querySelector('.visible');
        await sleep(28);
        await fast();
        const quick=!sample.firstChild&&!sample.hasAttribute('aria-busy');
        const start=performance.now(),finish=loadingState(sample,'detail');
        const pane=sample.firstElementChild;
        const revealed=await new Promise(r=>{
          const observer=new MutationObserver(()=>{
            if(pane.classList.contains('visible')){r(performance.now());observer.disconnect()}
          });
          observer.observe(pane,{attributes:true});
        });
        const still=getComputedStyle(pane,'::after').display==='none';
        await finish();
        const hidden=performance.now();
        const old=loadingState(sample,'editor');
        const current=loadingState(sample,'posts');
        await old();
        const owned=sample.hasAttribute('aria-busy')&&!!sample.querySelector('.loadPost');
        await current();
        sample.remove();
        return {starts,quick,still,owned,delay:revealed-start,duration:hidden-revealed};
    }""")
    assert all(timing[k] for k in ["starts", "quick", "still", "owned"])
    assert timing["delay"] >= 149
    assert timing["duration"] >= 298


def test_loading_on_routes_wallet_buttons_and_error_retry(site, browser_page):
    url, _ = site
    p = browser_page
    f = p.locator
    response = p.request.post(
        url + "/api/auth/register",
        data={
            "username": "test" + secrets.token_hex(5),
            "password": secrets.token_hex(12),
        },
        headers={"X-OIP": "browser", "Origin": url},
    )
    assert response.ok
    p.add_init_script("""
      const get=window.fetch;
      window.delayUI=540;
      window.fetch=async(url,opts)=>{
        if(!String(url).startsWith('/api/'))return get(url,opts);
        const real=await get(url,opts);
        if(url!='/api/me')await new Promise(r=>setTimeout(r,window.delayUI));
        if(window.failDirectory&&url==='/api/strategies')return new Response(null,{status:503});
        return real;
      };
    """)
    p.goto(url + "/#Explore")
    expect(f("#app[aria-busy] .load-rows.visible .loadRow").first).to_be_visible()
    expect(f("#pilotRows .planname")).to_have_count(2)
    p.evaluate("openCompare(pilotCatalog.slice(0,2).map(v=>'s:'+v.id))")
    expect(f("#compareBody .load-detail.visible .loadGraph")).to_be_visible()
    expect(f("#compareChart")).to_be_visible()
    expect(f("#overlap .load-compact.visible")).to_be_visible()
    expect(f("#overlap select")).to_be_visible()
    p.evaluate("showPilot(pilotCatalog[0].id)")
    expect(f("#app[aria-busy] .load-detail.visible .loadTitle")).to_be_visible()
    expect(f("#runOutput .load-detail.visible .loadMetrics")).to_be_visible()
    expect(f("#runOutput .load-detail")).to_have_count(0)
    p.evaluate("go('Forum')")
    expect(f("#feedList .load-posts.visible .loadPost").first).to_be_visible()
    expect(f("#feedList .oipLoad")).to_have_count(0)
    p.evaluate("go('My Pilot')")
    expect(f("#app .load-rows.visible")).to_be_visible()
    log = f('[data-wallet="log"]')
    expect(log).to_be_visible()
    before = log.bounding_box()["width"]
    log.click()
    expect(f("#walletLog .load-rows.visible")).to_be_visible()
    expect(log).to_have_class(re.compile("oipWaiting"))
    expect(log).to_have_attribute("aria-busy", "true")
    assert abs(log.bounding_box()["width"] - before) < 1
    assert log.evaluate("n=>getComputedStyle(n,'::after').animationName==='oipSpin'")
    expect(f("#walletLog .bar")).to_be_visible()
    expect(log).not_to_have_class(re.compile("oipWaiting"))
    p.evaluate("openInbox('all')")
    expect(f("#inboxList[aria-busy] .load-rows.visible")).to_be_visible()
    expect(f("#inboxList .oipLoad")).to_have_count(0)
    p.evaluate("go('Studio')")
    expect(f("#app[aria-busy] .load-editor.visible .loadEditor")).to_be_visible()
    expect(f("#studio")).to_be_visible()
    p.evaluate("()=>{window.failDirectory=true;go('Explore')}")
    expect(f("#app[aria-busy] .load-rows.visible")).to_be_visible()
    retry = f("#app button[onclick='render()']")
    expect(retry).to_be_visible()
    p.evaluate("window.failDirectory=false")
    retry.click()
    expect(f("#pilotRows .planname")).to_have_count(2)
    expect(f("#app[aria-busy]")).to_have_count(0)
