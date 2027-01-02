// The simulated account: total assets, profit over time, positions and history.
'use strict';
const usd=(n,digits=2)=>n==null?'—':(n<0?'-':'')+'$'+Math.abs(n).toLocaleString('en-US',{minimumFractionDigits:digits,maximumFractionDigits:digits});
const gain=(n,digits=2)=>(n>0?'+':'')+usd(Math.abs(n)<.005?0:n,digits);
const gainCell=(n,base,digits=0)=>`<b class="${signed(n)}">${gain(n,digits)}</b>${base?`<small class="${signed(n)}">${percentShort(n/base)}</small>`:''}`;
const rateTip=w=>tip('info',tr(`A simulated account in US dollars. Shares trade in yuan, converted at a fixed 1 USD = ${w.rate} CNY.`,`美元模拟账户。股票以人民币成交，按固定汇率 1 美元 = ${w.rate} 元人民币换算。`));
// Choices that survive a repaint of the page.
const walletView={tab:'plans',chart:'total',range:'All',kind:'',items:[],count:0};
let wallet=null;

function moves(w){
  return w.curve.map((p,i)=>({date:p.date,total:p.total,pnl:p.total-w.initial,day:p.total-(i?w.curve[i-1].total:w.initial)}));
}
function walletArea(w,papers,labels,paperRow){
  if(!w)return `<div class="panel emptyPortfolio">${ic('alert')}<p>${tr('The account cannot be calculated right now. Try again later.','账户暂时无法计算，请稍后再试。')}</p></div>`;
  wallet=w;
  const last=moves(w).at(-1),fact=(label,body,hint='')=>`<div><small>${label}${hint}</small><b>${body}</b></div>`;
  const running=papers.filter(p=>!p.closed),closed=papers.filter(p=>p.closed);
  const shares=[...running.filter(p=>p.amount!=null).map(p=>({label:p.name,value:p.value,color:colors[hash(p.strategy_id)%colors.length]})),{label:tr('Available cash','可用现金'),value:w.cash,color:'var(--edge)'}];
  const tabs={plans:['layers',tr('Strategies','策略')+`<span class="n"> · ${running.length}</span>`],held:['pilot',tr('Positions','持仓')+`<span class="n"> · ${w.positions.length}</span>`],profit:['chart',tr('P/L','收益')+`<span class="n">${tr(' analysis','分析')}</span>`],log:['clock',tr('History','历史')+`<span class="n">${tr('','记录')}</span>`]};
  return `<div class="walletTop"><div class="panel walletSum">
      <small>${tr('Total assets','总资产')} · USD ${rateTip(w)} ${downloadButton('wallet')}</small><strong>${usd(w.total)}</strong>
      <div class="walletGain">${last?fact(tr('Latest day','当日盈亏'),`<span class="${signed(last.day)}">${gain(last.day)}</span>`,' · '+last.date):''}${fact(tr('Total P/L','累计盈亏'),`<span class="${signed(w.pnl)}">${gain(w.pnl)} <em>${percentShort(w.pnl/w.initial)}</em></span>`)}</div>
      <div class="walletSplit" role="img" aria-label="${tr('Where the money is','资金分布')}">${shares.filter(s=>s.value>0).map(s=>`<i style="flex:${s.value};background:${s.color}" data-tip="${esc(s.label)} · ${usd(s.value,0)} · ${percentPlain(s.value/w.total)}"></i>`).join('')}</div>
      <div class="walletFacts">${fact(tr('Available cash','可用现金'),usd(w.cash,0))}${fact(tr('In strategies','策略市值'),usd(w.invested,0))}${w.waiting?fact(tr('Waiting to start','等待开始'),usd(w.waiting,0),' '+tip('clock',tr('Starts with the next daily update','下一次盘后更新时开始'))):''}${fact(tr('Starting money','初始资金'),usd(w.initial,0))}</div>
      <button class="dark" onclick="browseMarket()">${ic('plus')}${tr('Invest in a strategy','选择策略投资')}</button></div>
    <div class="panel walletChart" id="walletChart"></div></div>
    <div class="marketTabs walletTabs">${Object.entries(tabs).map(([k,[icon,label]])=>`<button data-wallet="${k}" onclick="walletTab('${k}')">${ic(icon)}<span>${label}</span></button>`).join('')}</div>
    <div data-pane="plans">${running.length?`<div class="rows">${rowHead(tr('Strategy','策略'),tr('NAV','走势'),...labels,'')}${running.map(paperRow).join('')}</div>`:emptyPortfolio(tr('Pick a strategy and decide how much to invest.','选一个策略，决定投入多少资金。'))}
      ${closed.length?`<details class="fold"><summary>${ic('check')}<b>${tr('Closed','已结束')}</b><span>${closed.length}</span>${ic('down')}</summary><div class="rows">${closed.map(paperRow).join('')}</div></details>`:''}</div>
    <div data-pane="held">${heldTable(w,running)}</div><div data-pane="profit">${profitPane(w)}</div><div data-pane="log" id="walletLog"></div>`;
}
function bindWallet(){
  if(!$('walletChart'))return;
  Object.assign(walletView,{items:[],count:0,turn:null});
  paintWalletChart();walletView.ready=walletTab(walletView.tab);
}
function walletTab(k){
  walletView.tab=k;
  $('area-papers').querySelectorAll('[data-pane]').forEach(p=>p.hidden=p.dataset.pane!==k);
  $('area-papers').querySelectorAll('[data-wallet]').forEach(b=>{b.classList.toggle('on',b.dataset.wallet===k);b.setAttribute('aria-pressed',String(b.dataset.wallet===k))});
  if(k==='profit')return loadCalendar();
  if(k==='log'&&!walletView.items.length)return walletLog();
}
const plain=(head,rows)=>`<div class="scroll"><table class="directory walletTable"><thead><tr>${head.map(h=>'<th>'+h+'</th>').join('')}</tr></thead><tbody>${rows.map(r=>'<tr>'+r.map(c=>'<td>'+c+'</td>').join('')+'</tr>').join('')}</tbody></table></div>`;
function heldTable(w,running=[]){
  if(!w.positions.length){
    const coming=running.filter(p=>p.next_rebalance);
    const hints=coming.map(p=>`<div>${coming.length>1?esc(p.name)+' · ':''}${nextRebalance(p.next_rebalance)}</div>`).join('');
    return `<div class="none">${tr('No positions','空仓')}${hints}</div>`;
  }
  const yuan=tip('info',quoteHint()+'\n'+proportionalHint()),most=w.positions[0].weight||1;
  return plain([tr('Instrument','标的'),tr('Quantity','数量'),tr('Average cost','成本价')+' '+yuan,tr('Close','收盘价')+' '+yuan,tr('Market value','市值')+' USD',tr('Unrealized P/L','浮动盈亏'),tr('Of total assets','占总资产')],
    w.positions.map(p=>[instrument(p.symbol,{[p.symbol]:p.name})+(p.strategies>1?` <small>${p.strategies} ${tr('strategies','个策略')}</small>`:''),displayQuantity(p.quantity),p.average.toFixed(2),p.price.toFixed(2),usd(p.value,0),gainCell(p.pnl,p.cost),`<span class="weight" style="--w:${(p.weight/most*100).toFixed(1)}%">${percentPlain(p.weight)}</span>`]));
}
function gainBars(rows){
  const top=Math.max(1,...rows.map(r=>Math.abs(r.pnl)));
  return `<div class="gainBars">${rows.map(r=>`<div><span class="strategyName">${r.label}</span><i class="${r.pnl<0?'neg':'pos'}" style="--w:${(Math.abs(r.pnl)/top*50).toFixed(1)}%"></i><b class="${signed(r.pnl)}">${gain(r.pnl,0)}</b></div>`).join('')}</div>`;
}
function profitPane(w){
  const days=moves(w);
  if(!days.length)return `<p class="none">${tr('Results appear after the first daily update.','第一次盘后更新后显示收益分析。')}</p>`;
  let high=w.initial,drop=0;
  for(const d of days){high=Math.max(high,d.total);drop=Math.min(drop,d.total/high-1)}
  const active=days.filter(d=>Math.abs(d.day)>=.005),best=days.reduce((a,b)=>b.day>a.day?b:a),worst=days.reduce((a,b)=>b.day<a.day?b:a);
  const stats=[[tr('Max drawdown','最大回撤'),percentShort(drop),''],[tr('Winning days','盈利天数占比'),active.length?percentPlain(active.filter(d=>d.day>0).length/active.length):'—',''],[tr('Best day','单日最大盈利')+' · '+best.date,gain(best.day,0),signed(best.day)],[tr('Worst day','单日最大亏损')+' · '+worst.date,gain(worst.day,0),signed(worst.day)]];
  const parts=w.contributions.map(p=>({label:esc(p.name),pnl:p.pnl})).sort((a,b)=>b.pnl-a.pnl);
  return `<div class="topMetrics walletStats">${stats.map(([k,v,c])=>`<div><small>${k}</small><b class="${c}">${v}</b></div>`).join('')}</div>
    <div class="panel" id="profitCalendar"></div>
    <div class="gainGrid"><div class="panel"><h3>${tr('P/L by strategy','各策略盈亏')}</h3>${gainBars(parts)}</div>
    <div class="panel"><h3>${tr('P/L by instrument','各标的盈亏')} ${tip('info',tr('Realized and unrealized, after fees. With more than ten, the five best and five worst are listed and the others are added up.','含已实现与浮动盈亏，已扣费用。超过十只时列出盈利和亏损各五只，其余合并为一行。'))}</h3>${w.symbols.length?gainBars(w.symbols.map(s=>({label:s.symbol?instrument(s.symbol,{[s.symbol]:s.name}):tr(`${s.count} others`,`其余 ${s.count} 只`),pnl:s.pnl}))):`<p class="none">${tr('No trades yet','暂无成交')}</p>`}</div></div>`;
}
async function walletLog(kind=walletView.kind){
  const v=walletView,turn={kind};
  // One page at a time, and only the latest request may add rows.
  if(v.turn?.kind===kind)return;
  v.turn=turn;
  if(kind!==v.kind)Object.assign(v,{kind,items:[],count:0});
  const box=$('walletLog'),more=box.querySelector('.more');
  const finish=box.childElementCount?null:loadingState(box);
  if(more)more.disabled=true;
  try{
    const got=await api(`/portfolio/history?offset=${v.items.length}${kind?'&kind='+kind:''}`).finally(finish);
    if(turn!==v.turn||!box.isConnected)return;
    v.items.push(...got.items);v.count=got.total;
  }catch(e){if(turn===v.turn){toast(e.message);if(more)more.disabled=false}return}
  finally{if(turn===v.turn)v.turn=null}
  const names={invest:['arrow',tr('Invest','投入策略')],redeem:['reply',tr('Sell and return','卖出收回')],cancel:['close',tr('Cancelled','取消投资')],buy:['',tr('Buy','买入')],sell:['',tr('Sell','卖出')]};
  const rows=v.items.map(i=>[i.date||tr('Next session','下一交易日'),`<span class="${i.kind==='buy'?'pos':i.kind==='sell'?'neg':''}">${names[i.kind][0]?ic(names[i.kind][0])+' ':''}${names[i.kind][1]}</span>`,i.symbol?instrument(i.symbol,{[i.symbol]:i.name}):'—',i.symbol?displayQuantity(i.quantity)+' × '+i.price.toFixed(2):'—',usd(i.value),i.symbol?usd(i.fee):'—',`<span class="strategyName">${esc(i.strategy)}</span>`]);
  $('walletLog').innerHTML=`<div class="bar"><div class="row presets">${[['',tr('All','全部')],['cash',tr('Money','资金')],['trade',tr('Trades','成交')]].map(([k,n])=>`<button class="${k===v.kind?'on':''}" aria-pressed="${k===v.kind}" onclick="walletLog('${k}')">${n}</button>`).join('')}</div><small>${v.count.toLocaleString('en-US')} ${tr('records','条记录')}</small></div>
    ${rows.length?plain([tr('Date','日期'),tr('Type','类型'),tr('Instrument','标的'),tr('Quantity × price','数量 × 价格')+' '+tip('info',quoteHint()+'\n'+proportionalHint()),tr('Amount','金额')+' USD',tr('Fee','费用')+' USD',tr('Strategy','策略')],rows):`<p class="none">${tr('No records yet','暂无记录')}</p>`}
    ${v.items.length<v.count?`<button class="more" onclick="walletLog()">${tr('Show more','显示更多')}</button>`:''}`;
}
// Round steps, and one unit with enough digits that no two labels are the same.
function axis(lo,hi){
  const raw=(hi-lo)/4,ten=10**Math.floor(Math.log10(raw)),step=Math.max(.01,[1,2,ten<.05?2:2.5,5,10].map(k=>k*ten).find(k=>k>=raw*.999));
  const ticks=[];
  for(let k=Math.floor(lo/step+1e-6);k<=Math.ceil(hi/step-1e-6);k++)ticks.push(k*step);
  const top=Math.max(...ticks.map(Math.abs)),digits=u=>[0,1,2,3].find(d=>{const n=step/u*10**d;return n>.99&&Math.abs(n-Math.round(n))<1e-6});
  const [unit,mark]=[[1e6,'M',3],[1e3,'k',2]].find(([u,,most])=>top>=u&&digits(u)<=most)||[1,''],d=digits(unit)??2;
  return {ticks,label:n=>(n<0?'-':'')+'$'+(Math.abs(n)/unit).toLocaleString('en-US',{minimumFractionDigits:n?d:0,maximumFractionDigits:n?d:0})+(n?mark:'')};
}
function paintWalletChart(){
  const box=$('walletChart'),w=wallet,all=moves(w),{chart,range}=walletView;
  const modes={total:tr('Total assets','总资产'),pnl:tr('Total P/L','累计盈亏'),day:tr('Daily P/L','每日盈亏')};
  const head=points=>`<div class="bar"><div class="row presets">${Object.entries(modes).map(([k,n])=>`<button class="${k===chart?'on':''}" aria-pressed="${k===chart}" onclick="walletView.chart='${k}';paintWalletChart()">${n}</button>`).join('')}</div>
    <div class="row presets">${points?presets.map(r=>`<button class="${r===range?'on':''}" aria-pressed="${r===range}" onclick="walletView.range='${r}';paintWalletChart()">${r==='All'?tr('All','全部'):r}</button>`).join(''):''}</div></div>`;
  if(!all.length){box.innerHTML=head(false)+`<div class="walletEmpty">${ic('chart')}<p>${tr('The curve starts with your first investment.','第一笔投资开始后显示资产曲线。')}</p></div>`;return}
  const from=windowStart(all.at(-1).date,range),pts=all.filter(p=>p.date>=from),v=pts.map(p=>p[chart]),base=chart==='total'?w.initial:0;
  // Keep the zero line in view for profit, so a gain never looks like a loss.
  let lo=Math.min(...v),hi=Math.max(...v);
  if(chart!=='total'){lo=Math.min(lo,0);hi=Math.max(hi,0)}
  if(hi-lo<.04){lo-=1;hi+=1}
  const {ticks,label}=axis(lo,hi),marks=ticks.map(label),left=10+Math.max(...marks.map(m=>m.length))*7;
  lo=ticks[0];hi=ticks.at(-1);
  const W=Math.max(280,box.clientWidth-parseFloat(getComputedStyle(box).paddingLeft)*2),H=W<500?170:260,x=i=>left+(pts.length>1?i/(pts.length-1):.5)*(W-left-2),y=n=>16+H-(n-lo)/(hi-lo)*H,path=v.map((n,i)=>(i?'L':'M')+x(i).toFixed(1)+' '+y(n).toFixed(1)).join('');
  const width=Math.max(1,(W-left-2)/pts.length*.7),shown=base>=lo&&base<=hi;
  box.innerHTML=head(true)+`<div class="walletRead" aria-live="off"></div><svg viewBox="0 0 ${W} ${H+48}" role="img" aria-label="${modes[chart]}">
    ${ticks.map((n,i)=>`<path stroke="var(--line)" d="M${left} ${y(n).toFixed(1)}H${W}"/><text x="0" y="${(y(n)+5).toFixed(1)}">${marks[i]}</text>`).join('')}
    ${chart==='day'?v.map((n,i)=>`<rect class="${n<0?'neg':'pos'}" x="${(x(i)-width/2).toFixed(1)}" y="${Math.min(y(n),y(0)).toFixed(1)}" width="${width.toFixed(1)}" height="${Math.max(.6,Math.abs(y(n)-y(0))).toFixed(1)}"/>`).join('')
      :`<defs><linearGradient id="walletFill" x2="0" y2="1"><stop stop-color="var(--blue)" stop-opacity=".2"/><stop offset="1" stop-color="var(--blue)" stop-opacity="0"/></linearGradient></defs><path fill="url(#walletFill)" d="${path}L${x(v.length-1)} ${16+H}L${x(0)} ${16+H}Z"/><path fill="none" stroke="var(--blue)" stroke-width="2.200" stroke-linejoin="round" d="${path}"/>${v.length===1?`<circle cx="${x(0)}" cy="${y(v[0])}" r="4" fill="var(--blue)"/>`:''}`}
    ${shown?`<path stroke="var(--faint)" stroke-dasharray="4 4" d="M${left} ${y(base).toFixed(1)}H${W}"/>`:''}<path class="at" stroke="var(--ink)" stroke-dasharray="3 4"/>
    <text x="${left}" y="${H+40}">${pts[0].date}</text><text x="${W}" y="${H+40}" text-anchor="end">${pts.at(-1).date}</text></svg>`;
  const svg=box.querySelector('svg'),read=box.querySelector('.walletRead');
  const show=i=>{const p=pts[i];read.innerHTML=`<span>${p.date}</span><span>${modes.total} <b>${usd(p.total)}</b></span><span>${modes.pnl} <b class="${signed(p.pnl)}">${gain(p.pnl)}</b></span><span>${modes.day} <b class="${signed(p.day)}">${gain(p.day)}</b></span>`};
  show(pts.length-1);
  svg.onpointermove=e=>{const r=svg.getBoundingClientRect(),i=Math.round(Math.max(0,Math.min(1,((e.clientX-r.left)/r.width*W-left)/(W-left-2)))*(pts.length-1));svg.querySelector('.at').setAttribute('d',`M${x(i)} 12V${16+H}`);show(i)};
  svg.onpointerleave=()=>{svg.querySelector('.at').removeAttribute('d');show(pts.length-1)};
}

