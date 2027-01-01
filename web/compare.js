// Backtest history, and up to five results over the same days.
'use strict';
const comparedMost=5;
// Results waiting to be compared: {key,name,sub,color}. Keys are s:<strategy> or b:<backtest>.
let basket=[],compareKeys=[],openTab=null;
const compareView={mode:'nav',range:'All',data:null,turn:null,slots:new Map()};
const validKeys=text=>/^[bs]:[a-z0-9_-]{1,36}(,[bs]:[a-z0-9_-]{1,36}){0,4}$/.test(text||'')?[...new Set(text.split(','))]:[];
const paramText=p=>Object.entries(p||{}).map(([k,n])=>k+' '+n).join(' · ');

function pickButton(key,name,sub,color){
  const on=basket.some(b=>b.key===key),label=on?tr('Remove from comparison','移出对比'):tr('Add to comparison','加入对比');
  return `<button type="button" class="ib pick ${on?'on':''}" data-key="${key}" data-name="${esc(name)}" data-sub="${esc(sub)}" data-color="${color}" aria-pressed="${on}" aria-label="${label}" data-tip="${label}" onclick="event.stopPropagation();pickToggle(this)">${ic(on?'check':'compare')}</button>`;
}
// The result a strategy row stands for: the shared one, or the latest own run.
function pickOf(v){
  const of=(key,sub)=>({key,name:v.name,sub:sub+'v'+v.revision,color:glyph(v)});
  if(isPublic(v))return v.shared?of('s:'+v.id,tr('Shared','共享')+' · '):null;
  return v.latest?.status==='succeeded'?of('b:'+v.latest.id,''):null;
}
function pickFor(v){const p=pickOf(v);return p?pickButton(p.key,p.name,p.sub,p.color):''}
function pickToggle(b){
  const {key,name,sub,color}=b.dataset;
  if(basket.some(x=>x.key===key))basket=basket.filter(x=>x.key!==key);
  else if(basket.length>=comparedMost)return toast(tr('Up to five results at a time','最多同时对比 5 项'));
  else basket.push({key,name,sub,color:+color});
  hideTip();paintBasket();
}
function paintBasket(){
  document.querySelectorAll('.pick').forEach(b=>{
    const on=basket.some(x=>x.key===b.dataset.key),label=on?tr('Remove from comparison','移出对比'):tr('Add to comparison','加入对比');
    if(b.classList.contains('on')!==on)b.innerHTML=ic(on?'check':'compare');
    b.classList.toggle('on',on);b.setAttribute('aria-pressed',String(on));b.setAttribute('aria-label',label);b.dataset.tip=label;
  });
  const box=$('basket');
  box.hidden=!basket.length||page==='Compare';
  if(box.hidden)return;
  box.innerHTML=`<div class="chosenList">${basket.map((x,i)=>`<span class="chosenItem">${tile(x.color)}<span class="strategyName">${esc(x.name)}<small>${esc(x.sub)}</small></span><button type="button" class="ib" aria-label="${tr('Remove','移除')}" onclick="basket.splice(${i},1);paintBasket()">${ic('close')}</button></span>`).join('')}</div>
    <button type="button" class="sb cta" ${basket.length<2?'disabled':''} onclick="openCompare(basket.map(x=>x.key))">${ic('compare')}${tr('Compare','对比')} ${basket.length}</button>`;
}
function openCompare(keys){
  compareKeys=keys;compareView.range='All';basket=[];go('Compare');
}

