"""Observe actual DOM, fetch and chart paints, with a long trip to the data server."""

import re

import pytest
import test_browser_synthetic as ui
from test_browser_synthetic import expect
from test_markets_browser import track_plot

browser_page = ui.browser_page
workspace = ui.workspace
site = ui.site
pytestmark = pytest.mark.parametrize("site", ["charts"], indirect=True)


# Used for public preview measurements as well as the isolated fixtures. The
# timebase is the page clock. Driver command latency is excluded.
LATENCY = """
  const original=window.fetch;
  window.slow=800;
  window.requests=[];
  window.fetch=async(input,opts={})=>{
    const url=new URL(input,location.href);
    if(!url.pathname.startsWith('/api/markets'))return original(input,opts);
    const record={code:url.pathname.split('/')[3],period:url.searchParams.get('interval'),
      start:performance.now(),low:opts.priority==='low'};
    requests.push(record);
    const response=await original(input,opts);
    await new Promise(resolve=>setTimeout(resolve,window.slow));
    record.end=performance.now();
    return response;
  };
  window.calls=(code,period)=>requests.filter(r=>r.code===code&&r.period===period);
  window.measure=(code,period='1d',byPeriod=false)=>{
    const fig=document.getElementById('mkFigure'),listRow=document.querySelector('[data-code="'+code+'"]');
    const el=byPeriod?document.querySelector('[data-interval="'+period+'"]'):listRow;
    const ready=()=>fig.dataset.symbol===code&&fig.dataset.frame===period&&
        !fig.hasAttribute('aria-busy')&&!!fig.querySelector('canvas');
    const same=(selector,id)=>listRow.querySelector(selector).textContent===document.getElementById(id).textContent;
    const reset=fig.querySelector('canvas');
    const start=performance.now();
    el.click();
    const titleOK=byPeriod||(same('b','mkName')&&same('span','mkPrice')&&same('small:last-child','mkChange'));
    const result={titleOK,title:performance.now()-start,busy:fig.hasAttribute('aria-busy'),
      oldRemoved:!reset||!reset.isConnected,top:fig.getBoundingClientRect().top};
    window.painted=new Promise(resolve=>{
      const watch=new MutationObserver(()=>{
        if(!ready())return;
        watch.disconnect();
        requestAnimationFrame(()=>{
          result.chart=performance.now()-start;
          result.finalTop=fig.getBoundingClientRect().top;
          result.ok=ready();
          resolve(result);
        });
      });
      watch.observe(fig,{attributes:true,childList:true,subtree:true});
    });
    return result;
  };
"""


