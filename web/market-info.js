// This strip always describes the published daily quote, never the cursor.
import {price,change} from './candles.js';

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
    pe_ttm:[tr('P/E TTM','市盈率 TTM'),stats.pe_ttm>0?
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
  function stat(key){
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
    return `<span class="tip mkDatum" role="note" tabindex="0" data-field="${key}"
      data-tip="${esc(hint)}" aria-description="${esc(hint)}"><span>${label}</span><b class="${color}">${text}</b></span>`;
  }
  $('mkStats').innerHTML=['open','high','low','amount',...(fund?['size','premium']:['market_cap','pe_ttm'])].map(stat).join('');
  $('mkExtra').innerHTML=(fund?['turnover','nav','volume_ratio']:['turnover','float_cap','pb','dividend_ttm','volume_ratio']).map(stat).join('');
  const context=$('mkContext'),group=stats.industry;
  context.textContent='';
  if(!fund&&group){
    const hint=tr('Equal-weighted average of constituent returns','按成分股平均计算');
    context.innerHTML=`<button class="sb" type="button" data-sector="${group.id}" data-tip="${esc(hint)}" aria-description="${esc(hint)}">${esc(group.name)} <span class="${tone(group.change)}">${change(group.change)}</span></button>`;
  }else if(fund&&stats.index_name){
    context.textContent=tr('Tracks ','跟踪 ')+stats.index_name;
  }
  context.hidden=!context.textContent;
}
