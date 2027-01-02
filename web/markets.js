// Loaded only for the Markets route or when a visitor points to its navigation item.
import {makePlot} from './candles.js';
import {price,change,formatVolume,showNumbers,relatedList} from './market-info.js';
import {makeLine,lineView} from './market-line.js';
import {quotes,prefetch,barsPath} from './market-data.js';

const narrow=matchMedia('(max-width:760px)');
const labels=()=>({intraday:tr('Intraday','分时'),'5d':tr('5D','五日'),'1m':tr('1m','1分'),'5m':tr('5m','5分'),'15m':tr('15m','15分'),'1h':tr('1h','1小时'),
  '1d':tr('1D','日K'),'1w':tr('1W','周K'),'1M':tr('1M','月K')});
const compactCode=code=>code.slice(3);
const isFund=code=>/^(SH\.5|SZ\.(15|16|18))/.test(code);
const sign=value=>value>0?'up':value<0?'down':'';
const control=(id,icon,title)=>`<button type="button" class="ib" id="${id}" aria-label="${esc(title)}" data-tip="${esc(title)}">${ic(icon)}</button>`;
const columns=()=>`<div class="mkFinderHead">
  ${control('mkOverview','back',tr('Market overview','返回行情总览'))}
  <input type="search" id="marketQuery"  autocomplete="off" spellcheck="false" maxlength="60" placeholder="${tr('Name or ticker','名称或代码')}" aria-label="${tr('Search markets','搜索行情')}">
  ${control("mkCloseFinder","close",tr("Close","关闭"))}</div>
  <div class="presets row mkVenues" role="group" aria-label="${tr('Market','市场')}">${['AShare','AShareETF'].map(key=>`<button class="sb" data-venue="${key}">${marketLabel(key)}</button>`).join('')}</div>
  <button type="button" class="sb" id="mkSector" hidden></button>
  <div id="mkList" aria-live="polite"></div>
  <div class="mkPages">${control('mkPrev','back',tr('Previous page','上一页'))}<span id="mkPage"></span>${control('mkNext','arrow',tr('Next page','下一页'))}</div>`;

// Fixed, neutral outlines hint at the two plots without imitating prices.
function chartPlaceholder(){
  const steps=[78,69,71,55,68,56,43,40,52,66,60,49,41,46,31,26,18,33,28,41,46,53,56,43];
  return `<svg viewBox="0 0 480 148" preserveAspectRatio="none" aria-hidden="true">${steps.map((v,i)=>{
    const x=10+i*20,h=5+i%4*2,volume=6+(i*7)%29;
    return `<path d="M${x} ${v-6}v6m0 ${h}v6"/><rect x="${x-4}" y="${v}" width="8" height="${h}"/>
      <rect x="${x-4}" y="${145-volume}" width="8" height="${volume}"/>`;
  }).join('')}</svg>`;
}

