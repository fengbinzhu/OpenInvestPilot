"""Exercise the real, self-hosted chart bundle using small, isolated synthetic quotes."""

import re

import pytest
import test_browser_synthetic as ui
from test_browser_synthetic import expect

browser_page = ui.browser_page
workspace = ui.workspace
site = ui.site
pytestmark = pytest.mark.parametrize("site", ["charts"], indirect=True)


def track_plot(page):
    # Observe actual chart lifetimes without a production debug handle.
    page.add_init_script("""
      window.stats={removed:0};
      let library;
      Object.defineProperty(window,'LightweightCharts',{
        configurable:true,get:()=>library,set:official=>{
          library={...official,createSeriesMarkers(...args){
            const markers=official.createSeriesMarkers(...args);
            window.stats.markers=markers;
            return markers;
          },createChart(...args){
            const chart=official.createChart(...args);
            const remove=chart.remove.bind(chart);
            window.stats.chart=chart;
            const add=chart.addSeries.bind(chart),inspect=chart.setCrosshairPosition.bind(chart);
            chart.addSeries=(...params)=>{
              const s=add(...params);
              if(params[0]===official.CandlestickSeries&&!params[2])stats.price=s;
              return s;
            };
            chart.setCrosshairPosition=(value,...args)=>{
              stats.crosshairPrice=value;
              return inspect(value,...args);
            };
            chart.remove=()=>{window.stats.removed++;remove()};
            return chart;
          }};
        }
      });
      window.range=()=>stats.chart.timeScale().getVisibleLogicalRange();
      window.span=()=>range().to-range().from;
    """)


def drag_history(p, touch=False):
    """Drag through the oldest loaded bar. Hold the response while the pointer stays down."""
    figure = p.locator("#mkFigure")
    p.evaluate("""()=>{
      const get=window.fetch,scale=stats.chart.timeScale();
      window.visible=()=>scale.getVisibleRange();
      window.timeAtCenter=()=>scale.coordinateToTime(scale.width()/2);
      window.fetch=(url,options)=>{
        const result=get(url,options);
        if(!String(url).includes('before='))return result;
        return new Promise(resolve=>{window.releaseHistory=()=>resolve(result)});
      };
      scale.setVisibleLogicalRange({from:30,to:110});
    }""")
    p.wait_for_function("Math.abs(range().from-30)<1")
    earlier = p.evaluate("timeAtCenter()")
    box = figure.bounding_box()
    width = p.evaluate("stats.chart.timeScale().width()")
    y = box["y"] + 85
    cdp = p.context.new_cdp_session(p) if touch else None

    def pointer(action, frac):
        x = box["x"] + width * frac
        if cdp:
            cdp.send(
                "Input.dispatchTouchEvent",
                {
                    "type": action,
                    "touchPoints": []
                    if action == "touchEnd"
                    else [{"id": 1, "x": x, "y": y}],
                },
            )
        else:
            if action == "touchEnd":
                p.mouse.up()
                return
            p.mouse.move(x, y)
            if action == "touchStart":
                p.mouse.down()

    pointer("touchStart", 0.07)
    pointer("touchMove", 0.2)
    p.wait_for_function("t=>timeAtCenter()<t", arg=earlier)
    with p.expect_response(lambda r: "/bars?" in r.url and "before=" in r.url and r.ok):
        pointer("touchMove", 0.7)
    p.wait_for_function("!!window.releaseHistory")
    # The width can change by a few pixels as the price axis resizes.
    p.wait_for_function("range().from<5")
    expect(p.locator("#mkPast .oipSpinner")).to_be_visible()
    expect(p.locator("#mkNotice")).to_be_hidden()
    held = p.evaluate("visible()")
    anchor = p.evaluate("timeAtCenter()")
    assert anchor < earlier
    p.evaluate("releaseHistory()")
    p.wait_for_function("range().from>150")
    expect(p.locator("#mkPast")).to_be_hidden()
    assert p.evaluate("timeAtCenter()") == anchor
    assert p.evaluate("visible()") == held
    prefix = p.evaluate("range().from")
    pointer("touchMove", 0.75)
    p.wait_for_function("x=>range().from<x-1", arg=prefix)
    assert 2.5 < prefix - p.evaluate("range().from") < 5.5
    assert p.evaluate("timeAtCenter()") < anchor
    pointer("touchMove", 0.5)
    p.wait_for_function("t=>timeAtCenter()>t", arg=anchor)
    pointer("touchEnd", 0.5)
    figure.press("Home")
    p.wait_for_function("range().from<1")
    figure.press("PageDown")
    p.wait_for_function("range().from>10")
    figure.press("PageUp")
    p.wait_for_function("range().from<1")
    figure.press("End")
    p.wait_for_function("range().to>719")
    if cdp:
        cdp.detach()


