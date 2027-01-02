// This strip always describes the published daily quote, never the cursor.
const formatters=new Map();
function fixed(value,digits){
  if(value==null||!Number.isFinite(value))return '—';
  if(!formatters.has(digits))formatters.set(digits,new Intl.NumberFormat('en-US',{
    minimumFractionDigits:digits,maximumFractionDigits:digits,useGrouping:false,
  }));
  return formatters.get(digits).format(value);
}
export const price=(value,market)=>fixed(value,market==='AShareETF'?3:2);
export const change=value=>value==null?'—':(value>0?'+':'')+fixed(value,2)+'%';
export function formatVolume(shares,short=false){
  if(shares==null)return '—';
  if(currentLang==='zh-CN'){
    const lots=shares/100;
    const txt=lots>=1e8?fixed(lots/1e8,2)+'亿':lots>=1e4?fixed(lots/1e4,2)+'万':fixed(lots,lots%1?2:0);
    return txt+(short?'':'手');
  }
  const text=shares>=1e9?fixed(shares/1e9,2)+'B':shares>=1e6?fixed(shares/1e6,2)+'M':shares>=1e3?fixed(shares/1e3,2)+'K':fixed(shares,0);
  return text+(short?'':' shares');
}

const tone=value=>value>0?'up':value<0?'down':'';
const quoteMoney=n=>{
  if(currentLang==='zh-CN'){
    if(n>=1e8)return (n/1e8).toFixed(2)+' 亿';
    if(n>=1e4)return (n/1e4).toFixed(2)+' 万';
  }else{
    if(n>=1e9)return (n/1e9).toFixed(2)+'B';
    if(n>=1e6)return (n/1e6).toFixed(2)+'M';
    if(n>=1e3)return (n/1e3).toFixed(2)+'K';
  }
  return n.toFixed(2);
};

export function showNumbers(quote,market,stats={}){
  const fund=market==='AShareETF';
  const last=quote.change!=null&&quote.change>-100?quote.price/(1+quote.change/100):null;
  const fields={
    open:[tr('Open','今开'),tr('First traded price this session.','该交易日第一笔成交的价格。')],
    high:[tr('High','最高'),tr('Highest traded price this session.','该交易日的最高成交价。')],
    low:[tr('Low','最低'),tr('Lowest traded price this session.','该交易日的最低成交价。')],
    amount:[tr('Value','成交额'),tr('Total value traded this session, in CNY.','该交易日所有成交的总金额，单位为元。')],
    market_cap:[tr('Mkt cap','总市值'),tr('All shares valued at the closing price, in CNY.','按收盘价计算的全部股份价值，单位为元。')],
    pe_ttm:[tr('P/E TTM','市盈率 TTM'),quote.price==null||stats.pe_ttm>0?
      tr('Market value divided by earnings over the last four quarters.','总市值是最近四个季度净利润的多少倍。'):
      tr('The company reported a loss over the past year or data is unavailable.','公司近一年亏损或暂无数据')],
    size:[tr('Assets','规模'),tr('Total assets of the fund, in CNY.','基金资产总规模，单位为元。')],
    premium:[tr('Premium','折溢价'),tr('Price relative to net asset value. Positive is a premium, negative a discount.','收盘价与单位净值的差异，正数为溢价，负数为折价。')],
    turnover:[tr('Turnover','换手率'),fund?
      tr('Shares traded as a percentage of total fund shares.','成交份额占基金总份额的比例。'):
      tr('Shares traded as a percentage of circulating shares.','成交股数占流通股数的比例。')],
    float_cap:[tr('Float cap','流通市值'),tr('Circulating shares valued at the closing price, in CNY.','按收盘价计算的流通股份价值，单位为元。')],
    pb:[tr('P/B','市净率'),tr('Market value divided by book value.','总市值是公司净资产的多少倍。')],
    dividend_ttm:[tr('Yield TTM','股息率 TTM'),tr('Cash dividends over the last year relative to price.','过去一年的现金分红相对股价的比例。')],
    nav:[tr('NAV','单位净值'),tr('Net assets per fund share, in CNY.','每份基金对应的净资产，单位为元。')],
    volume_ratio:[tr('Vol ratio','量比'),tr('Volume relative to the average of the previous five sessions.','该交易日成交量是此前五个交易日平均成交量的多少倍。')],
  };
  function updateStat(el,key){
    const [label,hint]=fields[key],v=stats[key];
    let text='—',color='';
    if(Number.isFinite(v)&&!(key==='pe_ttm'&&v<=0)){
      if(['open','high','low'].includes(key)){
        text=price(v,market);
        if(last!=null)color=tone(+text-Number(price(last,market)));
      }else if(['amount','market_cap','float_cap','size'].includes(key))text=quoteMoney(v);
      else if(key==='premium'){text=change(v);color=tone(v)}
      else if(['turnover','dividend_ttm'].includes(key))text=v.toFixed(2)+'%';
      else text=v.toFixed(key==='nav'?4:2);
    }
    const value=el.lastElementChild;
    el.firstElementChild.textContent=label;
    value.textContent=text;
    value.className=color;
    updateHint(el,hint);
  }
  function fill(host,keys){
    const cells=host.children;
    if(cells.length!==keys.length||keys.some((k,i)=>cells[i].dataset.field!==k)){
      if(host.contains(tipFor))hideTip();
      host.innerHTML=keys.map(key=>`<span class="tip mkDatum" role="note" tabindex="0" data-field="${key}"><span></span><b></b></span>`).join('');
    }
    keys.forEach((key,i)=>updateStat(cells[i],key));
  }
  fill($('mkStats'),['open','high','low','amount',...(fund?['size','premium']:['market_cap','pe_ttm'])]);
  fill($('mkExtra'),fund?['turnover','nav','volume_ratio']:['turnover','float_cap','pb','dividend_ttm','volume_ratio']);
  const context=$('mkContext'),group=stats.industry;
  if(!fund&&group){
    let button=context.querySelector('[data-sector]');
    if(!button){
      button=document.createElement('button');
      button.type='button';
      button.className='sb';
      button.append(document.createTextNode(''),document.createElement('span'));
      context.replaceChildren(button);
    }
    button.dataset.sector=group.id;
    button.firstChild.nodeValue=group.name+' ';
    button.lastElementChild.className=tone(group.change);
    button.lastElementChild.textContent=change(group.change);
    updateHint(button,tr('Equal-weighted average of constituent returns','按成分股平均计算'));
  }else{
    if(context.contains(tipFor))hideTip();
    context.textContent=fund&&stats.index_name?tr('Tracks ','跟踪 ')+stats.index_name:'';
  }
  context.hidden=!context.textContent;
}

