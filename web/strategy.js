// Strategy detail, comments, publication, runs and results.
'use strict';
function showPilot(id,edit=false){
  pilot=id;go(edit?'Studio':'A-Shares',true);
}
async function copyPilot(id){
  try{const v=await api('/strategies/'+id+'/copy',null);showPilot(v.id,true)}
  catch(e){toast(e.message)}
}
// Unsent comments by version and parent comment.
const commentDrafts=new Map();
async function discussion(v,serial){
  const path='/versions/'+v.version_id+'/comments', rows=await api(path);
  if(serial!==viewSerial)return;
  const form=id=>account?`<form data-parent="${id}"><input aria-label="${tr('Comment','评论')}" required maxlength="1500"><button>${id?tr('Reply','回复'):tr('Post comment','发表评论')}</button></form>`:'';
  const renderComment=c=>`<article><small>${esc(c.author)} · ${esc(c.created)}</small><p>${esc(c.text??tr('Deleted','已删除'))}</p>
    ${c.can_delete?`<button class="ib" data-remove="${c.id}" title="${tr('Delete','删除')}">${ic('trash')}</button>`:''}
    ${c.parent_id?'':`<div class="replies">${rows.filter(x=>x.parent_id===c.id).map(renderComment).join('')}</div>${c.text&&account?`${iconButton('reply',tr('Reply','回复'),'const f=this.nextElementSibling;f.hidden=!f.hidden;if(!f.hidden)f.querySelector(\'input\').focus()')}${form(c.id).replace('<form','<form hidden')}`:''}`}</article>`;
  const area=$('discussion');
  area.innerHTML=`<h3>${tr('Version comments','版本评论')} · v${v.revision}</h3>${form('')}${rows.filter(x=>!x.parent_id).map(renderComment).join('')||tr('No comments yet','暂无评论')}`;
  area.querySelectorAll('form').forEach(f=>{
    const input=f.querySelector('input'),key=path+'#'+f.dataset.parent;
    input.value=commentDrafts.get(key)||'';
    if(input.value)f.hidden=false;
    input.oninput=()=>commentDrafts.set(key,input.value);
    f.onsubmit=async e=>{
      e.preventDefault();
      const text=input.value;
      try{
        await api(path,{text,parent_id:f.dataset.parent||undefined});
        if(commentDrafts.get(key)===text)commentDrafts.delete(key);
        await discussion(v,serial);
      }catch(e){toast(e.message)}
    };
  });
  area.querySelectorAll('[data-remove]').forEach(b=>b.onclick=async()=>{
    try{await api('/comments/'+b.dataset.remove+'/delete',null);await discussion(v,serial)}catch(e){toast(e.message)}
  });
}
function publication(v){
  if(!v.mine)return '';
  if(v.community)return `<button id="withdraw">${tr('Withdraw publication','撤回发布')}</button>`;
  return `<details class="panel editor" id="preview"><summary>${tr('Preview publication','预览发布到社区')}</summary>
    <form id="publish"><label>${tr('Name','名称')}<input name="name" required maxlength="128" value="${esc(v.name)}"></label>
    <label>${tr('Version','版本')}<select id="publishVersion">${v.history.map(r=>`<option value="${r.version_id}">v${r.revision} · ${esc(r.note||'')}</option>`).join('')}</select></label>
    <div id="previewBody"></div>
    <label><input type="checkbox" name="code_public"> ${tr('Make code public','公开代码')}</label>
    <small>${tr('Personal records remain private. Shared results update after close.','个人记录保持私有，盘后计算社区共享结果。')}</small>
    <button class="dark">${tr('Publish this version','发布此版本')}</button></form></details>`;
}
function bindPublication(v){
  if($('withdraw'))$('withdraw').onclick=async()=>{
    if(!confirm(tr('Withdraw and freeze followers’ simulations?','确认撤回并冻结其他用户的关联模拟账户？')))return;
    try{await api('/strategies/'+v.id+'/withdraw',null);go('My Pilot')}catch(e){toast(e.message)}
  };
  if(!$('publish'))return;
  const choose=$('publishVersion'),check=$('publish').elements.code_public;
  choose.onchange=()=>{
    const r=v.history.find(x=>x.version_id===choose.value);
    check.checked=false;check.disabled=!r.readable;
    $('previewBody').innerHTML=`<p>${tr('Source version','来源版本')} · ${esc(r.source_id||'—')}</p><p>${universe(r)}</p>
      <p>${esc(r.summary||'—')}</p><p>${esc(r.how_it_works||'—')}</p><p>${esc(r.highlights||'—')}</p>
      ${r.metrics?periodTable(r.metrics):tr('No completed backtest','暂无已完成回测')}`;
  };
  choose.onchange();
  $('preview').addEventListener('completed',e=>{
    v.history[0].metrics=e.detail;
    const share=check.checked;
    choose.onchange();
    check.checked=share&&!check.disabled;
  });
  $('preview').ontoggle=async()=>{
    if(!$('preview')?.open)return;
    try{
      const fresh=await api('/strategies/'+v.id);
      if(choose.isConnected&&fresh.version_id===v.version_id){
        v.history=fresh.history;
        const share=check.checked;
        choose.onchange();
        check.checked=share&&!check.disabled;
      }
    }catch(e){toast(e.message)}
  };
  $('publish').onsubmit=async e=>{
    e.preventDefault();e.submitter.disabled=true;
    try{
      const pub=await api('/versions/'+choose.value+'/publish',{name:new FormData(e.target).get('name'),code_public:check.checked});
      showPilot(pub.id);
    }catch(err){toast(err.message);e.submitter.disabled=false}
  };
}