let walletSize=innerWidth;
window.addEventListener('resize',()=>{if(innerWidth!==walletSize){walletSize=innerWidth;if($('walletChart')&&wallet)paintWalletChart()}});

// Investing and selling
async function openPaper(){
  const form=$('paperForm');
  form.hidden=false;form.scrollIntoView({block:'nearest'});
  try{
    const w=await api('/portfolio'),input=form.elements.amount;
    if(!form.isConnected)return;
    input.max=w.cash;
    if(+input.value>w.cash)input.value=Math.floor(w.cash);
    $('paperCash').innerHTML=`${tr('Available','可用')} <b>${usd(w.cash)}</b> ${rateTip(w)}`;
    $('paperShares').innerHTML=[.1,.25,.5,1].map(s=>`<button type="button" class="sb" ${w.cash*s<w.minimum?'disabled':''} data-share="${Math.floor(w.cash*s*100)/100}">${s===1?tr('All','全部'):s*100+'%'}</button>`).join('');
    $('paperShares').onclick=e=>{const b=e.target.closest('[data-share]');if(b){input.value=b.dataset.share;paintInvestment(form,w)}};
    form.oninput=()=>paintInvestment(form,w);paintInvestment(form,w);
  }catch(e){toast(e.message)}
}
// What the amount means for the account, before anything is bought.
function paintInvestment(form,w){
  const amount=+form.elements.amount.value,start=form.elements.start?.value,left=w.cash-amount,box=$('paperPreview');
  const upcoming=form.querySelector('.nextRebalance');
  if(upcoming)upcoming.hidden=!!start;
  const fault=!(amount>=w.minimum)?tr('At least ','至少投入 ')+usd(w.minimum,0):left<-.004?tr('More than the available cash','超过可用现金'):'';
  form.querySelector('button.dark').disabled=!!fault;
  if(fault){box.innerHTML=`<p class="bad">${ic('alert')}${fault}</p>`;return}
  const other=w.total-w.cash,part=(value,color,label)=>value>0?`<i style="flex:${value};background:${color}" data-tip="${esc(label)} · ${usd(value,0)} · ${percentPlain(value/w.total)}"></i>`:'';
  const fact=(label,body)=>`<div><small>${label}</small><b>${body}</b></div>`;
  const drawdown=Math.abs(Number(form.dataset.drawdown)),rate=(drawdown*100).toFixed(1)+'%';
  const value=usd(amount,0),loss='$'+(amount*drawdown).toLocaleString('en-US',{maximumSignificantDigits:3});
  const risk=Number.isFinite(drawdown)?tr(`Historical max drawdown ${rate}, about ${loss} on a market value of ${value}.`,`历史最大回撤 ${rate}，市值 ${value} 时约合 ${loss}`):'';
  box.innerHTML=`<div class="walletSplit" role="img" aria-label="${tr('Where the money would be','投资后的资金分布')}">${part(other,'var(--faint)',tr('Other investments','其他投资'))}${part(amount,'var(--blue)',tr('This investment','本次投入'))}${part(left,'var(--edge)',tr('Available cash','可用现金'))}</div>
    <div class="walletFacts">${fact(tr('Share of total assets','占总资产'),percentPlain(amount/w.total))}${fact(tr('Cash afterwards','投资后可用现金'),usd(Math.max(0,left)))}${fact(tr('In yuan','折合人民币'),'¥'+(amount*w.rate).toLocaleString('en-US',{maximumFractionDigits:0}))}${fact(tr('Starts','开始时间'),start||tr('Next session','下一交易日'))}</div>${risk?`<small>${risk}</small>`:''}`;
}
async function redeemPaper(id,day,value,back){
  if(!confirm(day?tr(`Sell everything at the close of ${day}?`,`按 ${day} 收盘价全部卖出？`)+'\n\n'+[[tr('Market value','市值'),value],[tr('Fees and slippage','交易费用和滑点'),back-value],[tr('Returned to your cash','回到可用现金'),back]].map(([k,n])=>k+tr(': ','：')+usd(n)).join('\n'):tr('Cancel this investment and return ','取消这笔投资，退回 ')+usd(value)+tr('?','？')))return;
  try{
    const got=await api('/papers/'+id+'/redeem',null);
    toast(usd(got.proceeds)+tr(' returned to your cash',' 已回到可用现金'));
    go('My Pilot');
  }catch(e){toast(e.message)}
}