def test_latency_title_cached_frame_hover_and_shared_fetch(site, browser_page):
    url, _ = site
    p = browser_page
    f = p.locator
    p.add_init_script(LATENCY)
    p.goto(url + "/#Markets/SH.600036")
    expect(f(".mkUntitled #mkName")).to_be_visible()
    expect(f(".load-candles.visible svg")).to_be_visible()
    expect(f("#mkFigure")).to_have_attribute("data-frame", "1d")
    # The next row and the weekly chart are warmed without a click.
    p.wait_for_function("""()=>{
      const next=document.querySelector('[data-code="SH.600036"]').nextElementSibling;
      return calls('SH.600036','1w')[0]?.end&&calls(next.dataset.code,'1d')[0]?.end;
    }""")
    # Isolate the pointer cases from subsequent idle callbacks.
    p.evaluate("window.requestIdleCallback=()=>0")
    assert p.evaluate("!calls('SH.603409','1d').length")
    now = p.evaluate("measure('SH.603409')")
    assert now["titleOK"] and now["title"] < 50 and now["oldRemoved"] and now["busy"]
    expect(f(".load-candles.visible svg")).to_be_visible()
    assert f("#mkNotice").get_attribute("aria-busy") == "true"
    cold = p.evaluate("painted")
    assert cold["ok"] and cold["chart"] >= 800
    assert abs(cold["finalTop"] - cold["top"]) < 1
    p.evaluate("measure('SH.600036')")
    cached = p.evaluate("painted")
    assert cached["titleOK"] and cached["ok"] and not cached["busy"]
    assert cached["chart"] < 100
    assert p.evaluate("calls('SH.600036','1d').length") == 1
    f('[data-code="SH.600519"]').hover()
    p.wait_for_timeout(1000)
    p.evaluate("measure('SH.600519')")
    warmed = p.evaluate("painted")
    assert warmed["ok"] and not warmed["busy"] and warmed["chart"] < 150
    assert p.evaluate("calls('SH.600519','1d').length") == 1
    f('[data-code="SH.600000"]').hover()
    p.wait_for_function("calls('SH.600000','1d').length>0")
    p.evaluate("measure('SH.600000')")
    assert p.evaluate("painted")["ok"]
    assert p.evaluate("calls('SH.600000','1d').length") == 1
    p.evaluate("measure('SH.600036')")
    assert p.evaluate("painted")["ok"]
    # The old plot survives a slow change of period, inert, with a thin progress line.
    now = p.evaluate("measure('SH.600036','1m',true)")
    assert now["busy"] and not now["oldRemoved"]
    expect(f("#mkBoard")).to_have_class(re.compile("swapping"))
    expect(f("#mkCanvas")).to_have_css("opacity", "0.4")
    assert p.evaluate(
        """()=>mkFigure.inert&&getComputedStyle(mkFigure,'::after').height==='2px'"""
    )
    f("#mkCanvas").dispatch_event("mousemove", {"clientX": 400, "clientY": 450})
    expect(f("#mkCross")).to_be_hidden()
    assert p.evaluate("painted")["ok"]
    p.evaluate("measure('SH.600036','1d',true)")
    again = p.evaluate("painted")
    assert again["ok"] and not again["busy"] and again["chart"] < 100
    f('[data-interval="5m"]').hover()
    p.wait_for_function("calls('SH.600036','5m')[0]?.end")
    p.evaluate("measure('SH.600036','5m',true)")
    assert p.evaluate("painted")["chart"] < 150
    assert p.evaluate("calls('SH.600036','5m').length") == 1


def test_navigation_data_saver_offline_and_reduced_motion(site, browser_page):
    url, _ = site
    p = browser_page
    f = p.locator
    p.add_init_script("""
      window.budget={saveData:true};
      Object.defineProperty(navigator,'connection',{value:budget});
    """)
    p.emulate_media(reduced_motion="reduce")
    p.add_init_script(LATENCY)
    p.goto(url + "/#Explore")
    expect(f("#pilotRows .planname").first).to_be_visible()
    nav = f("[data-market-nav]").first
    nav.hover()
    p.wait_for_timeout(140)
    assert p.evaluate(
        "!window.LightweightCharts&&!document.querySelector('link[href$=\"markets.css\"]')"
    )
    p.mouse.move(0, 0)
    p.evaluate("budget.saveData=false")
    nav.hover()
    p.wait_for_function(
        "window.LightweightCharts&&document.querySelector('link[href$=\"markets.css\"]').sheet"
    )
    assert not p.evaluate("requests.length")
    p.evaluate("budget.saveData=true")
    nav.click()
    expect(f("#marketOverview")).to_be_visible()
    f("#moQuery").fill("600036")
    expect(f("#moOption0")).to_be_visible()
    f("#moQuery").press("Enter")
    expect(f(".load-candles.visible")).to_be_attached()
    assert f(".load-candles").evaluate(
        "e=>getComputedStyle(e,'::after').display==='none'"
    )
    expect(f("#mkFigure")).to_have_attribute("data-frame", "1d")
    assert p.evaluate("mkCanvas.getAnimations().length") == 0
    f('[data-code="SH.603409"]').hover()
    f('[data-interval="5m"]').focus()
    p.wait_for_timeout(280)
    assert not p.evaluate("requests.some(r=>r.low)")
    p.context.set_offline(True)
    p.evaluate("measure('SH.603409')")
    expect(f("[data-retry]")).to_be_visible()
    expect(f("#mkCanvas canvas")).to_have_count(0)
    p.context.set_offline(False)
    f("[data-retry]").click()
    expect(f("#mkFigure")).to_have_attribute("data-symbol", "SH.603409")
    assert not p.evaluate("requests.some(r=>r.low)")
    expect(f("#mkNotice")).to_be_hidden()