const exampleText={
  "Follow the trend of a single stock and hold cash when the trend weakens.": "根据一只股票的趋势决定持股或持有现金。",
  "At each close, compare the stock price with its recent average. Hold one lot above the average and exit otherwise.": "每天收盘比较股价和近期均价。高于均价时持有一手，否则清仓。",
  "Cash can reduce exposure in a decline, but the rule may miss a rebound and frequent trades add costs.": "持有现金可能减少下跌时的损失，也可能错过反弹，频繁交易会增加成本。",
  "Rank current index members by price relative to their recent average.": "按股价相对近期均价的强弱，对当日指数成分股排序。",
  "Each day, compare the latest close with a four-day average and hold one lot per selected stock.": "每天比较收盘价与四日均价，选择前 count 只股票，每只持有一手。",
  "The holdings can change as leaders change. Concentration and turnover can increase risk relative to the index.": "持仓可随领涨股票变化。与指数相比，集中持仓和频繁换仓可能增加风险。"
};
function instrument(code,names={}){
  return esc([code.split('.').pop(),names[code]||(code==='sh.000300'?tr('CSI 300','沪深 300'):'')].filter(Boolean).join(' '));
}
function universe(v){
  const snap=(v.shared||v.latest)?.snapshot;
  if(v.pool.length)return v.pool.map(code=>instrument(code,snap?.names)).join(' / ');
  if(v.kind==='cross')return tr('CSI 300 · daily membership','沪深 300 · 当日成分股');
  return instrument(snap?.benchmark||v.benchmark||'sh.000300');
}
function symbolList(names){
  const codes=Object.keys(names||{});
  return codes.length>1?`<details><summary>${tr('Instruments in this run','本次回测标的')} (${codes.length})</summary><p style="max-height:12rem;overflow:auto">${codes.map(c=>instrument(c,names)).join(' · ')}</p></details>`:'';
}
function plainProfile(v){
  const fields={summary:tr('Summary','策略概述'),how_it_works:tr('How it works','运作原理'),highlights:tr('Highlights & risks','亮点与风险')};
  const frequency={daily:tr('Daily','每日'),hs300:tr('CSI 300 review dates','沪深 300 调仓日')}[v.rebalance_frequency]||v.rebalance_frequency;
  const text=k=>tr(v[k],exampleText[v[k]]||v[k])||'',brief=s=>s.length>160?s.slice(0,160)+'…':s;
  const more=(k,icon)=>text(k)?`<button type="button" class="chip sb" aria-expanded="false" data-text="${esc(text(k))}" data-tip="${esc(brief(text(k)))}" onclick="toggleAbout(this)">${ic(icon)}${fields[k]}</button>`:'';
  return `<div class="about"><p class="lead">${esc(text('summary')||tr('No description yet','暂无说明'))}</p>
    <div class="chips">${more('how_it_works','layers')}${more('highlights','shield')}
     ${v.tags.length?tip('flag',tr('Tags','标签'),'chip',esc(v.tags.join(' · '))):''}
     ${frequency?tip('loop',tr('Rebalance frequency','调仓频率')+(v.rebalance_threshold==null?'':' · '+tr('threshold ','再平衡阈值 ')+percent(v.rebalance_threshold)),'chip',esc(frequency)):''}
     ${v.oos_start?tip('clock',tr('Out of sample starts after this date. Later returns were not used to design the strategy.','样本外分界日。分界日之后的收益用于检验策略。'),'chip',esc(v.oos_start)):''}</div>
    <p class="aboutText" hidden></p></div>
  ${isPublic(v)?'':`<details class="editor"><summary>${tr('Edit description','编辑策略说明')}</summary><form onsubmit="saveProfile(event,'${v.id}')">
    ${Object.entries(fields).map(([k,label],i)=>`<label>${label}<textarea rows="2" maxlength="${[500,3000,1500][i]}" name="${k}">${esc(v[k])}</textarea></label>`).join('')}
    <button class="dark">${tr('Save','保存')}</button></form></details>`}`;
}
function toggleAbout(button){
  const root=button.closest('.about'),box=root.querySelector('.aboutText'),open=button.getAttribute('aria-expanded')!=='true';
  root.querySelectorAll('[aria-expanded]').forEach(b=>b.setAttribute('aria-expanded',String(b===button&&open)));
  box.hidden=!open;box.textContent=button.dataset.text;hideTip();
}
async function saveProfile(event,id){
  event.preventDefault();
  try{
    await api('/strategies/'+id,Object.fromEntries(new FormData(event.target)),'PATCH');
    if(pilot===id)render();
  }catch(e){toast(e.message)}
}
function periodTable(m){
  const legacy=m.accounting_version==='akquant-legacy'?'<p class="warning">'+tr('Accounting changed. Rerun recommended.','口径已更新，建议重新运行')+'</p>':'';
  if(!m.full)return legacy+'<p>'+tr('Legacy run. Run again for the new metrics.','旧版结果，请重新回测以查看新增指标。')+'</p>';
  const fields=performanceFields();
  return legacy+`<div class="panel periodTable"><table><thead><tr><th>${tr('Performance','指标')}</th><th>${tr('Full period','全区间')} · ${m.full.observations}${tr(' days',' 日')}</th>
    <th>${tr('Out of sample','样本外')} · ${m.oos?.observations??0}${tr(' days',' 日')}</th></tr></thead>
    <tbody>${Object.entries(fields).map(([key,label])=>`<tr><td>${label}</td><td>${metricText(key,m.full[key])}</td><td>${metricText(key,m.oos?.[key])}</td></tr>`).join('')}</tbody></table>
    <p class="muted">${tr('Returns after the boundary only. A dash means insufficient data or an undefined statistic.','样本外只计算分界日之后的收益。数据不足或指标无定义时显示短横线。')}</p></div>`;
}
const presets=['1M','3M','6M','YTD','1Y','3Y','All'];
function windowStart(end,period){
  if(period==='All')return '';
  if(period==='YTD')return end.slice(0,4)+'-01-01';
  const d=new Date(end+'T00:00:00Z'),day=d.getUTCDate();
  d.setUTCDate(1);
  d.setUTCMonth(d.getUTCMonth()-parseInt(period)*(period.endsWith('Y')?12:1));
  const last=new Date(Date.UTC(d.getUTCFullYear(),d.getUTCMonth()+1,0)).getUTCDate();
  d.setUTCDate(Math.min(day,last));
  return d.toISOString().slice(0,10);
}
function liveDetail(v){
  return `<section class="live detail">
    <div class="detailTop">${iconButton('back',tr('Explore strategies','返回策略广场'),'browseMarket()')}<div class="sid">${tile(glyph(v))}
     <div><h2 class="strategyName">${esc(v.name)}</h2>
     <small>${sourceName(v)} · v${v.revision} · ${universe(v)} ${v.profile_draft?tip('doc',tr('Draft profile, pending review','草稿资料，待组内确认')):''}</small>${v.placeholder?placeholderTag():''}</div></div>
     <div class="row actions">
       ${iconButton('copy',tr('Make private copy','复制为私有策略'),`backendAction(()=>copyPilot('${v.id}'))`)}
       ${pickFor(v)}
       ${iconButton('work',tr('Open in Studio','在工作台打开'),`backendAction(()=>showPilot('${v.id}',true))`)}
       ${toolsFor(v)}
     </div></div>
    ${paperForm(v)}${plainProfile(v)}${signalPanel(v.shared?.signal)}
    <p id="jobState" role="status"></p><div id="comparison" class="scroll"></div><div id="runOutput"></div>
    ${publication(v)}${adminForm(v)}
    ${isPublic(v)?(account?'<div id="hotPosts" class="panel"></div>':'')+'<div id="discussion" class="panel"></div>':''}
  </section>`;
}
async function runForm(e,v,serial){
  e.preventDefault();
  const fields=new FormData(e.target);
  const params=Object.fromEntries(Object.keys(v.params).map(k=>[k,Number(fields.get(k))]));
  const body={params,start:fields.get('start'),end:fields.get('end'),version_id:v.version_id};
  e.submitter.disabled=true;
  runStarted=Date.now();followRun='pending';runProgress({id:'pending',status:'queued'});
  try{
    const job=await api('/backtests',body);
    if(serial===viewSerial){$('runOutput').innerHTML='';$('runLabel')?.replaceChildren();ws.shown=null;followRun=job.id;watch(job,serial)}
  }catch(error){if(serial===viewSerial){$('jobState').textContent=error.message;runProgress({status:'failed',error:error.message});e.submitter.disabled=false}}
}
// Visible progress next to the Run button. The API reports status only, so the bar is indeterminate.
let followRun=null,runStarted=0;
function runProgress(job){
  const box=$('runProgress');if(!box)return;
  const secs=Math.round((Date.now()-runStarted)/1000);
  const busy=['queued','running'].includes(job.status);
  box.hidden=false;box.className='runProgress '+job.status;
  box.innerHTML=busy?`<div class="bar"><strong>${stateLabel(job.status)}</strong><small>${tr('Elapsed','已用时')} ${secs}s</small></div><progress></progress><small>${job.status==='queued'?tr('Waiting for a worker…','等待计算资源…'):tr('Running AKQuant backtest…','AKQuant 回测计算中…')}</small>`
   :job.status==='succeeded'?`<div class="bar"><strong>${ic('check')}${tr('Done','已完成')}</strong><small>${tr('Took','用时')} ${secs}s</small></div><button type="button" class="link" onclick="studioActions.panel('test')">${tr('View result','查看结果')} ${ic('arrow')}</button>`
   :`<div class="bar"><strong>${stateLabel(job.status)}</strong></div><small>${esc(job.error||'')}</small>`;
}
async function watch(job,serial){
  if(serial!==viewSerial)return;
  const busy=['queued','running'].includes(job.status);
  const button=document.querySelector('#paramsForm button');
  if(button)button.disabled=busy;
  $('jobState').textContent=stateLabel(job.status)+' · '+job.inputs.start+' — '+job.inputs.end+Object.entries(job.inputs.params).map(([k,n])=>' · '+k+' '+n).join('')+(job.error?' · '+job.error:'');
  if(job.id===followRun)runProgress(job);
  try{
    if(busy){
      pollTimer=setTimeout(async()=>{
        try{watch(await api('/backtests/'+job.id),serial)}catch(e){watchError(e,serial)}
      },600);
    }else if(job.status==='succeeded'){
      const result=await api('/backtests/'+job.id+'/result');
      if(serial===viewSerial){
        const fresh=job.id===followRun;
        if(fresh)followRun=null;
        paintResult(job.id,result);studioResult(job,result,fresh);
      }
    }else if(job.id===followRun){followRun=null;if(job.status==='failed')studioFailed(job)}
  }catch(e){watchError(e,serial)}
}
// A failed poll must not replace the Studio, which may hold unsaved code.
function watchError(e,serial){
  if(!$('studio')||e.status===401)return showError(e,serial);
  if(serial!==viewSerial)return;
  $('jobState').textContent=e.message;
  runProgress({status:'failed',error:e.message});
  const button=find('#paramsForm button.dark');
  if(button)button.disabled=false;
}
// The chosen range stays with its chart when the page is drawn again.
let chartRange={};
function paintResult(id,result,range=chartRange.id===id?chartRange.range:'All'){
  const {metrics:m,snapshot:s}=result;
  chartRange={id,range};
  const run=$('studio')&&ws.runs.get(id);
  // An older version on screen must not stand in for the version being published.
  if($('publish')&&!id.startsWith('/')&&(!run||run.version===ws.v?.version_id)){
    const preview=$('preview');
    if(preview)preview.dispatchEvent(new CustomEvent('completed',{detail:m}));
  }
  const cutoff=windowStart(result.curve.at(-1).date,range);
  const curve=result.curve.filter(p=>p.date>=cutoff);
  const keep=activeRun?.id===id?activeRun.curve[activeRun.day]?.date:null;
  activeRun={id,curve,result,offset:result.curve.length-curve.length,day:0,days:activeRun?.result===result?activeRun.days:new Map(),traded:new Set(result.trade_days)};
  // Dots and jumps only help when trading days are the exception.
  if(activeRun.traded.size>result.curve.length*.6)activeRun.traded.clear();
  const H=activeRun.h=$('runOutput').clientWidth>1000?150:200;
  const first=curve[0].date, last=curve.at(-1).date;
  const boundary=curve.findIndex(p=>p.date>m.oos_start);
  const spans=m.oos_start&&first<=m.oos_start&&m.oos_start<last;
  let lo=Infinity,hi=-Infinity;
  for(const p of curve){lo=Math.min(lo,p.nav,p.benchmark);hi=Math.max(hi,p.nav,p.benchmark)}
  const x=i=>72+i*708/Math.max(1,curve.length-1), y=n=>24+H-(n-lo)*H/(hi-lo||1);
  const inRange=k=>{const n=curve.at(-1)[k]/curve[0][k]-1;return `<b class="${signed(n)}">${percentShort(n)}</b>`};
  const line=k=>curve.map((p,i)=>x(i)+','+y(p[k])).join(' ');
  const costs=[[tr('Trades','成交笔数'),m.trades],[tr('Fees','累计费用'),whole(m.total_fees)],[tr('Slippage','累计滑点')+' · '+(m.slippage_bps??0)+' bp',whole(m.total_slippage)],[tr('Initial cash','初始资金'),whole(m.initial_cash)],[tr('Final value','期末价值'),whole(m.final_value)],[tr('Final NAV','期末净值'),m.nav.toFixed(4)]];
  if(m.accounting_version==='fills-v1')costs.unshift([tr('Annual turnover','年化换手率'),percentPlain(m.annual_turnover)],[tr('Trades / year','年均成交笔数'),m.annual_trades?.toFixed(1)??'—'],[tr('Total cost','成本合计'),whole(m.total_cost)],[tr('Cost / capital','成本占初始资金'),percentPlain(m.cost_initial)],[tr('Cost / avg. equity','成本占平均权益'),percentPlain(m.cost_average)]);
  const kind=id.startsWith('/papers')?tr('Paper trading','模拟交易'):id.startsWith('/')?tr('Shared backtest','共享历史回测'):tr('Personal backtest','个人历史回测');
  const facts=[kind+' · '+tr('full-period metrics','指标为全区间'),(s.synthetic?tr('Synthetic data','合成数据'):tr('Historical daily bars','历史日线行情'))+' · '+tr('Benchmark ','基准 ')+instrument(s.benchmark),m.oos_start?tr('OOS boundary ','样本外分界 ')+m.oos_start:''].filter(Boolean).join('\n');
  const top=m.full?`<div class="topMetrics">${['cumulative','annualized','excess','max_drawdown','sharpe'].map(key=>`<div><small>${performanceFields()[key]}</small><b class="${['max_drawdown','sharpe'].includes(key)?'':signed(m.full[key])}">${metricShort(key,m.full[key])}</b></div>`).join('')}</div>`:'';
  $('runOutput').innerHTML=`
    <div class="report"><div class="panel chartPanel">
    <div class="factLine"><span>${kind}</span><span>${s.start} — ${s.end}</span>${s.synthetic?'<b class="warning">'+tr('Synthetic data','合成数据')+'</b>':''}${tip('info',facts)}${costTag(m)}${id.startsWith('/papers/')?'':downloadButton('run')}</div>
    ${m.accounting_version?'':'<b class="warning">'+tr('Accounting changed. Rerun recommended.','口径已更新，建议重新运行')+'</b>'}
    ${top}
    <div class="bar">
      <div class="row legend"><span><i></i>${tr('Strategy','策略')}</span><span class="base"><i></i>${instrument(s.benchmark)}</span><small id="hoverRead"></small></div>
      <div class="row presets">${presets.map(r=>`<button aria-pressed="${r===range}" class="${r===range?'on':''}" onclick="paintResult(activeRun.id,activeRun.result,'${r}')">${r==='All'?tr('All','全部'):r}</button>`).join('')}</div>
    </div>
    ${range==='All'?'':`<p class="rangeRead">${tr('From ','自 ')}${first}${tr(': strategy ',' 起：策略 ')}${inRange('nav')}${tr(', benchmark ','，基准 ')}${inRange('benchmark')}<small>${tr('The figures above cover the full period','上方指标为全区间')}</small></p>`}
    <svg id="navPlot" role="img" aria-label="${tr('Strategy and benchmark NAV','策略与基准净值')}"  viewBox="0 0 800 ${65+H}" style="width:100%;cursor:crosshair;display:block">
    ${[0,.25,.5,.75,1].map(r=>`<path stroke="var(--line)" d="M72 ${24+H-H*r}H780"/><text fill="currentColor" x="0" y="${29+H-H*r}">${(lo+(hi-lo)*r).toFixed(2)}</text>`).join('')}
    ${spans?`<rect x="${x(boundary-0.5)}" y="24" width="${780-x(boundary-0.5)}" height="${H}" fill="var(--teal)" opacity=".08"/><path stroke="#cd8538" stroke-width="2" stroke-dasharray="6 4" d="M${x(boundary-0.5)} 24V${24+H}"/><text x="${Math.min(x(boundary-.5),605)}" y="18" fill="currentColor">OOS · ${m.oos_start}</text>`:''}
    ${curve.length===1?`<circle cx="72" cy="${y(curve[0].nav)}" r="4" fill="var(--teal)"/><circle cx="72" cy="${y(curve[0].benchmark)}" r="4" fill="#a277e3"/>`:''}
    <defs><linearGradient id="area" x2="0" y2="1"><stop stop-color="var(--blue)" stop-opacity=".16"/><stop offset="1" stop-color="var(--blue)" stop-opacity="0"/></linearGradient></defs>
    <polygon fill="url(#area)" points="72,${24+H} ${line('nav')} ${x(curve.length-1)},${24+H}"/>
    <polyline fill="none" stroke="var(--benchmark)" stroke-width="2" points="${line('benchmark')}"/>
    <polyline class="navLine" pathLength="1" fill="none" stroke="var(--blue)" stroke-width="2.5" stroke-linejoin="round" points="${line('nav')}"/>
    <g id="hoverPoint" style="visibility:hidden">
      <path id="hoverDay" stroke="var(--blue)" stroke-dasharray="3 4"/>
      <circle id="hoverDot" r="6" stroke="var(--paper)" stroke-width="2" fill="var(--blue)"/>
    </g>
    <path id="cursorDay" stroke="currentColor" stroke-dasharray="3 5"/>
    <text x="72" y="${55+H}" fill="currentColor">${first}</text><text text-anchor="end" x="780" y="${55+H}" fill="currentColor">${s.end}</text></svg>
    <div class="dayNav" onkeydown="dayKeys(event)">
      <div class="row daySteps">${activeRun.traded.size?iconButton('first',tr('Previous day with trades','上一个有成交的交易日'),'jumpTrade(-1)'):''}${iconButton('left',tr('Previous day · ←','前一交易日 · ←'),'stepDay(-1)')}
        <input type="date" id="dayPicker" aria-label="${tr('Trading day','交易日')}" min="${first}" max="${last}" onchange="pickDate(this.value)">
        ${iconButton('right',tr('Next day · →','后一交易日 · →'),'stepDay(1)')}${activeRun.traded.size?iconButton('last',tr('Next day with trades','下一个有成交的交易日'),'jumpTrade(1)'):''}</div>
      <div id="dayFacts" class="dayFacts" aria-live="polite"></div></div>
    <div id="dayStrip" class="dayStrip" role="group" aria-label="${tr('Daily returns','每日收益')}"></div>
    <div id="dayInfo"></div></div></div>
    <details class="fold"><summary>${ic('chart')}<b>${tr('All metrics','全部指标')}</b>${m.oos?`<span>${tr('OOS','样本外')} <em class="${signed(m.oos.cumulative)}">${percentShort(m.oos.cumulative)}</em></span><span>${tr('Sharpe','夏普比率')} ${metricShort('sharpe',m.oos.sharpe)}</span>`:''}${ic('down')}</summary>${periodTable(m)}</details>
    <details class="fold"><summary>${ic('sliders')}<b>${tr('Costs & activity','交易与成本')}</b><span>${tr('Trades','成交')} ${m.trades}</span>${m.total_cost==null?'':`<span>${tr('Cost','成本')} ${whole(m.total_cost)}</span>`}${ic('down')}</summary>
    <div class="tiles">${costs.map(([k,n])=>`<div><small>${k}</small><strong>${n}</strong></div>`).join('')}</div>${symbolList(s.names)}</details>`;
  function pointAt(e){
    const box=e.currentTarget.getBoundingClientRect();
    const ratio=((e.clientX-box.left)*800/box.width-72)/708;
    return Math.round(Math.max(0,Math.min(1,ratio))*(curve.length-1));
  }
  const plot=$('navPlot');
  let dragging=false;
  plot.onpointerdown=e=>{dragging=true;try{plot.setPointerCapture(e.pointerId)}catch{}selectDay(pointAt(e))};
  plot.onpointerup=plot.onpointercancel=()=>{dragging=false};
  plot.onpointermove=e=>{
    const i=pointAt(e),point=curve[i];
    if(dragging&&i!==activeRun.day)selectDay(i);
    $('hoverDay').setAttribute('d','M'+x(i)+' 18V'+(28+H));
    $('hoverDot').setAttribute('cx',x(i));$('hoverDot').setAttribute('cy',y(point.nav));
    $('hoverPoint').style.visibility='visible';
    $('hoverRead').textContent=point.date+' · '+point.nav.toFixed(4)+' / '+point.benchmark.toFixed(4);
  };
  plot.onpointerleave=()=>{$('hoverPoint').style.visibility='hidden';$('hoverRead').textContent=''};
  const kept=keep?curve.findIndex(p=>p.date===keep):-1;
  selectDay(kept<0?curve.length-1:kept);
  let width=$('dayStrip').clientWidth;
  new ResizeObserver(([e])=>{const w=Math.round(e.contentRect.width);if(w&&Math.abs(w-width)>20&&e.target.isConnected){width=w;paintStrip()}}).observe($('dayStrip'));
}
const percentPlain=n=>n==null?'—':(n*100).toFixed(2)+'%';
const whole=n=>n==null?'—':Math.round(n).toLocaleString('en-US');
const metricShort=(key,n)=>n==null?'—':['beta','sharpe','calmar','r_squared'].includes(key)?n.toFixed(2):percentShort(n);
function stepDay(by){selectDay(Math.max(0,Math.min(activeRun.curve.length-1,activeRun.day+by)))}
function jumpTrade(by){
  const {curve,traded,day}=activeRun;
  for(let i=day+by;i>=0&&i<curve.length;i+=by)if(traded.has(curve[i].date))return selectDay(i);
  toast(tr('No more trades in this range','所选区间内没有更多成交'));
}
function pickDate(value){
  if(!value)return;
  const {curve}=activeRun;
  let i=curve.findIndex(p=>p.date>=value);
  if(i<0)i=curve.length-1;
  if(curve[i].date!==value)toast(tr('No trading on '+value+'. Showing '+curve[i].date,value+' 不是交易日，已显示 '+curve[i].date));
  selectDay(i);
}
function dayKeys(e){
  if(e.target.id==='dayPicker'||!['ArrowLeft','ArrowRight'].includes(e.key))return;
  e.preventDefault();stepDay(e.key==='ArrowLeft'?-1:1);
}
function dailyReturn(i){
  const {curve,result,offset}=activeRun,before=result.curve[offset+i-1];
  return before?curve[i].nav/before.nav-1:0;
}
// One bar per trading day around the selected one, so daily returns can be stepped through directly.
function paintStrip(){
  const {curve,traded,day}=activeRun,box=$('dayStrip');
  const count=Math.min(curve.length,Math.max(15,Math.min(61,Math.floor(box.clientWidth/22)))),start=Math.max(0,Math.min(curve.length-count,day-Math.floor(count/2)));
  const days=Array.from({length:count},(_,k)=>start+k),moves=days.map(dailyReturn),top=Math.max(.002,...moves.map(Math.abs));
  box.innerHTML=days.map((i,k)=>`<button type="button" class="sb ${i===day?'on':''}" tabindex="-1" onclick="selectDay(${i})" aria-label="${curve[i].date}" data-tip="${curve[i].date}  ${percentShort(moves[k])}${traded.has(curve[i].date)?'\n'+tr('Has trades','当日有成交'):''}"><i class="${signed(moves[k])}" style="--h:${Math.max(3,Math.abs(moves[k])/top*100).toFixed(1)}%"></i>${traded.has(curve[i].date)?'<u></u>':''}</button>`).join('');
}
async function selectDay(i){
  const run=activeRun,{id,curve}=run,point=curve[i],serial=++requestDay,move=(run.day=i,dailyReturn(i));
  $('dayPicker').value=point.date;
  $('cursorDay').setAttribute('d','M'+(72+i*708/Math.max(1,curve.length-1))+' 18V'+(28+run.h));
  hideTip();paintStrip();
  const fact=(label,n)=>`<span><small>${label}</small><b class="${signed(n)}">${percentShort(n)}</b></span>`;
  $('dayFacts').innerHTML=fact(tr('Day','当日'),move)+fact(tr('To date','累计'),point.nav-1)+fact(tr('Excess','超额'),point.excess);
  const panel=$('dayInfo');
  try{
    // Dragging across the chart passes many days. Only fetch the one it settles on.
    if(!run.days.has(point.date)){
      panel.classList.add('waiting');
      await new Promise(r=>setTimeout(r,run.days.size?110:0));
      if(serial!==requestDay)return;
      const d=await api((id.startsWith('/')?id:'/backtests/'+id+'/result')+'?day='+point.date);
      run.days.set(point.date,d);
    }
    if(serial!==requestDay)return;
    const d=run.days.get(point.date);
    panel.classList.remove('waiting');
    const names=run.result.snapshot.names;
    const label=s=>s==='sh.000300'?tr('CSI 300 Index','沪深300指数')+' '+tip('info',tr('Simulated instrument','模拟标的，不是可交易的股票')):instrument(s,names);
    const adjusted=tip('info',tr('Back-adjusted price','后复权价格'));
    const ledger=(icon,title,head,rows,empty)=>`<section><h3>${ic(icon)}${title}<span class="label">${rows.length}</span></h3>${rows.length?
      `<div class="scroll"><table><thead><tr>${head.map(h=>'<th>'+h+'</th>').join('')}</tr></thead><tbody>${rows.map(r=>'<tr>'+r.map(c=>'<td>'+c+'</td>').join('')+'</tr>').join('')}</tbody></table></div>`:`<p class="none">${empty}</p>`}</section>`;
    const symbol=tr('Instrument','标的'),quantity=tr('Quantity','数量');
    const held=[...d.positions].sort((a,b)=>b.weight-a.weight),most=Math.max(.0001,...held.map(p=>p.weight));
    panel.innerHTML=`<div class="dayGrid">${ledger('layers',tr('Holdings','持仓'),[symbol,tr('Weight','权重'),quantity,tr('Close','收盘价')+adjusted],
      held.map(p=>[label(p.symbol),`<span class="weight" style="--w:${(p.weight/most*100).toFixed(1)}%">${percentPlain(p.weight)}</span>`,Number(p.quantity).toLocaleString('en-US')+' '+(p.symbol==='sh.000300'?tr('units','份'):tr('shares','股')),Number(p.close).toFixed(2)]),tr('No positions','空仓'))}
      ${ledger('diff',tr('Trades','成交'),[symbol,tr('Side','方向'),quantity,tr('Price','价格')+adjusted,tr('Cost','成本')],
      d.trades.map(t=>[label(t.symbol),t.side==='buy'?'<span class="pos">'+tr('Buy','买入')+'</span>':'<span class="neg">'+tr('Sell','卖出')+'</span>',
        t.symbol==='sh.000300'?esc(t.quantity)+tr(' units',' 份'):esc(t.lots)+tr(' lots',' 手'),Number(t.price).toFixed(2),
        `<span data-tip="${tr('Fees','费用')} ${t.fee.toFixed(2)}\n${tr('Slippage','滑点')} ${t.slippage?.toFixed(2)??'—'}">${(t.fee+(t.slippage||0)).toFixed(2)}</span>`]),tr('No trades','无成交'))}</div>`;
    if(d.cash!=null)$('dayFacts').insertAdjacentHTML('beforeend',`<span><small>${tr('Cash','现金')}</small><b>${whole(d.cash)}</b></span>`);
  }catch(e){if(serial===requestDay){panel.classList.remove('waiting');panel.textContent=e.message}}
}
function showError(e,serial){
  if(serial!==viewSerial)return;
  document.body.classList.remove('studioOn');$('app').className='wrap';$('app').inert=false;entering=null;
  $('app').innerHTML=e.status===401?'<div class="panel"><p>'+tr('Your session has ended. Unsent work is kept until you close this page.','登录已失效。重新登录后可以继续，关闭页面前未提交的内容都会保留。')+'</p><button class="dark" onclick="loginAgain()">'+tr('Log in','重新登录')+'</button></div>'
    :'<div class="panel"><p>'+esc(e.message)+'</p><button onclick="render()">'+tr('Retry','重试')+'</button></div>';
}