// History. One list per place: the whole one in My Pilot, one strategy in Studio.
const runsView={favorite:false,q:'',items:[],more:false,turn:null};
const runTime=r=>`<time datetime="${esc(r.created)}" title="${esc(new Date(r.created).toLocaleString(currentLang))}">${ago(r.created)}</time>`;
const runPick=r=>r.status==='succeeded'?pickButton('b:'+r.id,r.name,`v${r.revision} · ${r.inputs.start} — ${r.inputs.end}${Object.keys(r.inputs.params).length?' · '+paramText(r.inputs.params):''}`,hash(r.color_id)%colors.length):'';
function runsArea(){
  return `<section class="live" id="area-runs" hidden><div class="bar dirTools"><label class="field">${ic('search')}<input id="runSearch" maxlength="100" value="${esc(runsView.q)}" placeholder="${tr('Strategy or note','策略或备注')}" oninput="clearTimeout(runsView.timer);runsView.timer=setTimeout(()=>loadRuns(this.value),250)"></label>
    <div class="row"><button class="ib" id="onlyStars" aria-pressed="${runsView.favorite}" aria-label="${tr('Favorites only','只看收藏')}" data-tip="${tr('Favorites only','只看收藏')}" onclick="runsView.favorite=!runsView.favorite;this.setAttribute('aria-pressed',runsView.favorite);loadRuns($('runSearch').value)">${ic('star')}</button>${tip('info',tr('Your own backtests, newest first. Open one to see its daily holdings, or add several to a comparison.','你运行过的回测，最近的在前。点击查看当时的结果，也可以选几条一起对比。'))}</div></div><div id="runRows"></div></section>`;
}
async function loadRuns(q){
  const v=runsView,fresh=q!==undefined,turn={};
  if(!fresh&&v.turn)return;
  v.turn=turn;
  if(fresh)v.q=q;
  const finish=fresh?loadingState($('runRows')):null;
  try{
    const got=await api('/backtests?q='+encodeURIComponent(v.q)+(v.favorite?'&favorite=true':'')+(fresh?'':'&before='+v.items.at(-1).id)).finally(finish);
    if(turn!==v.turn||!$('runRows'))return;
    v.items=fresh?got.items:[...v.items,...got.items];v.more=got.more;
    paintRuns();
  }catch(e){if(turn===v.turn)toast(e.message)}
  finally{if(turn===v.turn)v.turn=null}
}
function paintRuns(){
  const {items,more,q}=runsView,f=performanceFields(),text=r=>paramText(r.inputs.params);
  $('runRows').innerHTML=!items.length?q||runsView.favorite?`<p class="none">${tr('No matches','没有匹配的回测')}</p>`:emptyPortfolio(tr('Backtests you run in Studio are kept here.','在工作台运行过的回测会保存在这里。'))
    :`<div class="rows runs">${rowHead(tr('Strategy','策略'),tr('NAV','走势'),tr('Range','回测区间'),f.cumulative,f.max_drawdown,f.sharpe,tr('Run','运行时间'),'')}${items.map((r,n)=>{
      const color=hash(r.color_id)%colors.length,m=r.metrics?.full||r.metrics,old=r.runnable===false,open=!!(r.strategy_id||m);
      const id=`<div class="sid">${tile(color)}<div class="identity"><button class="planname strategyName" ${open?'':'disabled'}>${esc(r.name)}</button><small>v${r.revision}${text(r)?' · '+esc(text(r)):''}${r.strategy_id?'':tip('lock',tr('Strategy withdrawn. Open the saved result or compare it.','策略已撤回，可查看或对比已保存的结果。'),'warn')}${old?' · '+tr('Legacy engine · read only','旧引擎，不能再运行'):''}</small>
        ${runNotes(r,n)}</div></div>`;
      const range=rowCell(tr('Range','回测区间'),`<span class="span">${r.inputs.start}<i> — </i><br>${r.inputs.end}</span>`,'when'),go=`<div class="cell go">${runPick(r)}</div>`,time=rowCell(tr('Run','运行时间'),runTime(r),'ran');
      return `<article class="rowItem ${m?'':'waiting'}" ${open?`style="cursor:pointer" onclick="if(!event.target.closest('.tip'))openRun(runsView.items[${n}])"`:'style="cursor:default"'}>${id}${m?`<div class="cell spark">${miniature(r,m.cumulative)}</div>${range}${rowCell(f.cumulative,`<b class="${signed(m.cumulative)}">${percentShort(m.cumulative)}</b>`,'key')}${rowCell(f.max_drawdown,percentShort(m.max_drawdown))}${rowCell(f.sharpe,metricShort('sharpe',m.sharpe))}`
        :`<div class="cell spark"></div>${range}<div class="cell state ${r.status==='failed'?'bad':''}">${stateLabel(r.status)}${r.error?' '+tip('alert',r.error,'warn'):''}</div>`}${time}${go}</article>`}).join('')}</div>${more?`<button class="more" onclick="loadRuns()">${tr('Show more','显示更多')}</button>`:''}`;
}
function runNotes(r,n,list='runsView'){
  const item=list+'.items['+n+']';
  return `<div class="runNotes" onclick="event.stopPropagation()">${iconButton('star',r.favorite?tr('Unfavorite','取消收藏'):tr('Favorite','收藏'),`updateRun(${item},{favorite:${!r.favorite}})`,r.favorite?'starred':'')}${iconButton('edit',tr('Private note','私人备注'),`noteRun(${item})`)}<span title="${esc(r.memo||'')}">${esc(r.memo||'')}</span></div>`;
}
async function updateRun(run,body,form){
  try{
    await api('/backtests/'+run.id,body,'PATCH');
    if(form?.isConnected)$('modal').close();
    for(const v of [runsView,strategyRuns]){
      const item=v.items.find(i=>i.id===run.id);
      if(!item)continue;
      Object.assign(item,body);
      if(v===strategyRuns)paintStrategyRuns();
      else if($('runRows')){
        if((v.favorite&&!item.favorite)||v.q)await loadRuns(v.q);
        else paintRuns();
      }
    }
  }catch(e){toast(e.message)}
}
function noteRun(run){
  const d=$('modal');
  d.innerHTML=`${dialogHead(tr('Private note','私人备注'))}<form><label>${esc(run.name)}<textarea name="memo" rows="5" placeholder="${tr('Up to 200 characters','最多 200 字')}">${esc(run.memo||'')}</textarea></label><button class="dark">${tr('Save','保存')}</button></form>`;
  d.querySelector('form').onsubmit=e=>{
    e.preventDefault();
    const field=e.target.elements.memo;
    field.setCustomValidity([...field.value].length>200?tr('Up to 200 characters','最多 200 字'):'');
    field.oninput=()=>field.setCustomValidity('');
    if(field.reportValidity())updateRun(run,{memo:field.value.trim()},e.target);
  };
  d.showModal();d.querySelector('textarea').focus();
}
// Shows an earlier run in Studio with the settings it used.
async function openRun(r){
  if(r.status==='succeeded'&&(!r.strategy_id||r.runnable===false)){
    pilot='run-'+r.id;
    return go('My Pilot',true);
  }
  if(page!=='Studio'||ws.v?.id!==r.strategy_id){
    ws.want=r;return showPilot(r.strategy_id,true);
  }
  const serial=viewSerial;
  ws.want=null;
  const form=$('paramsForm');
  for(const [k,n] of Object.entries({...r.inputs.params,start:r.inputs.start,end:r.inputs.end}))if(form.elements[k])form.elements[k].value=n;
  form.oninput();
  studioActions.panel('test');
  if(r.status!=='succeeded'){
    // Another run's figures below would look like the result of this one.
    ws.shown=null;$('runOutput').innerHTML='';
    $('jobState').textContent=stateLabel(r.status)+(r.error?' · '+r.error:'');
    $('runLabel').innerHTML=`<b>v${r.revision}</b><span>${r.inputs.start} — ${r.inputs.end}</span>${ws.last?sb('result:'+ws.last.key,tr('Latest result','查看最近结果')):''}`;
    return;
  }
  try{
    if(!ws.runs.has(r.id)){
      const result=await api('/backtests/'+r.id+'/result');
      if(serial!==viewSerial)return;
      ws.runs.set(r.id,{key:r.id,job:r,result,revision:r.revision,version:r.version_id});
    }
    showRun(ws.runs.get(r.id));$('runLabel').scrollIntoView({block:'nearest'});
  }catch(error){
    if(serial!==viewSerial)return;
    if(interrupted(error))resultUnavailable($('jobState'),()=>openRun(r));else watchError(error,serial);
  }
}
const strategyRuns={items:[],more:false};
const runsFold=()=>`<details class="fold runsFold" id="runsFold" ontoggle="if(this.open)loadStrategyRuns()"><summary>${ic('clock')}<b>${tr('Backtest history','回测历史')}</b>${ic('down')}</summary><div class="runList"></div></details>`;
async function loadStrategyRuns(more){
  const box=$('runsFold')?.querySelector('.runList'),serial=viewSerial,v=strategyRuns;
  if(!box)return;
  try{
    const finish=more?null:loadingState(box,'compact');
    const got=await api('/backtests?strategy='+ws.v.id+(more?'&before='+v.items.at(-1).id:'')).finally(finish);
    if(serial!==viewSerial)return;
    v.items=more?[...v.items,...got.items]:got.items;v.more=got.more;
    paintStrategyRuns();
  }catch(e){if(serial===viewSerial)box.textContent=e.message}
}
function paintStrategyRuns(){
    const box=$('runsFold')?.querySelector('.runList'),v=strategyRuns;
    if(!box)return;
    box.innerHTML=v.items.map((r,n)=>{
      const m=r.metrics?.full||r.metrics;
      return `<div class="runLine"><button type="button" class="sb" onclick="openRun(strategyRuns.items[${n}])"><b>v${r.revision}</b><span>${r.inputs.start} — ${r.inputs.end}<small>${esc(paramText(r.inputs.params))}</small></span>${m?`<b class="${signed(m.cumulative)}">${percentShort(m.cumulative)}</b><span>${percentShort(m.max_drawdown)}</span>`:`<span class="wide ${r.status==='failed'?'bad':''}">${stateLabel(r.status)}</span>`}${runTime(r)}</button>${runPick(r)}</div>${runNotes(r,n,'strategyRuns')}`}).join('')
      ||`<p class="none">${tr('No backtest yet','还没有回测')}</p>`;
    if(v.more)box.insertAdjacentHTML('beforeend',`<button class="more" onclick="loadStrategyRuns(true)">${tr('Show more','显示更多')}</button>`);
}