def test_market_navigation_and_history(site, browser_page):
    url, _ = site
    p = browser_page
    track_plot(p)
    find = p.locator
    p.goto(url + "/#Explore")
    expect(find("#pilotRows .planname")).to_have_count(2)
    assert p.evaluate("!window.LightweightCharts")
    find("#nav button").nth(2).click()
    expect(find("#marketOverview")).to_be_visible()
    find("#moQuery").fill("600036")
    expect(find("#moOption0")).to_be_visible()
    find("#moQuery").press("Enter")
    expect(find("#mkName")).to_have_text("招商银行")
    expect(find("#mkNotice")).to_be_hidden()
    expect(find("#mkHighest")).to_be_visible()
    expect(find("#mkLowest")).to_be_visible()
    expect(find("#mkIntervals button")).to_have_count(9)
    expect(find(".mkBottom a")).to_have_attribute(
        "href", "https://www.tradingview.com/"
    )
    expect(find("#mkMACD")).to_have_attribute("aria-pressed", "true")
    expect(find("#mkMA")).to_contain_text("MA30")
    expect(find("#mkList .mkSymbol")).to_have_count(5)
    # A longer result page must stay inside the chart height.
    assert p.evaluate("""()=>{
        const list=document.querySelector('#mkList'),board=document.querySelector('#mkBoard');
        const count=list.children.length,original=board.clientHeight;
        for(let i=count;i<40;i++)list.append(list.firstElementChild.cloneNode(true));
        const fits=board.clientHeight===original&&list.scrollHeight>list.clientHeight;
        while(list.children.length>count)list.lastElementChild.remove();
        return fits;
    }""")
    assert p.evaluate("LightweightCharts.version()") == "5.4.0"
    find(".mkAsOf").focus()
    expect(find("#hint")).to_be_visible()
    p.keyboard.press("Escape")
    find("#mkFigure").press("ArrowLeft")
    expect(find("#mkCross")).to_contain_text("2026-01-06")
    assert p.evaluate("stats.chart.options().crosshair.horzLine.labelVisible")
    assert p.evaluate("stats.chart.options().crosshair.vertLine.labelVisible")
    find("#mkFigure").press("End")
    expect(find("#mkCross")).to_be_hidden()
    # Resolve outdated requests last, even if the browser was instructed to abort.
    p.evaluate("""()=>{
      const get=window.fetch;
      window.pending=[];
      window.fetch=(url,opts)=>{
        if(String(url).includes('interval=5m')){
          const stale=get(url,{...opts,signal:undefined});
          return new Promise(resolve=>pending.push(()=>resolve(stale)));
        }
        return get(url,opts);
      };
    }""")
    find('[data-interval="5m"]').click()
    find('[data-code="SH.603409"]').click()
    find('[data-interval="1h"]').click()
    expect(find("#mkName")).to_have_text("汇通控股")
    expect(find("#mkNotice")).to_be_hidden()
    assert p.evaluate("pending.reverse().map(f=>f()).length") == 2
    p.wait_for_function("range()!==null")
    expect(find("#mkName")).to_have_text("汇通控股")
    expect(find('[data-interval="1h"]')).to_have_attribute("aria-pressed", "true")
    p.reload()
    expect(find("#mkName")).to_have_text("汇通控股")
    expect(find('[data-interval="1d"]')).to_have_attribute("aria-pressed", "true")
    find("#marketQuery").fill("银行")
    expect(find("#mkList .mkSymbol")).to_have_count(3)
    find("#marketQuery").fill("600036")
    expect(find("#mkList .mkSymbol")).to_have_count(1)
    find("#marketQuery").press("Enter")
    expect(find("#mkName")).to_have_text("招商银行")
    find('[data-interval="1m"]').click()
    expect(find("#mkNotice")).to_be_hidden()
    box = find("#mkFigure").bounding_box()
    p.mouse.move(box["x"] + 320, box["y"] + 100)
    expect(find("#mkCross")).to_contain_text(re.compile(r"2026-01-07 \d\d:\d\d"))
    before = p.evaluate("span()")
    p.mouse.wheel(0, -400)
    p.wait_for_function("before=>span()<before", arg=before)
    expect(find("#mkFigure")).to_have_attribute("aria-label", re.compile("Drag right"))
    drag_history(p)
    p.mouse.move(1, 1)
    find("#mkLatest").click()
    p.wait_for_function("range().to>719")
    find("#mkFull").click()
    expect(find("#mkBoard")).to_have_class(re.compile("mkFull"))
    find("#mkFull").click()
    expect(find("#mkBoard")).not_to_have_class(re.compile("mkFull"))
    p.select_option("#language", "en")
    find("#themeToggle").click()
    p.wait_for_function("""()=>stats.chart.options().layout.background.color===
        getComputedStyle(document.documentElement).getPropertyValue('--paper').trim()""")
    expect(find("#mkVolumes")).to_contain_text("shares")
    count = p.evaluate("stats.removed")
    find("#nav button").first.click()
    expect(find("#mkCanvas")).to_have_count(0)
    assert p.evaluate("stats.removed") == count + 1


