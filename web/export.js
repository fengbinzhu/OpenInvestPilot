// Print / Save as PDF and CSV export of the visible result.
'use strict';
// The browser takes a synchronous snapshot when print opens, including for PDF.
const nativePrint=window.print.bind(window);
let pendingPrint;
window.print=()=>pendingPrint??=document.fonts.ready.then(nativePrint).finally(()=>pendingPrint=null);
addEventListener('keydown',e=>{
  if((e.ctrlKey||e.metaKey)&&!e.altKey&&!e.shiftKey&&e.key.toLowerCase()==='p'&&!e.defaultPrevented&&document.fonts.status==='loading'){
    e.preventDefault();
    window.print();
  }
});

// CSV includes the comparison's selected range.
function downloadButton(section){
  return iconButton('save',tr('Download CSV','下载 CSV'),`downloadMenu('${section}')`);
}
function downloadMenu(section){
  const options={
    run:{curve:tr('Daily NAV','每日净值'),held:tr('Daily positions','每日持仓'),trades:tr('Trades','成交记录'),metrics:tr('Metrics','指标')},
    wallet:{curve:tr('Daily assets and P/L','每日总资产与盈亏'),held:tr('Current positions','当前持仓'),trades:tr('Trades','成交记录')},
    compare:{curve:tr('Aligned curves','对齐曲线'),metrics:tr('Aligned metrics','对齐指标')}
  };
  const box=$('modal'),serial=viewSerial;
  box.innerHTML=dialogHead(tr('Download CSV','下载 CSV'))+Object.entries(options[section]).map(([k,label])=>`<button class="csvChoice" data-csv="${k}">${ic('save')}${label}</button>`).join('');
  box.querySelectorAll('button[data-csv]').forEach(btn=>btn.onclick=async()=>{
    const kind=btn.dataset.csv;
    btn.disabled=true;
    try{
      const rows=await exportRows(section,kind);
      if(viewSerial!==serial||!btn.isConnected||!box.open)return;
      const file=rows.map(row=>row.map(csvCell).join(',')).join('\r\n');
      saveFile('OpenInvestPilot-'+section+'-'+kind,'\ufeff'+file+'\r\n','.csv','text/csv;charset=utf-8');
      box.close();
    }catch(e){toast(e.message);btn.disabled=false}
  });
  box.showModal();
}
function csvCell(value){
  if(value==null)return '';
  if(typeof value==='number')return Number.isFinite(value)?String(value):'';
  const text=String(value);
  // Quote CSV delimiters separately from spreadsheet formula protection.
  return '"'+(/^[\s\uFEFF]*[=+\-@]|^[\t\r\n]/.test(text)?"'":'')+text.replaceAll('"','""')+'"';
}
function csvMetrics(series){
  const labels={start:tr('Start','开始日期'),end:tr('End','结束日期'),observations:tr('Days','天数'),...performanceFields(),
    slippage_bps:tr('Slippage (bp)','滑点 (bp)'),oos_start:tr('Out-of-sample start','样本外起点'),
    nav:tr('NAV','净值'),annual_turnover:tr('Annual turnover','年化换手率'),trades:tr('Trades','成交笔数'),
    annual_trades:tr('Trades per year','年均成交笔数'),cost_initial:tr('Cost / initial','成本占初始资金'),
    cost_average:tr('Cost / average equity','成本占平均权益'),initial_cash:tr('Starting cash','初始资金')+' (CNY)',
    final_value:tr('Final value','期末价值')+' (CNY)',total_cost:tr('Cost','成本')+' (CNY)',
    total_fees:tr('Fees','费用')+' (CNY)',total_slippage:tr('Slippage','滑点')+' (CNY)'};
  const rows=[[tr('Metric','指标'),...series.map(x=>x.name)]];
  for(const [k,label] of Object.entries(labels)){
    const vals=series.map(x=>x.metrics?.[k]);
    if(vals.some(x=>x!==undefined))rows.push([label,...vals]);
  }
  return rows;
}
async function exportRows(section,kind){
  const date=tr('Date','日期'),base=tr('Benchmark NAV','基准净值'),pnl=tr('P/L','盈亏')+' (USD)';
  const stock=[tr('Code','代码'),tr('Name','名称')],qty=tr('Quantity','数量'),weight=tr('Weight','权重');
  const close=tr('Close','收盘价')+' (CNY)',price=tr('Fill price','成交价')+' (CNY)';
  const side=tr('Side','方向'),action=x=>x==='buy'?tr('Buy','买入'):tr('Sell','卖出');
  // Exchange-qualified IDs are text in Excel and retain all six digits.
  if(section==='compare'){
    const d=compareView.data;
    const series=d.items.map(i=>({...i,name:i.name+' · v'+i.revision+' #'+(compareView.slots.get(i.key)+1),metrics:{...i.metrics,start:d.start,end:d.end}}));
    const benchmarks=[...new Map(series.map(i=>[i.benchmark,i.base])).entries()];
    return kind==='metrics'?csvMetrics(series):[[date,...benchmarks.map(([key])=>base+' · '+key),...series.map(i=>i.name)],...d.dates.map((day,n)=>[day,...benchmarks.map(([,values])=>values[n]),...series.map(i=>i.nav[n])])];
  }
  if(section==='wallet'){
    if(kind==='curve'){
      const {items}=await api('/portfolio/history?kind=pnl');
      return [[date,tr('Total assets','总资产')+' (USD)',pnl,tr('Daily return','当日收益率')],...items.map(i=>[i.date,i.total,i.pnl,i.rate])];
    }
    if(kind==='held')return [[...stock,qty,tr('Average cost','成本价')+' (CNY)',close,tr('Value','市值')+' (USD)',pnl,weight],...wallet.positions.map(p=>[p.symbol,p.name,p.quantity,p.average,p.price,p.value,p.pnl,p.weight])];
    const rows=[[date,tr('Strategy','策略'),...stock,side,qty,price,tr('Value','金额')+' (USD)',tr('Fee','费用')+' (USD)']];
    let offset=0;
    for(;;){
      const {items,total}=await api('/portfolio/history?kind=trade&limit=200&offset='+offset);
      for(const i of items)rows.push([i.date,i.strategy,i.symbol,i.name,action(i.kind),i.quantity,i.price,i.value,i.fee]);
      offset+=items.length;
      if(!items.length||offset>=total)return rows;
    }
  }
  const {id,result}=activeRun,{metrics:m,curve,snapshot}=result;
  if(kind==='curve')return [[date,tr('NAV','净值'),base,tr('Excess','超额收益'),tr('Drawdown','回撤')],...curve.map(p=>[p.date,p.nav,p.benchmark,p.excess,p.drawdown])];
  if(kind==='metrics')return csvMetrics([{name:tr('Full period','全区间'),metrics:{...m,...m.full}},{name:tr('Out of sample','样本外'),metrics:m.oos}]);
  const item=id.startsWith('/strategies/')?'s:'+id.split('/')[2]:'b:'+id;
  const {rows,names}=await api('/result-rows?item='+encodeURIComponent(item)+'&kind='+(kind==='held'?'positions':'trades'));
  const name=s=>names?.[s]||snapshot.names?.[s]||'';
  if(kind==='held')return [[date,...stock,qty,close,weight],...curve.flatMap(p=>(rows[p.date]||[]).map(h=>[p.date,h.symbol,name(h.symbol),h.quantity,h.close,h.weight]))];
  return [[date,...stock,side,qty,price,tr('Fee','费用')+' (CNY)',tr('Slippage','滑点')+' (CNY)'],...rows.filter(t=>t.date<=curve.at(-1).date).map(t=>[t.date,t.symbol,name(t.symbol),action(t.side),t.quantity,t.price,t.fee,t.slippage])];
}