def test_page_limit_versions_budget_and_failed_prefetch(site, browser_page):
    url, _ = site
    p = browser_page
    p.goto(url + "/#Explore")
    # Use the actual ES module, but replace its transport so 40 distinct pages
    # do not require 40 instruments or a database full of rows.
    observed = p.evaluate("""async()=>{
      const {QuotePages,barsPath}=await import('/web/market-data.js');
      const code='SH.600036',path=i=>barsPath(code,'1d',i);
      const get=fetch,cache=new QuotePages(),stored=JSON.stringify(localStorage);
      const payload={revision:'v1',asof:'2026-01-06'};
      const wait=()=>new Promise(resolve=>setTimeout(resolve,0));
      const calls=[],out={};
      const answer=()=>Response.json(payload,{headers:{ETag:'"first"'}});
      try{
        window.fetch=async(url,opts)=>{calls.push(url);return answer()};
        for(let i=1;i<=40;i++)await cache.load(path(i));
        cache.peek(path(1));
        await cache.load(path(41));
        out.size=cache.pages.size;
        out.lru=!!cache.peek(path(1))&&!cache.peek(path(2))&&!!cache.peek(path(41));
        out.keys=!cache.peek(barsPath(code,'1m',41))&&!cache.peek(barsPath('SH.600519','1d',41));
        const old=cache.ticket();
        out.changed=cache.observe({...payload,revision:'v2'},cache.ticket())&&cache.pages.size===0;
        out.stable=!cache.observe(payload,old)&&
          !cache.observe({...payload,asof:'2026-01-05'},cache.ticket())&&cache.rev==='v2';
        out.memory=stored===JSON.stringify(localStorage);
        const work=new QuotePages(),signals=[];
        let finish;
        window.fetch=(url,opts)=>new Promise(resolve=>{
          signals.push(opts.signal);
          finish=()=>resolve(answer());
        });
        for(let i=0;i<50;i++)work.warm(path(i));
        out.max=signals.length;
        work.warm(path(54),2);
        out.promoted=signals.length===3&&signals[0].aborted;
        const go=work.load(path(54));
        work.cancel(path(54));
        out.reused=signals.length===3&&signals[1].aborted&&!signals[2].aborted;
        finish();await go;
        const fast=new QuotePages();
        let count=0;
        window.fetch=async()=>{count++;return answer()};
        for(let i=0;i<20;i++){fast.warm(path(i));await wait()}
        out.bounded=count;
        const failed=new QuotePages();
        count=0;
        window.fetch=async()=>{count++;return new Response(null,{status:429})};
        failed.warm(path(60));await wait();failed.warm(path(61));await wait();
        out.rate=count;
        window.fetch=async()=>answer();
        out.foreground=!!(await failed.load(path(61)));
        return out;
      }finally{window.fetch=get}
    }""")
    assert observed == {
        "size": 40,
        "lru": True,
        "keys": True,
        "changed": True,
        "stable": True,
        "memory": True,
        "max": 2,
        "promoted": True,
        "reused": True,
        "bounded": 8,
        "rate": 1,
        "foreground": True,
    }


