// My Pilot: signals, follows and paper accounts.
'use strict';
let feed={};
function asOf(){
  const stamp=feed.asof?tr('Data through ','数据截至 ')+feed.asof:tr('Awaiting first close','等待首次盘后更新');
  return `<div class="asof"><b>${stamp}</b> · ${feed.synthetic?tr('Synthetic','合成数据'):tr('Daily data','日线行情')}${feed.pending?' · '+feed.pending+' '+tr('Data pending','数据待更新'):''}</div>`;
}
const signalSides=()=>({buy:tr('Buy','买入'),sell:tr('Sell','卖出'),hold:tr('Hold','持有'),entry:tr('New buy','新买入'),exit:tr('Exit','清仓')});
function signalGroups(s){
  const of=(...levels)=>s.items.filter(i=>levels.includes(i.level));
  return {major:of('entry','exit','major').sort((a,b)=>Number(a.level==='major')-Number(b.level==='major')||Math.abs(b.weight_change)-Math.abs(a.weight_change)),minor:of('minor'),held:of('hold')};
}
// Counts by direction. The instruments are in the hint and on the detail page.
function signalChips(s,hint=true){
  if(!s)return `<span class="muted">—</span>`;
  const {major,minor,held}=signalGroups(s),up=major.filter(i=>i.weight_change>0),down=major.filter(i=>i.weight_change<=0);
  const list=(label,items)=>items.length?label+tr(': ','：')+items.slice(0,6).map(i=>`${i.name||i.symbol.split('.').pop()} ${percentPlain(i.current_weight)} → ${percentPlain(i.target_weight)}`).join(tr(', ','，'))+(items.length>6?' …':''):'';
  const text=[tr('Next session after ','次日信号 · ')+s.asof,list(tr('Buy','买入'),up),list(tr('Sell','卖出'),down),minor.length?tr('Minor adjustments: ','仓位微调：')+minor.length+tr('',' 只'):'',held.length?tr('Hold: ','持有：')+held.length+tr('',' 只'):''].filter(Boolean).join('\n');
  const body=major.length?(up.length?`<b class="pos">${ic('up')}${up.length}</b>`:'')+(down.length?`<b class="neg">${ic('desc')}${down.length}</b>`:''):minor.length?`<b>${ic('sliders')}${minor.length}</b>`:`<b class="muted">${ic('check')}${tr('No change','无调仓')}</b>`;
  return hint?`<span class="sigChips tip" tabindex="0" role="note" aria-label="${esc(text)}" data-tip="${esc(text)}">${body}</span>`:`<span class="sigChips">${body}</span>`;
}
function signalPanel(s){
  if(!s)return '';
  const sides=signalSides(),{major,minor,held}=signalGroups(s);
  const table=items=>`<div class="scroll"><table class="directory"><thead><tr><th>${tr('Instrument','标的')}</th><th>${tr('Side','方向')}</th><th>${tr('Current','当前权重')}</th><th>${tr('Target','目标权重')}</th><th>${tr('Change','权重变化')}</th></tr></thead>
    <tbody>${items.map(i=>`<tr><td>${instrument(i.symbol,{[i.symbol]:i.name})}</td><td>${sides[i.level]||sides[i.side]}</td><td>${percentPlain(i.current_weight)}</td><td>${percentPlain(i.target_weight)}</td><td class="${signed(i.weight_change)}">${percentShort(i.weight_change)}</td></tr>`).join('')}</tbody></table></div>`;
  const note=tr('For reference only. Not investment advice. No live trading.','仅供参考，不构成投资建议，平台不执行实盘交易。')+'\n'+tr('Estimated at the adjusted close. Fills may differ.','按收盘后复权价估算，实际模拟成交可能不同。');
  const head=`${ic('bell')}<b>${tr('Next session','次日信号')}</b><span>${s.asof}</span>${signalChips(s,false)}${tip('info',note)}`;
  if(!s.items.length)return `<div class="fold signals"><div class="foldHead">${head}</div></div>`;
  return `<details class="fold signals"><summary>${head}${ic('down')}</summary>${major.length?table(major):''}
    ${minor.length?`<h4>${tr('Minor adjustments','仓位微调')} · ${minor.length}</h4>${table(minor)}`:''}${held.length?`<h4>${tr('Hold','持有')} · ${held.length}</h4>${table(held)}`:''}</details>`;
}
async function followPilot(id,following){
  const selectedTab=find('#app [id^=tab-][aria-pressed=true]')?.id.slice(4);
  const q=$('pilotSearch')?.value,filter=$('sourceFilter')?.value;
  try{await api('/strategies/'+id+'/follow',{following});
    await render();
    if(selectedTab&&$('tab-follows'))setPilotSection(selectedTab);
    if(q!==undefined&&$('pilotSearch')){
      $('pilotSearch').value=q;
      if($('sourceFilter'))$('sourceFilter').value=filter||'';
      filterPilots();
    }}catch(e){toast(e.message)}
}
function toolsFor(v){
  return `${isPublic(v)?`<button class="ib ${v.following?'on':''}" aria-pressed="${!!v.following}" title="${v.following?tr('Unfollow','取消关注'):tr('Follow','关注')}" aria-label="${v.following?tr('Unfollow','取消关注'):tr('Follow','关注')}" onclick="backendAction(()=>followPilot('${v.id}',${!v.following}))">${ic('star')}</button>`:''}
    <button class="dark" onclick="backendAction(()=>$('paperForm').hidden=false)">${ic('play')}${tr('Start simulation','开始模拟交易')}</button>`;
}
function paperForm(v){
  const end=feed.asof||feed.available||'';
  return `
    <form class="panel runform" id="paperForm" hidden>
    <strong>${tr('Paper account','模拟账户')} · v${v.revision}</strong>
    ${feed.can_replay?`<label>${tr('Replay start · leave empty for forward trading','回放起始日 · 留空为正式账户')}<input type="date" name="start" min="${feed.first||''}" max="${end}"></label>`:tr('Starts next session after the last published close','从数据截至日的下一交易日开始')}
    <label>${tr('Starting cash','初始资金')}<input type="number" required name="initial_cash" min="0.01" step="0.01" value="1000000"></label>
    <button class="dark">${tr('Confirm version and start','确认版本并开始')}</button></form>`;
}
function adminForm(v){
  if(!feed.admin||!v.official)return '';
  const labels=currentLang==='en'?{name:'Display name',tags:'Tags (comma separated)',summary:'Summary',how_it_works:'How it works',highlights:'Highlights and risks',rebalance_frequency:'Rebalance frequency',rebalance_threshold:'Rebalance threshold (fraction)',oos_start:'OOS boundary',standard_start:'Standard start',standard_end:'Standard end'}:{name:'显示名称',tags:'标签（逗号分隔）',summary:'概述',how_it_works:'原理',highlights:'亮点与风险',rebalance_frequency:'调仓频率',rebalance_threshold:'再平衡阈值（小数）',oos_start:'样本外起点',standard_start:'标准起始日',standard_end:'标准结束日'};
  return `<details class="editor"><summary>${tr('Edit official profile','编辑官方资料')}</summary><form id="profileForm">
    ${Object.entries(labels).map(([k,label])=>`<label>${label}${['standard_start','standard_end','oos_start'].includes(k)?`<input name="${k}" type="date" value="${v[k]||''}">`:`<textarea name="${k}" rows="${['summary','how_it_works','highlights'].includes(k)?3:1}">${esc(v[k]??'')}</textarea>`}</label>`).join('')}
    <label><input type="checkbox" name="code_public" ${v.code_public?'checked':''}> ${tr('Publish source code','公开代码')}</label><label><input type="checkbox" name="hidden" ${v.hidden?'checked':''}> ${tr('Hide in Explore and rankings','在探索和排名中隐藏')}</label>
    <label><input type="checkbox" name="profile_draft" ${v.profile_draft?'checked':''}> ${tr('Draft · pending review','草稿 · 待组内确认')}</label><button class="dark">${tr('Save','保存')}</button></form></details>`;
}
function bindTools(v){
  $('paperForm').onsubmit=async e=>{
    e.preventDefault();const form=new FormData(e.target);e.submitter.disabled=true;
    try{
      const start=form.get('start');
      await api('/papers',{version_id:v.version_id,...(start?{start}:{}),initial_cash:Number(form.get('initial_cash'))});
      go('My Pilot');
      toast(start?tr('Replay account created · computing in My Pilot','回放账户已创建 · 正在计算，可在我的领航员查看'):tr('Paper account created · starts after the next close','模拟账户已创建 · 下一交易日盘后开始结算'));
    }catch(err){toast(err.message);e.submitter.disabled=false}
  };
  if($('profileForm'))$('profileForm').onsubmit=async e=>{
    e.preventDefault();const body=Object.fromEntries(new FormData(e.target));
    body.tags=body.tags.split(/[,，]/).map(s=>s.trim()).filter(Boolean);
    body.profile_draft=!!body.profile_draft;
    body.code_public=!!body.code_public;body.hidden=!!body.hidden;
    body.standard_start=body.standard_start||null;body.standard_end=body.standard_end||null;
    body.oos_start=body.oos_start||null;
    body.rebalance_threshold=body.rebalance_threshold?Number(body.rebalance_threshold):null;
    try{await api('/strategies/'+v.id+'/profile',body,'PATCH');render()}catch(err){toast(err.message)}
  };
}
// A replay whose start is already published is being computed by the worker.
const computing=p=>!p.frozen&&!p.asof&&!p.error&&p.start&&p.start<=feed.asof;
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
function myAccounts(papers,list){
  const followed=list.filter(v=>v.following),labels=[tr('Return','累计收益'),tr('Max drawdown','最大回撤'),tr('Value','总资产'),tr('Next session','次日信号')];
  const paperRow=p=>{
    const m=p.metrics,full=m?.full||m,color=hash(p.strategy_id)%colors.length;
    const type=p.replay?tip('loop',tr('Replay account: simulated over past dates','回放账户：用历史日期模拟')):tip('pulse',tr('Forward account: updated after each close','正式账户：每个交易日盘后更新'));
    const id=`<div class="sid">${tile(color)}<div class="identity"><button class="planname strategyName" ${p.asof?'':'disabled'}>${esc(p.name)}</button><small>${type}${p.frozen?tip('lock',tr('Strategy withdrawn by its author','策略已被作者撤回'),'warn'):''}v${p.revision} · ${p.start||tr('Next session','下一交易日')} → ${p.asof||'…'}</small></div></div>`;
    if(!p.asof)return `<article class="rowItem waiting">${id}<div class="cell wide">${esc(p.error||(computing(p)?tr('Computing…','回放计算中…'):tr('Waiting for settlement','等待盘后结算')))}</div></article>`;
    const value=m.final_value??p.initial_cash*(1+full.cumulative);
    return `<article class="rowItem" onclick="if(!event.target.closest('.tip')){pilot='${p.id}';render()}">${id}
      <div class="cell spark"><span data-path="/papers/${p.id}" data-color="${color}"></span></div>
      ${rowCell(labels[0],`<b class="${signed(full.cumulative)}">${percentShort(full.cumulative)}</b>`,'key')}${rowCell(labels[1],percentShort(full.max_drawdown))}
      ${rowCell(labels[2],`<span class="tip" tabindex="0" data-tip="${tr('Starting cash','初始资金')} ${whole(p.initial_cash)}\n${tr('Cash','现金')} ${whole(p.cash)}">${whole(value)}</span>`)}
      ${rowCell(labels[3],p.frozen?'—':signalChips(p.signal))}<div class="cell go">${ic('arrow')}</div></article>`;
  };
  const followRow=v=>{
    const m=v.shared?.metrics,full=m?.full||m;
    return `<article class="rowItem" onclick="if(!event.target.closest('.tip'))showPilot('${v.id}')"><div class="sid">${tile(glyph(v))}<div class="identity"><button class="planname strategyName">${esc(v.name)}</button><small>${sourceName(v)} · ${universe(v)}</small></div></div>
      ${m?`<div class="cell spark"><span data-path="/strategies/${v.id}/shared" data-color="${glyph(v)}"></span></div>${rowCell(labels[0],`<b class="${signed(full.cumulative)}">${percentShort(full.cumulative)}</b>`,'key')}${rowCell(labels[1],percentShort(full.max_drawdown))}${rowCell(tr('Sharpe','夏普比率'),metricShort('sharpe',full.sharpe))}${rowCell(labels[3],signalChips(v.shared.signal))}`:`<div class="cell wide">${tr('Awaiting close','等待盘后更新')}</div>`}
      <div class="cell go">${followStar(v)}</div></article>`;
  };
  return `${portfolioNav(papers,followed)}<section class="live" id="area-papers">${papers.length?`<div class="rows">${rowHead(tr('Account','账户'),tr('NAV','走势'),...labels,'')}${papers.map(paperRow).join('')}</div>`:emptyPortfolio(tr('Start a simulation on a strategy page.','从策略详情页开始模拟交易。'))}</section>
    <section class="live" id="area-follows" hidden>${followed.length?`<div class="rows">${rowHead(tr('Strategy','策略'),tr('NAV','走势'),labels[0],labels[1],tr('Sharpe','夏普比率'),labels[3],'')}${followed.map(followRow).join('')}</div>`:emptyPortfolio(tr('Follow a strategy to see its next-session signals.','关注策略后，可在这里查看次日信号。'))}</section>`;
}
async function livePage(serial,quiet){
  if(!quiet&&!$('studio')&&!entering)$('app').textContent=tr('Loading…','加载中…');
  try{
    const status=await api('/daily');
    if(serial!==viewSerial)return;
    feed=status;
    if(page==='Studio')return await studioLive(serial);
    if(pilot&&page==='My Pilot'){
      const path='/papers/'+pilot;
      const [result,accounts]=await Promise.all([api(path),api('/papers')]);
      if(serial!==viewSerial)return;
      const p=accounts.find(a=>a.id===pilot);
      const m=result.metrics;
      $('app').innerHTML=asOf()+`<section class="live detail"><div class="detailTop">${iconButton('back',tr('My Pilot','返回我的领航员'),"go('My Pilot')")}<div class="sid">${tile(hash(p.strategy_id)%colors.length)}
       <div><h2 class="strategyName">${esc(p.name)}</h2><small>${p.replay?tip('loop',tr('Replay account: simulated over past dates','回放账户：用历史日期模拟')):tip('pulse',tr('Forward account: updated after each close','正式账户：每个交易日盘后更新'))} v${p.revision} · ${p.start} → ${p.asof}</small></div></div>
       <div class="row accountValue"><span><small>${tr('Value','总资产')}</small><b>${whole(m.final_value)}</b></span><span><small>${tr('Cash','可用现金')}</small><b>${whole(result.cash)}</b></span></div>
       <div class="row actions">${iconButton('compass',tr('View strategy','查看策略'),`showPilot('${esc(p.strategy_id)}')`)}</div></div>
       ${p.frozen?frozenTag(p):signalPanel(result.signal)}<div id="comparison" class="scroll"></div><div id="runOutput"></div></section>`;
      paintResult(path,result);
    }else if(pilot&&page==='A-Shares'){
      const v=await api('/strategies/'+pilot);
      if(serial!==viewSerial)return;
      $('app').innerHTML=asOf()+liveDetail(v);
      bindTools(v);bindPublication(v);
      if(isPublic(v)){
        discussion(v,serial).catch(e=>toast(e.message));
        if(account)hotPosts(v,serial).catch(e=>toast(e.message));
        if(v.shared){
          const path='/strategies/'+pilot+'/shared';
          const result=await api(path);
          if(serial===viewSerial)paintResult(path,result);
        }else $('jobState').textContent=tr('Awaiting close','等待盘后更新');
      }else if(v.latest)watch(v.latest,serial);
      else $('jobState').textContent=tr('No personal backtest yet. Run one in Studio.','尚无个人回测，请前往工作台运行。');
    }else{
      const [list,papers]=await Promise.all([api('/strategies'),page==='My Pilot'?api('/papers'):[]]);
      if(serial!==viewSerial)return;
      pilotCatalog=list;
      const section=find('#app [id^=tab-][aria-pressed=true]')?.id.slice(4);
      $('app').innerHTML=asOf()+(page==='My Pilot'?myAccounts(papers,list):'')+pilotList();
      if(section&&page==='My Pilot')setPilotSection(section);
      filterPilots();
      const pending=papers.filter(computing).map(p=>p.id);
      if(pending.length)pollPapers(serial,pending);
    }
  }catch(e){showError(e,serial)}
}