@pytest.mark.parametrize(
    "browser_page", [{"is_mobile": True, "has_touch": True}], indirect=True
)
def test_mobile_market_search_and_pinch(site, browser_page):
    url, _ = site
    p = browser_page
    track_plot(p)
    p.set_viewport_size({"width": 360, "height": 800})
    p.add_init_script("localStorage.setItem('oip-language','zh-CN')")
    p.goto(url + "/#Markets/SH.600036")
    find = p.locator
    expect(find("#mkMACD")).to_have_attribute("aria-pressed", "false")
    expect(find("#mkHighest")).to_be_visible()
    expect(find("#mkFinder")).to_be_hidden()
    expect(find("#mkName")).to_have_text("招商银行")
    p.evaluate("document.fonts.ready")
    assert p.evaluate("""document.fonts.check('600 19px "OIP Han Serif"','招商银行')""")
    assert p.evaluate("document.documentElement.scrollWidth<=innerWidth")
    assert p.evaluate(
        "document.querySelector('#mkVolumes').clientWidth<document.querySelector('#mkFigure').clientWidth"
    )
    for lang in ("en", "zh-CN"):
        p.select_option("#language", lang)
        expect(find("#nav button")).to_have_count(6)
        assert p.evaluate("""[...document.querySelectorAll('#nav button')].every(
            b=>b.scrollWidth<=b.clientWidth&&b.getBoundingClientRect().right<=360)""")
        expect(find("#mkHighest")).to_be_visible()
    find("#mkSearch").tap()
    expect(find("#marketQuery")).to_be_focused()
    find("#marketQuery").fill("证券基金")
    expect(find('[data-venue="AShareETF"]')).to_have_attribute("aria-pressed", "true")
    expect(find("#marketQuery")).to_have_value("证券基金")
    find('[data-code="SH.510010"]').tap()
    expect(find("#mkFinder")).to_be_hidden()
    expect(find("#mkName")).to_have_text("证券基金")
    expect(find("#mkVolumes")).to_contain_text("成交量")
    expect(find("#mkVolumes")).not_to_contain_text("换手率")
    find("#mkMACD").tap()
    expect(find("#mkOsc")).to_be_visible()
    find('[data-interval="1m"]').tap()
    expect(find("#mkNotice")).to_be_hidden()
    box = find("#mkFigure").bounding_box()
    expect(find("#mkFigure")).to_have_attribute("aria-label", re.compile("向右拖动"))
    drag_history(p, True)
    initial = p.evaluate("span()")
    cdp = p.context.new_cdp_session(p)
    y = box["y"] + 80
    for r in (25, 33, 39, 46, 53, 60):
        cdp.send(
            "Input.dispatchTouchEvent",
            {
                "type": "touchStart" if r == 25 else "touchMove",
                "touchPoints": [
                    {"x": 150 + d * r, "y": y, "id": i} for i, d in enumerate((-1, 1))
                ],
            },
        )
    cdp.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})
    p.wait_for_function("initial=>span()<initial", arg=initial)
    assert p.evaluate("visualViewport.scale") == 1
    find("#mkSearch").tap()
    p.keyboard.press("Escape")
    expect(find("#mkFinder")).to_be_hidden()


def test_market_link_returns_to_selected_detail_row(site, browser_page):
    url, _ = site
    p = browser_page
    p.goto(url + "/#A-Shares/rotation")
    picker = p.locator("#dayPicker")
    expect(picker).to_be_visible()
    visited = None
    for step in range(1, 7):
        p.evaluate("k=>selectDay(activeRun.curve.length-1-k)", step)
        if p.locator("#dayInfo a[data-instrument]").count():
            visited = picker.input_value()
            break
    assert visited
    anchor = p.locator("#dayInfo a[data-instrument]").first
    code = anchor.get_attribute("data-instrument")
    assert anchor.get_attribute("href") == "#Markets/" + code
    p.evaluate("document.fonts.ready")
    anchor.evaluate("a=>a.scrollIntoView({block:'center',behavior:'instant'})")
    # Playwright can scroll the nested table a second time as it clicks.
    # Record the actual location the visitor saw at pointer down.
    anchor.evaluate("""a=>a.addEventListener('pointerdown',()=>{
      window.clickedTop=a.getBoundingClientRect().top;
    },{once:true})""")
    anchor.click()
    expect(p).to_have_url(url + "/#Markets/" + code)
    expect(p.locator("#mkIntervals")).to_be_visible()
    y = p.evaluate("window.clickedTop")
    assert 0 < y < p.viewport_size["height"]
    p.go_back()
    expect(picker).to_have_value(visited)
    expect(anchor).to_be_focused()
    assert abs(anchor.bounding_box()["y"] - y) < 5