def test_expired_page_draws_before_validation_and_new_revision_replaces_it(
    site, browser_page
):
    url, _ = site
    p = browser_page
    f = p.locator
    p.add_init_script(
        "Object.defineProperty(navigator,'connection',{value:{saveData:true}})"
    )
    p.goto(url + "/#Markets/SH.600036")
    expect(f("#mkFigure")).to_have_attribute("data-frame", "1d")
    expect(f("#mkList .mkSymbol")).to_have_count(5)
    p.evaluate("""async()=>{
        const {quotes,barsPath}=await import('/web/market-data.js');
        const path=barsPath('SH.600036','1d');
        window.pages=quotes;
        window.expire=()=>{quotes.pages.get(path).checked-=301000};
        window.matchHeaders=[];
        const get=window.fetch;
        window.nextRevision=false;
        window.fetch=async(url,opts)=>{
          const chart=url==='/api/markets'+path;
          if(chart){
            matchHeaders.push(!!opts.headers?.['If-None-Match']);
            await new Promise(r=>window.release=()=>{window.release=null;r()});
            if(!nextRevision)return new Response(null,{status:304});
          }
          const result=await get(url,opts);
          if(!nextRevision||!chart&&!url.startsWith('/api/markets?'))return result;
          const old=quotes.pages.get(path)?.data;
          const data=chart?structuredClone(old):await result.json();
          data.revision='revised';
          if(chart)data.quote.price=777.77;
          return Response.json(data);
        };
    }""")
    p.evaluate("""async()=>{const {barsPath}=await import('/web/market-data.js');
        await pages.load(barsPath('SH.603409','1d'));
    }""")
    before = f("#mkPrice").text_content()
    for revised in (False, True):
        p.evaluate("v=>{window.nextRevision=v;expire()}", revised)
        f('[data-code="SH.603409"]').click()
        expect(f("#mkFigure")).to_have_attribute("data-symbol", "SH.603409")
        f('[data-code="SH.600036"]').click()
        p.wait_for_function("!!window.release")
        expect(f("#mkPrice")).to_have_text(before)
        expect(f("#mkFigure")).to_have_attribute("data-symbol", "SH.600036")
        expect(f("#mkNotice")).to_be_hidden()
        expect(f(".swapping,.load-candles")).to_have_count(0)
        p.evaluate("release()")
        p.wait_for_function("pages.jobs.size===0")
        if not revised:
            expect(f("#mkPrice")).to_have_text(before)
            assert p.evaluate(
                "[...pages.pages.values()].every(v=>performance.now()-v.checked<300000)"
            )
    expect(f("#mkPrice")).to_have_text("777.77")
    assert p.evaluate("matchHeaders") == [True, True]
    assert p.evaluate("pages.rev==='revised'&&pages.pages.size===1")
    expect(f("#mkFigure")).to_have_attribute("data-symbol", "SH.600036")
    expect(f("#mkNotice")).to_be_hidden()


def test_preload_intent_and_quick_passes(site, browser_page):
    url, _ = site
    p = browser_page
    f = p.locator
    p.add_init_script(LATENCY)
    p.add_init_script("window.requestIdleCallback=()=>0")
    p.goto(url + "/#Markets/SH.600036")
    expect(f("#mkFigure")).to_have_attribute("data-frame", "1d")
    expect(f("#mkList .mkSymbol")).to_have_count(5)
    p.evaluate("""()=>{
      const items=[...document.querySelectorAll('#mkList a')];
      for(let i=0;i<10;i++)for(const el of items){
        el.dispatchEvent(new PointerEvent('pointerover',{pointerType:'mouse',bubbles:true}));
        el.dispatchEvent(new PointerEvent('pointerout',{pointerType:'mouse',bubbles:true}));
      }
    }""")
    p.wait_for_timeout(130)
    assert p.evaluate("requests.filter(r=>r.period).length") == 1
    f("#marketQuery").focus()
    p.keyboard.press("ArrowDown")
    p.wait_for_function(
        "requests.some(r=>r.low&&r.code===document.activeElement.dataset.code)"
    )
    # The first result follows turnover, so choose a different instrument.
    pressed = (
        "SH.600519"
        if p.evaluate("document.activeElement.dataset.code") == "SH.600000"
        else "SH.600000"
    )
    f(f'[data-code="{pressed}"]').dispatch_event(
        "pointerdown", {"pointerType": "touch", "button": 0}
    )
    assert p.evaluate("code=>calls(code,'1d').length", pressed) == 1
    assert p.evaluate("requests.filter(r=>r.low).length") == 2
    f('[data-code="SH.603409"]').dispatch_event(
        "pointerdown", {"pointerType": "mouse", "button": 0}
    )
    p.evaluate("measure('SH.603409')")
    assert p.evaluate("painted")["ok"]
    assert p.evaluate("calls('SH.603409','1d').length") == 1