// Only public close projections come from this endpoint. Never reuse them
// between visits or put them in the market price cache.
export function relatedList(panel,request,activate,remember){
  let code='',controller,items=[],expanded=false,selected=null,asof=null;
  function render(){
    panel.hidden=!items.length;
    if(!items.length){panel.replaceChildren();return}
    const title=tr('Related strategies','相关策略'),more=tr('Show all','展开全部')+' ('+items.length+')';
    panel.innerHTML=`<div class="mkRelation mkRelationHead">
        <h2>${title}</h2><span>${tr('Weight','当前仓位')}</span><span>${tr('Last trade','最近成交')}</span></div>
      ${items.slice(0,expanded?items.length:5).map((v,i)=>{
        const [day,side]=v.last||[];
        const action=tr('Show trades on the daily chart','在图上显示买卖点');
        return `<div class="mkRelation">
          <a class="sid" href="#A-Shares/${encodeURIComponent(v.id)}">${tile(glyph(v))}<b class="strategyName">${esc(tr(v.name_en||v.name,v.name))}</b></a>
          <span>${(v.weight*100).toFixed(2)}%</span>
          <span class="mkLast">${day?`<span class="${side==='B'?'up':'down'}">${side==='B'?tr('Buy','买入'):tr('Sell','卖出')}</span><time>${esc(day)}</time>`:'—'}</span>
          <button type="button" class="ib" data-trades="${i}" aria-pressed="${selected===v}"
            data-tip="${action}" aria-label="${action}" ${v.marks.length?'':'disabled'}>${ic('candles')}</button>
        </div>`;
      }).join('')}
      ${items.length>5?`<button type="button" class="sb" aria-expanded="${expanded}" id="mkExpand">${expanded?tr('Show less','收起'):more}${ic(expanded?'up':'down')}</button>`:''}`;
  }
  function choose(row){
    selected=row;
    panel.querySelectorAll('[data-trades]').forEach(b=>b.setAttribute('aria-pressed',String(items[b.dataset.trades]===row)));
  }
  async function load(symbol){
    code=symbol;
    controller?.abort();
    controller=new AbortController();
    const {signal}=controller;
    selected=null;asof=null;items=[];expanded=false;
    render();
    try{
      const data=await request('/'+symbol+'/related',signal);
      if(signal.aborted||data.symbol!==code)return;
      items=data.items;asof=data.asof;
      render();
    }catch{
      if(signal.aborted)return;
      panel.hidden=false;
      panel.innerHTML=`<div class="spread"><h2>${tr('Related strategies','相关策略')}</h2>
        <button type="button" class="sb" id="mkRetryRelated">${tr('Retry','重试')}</button></div>`;
    }
  }
  panel.onclick=e=>{
    const button=e.target.closest('button');
    if(e.target.closest('a'))remember();
    if(!button)return;
    if(button.id==='mkRetryRelated')load(code);
    if(button.id==='mkExpand'){
      expanded=!expanded;render();$('mkExpand').focus({preventScroll:true});
    }
    if(button.hasAttribute('data-trades')){
      const row=items[button.dataset.trades];
      choose(row===selected?null:row);hideTip();activate();
    }
  };
  return {
    load,
    clear:()=>choose(null),
    markers:day=>asof===day?(selected?.marks||[]):[],
    sync(day){if(asof&&asof!==day)load(code)},
    remove(){controller?.abort();panel.onclick=null},
  };
}