function shell(){
  const detail=tr('Adjusts past prices to the latest price basis for dividends and bonus shares. Historical prices may differ from actual trades.',
    '按最新价格调整分红和送股造成的价格断层，历史价格可能与当时成交价不同。');
  return `<div class="marketShell" id="markets">
    <aside id="mkFinder" class="panel mkFinder" aria-label="${tr('Instruments','标的列表')}">${columns()}</aside>
    <section id="mkBoard" class="panel mkBoard" aria-label="${tr('Market chart','行情图表')}">
      <div class="mkTop">
        <div class="mkQuote mkUntitled">
          ${control('mkMobileOverview','back',tr('Market overview','返回行情总览'))}
          <h1 id="mkName"></h1>
          <div class="mkPrice"><strong id="mkPrice"></strong><span id="mkChange"></span><small hidden id="mkStatus"></small></div>
          <div class="mkIdentity"><small id="mkCode"></small><span id="mkContext" hidden></span></div>
          ${control('mkSearch','search',tr('Find an instrument','搜索标的'))}
        </div>
        <div class="mkControls">
          <button class="sb" id="mkMACD" aria-pressed="false" aria-label="${tr('Toggle MACD','切换 MACD')}">MACD</button>
          ${control('mkLatest','latest',tr('Back to latest','回到最新'))}
          ${control('mkFull','maximize',tr('Fullscreen','全屏'))}
        </div>
      </div>
      <div class="mkOverview">
        <div class="mkFigures" id="mkStats"></div>
        ${control('mkMore','more',tr('More figures','更多'))}
        <div class="mkFigures" id="mkExtra" hidden></div>
      </div>
      <div class="mkBar">
        <div id="mkIntervals" class="presets row" role="group" aria-label="${tr('Interval','周期')}">${Object.entries(labels()).map(([key,title])=>`<button class="sb" data-interval="${key}">${title}</button>`).join('')}</div>
        <span class="mkAsOf tip" tabindex="0" role="note" aria-description="${esc(detail)}" data-tip="${esc(detail)}"><span id="mkDate" data-width="${tr('Forward adjusted · As of ','前复权 · 截至 ')}0000-00-00"></span></span>
      </div>
      <div class="mkLegend"><div class="mkRead" id="mkMA"></div>
        <div id="mkMobile" aria-live="polite" hidden></div>
      </div>
      <div id="mkFigure" tabindex="0" role="group">
        <div id="mkCanvas"></div>
        <div id="mkVolumes" class="mkRead mkInside"></div>
        <div id="mkOsc" class="mkRead mkInside"></div>
        <div class="mkEdge" id="mkHighest" hidden></div><div class="mkEdge" id="mkLowest" hidden></div>
        <div class="mkCross" id="mkCross" hidden aria-live="polite"></div>
        <div id="mkNotice" role="status" hidden></div>
        <span id="mkPast" class="mkPast" role="status" hidden></span>
      </div>
      <div class="mkBottom"><span id="mkPart"></span>
        <a href="https://www.tradingview.com/" target="_blank" rel="noopener noreferrer">TradingView Lightweight Charts™ · Copyright (с) 2025 TradingView, Inc.</a>
      </div>
    </section>
    <section class="panel mkRelated" id="mkRelated" hidden aria-live="polite"></section>
  </div>`;
}

async function request(url,signal){
  const result=await fetch('/api/markets'+url,{credentials:'same-origin',signal});
  if(!result.ok)throw Object.assign(new Error('Quotes unavailable'),{status:result.status});
  return result.json();
}