def test_market_search_switches_only_for_the_latest_term(site, browser_page):
    url, _ = site
    p = browser_page
    p.add_init_script("localStorage.setItem('oip-language','zh-CN')")
    p.goto(url + "/#Markets/SH.600036")
    find = p.locator
    query = find("#marketQuery")
    venue = find("[data-venue][aria-pressed=true]")
    expect(find(".mkSymbol")).to_have_count(5)
    query.fill("基金")
    expect(venue).to_have_attribute("data-venue", "AShareETF")
    expect(query).to_have_value("基金")
    expect(find(".mkSymbol")).to_have_count(2)
    query.fill("不存在的证券")
    expect(find("#mkList")).to_have_text("没有匹配结果")
    expect(venue).to_have_attribute("data-venue", "AShareETF")
    query.fill("茅台")
    expect(venue).to_have_attribute("data-venue", "AShare")
    expect(query).to_have_value("茅台")
    expect(find(".mkSymbol b")).to_have_text("贵州茅台")
    p.evaluate("""()=>{
      const original = window.fetch;
      window.fetch=async (url,opts)=>{
        if(new URL(url,location.href).searchParams.get('q')!=='510010')return original(url,opts);
        const response=await original(url,{...opts,signal:undefined});
        await new Promise(resolve=>window.resumeSearch=resolve);
        return response;
      }
    }""")
    query.fill("510010")
    p.wait_for_function("!!window.resumeSearch")
    query.fill("600036")
    expect(find(".mkSymbol b")).to_have_text("招商银行")
    p.evaluate(
        "async ()=>{resumeSearch();await new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)))}"
    )
    expect(venue).to_have_attribute("data-venue", "AShare")
    expect(find(".mkSymbol b")).to_have_text("招商银行")
    expect(query).to_have_value("600036")


@pytest.mark.parametrize(
    "browser_page", [{}, {"is_mobile": True, "has_touch": True}], indirect=True
)
def test_fixed_market_strip_and_sector(site, browser_page):
    url, _ = site
    p = browser_page
    mobile = p.evaluate("navigator.maxTouchPoints > 0")
    p.set_viewport_size({"width": 360 if mobile else 1366, "height": 865})
    p.add_init_script("localStorage.setItem('oip-language','zh-CN')")
    p.goto(url + "/#Markets/SH.600036")
    f = p.locator
    expect(f("#mkStats .mkDatum")).to_have_count(6)
    expect(f("[data-field=pe_ttm] b")).to_have_text("68.44")
    expect(f("[data-field=market_cap] b")).to_have_text("149.03 亿")
    assert f("#mkStats").evaluate(
        "el=>new Set([...el.children].map(c=>c.offsetTop)).size"
    ) == (2 if mobile else 1)
    f("#mkMore").click()
    expect(f("#mkExtra .mkDatum")).to_have_count(5)
    before = f(".mkOverview").inner_text()
    f("#mkFigure").press("ArrowLeft")
    assert before == f(".mkOverview").inner_text()
    f("[data-sector]").focus()
    expect(f("#hint")).to_have_text("按成分股平均计算")
    f("[data-sector]").click()
    expect(f("#mkFinder")).to_be_visible()
    expect(f("#mkSector")).to_contain_text("汽车零部件")
    expect(f(".mkSymbol")).to_have_count(4)
    f("#mkSector").click()
    expect(f(".mkSymbol")).to_have_count(5)
    f('[data-code="SH.603409"]').click()
    expect(f("#mkName")).to_have_text("汇通控股")
    expect(f("[data-field=pe_ttm] b")).to_have_text("—")
    if mobile:
        f("[data-field=pe_ttm]").tap()
    else:
        f("[data-field=pe_ttm]").focus()
    expect(f("#hint")).to_have_text("公司近一年亏损或暂无数据")
    if mobile:
        f("#mkSearch").tap()
    f("#marketQuery").fill("510010")
    f('[data-code="SH.510010"]').click()
    expect(f("#mkName")).to_have_text("证券基金")
    expect(f("#mkContext")).to_have_text("跟踪 沪深300")
    expect(f("[data-field=premium] b")).to_have_text("+0.06%")
    expect(f("#mkExtra")).to_be_hidden()
    f("#mkMore").click()
    expect(f("#mkExtra .mkDatum")).to_have_count(3)
    expect(f("[data-field=nav] b")).to_have_text("4.0647")
    expect(f("[data-field=turnover] b")).to_have_text("—")
    assert p.evaluate("document.documentElement.scrollWidth<=innerWidth")