def test_ten_fast_switches_with_late_responses(site, browser_page):
    url, _ = site
    p = browser_page
    f = p.locator
    track_plot(p)
    # Ten independent quotes from the same synthetic source. The simulated
    # upstream ignores AbortSignal and delivers the oldest replies last.
    p.add_init_script(r"""
      Object.defineProperty(navigator,'connection',{value:{saveData:true}});
      window.late=0;
      const get=fetch;
      const ticker=n=>({symbol:'SH.'+(602000+n),name:'Test '+n,price:10+n});
      window.fetch=async(input,opts)=>{
        const url=String(input);
        if(url.startsWith('/api/markets?')){
          const data=await (await get(input,opts)).json();
          const source=data.items.find(v=>v.symbol==='SH.600036');
          data.items=Array.from({length:10},(_,i)=>({...source,...ticker(i+1)}));
          return Response.json(data);
        }
        const match=url.match(/\/markets\/SH\.6020(\d\d)\//);
        if(!match)return get(input,opts);
        const n=+match[1],quote=ticker(n);
        if(url.endsWith('/related'))return Response.json({symbol:quote.symbol,items:[],asof:'2026-01-07'});
        late++;
        const real=url.replace(quote.symbol,'SH.600036');
        const data=await (await get(real,{...opts,signal:undefined})).json();
        Object.assign(data.quote,quote);
        for(const bar of data.bars)Object.assign(bar,{open:9+n,high:11+n,low:8+n,close:quote.price});
        await new Promise(r=>setTimeout(r,n===10&&data.interval==='1m'?12:800+(10-n)*35));
        late--;
        return Response.json(data);
      };
    """)
    p.goto(url + "/#Markets/SH.600036")
    expect(f("#mkFigure")).to_have_attribute("data-frame", "1d")
    expect(f(".mkSymbol")).to_have_count(10)
    assert p.evaluate("""async()=>{
      let i=0;
      for(const a of mkList.querySelectorAll('a')){
        a.click();i++;
        if(mkName.textContent!=='Test '+i||mkPrice.textContent!==(10+i).toFixed(2)||mkCanvas.children.length)return false;
        document.querySelector('[data-interval="'+(i%2?'15m':'1m')+'"]').click();
        await new Promise(r=>setTimeout(r,15));
      }
      return i===10;
    }""")
    expect(f("#mkFigure")).to_have_attribute("data-symbol", "SH.602010")
    expect(f("#mkFigure")).to_have_attribute("data-frame", "1m")
    assert p.evaluate("late>0")
    f("#mkFigure").press("ArrowRight")
    p.wait_for_function("late===0")
    expect(f("#mkName")).to_have_text("Test 10")
    expect(f("#mkPrice")).to_have_text("20.00")
    expect(f("#mkCross time")).to_contain_text("15:00")
    expect(f("#mkCross>div").nth(4).locator("strong")).to_have_text("20.00")
    assert p.evaluate("stats.price.data().at(-1).close===20&&stats.crosshairPrice===20")
    assert p.evaluate(
        "async()=>[...(await import('/web/market-data.js')).quotes.pages.values()].every(v=>['SH.600036','SH.602010'].includes(v.data.quote.symbol))"
    )
    assert p.url.endswith("#Markets/SH.602010")


