// My Pilot: signals, follows and paper accounts.
'use strict';
let feed={};
function asOf(){
  const stamp=feed.asof?tr('Data through ','数据截至 ')+feed.asof:tr('Awaiting first close','等待首次盘后更新');
  return `<div class="asof"><b>${stamp}</b> · ${feed.synthetic?tr('Synthetic','合成数据'):tr('Daily data','日线行情')}${feed.pending?' · '+feed.pending+' '+tr('Data pending','数据待更新'):''}</div>`;
}
const proportionalHint=()=>tr('Simulated proportionally. Quantities may be smaller than one lot.','按比例模拟，可能出现不足一手的数量');
const quoteHint=()=>tr('Price in yuan, converted using the adjustment factor for that day.','按当日复权因子换算的实际价格，单位为人民币。');
const quantityFormatter=new Intl.NumberFormat('en-US',{maximumFractionDigits:0});
function displayQuantity(value){
  const number=Number(value);
  if(!Number.isFinite(number))return '—';
  const shown=quantityFormatter.format(Math.abs(number)<0.5?0:number);
  return `<span class="quantity" title="${esc(String(value))}">${shown}</span>`;
}
const signalSides=()=>({buy:tr('Buy','买入'),sell:tr('Sell','卖出'),hold:tr('Hold','持有'),entry:tr('New buy','新买入'),exit:tr('Exit','清仓')});
const signalTitle=()=>tr('Rebalance signal','调仓信号');
const signalDate=day=>tr(`Next trading day after the ${day} close`,`${day} 收盘后的下一交易日`);
function signalHint(day){
  const today=new Date(),midnight=Date.UTC(today.getFullYear(),today.getMonth(),today.getDate());
  const stale=midnight-Date.parse(day+'T00:00:00Z')>10*86400000;
  return signalDate(day)+(stale?'\n'+tr(`Market data ends on ${day}. This is not today’s signal.`,`行情只更新到 ${day}，不是今天的信号`):'');
}
function signalGroups(s){
  const of=(...levels)=>s.items.filter(i=>levels.includes(i.level));
  return {major:of('entry','exit','major').sort((a,b)=>Number(a.level==='major')-Number(b.level==='major')||Math.abs(b.weight_change)-Math.abs(a.weight_change)),minor:of('minor'),held:of('hold')};
}
// Counts by direction. The instruments are in the hint and on the detail page.
function signalChips(s,hint=true){
  if(!s)return `<span class="muted">—</span>`;
  const {major,minor,held}=signalGroups(s),up=major.filter(i=>i.weight_change>0),down=major.filter(i=>i.weight_change<=0);
  const list=(label,items)=>items.length?label+tr(': ','：')+items.slice(0,6).map(i=>`${i.name||i.symbol.split('.').pop()} ${percentPlain(i.current_weight)} → ${percentPlain(i.target_weight)}`).join(tr(', ','，'))+(items.length>6?' …':''):'';
  const text=[signalHint(s.asof),list(tr('Buy','买入'),up),list(tr('Sell','卖出'),down),minor.length?tr('Minor adjustments: ','仓位微调：')+minor.length+tr('',' 只'):'',held.length?tr('Hold: ','持有：')+held.length+tr('',' 只'):''].filter(Boolean).join('\n');
  const body=major.length?(up.length?`<b class="pos">${ic('up')}${up.length}</b>`:'')+(down.length?`<b class="neg">${ic('desc')}${down.length}</b>`:''):minor.length?`<b>${ic('sliders')}${minor.length}</b>`:`<b class="muted">${ic('check')}${tr('No change','无调仓')}</b>`;
  return hint?`<span class="sigChips tip" tabindex="0" role="note" aria-label="${esc(text)}" data-tip="${esc(text)}">${body}</span>`:`<span class="sigChips">${body}</span>`;
}
function signalPanel(s){
  if(!s)return '';
  const sides=signalSides(),{major,minor,held}=signalGroups(s);
  const table=items=>`<div class="scroll"><table class="directory"><thead><tr><th>${tr('Instrument','标的')}</th><th>${tr('Side','方向')}</th><th>${tr('Current','当前权重')}</th><th>${tr('Target','目标权重')}</th><th>${tr('Change','权重变化')}</th></tr></thead>
    <tbody>${items.map(i=>`<tr><td>${instrument(i.symbol,{[i.symbol]:i.name})}</td><td>${sides[i.level]||sides[i.side]}</td><td>${percentPlain(i.current_weight)}</td><td>${percentPlain(i.target_weight)}</td><td class="${signed(i.weight_change)}">${percentShort(i.weight_change)}</td></tr>`).join('')}</tbody></table></div>`;
  const note=tr('For reference only. Not investment advice. No live trading.','仅供参考，不构成投资建议，平台不执行实盘交易。')+'\n'+tr('Weights use closing prices. Simulated fills may differ.','权重按收盘价估算，实际模拟成交可能不同。');
  const head=`${ic('bell')}<b>${signalTitle()}</b><span>${esc(signalDate(s.asof))}</span>${signalChips(s,false)}${tip('info',signalHint(s.asof)+'\n'+note)}`;
  if(!s.items.length)return `<div class="fold signals"><div class="foldHead">${head}</div></div>`;
  return `<details class="fold signals"><summary>${head}${ic('down')}</summary>${major.length?table(major):''}
    ${minor.length?`<h4>${tr('Minor adjustments','仓位微调')} · ${minor.length}</h4>${table(minor)}`:''}${held.length?`<h4>${tr('Hold','持有')} · ${held.length}</h4>${table(held)}`:''}</details>`;
}
async function followPilot(id,following){
  const selectedTab=find('#app [id^=tab-][aria-pressed=true]')?.id.slice(4);
  try{await api('/strategies/'+id+'/follow',{following});
    await render();
    if(selectedTab&&$('tab-follows'))setPilotSection(selectedTab);
  }catch(e){toast(e.message)}
}
function toolsFor(v){
  return `${isPublic(v)?`<button class="ib ${v.following?'on':''}" aria-pressed="${!!v.following}" title="${v.following?tr('Unfollow','取消关注'):tr('Follow','关注')}" aria-label="${v.following?tr('Unfollow','取消关注'):tr('Follow','关注')}" onclick="backendAction(()=>followPilot('${v.id}',${!v.following}))">${ic('star')}</button>`:''}
    ${v.runnable?`<button class="dark" onclick="trialAction(openPaper)">${ic('play')}${tr('Simulated investment','模拟投资')}</button>`:''}`;
}
function nextRebalance(day){
  return day?`<small class="nextRebalance">${tr('Next rebalance ','下次调仓 ')}${esc(day)}</small>`:'';
}
function paperForm(v){
  const end=feed.asof||feed.available||'';
  const metrics=v.shared?.metrics||v.latest?.metrics||v.history?.find(item=>item.version_id===v.version_id)?.metrics;
  const drawdown=metrics?.full?.max_drawdown;
  return `
    <form class="panel runform" id="paperForm" ${Number.isFinite(drawdown)?`data-drawdown="${drawdown}"`:''} hidden>
    <strong>${tr('Simulated investment','模拟投资')} · v${v.revision} ${tip('info',proportionalHint())}<small id="paperCash"></small>${nextRebalance(v.next_rebalance)}</strong>
    ${feed.can_replay?`<label>${tr('Replay start · leave empty to start next session','回放起始日 · 留空从下一交易日开始')}<input type="date" name="start" min="${feed.first||''}" max="${end}"></label>`:tr('Starts on the next trading day after you invest','从投入后的下一交易日开始')}
    <label>${tr('Amount','投入金额')} · USD<input type="number" required name="amount" min="1000" step="0.01" value="100000"><span id="paperShares" class="paperShares"></span></label>
    <div class="paperPreview" id="paperPreview" aria-live="polite"></div>
    <button class="dark">${tr('Invest','确认投资')}</button></form>`;
}
function adminForm(v){
  if(!feed.admin||!v.official)return '';
  const labels=currentLang==='en'?{name:'Display name',tags:'Tags (comma separated)',summary:'Summary',how_it_works:'How it works',highlights:'Highlights and risks',rebalance_frequency:'Rebalance frequency',rebalance_threshold:'Rebalance threshold (fraction)',oos_start:'OOS boundary',standard_start:'Standard start',standard_end:'Standard end'}:{name:'显示名称',tags:'标签（逗号分隔）',summary:'概述',how_it_works:'原理',highlights:'亮点与风险',rebalance_frequency:'调仓频率',rebalance_threshold:'再平衡阈值（小数）',oos_start:'样本外起点',standard_start:'标准起始日',standard_end:'标准结束日'};
  return `<details class="editor"><summary>${tr('Edit official profile','编辑官方资料')}</summary><form id="profileForm">
    ${Object.entries(labels).map(([k,label])=>`<label>${label}${['standard_start','standard_end','oos_start'].includes(k)?`<input name="${k}" type="date" value="${v[k]||''}">`:`<textarea name="${k}" rows="${['summary','how_it_works','highlights'].includes(k)?3:1}">${esc(v[k]??'')}</textarea>`}</label>`).join('')}
    <label><input type="checkbox" ${v.locked?'id="releaseSource"':'name="code_public"'} ${v.code_public?'checked':''} ${v.code_public&&v.locked?'disabled':''}> ${tr('Publish source code','公开代码')} · v${v.revision}</label><label><input type="checkbox" name="hidden" ${v.hidden?'checked':''}> ${tr('Hide in Explore and rankings','在探索和排名中隐藏')}</label>
    <label><input type="checkbox" name="profile_draft" ${v.profile_draft?'checked':''}> ${tr('Draft · pending review','草稿 · 待组内确认')}</label><button class="dark">${tr('Save','保存')}</button></form></details>`;
}
function bindTools(v){
  $('paperForm').onsubmit=async e=>{
    e.preventDefault();const form=new FormData(e.target);e.submitter.disabled=true;
    try{
      const start=form.get('start');
      await api('/papers',{version_id:v.version_id,...(start?{start}:{}),amount:Number(form.get('amount'))});
      walletView.tab='plans';go('My Pilot');
      toast(start?tr('Invested · replaying past dates now','已投入 · 正在回放历史日期'):tr('Invested · starts after the next close','已投入 · 下一交易日盘后开始结算'));
    }catch(err){toast(err.message);e.submitter.disabled=false}
  };
  if($('releaseSource'))$('releaseSource').onchange=async e=>{
    const check=e.target;
    check.checked=false;
    const message=tr('Publish the code for this version? Anyone can view and copy it. This cannot be undone.','确认公开此版本的代码？任何人都能查看和复制，公开后无法收回。');
    if(!confirm(v.name+' · v'+v.revision+'\n'+message))return;
    check.disabled=true;
    try{
      await api('/strategies/'+v.id+'/release-source',{version_id:v.version_id,confirm:true});
      check.checked=true;
      if(check.isConnected)render();
    }catch(err){check.disabled=false;toast(err.message)}
  };
  if($('profileForm'))$('profileForm').onsubmit=async e=>{
    e.preventDefault();const body=Object.fromEntries(new FormData(e.target));
    body.tags=body.tags.split(/[,，]/).map(s=>s.trim()).filter(Boolean);
    body.profile_draft=!!body.profile_draft;
    if(!v.locked)body.code_public=!!body.code_public;
    body.hidden=!!body.hidden;
    body.standard_start=body.standard_start||null;body.standard_end=body.standard_end||null;
    body.oos_start=body.oos_start||null;
    body.rebalance_threshold=body.rebalance_threshold?Number(body.rebalance_threshold):null;
    try{await api('/strategies/'+v.id+'/profile',body,'PATCH');render()}catch(err){toast(err.message)}
  };
}
// A replay whose start is already published is being computed by the worker.
const computing=p=>!p.frozen&&!p.closed&&!p.asof&&!p.error&&p.start&&p.start<=feed.asof;
function pollPapers(serial,pending){
  pollTimer=setTimeout(async()=>{
    try{
      const papers=await api('/papers');
      if(serial!==viewSerial)return;
      // Repaint only once an account finishes, so the page does not flash while waiting.
      if(papers.some(p=>pending.includes(p.id)&&!computing(p)))livePage(serial,true);
      else pollPapers(serial,pending);
    }catch(e){if(serial===viewSerial)pollPapers(serial,pending)}
  },3000);
}
const rowCell=(label,body,cls='')=>`<div class="cell ${cls}" data-label="${label}">${body}</div>`;
function rowHead(...labels){return `<div class="rowHead" aria-hidden="true">${labels.map(l=>`<span>${l}</span>`).join('')}</div>`}
function myAccounts(w,papers,list){
  const followed=list.filter(v=>v.following),labels=[tr('Return','累计收益'),tr('Max drawdown','最大回撤'),'',signalTitle()],money=[tr('Value','市值'),tr('P/L','盈亏'),tr('Invested','投入'),labels[3]];
  const paperRow=p=>{
    const color=hash(p.strategy_id)%colors.length;
    const type=p.replay?tip('loop',tr('Replay: simulated over past dates','回放：用历史日期模拟')):tip('pulse',tr('Updated after each close','每个交易日盘后更新'));
    const outside=p.amount==null?tip('info',tr('From before the account existed and not part of it. Values are in yuan.','账户上线前创建，未计入账户，金额为人民币。'),'warn'):'';
    const id=`<div class="sid">${tile(color)}<div class="identity"><button class="planname strategyName" ${p.asof?'':'disabled'}>${esc(p.name)}</button><small>${type}${outside}${p.frozen?tip('lock',tr('Strategy withdrawn by its author','策略已被作者撤回'),'warn'):p.error&&p.asof?tip('alert',tr('The last update failed, so this is the previous result. It is tried again with the next daily update.','最近一次更新计算失败，这里是上一次的结果，下次盘后更新会重试。'),'warn'):''}v${p.revision} · ${p.closed&&!p.asof?p.closed:(p.start||tr('Next session','下一交易日'))+' → '+(p.closed||p.asof||'…')}</small>${nextRebalance(p.next_rebalance)}</div></div>`;
    if(!p.asof)return `<article class="rowItem waiting">${id}<div class="cell wide">${p.closed?tr('Cancelled before it started','开始前已取消'):esc(p.error||(computing(p)?tr('Computing…','回放计算中…'):tr('Waiting for settlement','等待盘后结算')))}${p.amount==null?'':' · '+usd(p.amount,0)}</div>${p.closed||p.amount==null?'':`<div class="cell go">${iconButton('close',tr('Cancel and return the money','取消并退回资金'),`redeemPaper('${p.id}','',${p.amount})`)}</div>`}</article>`;
    const cash=p.amount==null?n=>whole(n):n=>usd(n,0),put=p.amount??p.initial_cash,value=p.amount==null?p.metrics.final_value??p.initial_cash*p.metrics.nav:p.value;
    return `<article class="rowItem" onclick="if(!event.target.closest('.tip')){pilot='${p.id}';render()}">${id}
      <div class="cell spark">${miniature(p,value-put)}</div>
      ${rowCell(money[0],cash(value))}${rowCell(money[1],`<b class="${signed(value-put)}">${value>put?'+':''}${cash(value-put)}</b> <small class="${signed(value-put)}">${percentShort(value/put-1)}</small>`,'key')}${rowCell(money[2],cash(put))}
      ${rowCell(money[3],p.frozen||p.closed?'—':signalChips(p.signal))}<div class="cell go">${ic('arrow')}</div></article>`;
  };
  const followRow=v=>{
    const m=v.shared?.metrics,full=m?.full||m;
    return `<article class="rowItem" onclick="if(!event.target.closest('.tip'))showPilot('${v.id}')"><div class="sid">${tile(glyph(v))}<div class="identity"><button class="planname strategyName">${esc(v.name)}</button><small>${sourceName(v)} · ${universe(v)}</small></div></div>
      ${m?`<div class="cell spark">${miniature(v.shared)}</div>${rowCell(labels[0],`<b class="${signed(full.cumulative)}">${percentShort(full.cumulative)}</b>`,'key')}${rowCell(labels[1],percentShort(full.max_drawdown))}${rowCell(tr('Sharpe','夏普比率'),metricShort('sharpe',full.sharpe))}${rowCell(labels[3],signalChips(v.shared.signal))}`:`<div class="cell wide">${tr('Awaiting close','等待盘后更新')}</div>`}
      <div class="cell go">${followStar(v)}</div></article>`;
  };
  return `${portfolioNav(followed)}<section class="live" id="area-papers">${walletArea(w,papers,money,paperRow)}</section>
    <section class="live" id="area-follows" hidden>${followed.length?`<div class="rows">${rowHead(tr('Strategy','策略'),tr('NAV','走势'),labels[0],labels[1],tr('Sharpe','夏普比率'),labels[3],'')}${followed.map(followRow).join('')}</div>`:emptyPortfolio(tr('Follow a strategy to see its rebalance signals.','关注策略后，可在这里查看调仓信号。'))}</section>${runsArea()}${mineArea()}`;
}
async function livePage(serial,quiet){
  const kind=page==='Studio'?'editor':pilot?'detail':'rows';
  const finish=quiet||$('studio')?null:loadingState($('app'),kind);
  try{
    const [status,directory]=await Promise.all([api('/daily'),page==='Explore'?api('/strategies'):null]);
    if(serial!==viewSerial)return;
    if(feed?.admin&&!status.admin)dropPrivateCode();
    feed=status;
    if(page==='Studio')return await studioLive(serial,finish);
    if(page==='My Pilot'&&/^run-[a-f0-9]{32}$/.test(pilot||'')){
      const id=pilot.slice(4),result=await api('/backtests/'+id+'/result');
      await finish?.();
      if(serial!==viewSerial)return;
      $('app').innerHTML=asOf()+`<section class="live detail"><div class="detailTop">${iconButton('back',tr('Backtest history','回测历史'),"openTab='runs';go('My Pilot')")}<h2>${tr('Saved backtest','已保存的回测')}</h2></div><div id="runOutput"></div></section>`;
      paintResult(id,result);
      return;
    }
    if(pilot&&page==='My Pilot'){
      const path='/papers/'+pilot;
      const [result,accounts]=await Promise.all([api(path),api('/papers')]);
      await finish?.();
      if(serial!==viewSerial)return;
      const p=accounts.find(a=>a.id===pilot);
      const m=result.metrics;
      $('app').innerHTML=asOf()+`<section class="live detail"><div class="detailTop">${iconButton('back',tr('My Pilot','返回我的领航员'),"go('My Pilot')")}<div class="sid">${tile(hash(p.strategy_id)%colors.length)}
       <div><h2 class="strategyName">${esc(p.name)}</h2><small>${p.replay?tip('loop',tr('Replay: simulated over past dates','回放：用历史日期模拟')):tip('pulse',tr('Updated after each close','每个交易日盘后更新'))} v${p.revision}</small>${nextRebalance(p.next_rebalance)}</div></div>
       <div class="row accountValue">${p.amount==null?`<span><small>${tr('Value','市值')}</small><b>${whole(m.final_value)}</b></span><span><small>${tr('Cash','可用现金')}</small><b>${whole(result.cash)}</b></span>`:`<span><small>${tr('Invested','投入')}</small><b>${usd(p.amount,0)}</b></span><span><small>${p.closed?tr('Returned','收回'):tr('Value','市值')}</small><b>${usd(p.value,0)}</b></span><span><small>${tr('P/L','盈亏')} ${tip('info',tr('Amounts below are in yuan, the currency the shares trade in.','下方明细以人民币计，即股票的成交货币。'))}</small><b class="${signed(p.value-p.amount)}">${gain(p.value-p.amount,0)}</b></span>`}</div>
       <div class="row actions">${iconButton('compass',tr('View strategy','查看策略'),`showPilot('${esc(p.strategy_id)}')`)}${p.closed||p.amount==null?'':`<button onclick="redeemPaper('${p.id}','${p.asof}',${p.value},${p.returns})">${ic('reply')}${tr('Sell all','全部卖出')}</button>`}</div></div>
       ${p.closed?`<p class="muted">${tr('Closed on ','已于 ')}${p.closed}${tr('',' 结束')}</p>`:p.frozen?frozenTag(p):signalPanel(result.signal)}<div id="comparison" class="scroll"></div><div id="runOutput"></div></section>`;
      paintResult(path,result);
    }else if(pilot&&page==='A-Shares'){
      const v=await api('/strategies/'+pilot);
      await finish?.();
      if(serial!==viewSerial)return;
      $('app').innerHTML=asOf()+liveDetail(v);
      bindTools(v);bindPublication(v);
      if(isPublic(v)){
        if(account&&!account.guest)strategyPosts(v,serial);
        if(v.shared)await loadShared(pilot,serial);
        else $('jobState').textContent=tr('Awaiting close','等待盘后更新');
      }else if(v.latest)watch(v.latest,serial);
      else $('jobState').textContent=tr('No personal backtest yet. Run one in Studio.','尚无个人回测，请前往工作台运行。');
    }else{
      const own=page==='My Pilot';
      const [list,papers,w]=await Promise.all([directory||api(own?'/strategies?signals=true':'/strategies'),own?api('/papers'):[],own?api('/portfolio').catch(e=>{if(e.status===503)return null;throw e}):null]);
      await finish?.();
      if(serial!==viewSerial)return;
      pilotCatalog=list;
      const section=own&&openTab||find('#app [id^=tab-][aria-pressed=true]')?.id.slice(4);
      if(own)openTab=null;
      $('app').innerHTML=asOf()+(own?myAccounts(w,papers,list):'')+pilotList();
      if(section&&page==='My Pilot')setPilotSection(section);
      if(own)bindWallet();
      filterPilots();
      const pending=papers.filter(computing).map(p=>p.id);
      if(pending.length)pollPapers(serial,pending);
    }
  }catch(e){await finish?.();showError(e,serial)}
}