@pytest.mark.parametrize(
    "browser_page", [{}, {"is_mobile": True, "has_touch": True}], indirect=True
)
def test_quote_arrival_preserves_focused_metric(site, browser_page):
    """Hold a response until focus (or a tap) has opened the placeholder's hint."""
    url, _ = site
    p = browser_page
    mobile = p.evaluate("navigator.maxTouchPoints > 0")
    p.set_viewport_size({"width": 390 if mobile else 1440, "height": 870})
    p.add_init_script("""
      localStorage.setItem('oip-language','zh-CN');
      const network=window.fetch;
      window.fetch=async (input,opts)=>{
        const response=await network(input,opts);
        if(new URL(input,location.href).pathname==='/api/markets/SH.603409/bars')
          await new Promise(resolve=>window.releaseQuote=resolve);
        return response;
      };
    """)
    p.goto(url + "/#Markets/SH.600036")
    f = p.locator
    pe = f('[data-field="pe_ttm"]')
    expect(pe.locator("b")).to_have_text("68.44")
    pe.evaluate("""el=>{
        window.keptMetric=el;
        window.keptFields=[...document.querySelectorAll('.mkDatum')];
    }""")
    if mobile:
        f("#mkSearch").tap()
    f('[data-code="SH.603409"]').click()
    p.wait_for_function("!!window.releaseQuote")
    expect(pe.locator("b")).to_have_text("—")
    if mobile:
        pe.tap()
    else:
        pe.focus()
    expect(pe).to_be_focused()
    expect(f("#hint")).to_be_visible()
    p.evaluate("""()=>{
        window.keptTip=document.getElementById('hint');
        window.releaseQuote();
    }""")
    expect(f("#mkFigure")).to_have_attribute("data-symbol", "SH.603409")
    expect(pe).to_be_focused()
    expect(f("#hint")).to_have_text("公司近一年亏损或暂无数据")
    assert pe.evaluate("""el=>el===keptMetric && keptTip===document.getElementById('hint')
        && keptTip.textContent===el.getAttribute('aria-description')
        && el.dataset.tip===keptTip.textContent && keptFields.every(n=>n.isConnected)""")
    expect(f("#hint")).to_be_visible()


def test_focused_industry_hint_survives_scroll_and_quote_refresh(site, browser_page):
    url, _ = site
    p = browser_page
    p.set_viewport_size({"width": 1366, "height": 865})
    p.add_init_script("localStorage.setItem('oip-language','zh-CN')")
    p.goto(url + "/#Markets/SH.600036")
    sector = p.locator("[data-sector]")
    chart = p.locator("#mkFigure")
    expect(chart).to_have_attribute("data-frame", "1d")
    p.locator("#mkMore").click()
    chart.press("ArrowLeft")
    # Browser scroll events from focusing the plot can land after focus
    # has already moved to the sector. Dispatch in that order, in one task.
    assert sector.evaluate("""el=>{
        el.focus();
        window.industryNode=el;
        window.industryTip=document.getElementById('hint');
        window.scrollBy({top:6,behavior:'instant'});
        document.dispatchEvent(new Event('scroll'));
        document.getElementById('mkList').dispatchEvent(new Event('scroll'));
        return el.matches(':focus-visible') && industryTip?.isConnected
            && industryTip.textContent===el.dataset.tip;
    }""")
    # Refresh the quote with no pointer or focus change.
    p.locator('[data-interval="1w"]').evaluate("el=>el.click()")
    expect(chart).to_have_attribute("data-frame", "1w")
    expect(sector).to_be_focused()
    expect(p.locator("#hint")).to_have_text("按成分股平均计算")
    assert sector.evaluate("""el=>el===industryNode && industryTip.isConnected
        && industryTip.textContent===el.getAttribute('aria-description')""")
    p.keyboard.press("Escape")
    expect(p.locator("#hint")).to_have_count(0)
    expect(sector).to_be_focused()


def test_market_intraday_and_five_day_modes(site, browser_page):
    url, _ = site
    p = browser_page
    f = p.locator
    seen = []
    p.on("request", lambda r: seen.append(r.url) if "before=" in r.url else None)
    p.goto(url + "/#Markets/SH.600036")
    expect(f("#mkFigure")).to_have_attribute("data-frame", "1d")
    for interval in ("intraday", "5d"):
        f(f'[data-interval="{interval}"]').click()
        expect(f("#mkFigure")).to_have_attribute("data-frame", interval)
        expect(f("#mkMACD")).to_be_hidden()
        expect(f("#mkMA")).not_to_contain_text("MA5")
        expect(f("#mkMA")).to_contain_text("Avg")
        expect(f(".mkLinePlot")).to_be_visible()
        f("#mkFigure").press("Home")
        expect(f("#mkCross")).to_contain_text(
            ("2026-01-07" if interval == "intraday" else "2026-01-05") + " 09:31"
        )
        f("#mkFigure").press("End")
        expect(f("#mkCross")).to_contain_text("2026-01-07 15:00")
        f("#mkFigure").press("ArrowLeft")
        expect(f("#mkCross")).to_contain_text("14:59")
        box = f("#mkCanvas").bounding_box()
        x, y = box["x"] + 110, box["y"] + 120
        p.mouse.move(x, y)
        p.mouse.down()
        p.mouse.move(x + 210, y, steps=5)
        p.mouse.up()
        assert not seen
        p.locator("#themeToggle").click()
        assert f(".mkLinePlot").evaluate(
            "canvas=>canvas.width>=canvas.clientWidth&&canvas.height>200"
        )
    p.set_viewport_size({"width": 360, "height": 800})
    for interval in ["1M", "intraday", "1d"]:
        f(f'[data-interval="{interval}"]').click()
        expect(f("#mkFigure")).to_have_attribute("data-frame", interval)
        assert f("#mkIntervals").evaluate("""el=>{
            const a=el.getBoundingClientRect(),b=el.querySelector('.on').getBoundingClientRect();
            return b.left>=a.left-1&&b.right<=a.right+1&&a.right<=innerWidth
        }""")
    expect(f(".mkLinePlot")).to_have_count(0)
    expect(f("#mkMACD")).to_be_visible()