def test_crosshair_side_bounds_fields_and_price_priority(site, browser_page):
    url, _ = site
    p = browser_page
    f = p.locator
    track_plot(p)
    p.goto(url + "/#Markets/SH.600036")
    fig = f("#mkFigure")
    card = f("#mkCross")
    expect(fig).to_have_attribute("data-frame", "1d")
    fig.press("ArrowRight")
    expect(card).to_be_visible()
    expect(card.locator("time")).to_have_text("2026-01-07 Wed")
    assert card.locator("div span").all_text_contents() == [
        "Open",
        "High",
        "Low",
        "Close",
        "Change",
        "Volume",
        "Turnover",
    ]
    colors = card.locator("div:not(.mkWhen) strong").evaluate_all(
        "rows=>rows.map(n=>n.className)"
    )
    assert colors[:5] == ["", "up", "down", "up", "up"]
    assert p.evaluate("""()=>{
        const {horzLine,vertLine}=stats.chart.options().crosshair;
        return stats.price.data().at(-1).close===stats.crosshairPrice
         &&horzLine.labelVisible&&horzLine.labelBackgroundColor===vertLine.labelBackgroundColor
         &&horzLine.labelBackgroundColor!==stats.price.options().priceLineColor
         &&!stats.price.options().lastValueVisible;
    }""")
    fig.press("Escape")
    expect(card).to_be_hidden()
    assert p.evaluate("stats.price.options().lastValueVisible")
    f('[data-interval="1m"]').click()
    expect(fig).to_have_attribute("data-frame", "1m")
    for width in [1440, 768]:
        p.set_viewport_size({"width": width, "height": 920})
        p.wait_for_timeout(260)
        origin = fig.bounding_box()
        size = p.evaluate("stats.chart.paneSize(0)")
        w, h = size["width"], size["height"]
        for x, y in ((16, 8), (w - 34, h - 6), (w * 0.5, h - 3), (w * 0.5, 5)):
            p.mouse.move(origin["x"] + x, origin["y"] + y)
            expect(card).to_be_visible()
            p.wait_for_timeout(165)
            rect = card.bounding_box()
            assert origin["y"] <= rect["y"] <= origin["y"] + h - rect["height"] + 1
            assert origin["x"] <= rect["x"] <= origin["x"] + w - rect["width"] + 1
            west = origin["x"] + x - rect["x"] - rect["width"]
            east = rect["x"] - origin["x"] - x
            assert max(west, east) > 10
            if x == 16:
                assert east > 10
            if x == w - 34:
                assert west > 10
            assert card.evaluate(
                "e=>[...e.children].every(r=>r.scrollWidth<=r.clientWidth+1)"
            )
            if width > 800:
                expect(card).to_have_css("font-size", "14px")
                assert rect["width"] == 200
            expect(card.locator("time")).to_have_text(
                re.compile(r"2026-01-\d\d \d\d:\d\d")
            )
        p.mouse.move(0, 0)
        expect(card).to_be_hidden()
        f("#themeToggle").click()
    f('[data-interval="intraday"]').click()
    expect(fig).to_have_attribute("data-frame", "intraday")
    fig.press("End")
    assert card.locator("div span").all_text_contents() == [
        "Price",
        "Average",
        "Volume",
    ]
    expect(card.locator(".mkWhen strong")).to_contain_text("%")
    expect(card.locator("time")).to_have_text("2026-01-07 15:00")
    rect = fig.bounding_box()
    p.mouse.move(rect["x"] + rect["width"] / 2, rect["y"] + 30)
    expect(card).to_be_visible()
    assert card.evaluate("e=>[...e.children].every(r=>r.scrollWidth<=r.clientWidth+1)")
    p.goto(url + "/#Markets/SH.510010")
    expect(fig).to_have_attribute("data-symbol", "SH.510010")
    fig.press("ArrowLeft")
    expect(card).to_be_visible()
    expect(card).not_to_contain_text("Turnover")


@pytest.mark.parametrize(
    "browser_page", [{"is_mobile": True, "has_touch": True}], indirect=True
)
def test_long_press_two_row_strip_and_restore(site, browser_page):
    url, _ = site
    p = browser_page
    f = p.locator
    p.set_viewport_size({"width": 360, "height": 850})
    p.goto(url + "/#Markets/SH.600036")
    fig = f("#mkFigure")
    strip = f("#mkMobile")
    expect(fig).to_have_attribute("data-frame", "1d")
    touch = p.context.new_cdp_session(p)
    for interval in ["1m", "5d"]:
        f(f'[data-interval="{interval}"]').click()
        expect(fig).to_have_attribute("data-frame", interval)
        box = fig.bounding_box()
        x, y = box["x"] + box["width"] * 0.5, box["y"] + 92

        def point(kind, location, y=y):
            touch.send(
                "Input.dispatchTouchEvent",
                {
                    "type": "touch" + kind,
                    "touchPoints": []
                    if location is None
                    else [{"x": location, "y": y, "id": 1}],
                },
            )

        point("Start", x)
        p.wait_for_timeout(120)
        expect(strip).to_be_hidden()
        expect(strip).to_be_visible()
        expect(f("#mkCross")).to_be_hidden()
        expect(f("#mkMA")).to_be_hidden()
        expect(strip.locator(":scope>div")).to_have_count(2)
        assert strip.evaluate(
            "e=>e.scrollHeight<=e.clientHeight&&e.scrollWidth<=e.clientWidth+1"
        )
        assert fig.bounding_box() == box
        old = strip.get_attribute("data-time")
        point("Move", x + 38)
        p.wait_for_function("t=>mkMobile.dataset.time!==t", arg=old)
        point("End", None)
        p.wait_for_timeout(1550)
        expect(strip).to_be_visible()
        expect(strip).to_be_hidden(timeout=1000)
        expect(f("#mkMA")).to_be_visible()
        assert fig.bounding_box() == box
    touch.detach()