export function mountMarkets(app,initial,previous){
  const state=previous?.symbol===initial?previous:{};
  let removed=false,symbol=initial,interval=state.interval||'1d';
  let venue=state.venue||(isFund(symbol)?'AShareETF':'AShare'),offset=state.offset||0;
  let macd=state.macd??!narrow.matches,macdChanged=!!state.macdChanged;
  let plot=null,serial=0,older=false,before=null,revision,pastFailed=false;
  let tickerRequest,barsRequest,debounce,industry=state.industry||null;
  let group=null;
  const lifetime=new AbortController(),signal=lifetime.signal;
  const on=(target,type,fn)=>target.addEventListener(type,fn,{signal});
  const size=40;
  app.innerHTML=shell();
  const root=$('markets'),board=$('mkBoard'),finder=$('mkFinder'),input=$('marketQuery'),list=$('mkList');
  const status=$('mkNotice'),figure=$('mkFigure'),date=$('mkDate');
  function candleLabel(){
    const daily=['1d','1w','1M'].includes(interval);
    return (daily?tr('Candlesticks. Drag left for earlier bars and right for newer bars.',
      '蜡烛图。向左拖动查看更早行情，向右拖动查看较新行情。'):
      tr('Candlesticks. Drag right for earlier bars and left for newer bars.',
        '蜡烛图。向右拖动查看更早行情，向左拖动查看较新行情。'))+
      tr(' Inspect with arrow keys, zoom with plus or minus, page with Page Up or Page Down. Home and End jump to the edges.',
        '方向键查看，加减键缩放，PageUp 和 PageDown 翻页，Home 和 End 跳到两端。');
  }
  let chartDay,listRevision,rows=new Map(),painting=false;
  const options=()=>({symbol,interval,venue,offset,industry,macd,macdChanged,q:input.value});
  const afterPaint=prefetch(root,options,signal);
  const related=relatedList($('mkRelated'),request,()=>{
    if(interval!=='1d'){interval='1d';refresh()}
    else plot?.setTrades?.(related.markers(chartDay));
    if(figure.getBoundingClientRect().top<40)board.scrollIntoView({block:'start',behavior:reducedMotion.matches?'instant':'smooth'});
  },()=>history.replaceState({...history.state,marketOptions:options()},'',location.href));
  input.value=state.q||'';
  const extra=$('mkExtra'),sector=$('mkSector');
  $('mkMore').setAttribute('aria-controls','mkExtra');
  function showExtra(open){
    extra.hidden=!open;
    $('mkMore').setAttribute('aria-expanded',String(open));
    const hint=open?tr('Fewer figures','收起'):tr('More figures','更多');
    $('mkMore').setAttribute('aria-label',hint);
    $('mkMore').dataset.tip=hint;
    $('mkMore').innerHTML=ic(open?'up':'more');
  }
  function sectorChip(){
    sector.hidden=!industry;
    sector.innerHTML=industry?esc(industry.name)+ic('close'):'';
    sector.setAttribute('aria-label',tr('Clear industry filter','清除行业筛选'));
  }
  sectorChip();showExtra(false);
  $('mkSearch').setAttribute('aria-expanded','false');
  $('mkSearch').setAttribute('aria-controls','mkFinder');
  function updateCurrent(){
    root.querySelectorAll('[data-code]').forEach(b=>{
      if(b.dataset.code===symbol)b.setAttribute('aria-current','true');
      else b.removeAttribute('aria-current');
    });
  }
  function toggleFinder(open,focusSearch=true){
    root.classList.toggle('choosing',open);
    board.inert=open&&narrow.matches;
    $('mkSearch').setAttribute('aria-expanded',String(open));
    if(open){
      if(!list.childElementCount)loadList();
      if(focusSearch){input.focus();input.select()}
      else $('mkCloseFinder').focus({preventScroll:true});
    }else if(narrow.matches)$('mkSearch').focus({preventScroll:true});
  }
  function mark(selector,attr,value){
    for(const button of root.querySelectorAll(selector)){
      const selected=button.dataset[attr]===value;
      button.classList.toggle('on',selected);
      button.setAttribute('aria-pressed',String(selected));
    }
  }
  async function loadList(retry=true){
    clearTimeout(debounce);
    tickerRequest?.abort();
    tickerRequest=new AbortController();
    const pending=tickerRequest.signal,ticket=quotes.ticket();
    const finish=rows.size?null:loadingState(list,'compact');
    mark('[data-venue]','venue',venue);
    list.setAttribute('aria-busy','true');
    const params=new URLSearchParams({market:venue,offset,limit:size});
    if(industry)params.set(industry.primary?'group_id':'industry',industry.id);
    if(input.value.trim()){params.set('q',input.value.trim());if(!industry)params.set('fallback','true')}
    try{
      const data=await request('?'+params,pending);
      await finish?.();
      if(removed||pending.aborted)return;
      if(!quotes.observe(data,ticket)){
        if(retry)return loadList(false);
        throw new Error('Stale directory');
      }
      rows=new Map(data.items.map(row=>[row.symbol,row]));
      if(!plot&&rows.has(symbol))title(rows.get(symbol),data.market);
      listRevision=data.revision;
      if(data.market!==venue){
        venue=data.market;
        mark('[data-venue]','venue',venue);
      }
      list.innerHTML=data.items.map(item=>`<a class="mkSymbol" href="#Markets/${item.symbol}" data-code="${item.symbol}">
        <b>${esc(item.name)}</b><span>${price(item.price,venue)}</span><small>${compactCode(item.symbol)}</small><small class="${sign(item.change)}">${change(item.change)}</small>
      </a>`).join('')||`<p class="muted">${tr('No results','没有匹配结果')}</p>`;
      updateCurrent();
      list.scrollTop=0;
      if(plot)afterPaint();
      $('mkPage').textContent=data.total?`${1+Math.floor(offset/size)} / ${Math.ceil(data.total/size)}`:'';
      $('mkPrev').disabled=offset===0;
      $('mkNext').disabled=offset+size>=data.total;
    }catch{
      await finish?.();
      if(!pending.aborted)list.innerHTML=`<button class="sb" data-reload>${tr('Retry','重试')}</button>`;
    }finally{if(!pending.aborted)list.removeAttribute('aria-busy')}
  }
  function title(q,market){
    root.querySelector('.mkQuote').classList.toggle('mkUntitled',!q);
    if(!q){
      for(const id of ['mkName','mkCode','mkPrice','mkChange','mkStatus'])$(id).textContent='';
      $('mkStatus').hidden=true;
      return;
    }
    $('mkName').textContent=q.name;
    $('mkCode').textContent=compactCode(q.symbol)+' · '+marketLabel(market);
    $('mkPrice').textContent=price(q.price,market);
    $('mkChange').textContent=change(q.change);
    $('mkPrice').parentElement.className='mkPrice '+sign(q.change);
    const msg=q.status==='suspended'?tr('Suspended','停牌'):q.status==='delisted'?tr('Delisted','已退市'):'';
    $('mkStatus').textContent=msg;$('mkStatus').hidden=!msg;
  }
  function setHint(bar,market){
    const value=k=>price(bar[k],market);
    const turn=bar.turnover==null?'':`<span>${tr('Turnover','换手率')} ${bar.turnover.toFixed(2)}%</span>`;
    const line=(n,t)=>`<span><b class="mkMa${n}">MA${n}</b> ${t}</span>`;
    $('mkMA').innerHTML=[5,10,20,30].map(n=>line(n,value('ma'+n))).join('');
    $('mkVolumes').innerHTML=`<span>${tr('Vol','成交量')} ${formatVolume(bar.volume)}</span>${turn}`+
      [5,10].map(n=>line(n,formatVolume(bar['vma'+n],true))).join('');
    const digits=market==='AShareETF'||Math.abs(bar.diff)<.01?4:2;
    $('mkOsc').innerHTML=`<span>MACD 12 26 9</span><span class="mkMa5">DIFF ${bar.diff.toFixed(digits)}</span><span class="mkMa10">DEA ${bar.dea.toFixed(digits)}</span><span class="${sign(bar.macd)}">${bar.macd.toFixed(digits)}</span>`;
    const incomplete=interval==='1w'||interval==='1M'
      ? tr('Incomplete period','周期未结束') : tr('Missing minutes','部分分钟缺失');
    $('mkPart').textContent=bar.partial?incomplete:'';
  }
  function clearPlot(){
    plot?.remove();plot=null;
    delete figure.dataset.symbol;delete figure.dataset.frame;
    $('mkCanvas').replaceChildren();
    for(const id of ['mkMA','mkVolumes','mkOsc','mkPart'])$(id).textContent='';
    for(const id of ['mkCross','mkHighest','mkLowest','mkPast','mkMobile'])$(id).hidden=true;
  }
  function path(cursor){
    return barsPath(symbol,interval)+(cursor?'&before='+encodeURIComponent(cursor):'');
  }
  async function more(retry=false){
    if(!before||older||!plot||removed||(pastFailed&&!retry))return;
    pastFailed=false;older=true;
    const current=serial,notice=$('mkPast');
    notice.hidden=false;notice.innerHTML=`<span class="oipSpinner"></span><span class="oipReader">${tr('Loading','加载中')}</span>`;
    notice.setAttribute('aria-busy','true');
    try{
      const data=await request(path(before),barsRequest.signal);
      if(removed||current!==serial)return;
      if(revision!==data.revision){quotes.observe(data,quotes.ticket());refresh(true);return}
      before=data.before;
      plot.prepend(data.bars,!!before);
      notice.hidden=true;
    }catch{
      if(!removed&&current===serial){
        pastFailed=true;
        notice.innerHTML=`<button class="sb" data-retry-past>${tr('Retry','重试')}</button>`;
      }
    }finally{if(current===serial){older=false;notice.removeAttribute('aria-busy')}}
  }
  function selectPeriod(){
    mark('[data-interval]','interval',interval);
    const rail=$('mkIntervals'),active=rail.querySelector('.on');
    const frame=rail.getBoundingClientRect(),r=active.getBoundingClientRect();
    if(r.left<frame.left||r.right>frame.right)rail.scrollLeft+=r.left-frame.left+(r.width-frame.width)/2;
    const trend=lineView(interval);
    $('mkMACD').hidden=$('mkLatest').hidden=trend;
    figure.setAttribute('aria-label',trend?tr('Price and average. Use arrow keys to inspect minutes.','分时价格与均价。方向键查看每分钟行情。'):candleLabel());
    root.classList.toggle('timeline',trend);
  }
  function display(L,data){
    if(data.quote.symbol!==symbol||data.interval!==interval)throw new Error('Mismatched quote');
    clearPlot();
    if(data.market!==venue&&!input.value&&!list.childElementCount&&!tickerRequest){
      venue=data.market;mark('[data-venue]','venue',venue);
    }
    title(data.quote,data.market);group=data.stats?.industry;
    showNumbers(data.quote,data.market,data.stats);
    board.classList.remove('missingStats');
    date.textContent=tr('Forward adjusted · As of ','前复权 · 截至 ')+data.asof;
    revision=data.revision;before=data.before;chartDay=data.asof;related.sync(data.asof);
    const line=lineView(interval);
    if(line?!data.sessions.some(day=>day.points.some(Boolean)):!data.bars.length){
      status.hidden=false;status.textContent=tr('No quotes for this period','该周期暂无行情');return;
    }
    plot=line?makeLine(data):makePlot(L,data,macd,b=>setHint(b,data.market),more);
    if(interval==='1d')plot.setTrades(related.markers(data.asof));
    figure.dataset.symbol=data.quote.symbol;figure.dataset.frame=data.interval;
    status.hidden=true;
    if(!reducedMotion.matches)$('mkCanvas').animate?.([{opacity:.22},{opacity:1}],{duration:200,easing:'ease-out'});
    afterPaint();
  }
  function release(){
    painting=false;
    board.classList.remove('swapping');
    figure.inert=false;
    figure.removeAttribute('aria-busy');
    stopLoading(status);status.hidden=true;
  }
  async function refresh(background=false){
    barsRequest?.abort();barsRequest=new AbortController();
    const current=++serial,key=path();
    const valid=()=>!removed&&serial===current;
    quotes.cancel(key);
    const hit=quotes.peek(key);
    const preserve=!!plot&&figure.dataset.symbol===symbol;
    pastFailed=false;older=false;before=null;
    release();selectPeriod();painting=true;
    let finish;
    if(!preserve)clearPlot();
    if(!hit&&!(background&&preserve)){
      figure.setAttribute('aria-busy','true');
      if(preserve){
        plot.pause?.();figure.inert=true;board.classList.add('swapping');status.hidden=false;
        status.innerHTML=`<span class="oipReader">${tr('Loading','加载中')}</span>`;
      }else{
        status.hidden=false;
        finish=loadingState(status,'candles',chartPlaceholder());
      }
    }
    try{
      const lib=lineView(interval)?null:chartLibrary();
      if(hit){
        const L=await lib;
        if(!valid())return;
        release();display(L,hit.data);
        if(!hit.stale)return;
        // Revalidation is independent of rendering. An offline device keeps
        // the already-visible chart instead of losing it to a network error.
        const fresh=await quotes.load(key);
        if(!valid()||fresh===hit.data)return;
        display(L,fresh);
      }else{
        const [L,data]=await Promise.all([lib,quotes.load(key)]);
        await finish?.();
        if(!valid())return;
        if(data.revision!==quotes.rev){
          if(!background)return refresh(true);
          throw new Error('Stale quote');
        }
        release();display(L,data);
      }
    }catch(error){
      await finish?.();
      if(!valid())return;
      if(error?.obsolete&&!background){refresh(true);return}
      release();
      if((hit||background)&&plot)return;
      clearPlot();status.hidden=false;
      const message=error?.status===404?tr('Instrument unavailable','标的暂无行情'):tr('Chart unavailable','行情暂不可用');
      status.innerHTML=`<span>${message}</span><button class="sb" data-retry>${tr('Retry','重试')}</button>`;
    }
  }
  quotes.onChange=next=>{
    if(removed||next!==quotes.rev)return;
    if(!painting&&revision&&revision!==next)refresh(true);
    if(listRevision&&listRevision!==next)loadList();
  };
  function startSymbol(row){
    clearPlot();title(row,venue);
    group=null;showNumbers({},venue);showExtra(false);
    board.classList.add('missingStats');date.textContent='';
    updateCurrent();
    refresh();
    const focus=state.focusRelated&&symbol===initial;
    related.load(symbol).then(()=>{
      if(focus&&!removed&&symbol===initial&&!$('mkRelated').hidden){
        $('mkRelated').scrollIntoView({block:'center'});
        $('mkRelated').querySelector('a')?.focus({preventScroll:true});
      }
    });
  }
  function select(code){
    if(!validMarketCode(code))return;
    symbol=marketSymbol=code;
    history.replaceState(history.state,'','#Markets/'+symbol);
    if(narrow.matches)toggleFinder(false);
    startSymbol(rows.get(code));
  }
  function macdState(){
    $('mkMACD').setAttribute('aria-pressed',String(macd));
    root.classList.toggle('withMACD',macd);
    plot?.toggleMacd?.(macd);
  }
  function fullState(full){
    board.classList.toggle('mkFull',full);
    const label=full?tr('Exit fullscreen','退出全屏'):tr('Fullscreen','全屏');
    const button=$('mkFull');
    button.dataset.tip=label;button.setAttribute('aria-label',label);
    button.setAttribute('aria-pressed',String(full));
    button.innerHTML=ic(full?'minimize':'maximize');
  }
  async function fullscreen(){
    hideTip();
    if(document.fullscreenElement===board){await document.exitFullscreen();return}
    if(board.classList.contains('mkFull')){fullState(false);return}
    try{await board.requestFullscreen()}catch{if(!removed)fullState(true)}
  }
  on(document,'fullscreenchange',()=>fullState(document.fullscreenElement===board));
  on(narrow,'change',()=>{
    selectPeriod();
    if(!macdChanged){macd=!narrow.matches;macdState()}
    if(!narrow.matches){toggleFinder(false);loadList()}
  });
  on(input,'input',()=>{
    offset=0;tickerRequest?.abort();clearTimeout(debounce);
    list.setAttribute('aria-busy','true');
    debounce=setTimeout(loadList,160);
  });
  on(finder,'keydown',e=>{
    if(e.isComposing)return;
    if(e.key==='Escape'&&narrow.matches){e.preventDefault();toggleFinder(false)}
    if(e.target===input&&e.key==='ArrowDown'){e.preventDefault();list.querySelector('.mkSymbol')?.focus()}
    if(e.target===input&&e.key==='Enter'&&!list.hasAttribute('aria-busy')&&list.querySelector('.mkSymbol'))list.querySelector('.mkSymbol').click();
  });
  on(board,'keydown',e=>{
    if(e.key==='Escape'&&board.classList.contains('mkFull')&&!document.fullscreenElement)fullState(false);
    if(e.key==='f'&&e.target===figure)fullscreen();
  });
  on(root,'click',e=>{
    const el=e.target.closest('button,a[data-code]');
    if(!el||e.ctrlKey||e.metaKey||e.shiftKey)return;
    const d=el.dataset;
    if(d.code){e.preventDefault();if(!list.hasAttribute('aria-busy'))select(d.code)}
    if(d.interval&&d.interval!==interval){related.clear();interval=d.interval;refresh()}
    if(d.venue&&d.venue!==venue){industry=null;sectorChip();venue=d.venue;offset=0;loadList()}
    if(el.id==='mkMore'){hideTip();showExtra(extra.hidden)}
    if('sector' in d&&group){
      hideTip();industry=group;sectorChip();venue='AShare';offset=0;input.value='';
      const needsList=!narrow.matches||list.childElementCount;
      if(narrow.matches)toggleFinder(true,false);else sector.focus();
      if(needsList)loadList();
    }
    if(el===sector){industry=null;offset=0;sectorChip();loadList();input.focus()}
    if('reload' in d)loadList();
    if('retry' in d)refresh();
    if('retryPast' in d)more(true);
    if(el.id==='mkPrev'||el.id==='mkNext'){offset=Math.max(0,offset+(el.id==='mkPrev'?-size:size));loadList()}
    if(['mkOverview','mkMobileOverview'].includes(el.id)){
      if(history.state?.viaOverview)history.back();
      else go('Markets');
    }
    if(el.id==='mkSearch')toggleFinder(true);
    if(el.id==='mkCloseFinder')toggleFinder(false);
    if(el.id==='mkMACD'){macdChanged=true;macd=!macd;macdState()}
    if(el.id==='mkLatest')plot?.latest?.();
    if(el.id==='mkFull')fullscreen();
  });
  mark('[data-venue]','venue',venue);
  macdState();
  startSymbol();
  if(!narrow.matches)loadList();
  else if(state.openGroup)toggleFinder(true,false);
  return {options,dispose(){
    related.remove();quotes.onChange=null;quotes.cancel();stopLoading(list);stopLoading(status);
    removed=true;++serial;clearTimeout(debounce);
    lifetime.abort();tickerRequest?.abort();barsRequest?.abort();
    if(document.fullscreenElement===board)document.exitFullscreen().catch(()=>{});
    plot?.remove();plot=null;hideTip();
  }};
}