def test_public_positions_and_daily_fill_markers(site, browser_page):
    url, _ = site
    p = browser_page
    track_plot(p)
    f = p.locator

    def handler(route):
        code = route.request.url.split("/")[-2]
        items = [
            {
                "id": "rotation" if i == 0 else "item-" + str(i),
                "name": "组合" + str(i),
                "name_en": "Series " + str(i),
                "weight": (6 - i) * 0.01,
                "last": ["2026-01-07", "S"],
                "marks": [["2026-01-04", "B"], ["2026-01-05", "B"], ["2026-01-07", "S"]]
                if not i
                else [["2026-01-07", "B"]],
            }
            for i in range(7)
        ]
        route.fulfill(
            json={
                "items": items if code == "SH.600036" else [],
                "asof": "2026-01-07",
                "symbol": code,
            }
        )

    p.route("**/api/markets/*/related", handler)
    p.add_init_script("""const nativeFetch=window.fetch;
    window.fetch=(url,opts)=>{
      if(String(url).endsWith('/SH.600036/related')&&!window.releaseRelated){
        return new Promise(r=>window.releaseRelated=()=>r(nativeFetch(url,opts)));
      }
      return nativeFetch(url,opts);
    }""")
    p.goto(url + "/#Markets/SH.600036")
    expect(f("#mkHighest")).to_be_visible()
    expect(f("#mkRelated")).to_be_hidden()
    p.evaluate("releaseRelated()")
    expect(f(".mkRelation a")).to_have_count(5)
    expect(f(".mkRelation a").first).to_have_text("Series 0")
    expect(f(".mkRelation:has(a)").first).to_contain_text("6.00%")
    assert not p.evaluate("!!stats.markers")
    f("#mkExpand").click()
    expect(f(".mkRelation a")).to_have_count(7)
    f('[data-interval="1w"]').click()
    expect(f("#mkFigure")).to_have_attribute("data-frame", "1w")
    f('[data-trades="0"]').click()
    expect(f("#mkFigure")).to_have_attribute("data-frame", "1d")
    check = """()=>stats.markers.markers().map(m=>[new Date(m.time*1000).toISOString().slice(0,10),m.text,m.position])"""
    assert p.evaluate(check) == [
        ["2026-01-05", "B", "belowBar"],
        ["2026-01-07", "S", "aboveBar"],
    ]
    f('[data-trades="1"]').click()
    expect(f("[data-trades][aria-pressed=true]")).to_have_count(1)
    assert p.evaluate(check) == [["2026-01-07", "B", "belowBar"]]
    f('[data-trades="1"]').click()
    assert p.evaluate(check) == []
    f('[data-interval="5d"]').click()
    expect(f("#mkFigure")).to_have_attribute("data-frame", "5d")
    f(".mkRelation a").first.click()
    expect(f("#dayPicker")).to_be_visible()
    p.go_back()
    expect(f("#mkFigure")).to_have_attribute("data-frame", "5d")
    expect(f("#mkName")).to_have_text("招商银行")
    f('[data-code="SH.603409"]').click()
    expect(f("#mkName")).to_have_text("汇通控股")
    expect(f("#mkRelated")).to_be_hidden()
    p.route("**/api/markets/SH.600519/related", lambda r: r.fulfill(status=503))
    f('[data-code="SH.600519"]').click()
    expect(f("#mkRetryRelated")).to_be_visible()
    expect(f("#mkFigure")).to_have_attribute("data-symbol", "SH.600519")
    expect(f("#mkNotice")).to_be_hidden()