// Comparison page
function compareSlots(keys){
  const {slots}=compareView;
  // A result keeps its colour and number while others come and go.
  for(const k of [...slots.keys()])if(!keys.includes(k))slots.delete(k);
  for(const k of keys)if(!slots.has(k))slots.set(k,[0,1,2,3,4].find(n=>![...slots.values()].includes(n)));
}
const slotMark=key=>{const n=compareView.slots.get(key);return `<i class="slot" style="background:var(--c${n+1})">${n+1}</i>`};
async function comparePage(serial){
  const app=$('app'),v=compareView,keys=compareKeys;
  const finish=loadingState(app,'detail');
  try{
    if(!feed.asof)feed=await api('/daily');
    await finish();
    if(serial!==viewSerial)return;
    v.data=null;compareSlots(keys);
    app.innerHTML=`<section class="live detail comparePage"><div class="detailTop">${iconButton('back',tr('Back','返回'),'compareBack()')}<div><h2>${tr('Compare results','对比')}</h2></div>
      <div class="row actions">${keys.length<comparedMost?`<button onclick="comparePicker()">${ic('plus')}${tr('Add','添加')}</button>`:''}</div></div><div id="compareBody"></div></section>`;
    if(keys.length<2){
      $('compareBody').innerHTML=`<div class="panel emptyPortfolio">${ic('compare')}<p>${tr('Choose two to five results to see them over the same days.','选择 2 至 5 项结果，在相同日期内对比。')}</p><button class="dark" onclick="comparePicker()">${ic('plus')}${tr('Choose','选择')}</button></div>`;
      return;
    }
    await loadCompare(serial);
  }catch(e){await finish();showError(e,serial)}
}
function compareBack(){if(history.length>1)history.back();else go('Explore')}
async function loadCompare(serial=viewSerial,range=compareView.range){
  const v=compareView,turn=v.turn={},bounds=v.data?.bounds;
  const start=range==='All'||!bounds?'':range==='OOS'?v.data.oos_start:windowStart(bounds.end,range);
  try{
    const finish=v.data?null:loadingState($('compareBody'),'detail');
    const got=await api('/comparison?items='+compareKeys.join(',')+(start?'&start='+start:'')).finally(finish);
    if(serial!==viewSerial||turn!==v.turn)return;
    v.data=got;v.range=start?range:'All';
    paintCompare();
  }catch(e){
    if(serial!==viewSerial||turn!==v.turn)return;
    if(v.data)return toast(e.message);
    if(interrupted(e)&&v.completed===compareKeys)return resultUnavailable($('compareBody'),()=>comparePage(serial));
    const text={404:tr('One of these results is no longer available.','其中一项结果已不可用。'),409:e.message==='No common trading days'?tr('These results have no trading days in common.','这些结果没有重叠的交易日。'):tr('One of these backtests has no result.','其中一项回测没有结果。')}[e.status];
    if(!text)throw e;
    $('compareBody').innerHTML=`<div class="panel emptyPortfolio">${ic('alert')}<p>${text}</p><button class="dark" onclick="changeCompare([]);comparePicker()">${tr('Choose again','重新选择')}</button></div>`;
  }
}
function changeCompare(keys){
  compareKeys=keys;compareView.range='All';
  // One step in the browser history, so Back leaves the page instead of undoing each change.
  history.replaceState(null,'','#Compare'+(keys.length?'/'+keys.join(','):''));
  return render();
}
function paintCompare(){
  const v=compareView,d=v.data,f=performanceFields(),items=d.items;
  const names={benchmark:tr('benchmark','基准'),fees:tr('fees','费率'),slippage:tr('slippage','滑点'),cash:tr('starting cash','初始资金'),accounting:tr('accounting','计算口径'),data:tr('market data','行情数据')};
  const uneven=items.some(i=>i.start!==items[0].start||i.end!==items[0].end),notes=[];
  const legacy=items.some(i=>i.runnable===false);
  if(legacy)notes.push(tr('Legacy engine · read only','旧引擎，不能再运行'));
  if(d.differs.length)notes.push(tr('Different settings: ','设置不同：')+d.differs.map(k=>names[k]).join(tr(', ','、')));
  if(uneven)notes.push(tr('Different ranges, common days shown','区间不同，仅对比共同日期'));
  const rows=['cumulative','annualized','excess','max_drawdown','sharpe','volatility','calmar','annual_turnover','cost_initial','trades'];
  const labels={...f,annual_turnover:tr('Annual turnover','年化换手率'),cost_initial:tr('Cost / capital','成本占初始资金'),trades:tr('Trades','成交笔数')};
  const low=['volatility','cost_initial'],plain=['annual_turnover','cost_initial','volatility'];
  const show=(k,n)=>n==null?'—':k==='trades'?n.toLocaleString('en-US'):plain.includes(k)?percentPlain(n):metricShort(k,n);
  const best=k=>{
    if(['trades','annual_turnover'].includes(k))return null;
    // Never trading is not low risk, it is no result.
    const all=items.filter(i=>i.metrics.trades).map(i=>i.metrics[k]).filter(n=>n!=null);
    if(all.length<2)return null;
    const top=low.includes(k)?Math.min(...all):Math.max(...all);
    return all.every(n=>n===top)?null:top;
  };
  $('compareBody').innerHTML=`<div class="compared">${items.map(i=>`<div class="panel comparedItem">${slotMark(i.key)}<div class="identity"><button class="planname strategyName" ${i.strategy_id?`onclick="showPilot('${i.strategy_id}'${i.shared?'':',true'})"`:'disabled'}>${esc(i.name)}</button><small>${i.shared?tr('Shared','共享'):tr('My run','个人回测')} · v${i.revision}${paramText(i.params)?' · '+esc(paramText(i.params)):''}</small></div><button type="button" class="ib" data-tip="${tr('Remove','移除')}" aria-label="${tr('Remove','移除')}" onclick="changeCompare(compareKeys.filter(k=>k!=='${i.key}'))">${ic('close')}</button></div>`).join('')}</div>
    ${notes.length?`<div class="compareNote ${d.differs.length?'warn':''}">${ic(d.differs.length?'alert':'info')}<span>${notes.join(tr('. ','；'))}</span>${tip('info',tr('A run that started earlier may already hold positions on the first common day. Reruns align dates and starting cash. Each market keeps its fees and benchmark rules.','较早开始的回测在共同区间的第一天可能已有持仓。重新回测会对齐日期和初始资金，费用和基准仍按各自市场规则计算。'))}<button id="evenRun" ${legacy?'disabled':''} onclick="evenOut()">${ic('play')}${tr('Run again with the same settings','按相同设置重新回测')}</button><small id="evenState" role="status"></small></div>`:''}
    <div class="panel walletChart compareChart" id="compareChart"></div>
    <div class="panel compareTable"><div class="bar"><b>${tr('Aligned metrics','对齐指标')}</b>${downloadButton('compare')}</div><div class="scroll"><table><thead><tr><th>${tr('Metric','指标')} ${tip('info',tr(`Calculated for ${d.start} — ${d.end}, ${d.dates.length-1} trading days. The best figure in a row is highlighted.`,`按 ${d.start} — ${d.end} 共 ${d.dates.length-1} 个交易日计算，每行较好的数值会突出显示。`))}</th>${items.map(i=>`<th>${slotMark(i.key)}<span class="strategyName">${esc(i.name)}</span></th>`).join('')}</tr></thead>
      <tbody>${rows.map(k=>{const top=best(k);return `<tr><td>${metricLabel(k,labels[k],items.map(item=>item.metrics[k]))}</td>${items.map(i=>`<td class="${top!=null&&i.metrics.trades&&i.metrics[k]===top?'best':''}">${show(k,i.metrics[k])}</td>`).join('')}</tr>`}).join('')}</tbody></table></div></div>
    <div id="overlap" class="panel compareTable" aria-live="polite"></div>
    <details class="fold"><summary>${ic('link')}<b>${tr('Correlation of daily returns','日收益相关性')}</b>${ic('down')}</summary><div class="scroll"><table class="correlation"><thead><tr><th></th>${items.map(i=>`<th>${slotMark(i.key)}</th>`).join('')}</tr></thead><tbody>${items.map((i,a)=>`<tr><th>${slotMark(i.key)}<span class="strategyName">${esc(i.name)}</span></th>${d.correlation[a].map((n,b)=>`<td ${n==null||a===b?'':`style="--a:${(Math.abs(n)*45).toFixed(0)}%"`}>${a===b?'':n==null?'—':n.toFixed(2)}</td>`).join('')}</tr>`).join('')}</tbody></table></div>
      <p class="muted">${tr('Close to 1: they rise and fall together. Close to 0: little connection, so holding both spreads risk more.','接近 1 表示同涨同跌，接近 0 表示关联较小，组合持有更能分散风险。')}</p></details>`;
  if(v.repeat?.signal===tracking.signal&&$('evenRun')){
    $('evenRun').disabled=true;$('evenState').textContent=v.repeat.text;
  }
  paintCompareChart();paintOverlap();
}
function paintCompareChart(){
  const box=$('compareChart'),v=compareView,d=v.data;
  if(!box||!d)return;
  const falls=a=>{let top=a[0];return a.map(n=>(n/(top=Math.max(top,n))-1)*100)},gains=a=>a.map(n=>(n-1)*100),shape=v.mode==='nav'?gains:falls;
  const bases=[...new Map(d.items.map(i=>[i.benchmark,i])).values()];
  const lines=[...d.items.map(i=>({key:i.key,color:`var(--c${v.slots.get(i.key)+1})`,label:v.slots.get(i.key)+1,y:shape(i.nav)})),...bases.map(i=>({key:'',color:bases.length===1?'var(--benchmark)':`var(--c${v.slots.get(i.key)+1})`,label:i.benchmark,y:shape(i.base)}))];
  const all=lines.flatMap(l=>l.y);
  let lo=Math.min(0,...all),hi=Math.max(0,...all);
  if(hi-lo<.04)hi=lo+.04;
  const {ticks}=axis(lo,hi),step=ticks[1]-ticks[0],digits=[0,1,2].find(k=>Math.abs(step*10**k-Math.round(step*10**k))<1e-6)??2,marks=ticks.map(n=>n.toFixed(digits)+'%'),left=10+Math.max(...marks.map(m=>m.length))*7;
  lo=ticks[0];hi=ticks.at(-1);
  const W=Math.max(280,box.clientWidth-parseFloat(getComputedStyle(box).paddingLeft)*2),H=W<500?210:320,right=24,n=d.dates.length,x=i=>left+i/(n-1)*(W-left-right),y=k=>16+H-(k-lo)/(hi-lo)*H;
  const boundary=d.oos_start?d.dates.findIndex(day=>day>d.oos_start):-1;
  const cut=boundary>0?x(boundary-.5):null;
  const within=range=>range==='OOS'?!!d.oos_start:rangeFits(d.bounds.start,d.bounds.end,range);
  const ends=lines.filter(l=>l.key).map(l=>({l,at:y(l.y.at(-1))})).sort((a,b)=>a.at-b.at);
  // Numbers at the line ends are pushed apart so none covers another.
  ends.forEach((e,i)=>{if(i)e.at=Math.max(e.at,ends[i-1].at+17)});
  for(let i=ends.length-1,limit=16+H;i>=0;i--){ends[i].at=Math.min(ends[i].at,limit);limit=ends[i].at-17}
  const button=(on,act,label,hint='')=>`<button class="${on?'on':''}" aria-pressed="${on}" ${hint?`data-tip="${hint}"`:''} onclick="${act}">${label}</button>`;
  box.innerHTML=`<div class="bar"><div class="row presets">${[['nav',tr('Return','累计收益')],['fall',tr('Drawdown','回撤')]].map(([k,t])=>button(v.mode===k,`compareView.mode='${k}';paintCompareChart()`,t)).join('')}</div>
    <div class="row presets">${['1M','3M','6M','1Y','3Y','OOS','All'].filter(within).map(r=>button(v.range===r,`loadCompare(viewSerial,'${r}')`,r==='All'?tr('All','全部'):r==='OOS'?tr('OOS','样本外'):r,r==='OOS'?tr('After the design cut-off of every strategy, ','所有策略的样本外分界日之后，')+d.oos_start:'')).join('')}</div></div>
    <div class="walletRead"></div><svg viewBox="0 0 ${W} ${H+48}" role="img" aria-label="${tr('Results over the same days','相同日期内的走势对比')}">
    ${ticks.map((t,i)=>`<path stroke="${Math.abs(t)<1e-9?'var(--edge)':'var(--line)'}" d="M${left} ${y(t).toFixed(1)}H${W-right}"/><text x="0" y="${(y(t)+5).toFixed(1)}">${marks[i]}</text>`).join('')}
    ${cut===null?'':`<rect x="${cut}" y="16" width="${W-right-cut}" height="${H}" fill="var(--teal)" opacity=".08"/><path class="oosMark" d="M${cut} 16v${H}" stroke="#cd8538" stroke-width="2" stroke-dasharray="6 4"/><text x="${Math.min(W-right-84,Math.max(left,cut-35))}" y="12">${d.oos_start}</text>`}
    ${[...lines].reverse().map(l=>`<path fill="none" stroke="${l.color}" stroke-width="2" stroke-linejoin="round" ${l.key?'':'stroke-dasharray="5 4"'} d="${l.y.map((k,i)=>(i?'L':'M')+x(i).toFixed(1)+' '+y(k).toFixed(1)).join('')}"/>`).join('')}
    ${ends.map(e=>`<circle cx="${W-10}" cy="${e.at.toFixed(1)}" r="8" fill="${e.l.color}"/><text class="slotText" x="${W-10}" y="${(e.at+4).toFixed(1)}" text-anchor="middle">${e.l.label}</text>`).join('')}
    <path class="at" stroke="var(--ink)" stroke-dasharray="3 4"/>
    <text x="${left}" y="${H+40}">${d.start}</text><text x="${W-right}" y="${H+40}" text-anchor="end">${d.end}</text></svg>`;
  const svg=box.querySelector('svg:not(.icon)'),read=box.querySelector('.walletRead');
  const show=i=>{read.innerHTML=`<span>${d.dates[i]}</span>`+lines.map(l=>`<span>${l.key?slotMark(l.key):`<i class="dash"></i>${instrument(l.label)} `}<b>${(l.y[i]>0?'+':'')+l.y[i].toFixed(2)}%</b></span>`).join('')+(d.synthetic?`<b class="warning">${tr('Synthetic data','合成数据')}</b>`:'')};
  show(n-1);
  svg.onpointermove=e=>{const r=svg.getBoundingClientRect(),i=Math.round(Math.max(0,Math.min(1,((e.clientX-r.left)/r.width*W-left)/(W-left-right)))*(n-1));svg.querySelector('.at').setAttribute('d',`M${x(i)} 12V${16+H}`);show(i)};
  svg.onpointerleave=()=>{svg.querySelector('.at').removeAttribute('d');show(n-1)};
}
let compareSize=innerWidth;
window.addEventListener('resize',()=>{if(innerWidth!==compareSize){compareSize=innerWidth;if($('compareChart'))paintCompareChart()}});
// Runs every strategy again over the common days with today's settings, then compares those runs.
async function evenOut(){
  if(!account)return trialAction(evenOut);
  if(page!=='Compare'||!$('evenRun')||$('evenRun').disabled)return;
  const {bounds,items}=compareView.data,signal=stopTracking();
  const progress=done=>`${done} / ${items.length} · ${tr('you can leave, the runs are kept in the history','可以离开，结果会保存在回测历史')}`;
  compareView.repeat={signal,text:''};
  const notice=text=>{
    if(signal.aborted)return;
    compareView.repeat.text=text;
    if($('evenState'))$('evenState').textContent=text;
  };
  $('evenRun').disabled=true;
  try{
    const jobs=[];
    notice(progress(0));
    for(const item of items){
      jobs.push(await submitJob({version_id:item.version_id,...bounds,params:item.params},signal,notice));
    }
    await pollJobs(jobs,signal,notice,progress);
    const slots=new Map(items.map((i,n)=>['b:'+jobs[n].id,compareView.slots.get(i.key)]));
    compareView.slots=slots;
    compareView.completed=[...slots.keys()];
    changeCompare(compareView.completed);
  }catch(error){if(!signal.aborted)notice(error.status===404?tr('One strategy is no longer public, so it cannot run again.','其中一个策略已撤回，无法重新回测。'):error.message)}
  finally{
    if(compareView.repeat?.signal===signal)compareView.repeat=null;
    if(!signal.aborted&&$('evenRun'))$('evenRun').disabled=false;
  }
}
// Shared results and own backtests in one dialog.
async function comparePicker(){
  const d=$('searchDialog'),chosen=new Set(compareKeys);
  d.innerHTML=`<div class="spread mb"><h3>${tr('Add to comparison','添加对比')}</h3><button class="ib" onclick="this.closest('dialog').close()" aria-label="${tr('Close','关闭')}">${ic('close')}</button></div>
    <label class="field">${ic('search')}<input id="compareSearch" maxlength="100" placeholder="${tr('Strategy name','策略名称')}"></label><div class="pickList"></div><button class="dark" id="compareDone"></button>`;
  const input=$('compareSearch'),list=d.querySelector('.pickList'),done=$('compareDone');
  let turn=0,catalog=null,timer;
  const count=()=>{done.textContent=tr('Compare ','对比 ')+chosen.size+tr('',' 项');done.disabled=chosen.size<2};
  const fill=async()=>{
    const mine=++turn,q=input.value.trim();
    try{
      const [all,runs]=await Promise.all([catalog||api('/strategies'),account?api('/backtests?q='+encodeURIComponent(q)):{items:[]}]);
      if(mine!==turn||!input.isConnected)return;
      catalog=all;
      const line=(key,name,sub,color)=>`<button type="button" class="pickResult" data-key="${key}" aria-pressed="${chosen.has(key)}">${tile(color)}<span><span class="strategyName">${esc(name)}</span><small>${esc(sub)}</small></span>${ic('check')}</button>`;
      const shared=all.filter(v=>isPublic(v)&&!v.hidden&&v.shared&&v.name.toLowerCase().includes(q.toLowerCase())),own=runs.items.filter(r=>r.status==='succeeded');
      list.innerHTML=(shared.length?`<h4>${tr('Shared results','共享结果')}</h4>${shared.map(v=>line('s:'+v.id,v.name,sourceName(v)+' · v'+v.revision,glyph(v))).join('')}`:'')+(own.length?`<h4>${tr('My backtests','我的回测')}</h4>${own.map(r=>line('b:'+r.id,r.name,`v${r.revision} · ${r.inputs.start} — ${r.inputs.end}${paramText(r.inputs.params)?' · '+paramText(r.inputs.params):''}`,hash(r.color_id)%colors.length)).join('')}`:'')||`<p class="none">${tr('No matches','没有匹配的结果')}</p>`;
    }catch(e){if(mine===turn)list.textContent=e.message}
  };
  list.onclick=e=>{
    const b=e.target.closest('[data-key]');
    if(!b)return;
    const {key}=b.dataset;
    if(chosen.has(key))chosen.delete(key);
    else if(chosen.size>=comparedMost)return toast(tr('Up to five results at a time','最多同时对比 5 项'));
    else chosen.add(key);
    b.setAttribute('aria-pressed',String(chosen.has(key)));count();
  };
  input.oninput=()=>{clearTimeout(timer);timer=setTimeout(fill,200)};
  done.onclick=()=>{d.close();changeCompare([...chosen])};
  count();d.showModal();input.focus();fill();
}