// Calendar and chart use the same account history. Do not sum floating-point dollars.
async function loadCalendar(){
  const box=$('profitCalendar');
  if(!box||box.dataset.loaded)return;
  box.dataset.loaded='1';
  try{
    const {items,sessions}=await api('/portfolio/history?kind=pnl').finally(loadingState(box,'compact'));
    if(!box.isConnected||!items.length)return;
    const dayMap=new Map(items.map(i=>[i.date,i])),market=new Set(sessions);
    const months=new Map();
    for(const i of items){
      const key=i.date.slice(0,7);
      if(!months.has(key))months.set(key,{base:Math.round(i.total*100)-Math.round(i.pnl*100),cents:0});
      months.get(key).cents+=Math.round(i.pnl*100);
    }
    const first=items[0].date.slice(0,7),last=items.at(-1).date.slice(0,7);
    let month=last,monthly=false,chosen='';
    const pad=n=>String(n).padStart(2,'0');
    // Seven columns leave no room for the full amount on a phone. A tap shows it.
    const short=new Intl.NumberFormat('en',{notation:'compact',maximumFractionDigits:1,signDisplay:'exceptZero'}),brief=n=>short.format(Math.abs(n)<.005?0:n);
    function draw(){
      const [y,m]=month.split('-').map(Number),year=String(y);
      const period=monthly?year:month,cut=period.length;
      const cells=[],closed=tr('Market closed','休市'),none=tr('No data','无数据');
      if(!monthly){
        for(const label of tr('Mo Tu We Th Fr Sa Su','一 二 三 四 五 六 日').split(' '))cells.push(`<small>${label}</small>`);
        for(let n=(new Date(y,m-1,1).getDay()+6)%7;n;n--)cells.push('<span></span>');
      }
      const count=monthly?12:new Date(y,m,0).getDate();
      let sum=0;
      for(let n=1;n<=count;n++){
        const key=period+'-'+pad(n),label=monthly?tr(new Date(y,n-1,1).toLocaleString('en',{month:'short'}),n+'月'):n;
        const row=monthly?months.get(key):dayMap.get(key);
        if(!row){
          const shut=!monthly&&!market.has(key)&&((key>=sessions[0]&&key<=sessions.at(-1))||[0,6].includes(new Date(y,m-1,n).getDay()));
          cells.push(`<span class="calBlank"><small>${label}</small><span>${shut?closed:none}</span><i>${shut?tr('Shut','休市'):tr('None','无数据')}</i></span>`);continue;
        }
        const cents=monthly?row.cents:Math.round(row.pnl*100),value=cents/100;
        const rate=monthly?(row.base?cents/row.base:null):row.rate;
        sum+=cents;
        cells.push(`<button data-period="${key}" aria-pressed="${chosen===key}" class="sb ${signed(value)}"><small>${label}</small><b>${gain(value)}</b><i>${brief(value)}</i>${rate==null?'':`<span>${percentShort(rate)}</span>`}</button>`);
      }
      box.innerHTML=`<div class="bar"><h3>${tr('P/L calendar','盈亏日历')} · USD</h3><div class="row presets">${[tr('Daily','按日'),tr('Monthly','按月')].map((s,i)=>`<button data-monthly="${i}" class="${monthly===!!i?'on':''}" aria-pressed="${monthly===!!i}">${s}</button>`).join('')}</div></div>
        <div class="row calRange"><button class="ib" data-step="-1" aria-label="${tr('Previous','上一期')}" ${period<=first.slice(0,cut)?'disabled':''}>${ic('left')}</button><b>${period}</b><button class="ib" data-step="1" aria-label="${tr('Next','下一期')}" ${period>=last.slice(0,cut)?'disabled':''}>${ic('right')}</button><strong class="${signed(sum)}">${gain(sum/100)}</strong></div>
        <div class="pnlGrid ${monthly?'byMonth':''}">${cells.join('')}</div><div id="pnlSplit" aria-live="polite"></div>`;
      box.onclick=async e=>{
        const b=e.target.closest('button');if(!b)return;
        const {step,period:key,monthly:mode}=b.dataset;
        if(!monthly&&key){
          chosen=key;
          box.querySelectorAll('[data-period]').forEach(x=>x.setAttribute('aria-pressed',String(x===b)));
          const out=$('pnlSplit');
          const finish=loadingState(out,'compact');
          try{
            const d=await api('/portfolio/history?kind=pnl&day='+key).finally(finish);
            if(!out.isConnected||key!==chosen)return;
            out.innerHTML=`<div class="bar"><b>${key}</b><b>${gain(d.pnl)}</b></div>`+d.items.map(p=>`<div class="bar"><span class="strategyName">${esc(p.strategy)} <small>· ${esc(p.paper.slice(-6))}</small></span><b class="${signed(p.pnl)}">${gain(p.pnl)}</b></div>`).join('');
          }catch(err){if(chosen===key)out.textContent=err.message}
          return;
        }
        chosen='';
        if(key){month=key;monthly=false}
        if(mode!=null)monthly=!!Number(mode);
        if(step){
          const d=new Date(y,m-1+Number(step)*(monthly?12:1),1);
          month=d.getFullYear()+'-'+pad(d.getMonth()+1);
        }
        if(month<first)month=first;if(month>last)month=last;
        draw();
        (box.querySelector(step?`[data-step="${step}"]:enabled`:`[data-monthly="${+monthly}"]`)||box.querySelector('[data-step]:enabled'))?.focus({preventScroll:true});
      };
    }
    draw();
  }catch(e){delete box.dataset.loaded;box.textContent=e.message}
}