def test_overview_tabs_group_keyboard_and_history(site, browser_page):
    url, _ = site
    p = browser_page
    observed = []
    p.on(
        "request",
        lambda r: observed.append(r.url) if "/api/markets/overview" in r.url else None,
    )
    p.goto(url + "/#Markets")
    f = p.locator
    expect(f(".moTable tbody tr").first).to_be_visible()
    expect(f(".moBin")).to_have_count(11)
    assert not f("#mkFigure").count()
    start = len(observed)
    f('.mo [data-key="volume_ratio"]').click()
    expect(f('.mo [data-key="volume_ratio"]')).to_have_attribute("aria-pressed", "true")
    assert len(observed) == start
    assert "较昨日" not in f(".moAmount").inner_text()
    assert "vs previous session" in f(".moAmount").inner_text()
    f(".moTile").first.focus()
    f(".moTile").first.press("Enter")
    expect(f("#mkSector")).to_be_visible()
    expect(f("#mkFigure")).to_have_attribute("data-frame", "1d")
    f("#mkOverview").click()
    expect(f('.mo [data-key="volume_ratio"]')).to_have_attribute("aria-pressed", "true")
    p.go_forward()
    expect(f("#mkSector")).to_be_visible()
    p.go_back()
    f('.mo [data-key="AShareETF"]').click()
    expect(f(".moBin")).to_have_count(9)
    p.set_viewport_size({"width": 1280, "height": 500})
    old_y = f(".moTable .moLink").first.evaluate(
        """el=>{el.scrollIntoView({block:'center',behavior:'instant'}); return scrollY}"""
    )
    assert old_y > 0
    f(".moTable .moLink").first.click()
    expect(f("#mkFigure")).to_have_attribute("data-frame", "1d")
    p.go_back()
    expect(f(".moBin")).to_have_count(9)
    assert abs(p.evaluate("scrollY") - old_y) <= 1
    f("#moQuery").fill("600036")
    expect(f("#moOptions [role=option]").first).to_be_visible()
    f("#moQuery").press("ArrowDown")
    f("#moQuery").press("Enter")
    expect(p).to_have_url(url + "/#Markets/SH.600036")
    expect(f("#mkFigure")).to_have_attribute("data-symbol", "SH.600036")
    p.evaluate("go('Markets')")
    expect(p).to_have_url(url + "/#Markets")
    expect(f("#marketOverview")).to_be_visible()


@pytest.mark.parametrize(
    "browser_page", [{"is_mobile": True, "has_touch": True}], indirect=True
)
def test_overview_mobile_touch_and_missing_projection(site, browser_page):
    url, _ = site
    p = browser_page
    p.set_viewport_size({"width": 360, "height": 810})
    p.goto(url + "/#Markets")
    f = p.locator
    assert "vs prior" in f(".moAmount").inner_text()
    f(".moTile").first.tap()
    expect(f(".moTouch")).to_be_visible()
    f(".moTouch button").tap()
    expect(f(".marketShell.choosing")).to_be_visible()
    expect(f("#mkSector")).to_be_visible()
    expect(f("#marketQuery")).not_to_be_focused()
    f("#mkCloseFinder").click()
    f("#mkSearch").tap()
    expect(f("#marketQuery")).to_be_focused()
    f("#mkCloseFinder").click()
    p.route(
        "**/api/markets/overview?*", lambda route: route.fulfill(status=503, body="{}")
    )
    f("#mkMobileOverview").tap()
    expect(f(".moNotice button")).to_be_visible()
    f("#moQuery").fill("600036")
    f("#moOptions a").first.click()
    expect(f("#mkFigure")).to_have_attribute("data-symbol", "SH.600036")
    assert p.evaluate("document.documentElement.scrollWidth<=innerWidth")


@pytest.mark.parametrize("browser_page", [{}, {"has_touch": True}], indirect=True)
def test_long_daily_history_is_gesture_driven(site, browser_page):
    p = browser_page
    track_plot(p)
    touch = p.evaluate("navigator.maxTouchPoints>0")
    if touch:
        p.set_viewport_size({"width": 390, "height": 860})
    p.add_init_script("localStorage.setItem('oip-language','en')")
    loads = []
    p.on("request", lambda r: loads.append(r.url) if "before=" in r.url else None)
    p.goto(site[0] + "/#Markets/SH.600036")
    figure = p.locator("#mkFigure")
    expect(figure).to_have_attribute("data-frame", "1d")
    expect(figure).to_have_attribute("aria-label", re.compile("Drag right"))
    p.evaluate("""async()=>{
      await document.fonts.ready;
      window.center=()=>{const s=stats.chart.timeScale();return s.coordinateToTime(s.width()/2)};
      document.addEventListener('pointermove',e=>{window.lastDailyX=e.clientX});
      const get=window.fetch;
      window.fetch=(url,options)=>{
        const result=get(url,options);
        return String(url).includes('before=') ?
          new Promise(resolve=>{window.releaseDaily=()=>resolve(result)}):result;
      }
    }""")
    assert not loads and p.evaluate("stats.price.data().length") == 3
    box = figure.bounding_box()
    width = p.evaluate("stats.chart.timeScale().width()")
    y = box["y"] + 87
    cdp = p.context.new_cdp_session(p) if touch else None

    def point(kind, fraction):
        x = box["x"] + width * fraction
        if cdp:
            cdp.send(
                "Input.dispatchTouchEvent",
                {
                    "type": kind,
                    "touchPoints": []
                    if kind == "touchEnd"
                    else [{"id": 1, "x": x, "y": y}],
                },
            )
        elif kind == "touchEnd":
            p.mouse.up()
        else:
            p.mouse.move(x, y)
            if kind == "touchStart":
                p.mouse.down()

    point("touchStart", 0.12)
    point("touchMove", 0.39)
    point("touchMove", 0.74)
    # CDP may acknowledge touchMove while its pointer event is still queued.
    # Compare the same stationary point on both sides of the prepend.
    p.wait_for_function(
        "x=>window.releaseDaily && Math.abs(window.lastDailyX-x)<1",
        arg=box["x"] + width * 0.74,
    )
    expect(p.locator("#mkPast")).to_be_visible()
    center = p.evaluate("center()")
    p.evaluate("releaseDaily()")
    p.wait_for_function("stats.price.data().length>60")
    expect(p.locator("#mkPast")).to_be_hidden()
    assert p.evaluate("center()") == center
    point("touchEnd", 0.74)
    p.locator("#mkFigure").press("Home")
    p.wait_for_function("range().from<1")
    for _ in range(2):
        point("touchStart", 0.2)
        point("touchMove", 0.7)
        point("touchEnd", 0.7)
    p.evaluate(
        "new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(()=>r(true))))"
    )
    assert len(loads) == 1 and "before=2026-01-05" in loads[0]
    assert p.evaluate("center()") < center