async function paintOverlap(day){
  const box=$('overlap'),d=compareView.data;
  if(!box||!d)return;
  const turn=compareView.overlap={},finish=day?null:loadingState(box,'compact');
  box.setAttribute('aria-busy','true');
  const params=new URLSearchParams({items:d.items.map(i=>i.key).join(','),start:d.start,day:day||d.end});
  try{
    const got=await api('/comparison/overlap?'+params).finally(finish);
    if(!box.isConnected||turn!==compareView.overlap)return;
    const mark=n=>slotMark(d.items[n].key),na=tr('No positions','无持仓');
    const unavailable=tr('Position data unavailable','持仓数据不可用');
    const formula=tr('Sum of the lower weight for each shared stock, divided by the lower total stock exposure.','逐只取两者持仓权重的较小值，相加后除以双方股票总仓位的较小值。');
    const label=tr('Holdings overlap','持仓重合度');
    box.innerHTML=`<div class="bar"><h3>${label} ${tip('info',formula)}</h3>
      <select aria-label="${tr('Holdings date','持仓日期')}" onchange="paintOverlap(this.value)">${d.dates.map(k=>`<option ${k===got.day?'selected':''}>${k}</option>`).join('')}</select></div>
      <p class="muted">${tr('Average includes only days when both held positions.','区间均值只统计双方都有持仓的交易日。')}</p>
      ${got.unavailable.map(n=>`<p>${mark(n)} ${tr('Missing or incomplete position records','缺少完整持仓记录')}</p>`).join('')}
      <div class="scroll"><table><thead><tr><th>${tr('Pair','组合')}</th><th>${tr('Overlap','当日重合度')}</th><th>${tr('Average','区间均值')}</th><th>${tr('Common holdings','共同持有')}</th></tr></thead>
      <tbody>${got.pairs.map(p=>{
        const hidden=[p.a,p.b].some(i=>got.unavailable.includes(i));
        return `<tr><td>${mark(p.a)} ${mark(p.b)}</td>${hidden?`<td colspan="3">${unavailable}</td>`:`<td>${p.score==null?na:percentPlain(p.score)}</td><td>${p.average==null?na:percentPlain(p.average)+' · '+p.count+tr(' d',' 日')}</td><td>${p.common.length?`<details><summary>${p.common.length}${tr(' instruments',' 只')}</summary><div class="commonStocks">${p.common.map(s=>`<span>${instrument(s,got.names)}</span>`).join('')}</div></details>`:'—'}</td>`}</tr>`;
      }).join('')}</tbody></table></div>`;
    if(day)box.querySelector('select').focus({preventScroll:true});
  }catch(e){
    if(turn===compareView.overlap)box.textContent=e.status===404?tr('Result or holdings date unavailable.','结果或持仓日期不可访问。'):tr('Position data unavailable.','持仓数据暂不可用。');
  }finally{if(turn===compareView.overlap)box.removeAttribute('aria-busy')}
}