@pytest.mark.parametrize("browser_page", [{}, {"has_touch": True}], indirect=True)
def test_candles_follow_pointer_and_restore_period_range(site, browser_page):
    """Provide a long first page even for the three-day synthetic instrument."""
    p = browser_page
    track_plot(p)
    touch = p.evaluate("navigator.maxTouchPoints>0")
    if touch:
        p.set_viewport_size({"width": 390, "height": 860})
    p.add_init_script("""(()=>{
      localStorage.setItem('oip-language',navigator.maxTouchPoints?'zh-CN':'en');
      Object.defineProperty(navigator,'connection',{value:{saveData:true},configurable:true});
      const direct=window.fetch;
      window.firstPages=[];
      window.fetch=async(url,opts)=>{
        const r=await direct(url,opts),u=new URL(url,location.href);
        if(!u.pathname.endsWith('/SH.600036/bars'))return r;
        firstPages.push(u.search);
        const data=await r.json(),n=Number(u.searchParams.get('limit')),source=data.bars.at(-1);
        const frame=data.interval,minutes={'1m':1,'5m':5,'15m':15,'1h':60};
        data.bars=Array.from({length:n},(_,i)=>{
          const d=new Date('2026-01-07T15:00Z'),j=n-i-1;
          if(frame==='1M')d.setUTCMonth(d.getUTCMonth()-j);
          else if(minutes[frame])d.setUTCMinutes(-minutes[frame]*j);
          else d.setUTCDate(d.getUTCDate()-j*(frame==='1w'?7:1));
          return {...source,time:d.toISOString().slice(0,minutes[frame]?16:10)};
        });
        data.before=null;
        return Response.json(data);
      };
      window.windowDates=()=>stats.chart.timeScale().getVisibleRange();
    })()""")
    p.goto(site[0] + "/#Markets/SH.600036")
    figure = p.locator("#mkFigure")
    cdp = p.context.new_cdp_session(p) if touch else None

    def drag(start, end):
        box = figure.bounding_box()
        w = p.evaluate("stats.chart.timeScale().width()")
        y = box["y"] + 83
        for index, fraction in enumerate((start, (start + end) / 2, end, end)):
            x = box["x"] + w * fraction
            if cdp:
                cdp.send(
                    "Input.dispatchTouchEvent",
                    {
                        "type": ("touchStart", "touchMove", "touchMove", "touchEnd")[
                            index
                        ],
                        "touchPoints": []
                        if index == 3
                        else [{"id": 1, "x": x, "y": y}],
                    },
                )
            else:
                p.mouse.move(x, y)
                if index == 0:
                    p.mouse.down()
                elif index == 3:
                    p.mouse.up()

    for index, frame in enumerate(["1d", "1m", "5m", "15m", "1h", "1w", "1M"], 1):
        if index > 1:
            p.locator(f'[data-interval="{frame}"]').evaluate("el=>el.click()")
        expect(figure).to_have_attribute("data-frame", frame)
        expect(figure).to_have_attribute(
            "aria-label", re.compile("向右拖动" if touch else "Drag right")
        )
        p.wait_for_function(
            "stats.price && range() && range().to>stats.price.data().length-1"
        )
        latest = p.evaluate("windowDates()")
        size = p.evaluate("stats.price.data().length")
        assert size == {"1w": 128, "1M": 80}.get(frame, 480)
        assert p.evaluate("firstPages.length") == index
        if frame in ("1w", "1M"):
            span = p.evaluate("span()") - 1.4
            goal = 104 if frame == "1w" else 60
            if touch:
                assert 18 <= span < goal
            else:
                assert abs(span - goal) < 1
        drag(0.15, 0.72)
        p.wait_for_function("t=>windowDates().to<t", arg=latest["to"])
        earlier = p.evaluate("windowDates()")
        assert earlier["from"] < latest["from"]
        drag(0.72, 0.52)
        p.wait_for_function("t=>windowDates().to>t", arg=earlier["to"])
        p.locator("#mkLatest").click()
        p.wait_for_function(
            "r=>windowDates().from===r.from&&windowDates().to===r.to", arg=latest
        )
