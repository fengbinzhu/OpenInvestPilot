// Strategy detail, publication, runs and results.
'use strict';
function showPilot(id,edit=false){
  pilot=id;go(edit?'Studio':'A-Shares',true);
}
async function copyPilot(id){
  try{const v=await api('/strategies/'+id+'/copy',null);showPilot(v.id,true)}
  catch(e){toast(e.message)}
}
function publication(v){
  if(!v.mine)return '';
  if(v.community)return `<button id="withdraw">${tr('Withdraw publication','撤回发布')}</button>`;
  if(!v.runnable||(v.locked&&!v.readable))return '';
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
    check.checked=false;check.disabled=!!r.locked||!r.readable;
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
  "At each close, compare the price with its recent average. Target 95% above the average and hold cash otherwise.": "每天收盘比较价格和近期均价。高于均价时投入约 95% 的资金，否则持有现金。",
  "Cash can reduce exposure in a decline, but the rule may miss a rebound and frequent trades add costs.": "持有现金可能减少下跌时的损失，也可能错过反弹，频繁交易会增加成本。",
  "Rank current index members by price relative to their recent average.": "按股价相对近期均价的强弱，对当日指数成分股排序。",
  "Compare each close with its four-day average. Split about 95% equally among the selected stocks.": "每天比较收盘价与四日均价，选出排名靠前的股票，合计投入约 95% 的资金，等权持有。",
  "The holdings can change as leaders change. Concentration and turnover can increase risk relative to the index.": "持仓可随领涨股票变化。与指数相比，集中持仓和频繁换仓可能增加风险。"
};
function instrument(code,names={}){
  if(!code)return '—';
  if(code.startsWith('index/'))return esc(indexLabel(code.slice(6)));
  const label=esc([code.split('.').pop(),names[code]||(code==='sh.000300'?tr('CSI 300','沪深 300'):'')].filter(Boolean).join(' '));
  if(!validMarketCode(code))return label;
  const symbol=code.toUpperCase();
  return `<a class="instrumentLink" data-instrument="${symbol}" href="#Markets/${symbol}">${label}</a>`;
}
function indexLabel(code){
  return ({CSI300:tr('CSI 300','沪深300'),CSI500:tr('CSI 500','中证500'),CSI1000:tr('CSI 1000','中证1000'),CHINEXT:tr('ChiNext','创业板'),CSI_ALL:tr('CSI All Share','中证全指'),standard:tr('Broad market','全市场'),CSI_AI:tr('AI','人工智能'),CSI_CONS:tr('Consumer','消费'),CSI_IT:tr('Information technology','信息技术'),CSI_MED:tr('Healthcare','医药'),CSI_SEMI:tr('Semiconductors','半导体'),liquid:tr('Liquid ETFs','流动性 ETF'),tradable:tr('Tradable ETFs','可交易 ETF'),equity_sector:tr('Sector ETFs','行业 ETF'),equity_broad:tr('Broad ETFs','宽基 ETF'),equity_style:tr('Style ETFs','风格 ETF')})[code]||code;
}
function universe(v){
  const snap=(v.shared||v.latest)?.snapshot;
  if(v.locked)return esc(marketLabel(v.market)+' · '+(v.universe?indexLabel(v.universe):v.tags?.[1]||tr('Portfolio','组合')));
  if(v.pool?.length)return (v.market==='AShareETF'?marketLabel(v.market)+' · ':'')+v.pool.slice(0,3).map(code=>instrument(code,snap?.names)).join(' / ')+(v.pool.length>3?tr(' and '+(v.pool.length-3)+' more',' 等 '+v.pool.length+' 只'):'');
  if(v.universe)return esc(indexLabel(v.universe));
  if(v.kind==='cross')return tr('Index constituents','指数成分股');
  return instrument(snap?.benchmark||v.benchmark||'—');
}
function symbolList(names){
  const codes=Object.keys(names||{});
  return codes.length>1?`<details><summary>${tr('Instruments in this run','本次回测标的')} (${codes.length})</summary><p style="max-height:12rem;overflow:auto">${codes.map(c=>instrument(c,names)).join(' · ')}</p></details>`:'';
}
function plainProfile(v){
  const fields={summary:tr('Summary','策略概述'),how_it_works:tr('How it works','运作原理'),highlights:tr('Highlights & risks','亮点与风险')};
  const text=k=>tr(v[k],exampleText[v[k]]||v[k])||'',brief=s=>s.length>160?s.slice(0,160)+'…':s;
  const more=(k,icon)=>text(k)?`<button type="button" class="chip sb" aria-expanded="false" data-text="${esc(text(k))}" data-tip="${esc(brief(text(k)))}" onclick="toggleAbout(this)">${ic(icon)}${fields[k]}</button>`:'';
  return `<div class="about"><p class="lead">${esc(text('summary')||tr('No description yet','暂无说明'))}</p>
    ${cadenceHint(v)?`<p class="muted rebalanceNote">${esc(cadenceHint(v))}</p>`:''}
    <div class="chips">${more('how_it_works','layers')}${more('highlights','shield')}
     ${v.tags.length?tip('flag',tr('Tags','标签'),'chip',esc(v.tags.map(tagLabel).join(' · '))):''}
     ${v.oos_start?tip('clock',metricHint('oos'),'chip',esc(v.oos_start)):''}</div>
    <p class="aboutText" hidden></p>
    ${feed.admin&&v.official&&v.library_path?`<p class="libraryPath muted">${tr('Strategy folder','策略目录')} <code>${esc(v.library_path)}</code></p>`:''}</div>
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
  const legacy=m.accounting_version!=='aqtrader-v1'?'<p class="warning">'+tr('Legacy engine. This result is read-only.','旧引擎，不能再运行')+'</p>':'';
  if(!m.full)return legacy+'<p>'+tr('Historical results.','历史结果。')+'</p>';
  const fields=performanceFields();
  return legacy+`<div class="panel periodTable"><table><thead><tr><th>${tr('Performance','指标')}</th><th>${tr('Full period','全区间')} · ${m.full.observations}${tr(' days',' 日')}</th>
    <th>${metricLabel('oos',tr('Out of sample','样本外'))} · ${m.oos?m.oos.observations+tr(' days',' 日'):'—'}</th></tr></thead>
    <tbody>${Object.entries(fields).map(([key,label])=>`<tr><td>${metricLabel(key,label,m.oos?[m.full[key],m.oos[key]]:m.full[key])}</td><td>${metricText(key,m.full[key])}</td><td>${metricText(key,m.oos?.[key])}</td></tr>`).join('')}</tbody></table>
    <p class="muted">${tr('Returns after the boundary only. A dash means insufficient data or an undefined statistic.','样本外只计算分界日之后的收益。数据不足或指标无定义时显示短横线。')}</p></div>`;
}
const presets=['1M','3M','6M','YTD','1Y','3Y','All'];
const rangeFits=(first,last,range)=>range==='All'||windowStart(last,range)>first;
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
     <div><h2 class="strategyName">${esc(v.name)}</h2>${strategyBadges(v)}
     <small>${sourceName(v)} · v${v.revision} · ${universe(v)} ${v.profile_draft?tip('doc',tr('Draft profile, pending review','草稿资料，待组内确认')):''}</small>${v.placeholder?placeholderTag():''}</div></div>
     <div class="row actions">
       ${v.can_copy?iconButton('copy',tr('Make private copy','复制为私有策略'),`backendAction(()=>copyPilot('${v.id}'))`):''}
       ${pickFor(v)}
       ${v.runnable?iconButton('work',v.locked&&!v.readable?tr('Run backtest','运行回测'):tr('Open in Studio','在工作台打开'),`trialAction(()=>showPilot('${v.id}',true))`):''}
       ${toolsFor(v)}
     </div></div>
    ${!v.runnable?`<p class="warning">${tr('Legacy engine. This version is read-only.','旧引擎，不能再运行')}</p>`:''}
    ${paperForm(v)}${plainProfile(v)}${signalPanel(v.shared?.signal)}
    <p id="jobState" role="status"></p><div id="comparison" class="scroll"></div><div id="runOutput"></div>
    ${publication(v)}${adminForm(v)}
    ${isPublic(v)&&account&&!account.guest?'<div id="strategyPosts" class="panel"></div>':''}
  </section>`;
}
let tracking=new AbortController(),runStarted=null,runClock;
function stopTracking(){
  clearInterval(runClock);runStarted=null;
  tracking.abort();tracking=new AbortController();
  return tracking.signal;
}
const reconnectText=()=>tr('Connection lost. Reconnecting…','连接中断，正在重连…');
const interrupted=error=>error.status>=500||error instanceof TypeError||error instanceof SyntaxError;
function waitForPoll(signal,delay,online=false){
  return new Promise(resolve=>{
    function resume(){
      clearTimeout(timer);
      window.removeEventListener('online',resume);
      signal.removeEventListener('abort',resume);
      resolve();
    }
    const timer=setTimeout(resume,delay);
    signal.addEventListener('abort',resume,{once:true});
    if(online)window.addEventListener('online',resume,{once:true});
    if(signal.aborted)resume();
  });
}
async function retryRead(read,signal,notice){
  let delay=1000;
  for(;;){
    signal.throwIfAborted();
    try{
      const value=await read();
      signal.throwIfAborted();
      return value;
    }catch(error){
      if(signal.aborted||!interrupted(error))throw error;
      notice(reconnectText());
      await waitForPoll(signal,delay,true);
      delay=Math.min(10000,delay*2);
    }
  }
}
async function submitJob(body,signal,notice){
  signal.throwIfAborted();
  const request_id=Array.from(crypto.getRandomValues(new Uint8Array(16)),byte=>byte.toString(16).padStart(2,'0')).join('');
  try{
    const job=await api('/backtests',{...body,request_id});
    if(job.id)return job;
  }catch(error){if(!interrupted(error))throw error}
  signal.throwIfAborted();
  notice(tr('Checking whether your backtest was submitted…','正在确认回测是否已提交…'));
  const recent=await retryRead(()=>api('/backtests'),signal,notice);
  const found=recent.items.find(job=>job.inputs.request_id===request_id);
  if(!found)throw Error(tr('Backtest not submitted. Please try again.','回测未提交成功，请重试。'));
  return found;
}
// Comparisons can contain five entries. Wait for our own batch before
// admitting more, including on sites configured with fewer than three slots.
async function runBatch(bodies,signal,notice,progress){
  const jobs=[];
  let batch=3;
  while(jobs.length<bodies.length){
    const first=jobs.length;
    for(const body of bodies.slice(first,first+batch)){
      try{jobs.push(await submitJob(body,signal,notice))}
      catch(error){
        if(error.data?.code!=='backtest_active'||jobs.length===first)throw error;
        batch=jobs.length-first;
        break;
      }
    }
    await pollJobs(jobs.slice(first),signal,notice,progress&&(n=>progress(first+n)));
  }
  return jobs;
}
async function pollJobs(jobs,signal,notice,progress){
  for(;;){
    const states=await retryRead(()=>Promise.all(jobs.map(job=>api('/backtests/'+job.id))),signal,notice);
    const stopped=states.find(job=>['failed','cancelled'].includes(job.status));
    if(stopped)throw Error(stateLabel(stopped.status)+(stopped.error?' · '+stopped.error:''));
    const done=states.filter(job=>job.status==='succeeded').length;
    if(done===jobs.length)return;
    notice(progress?progress(done):states.map(job=>stateLabel(job.status)).join(' / '));
    await waitForPoll(signal,750);
  }
}
function runBusy(busy){
  for(const button of document.querySelectorAll('#paramsForm button.dark,#studio [data-do=compare],#studio [data-do=saveRun]'))button.disabled=busy;
}
function runFeedback(){
  clearInterval(runClock);
  const state=$('jobState'),progress=$('runProgress');
  if(!progress)return state;
  progress.hidden=devMode()&&(!ws.side||ws.view!=='test');
  progress.className='runProgress';
  if(progress.hidden)return state;
  state.textContent='';
  return progress;
}
function watchError(error,serial){
  if(serial!==viewSerial)return;
  runBusy(false);
  if(!$('studio'))return showError(error,serial);
  const box=runFeedback();
  box.textContent=error.message;
  if(error.status===401)box.insertAdjacentHTML('beforeend',`<button type="button" class="link" onclick="loginAgain()">${tr('Log in','重新登录')}</button>`);
}
function resultUnavailable(box,reload){
  const text=tr('Backtest completed. Results are temporarily unavailable.','回测已完成，结果暂时无法读取');
  box.innerHTML=`${text} <button type="button" class="link">${tr('Reload','重新加载')}</button>`;
  box.querySelector('button').onclick=event=>{event.currentTarget.disabled=true;reload()};
}
async function loadShared(id,serial,signal=tracking.signal){
  const path='/strategies/'+id+'/shared';
  let result;
  const output=$('runOutput');
  const finish=output&&!output.childElementCount?loadingState(output,'detail'):null;
  try{result=await api(path).finally(finish)}
  catch(error){
    if(signal.aborted)return;
    if(interrupted(error))resultUnavailable($('jobState'),()=>loadShared(id,serial,signal));
    else watchError(error,serial);
    return;
  }
  if(signal.aborted)return;
  $('jobState').textContent=$('studio')?tr('Shared backtest. You have not run your own yet.','共享历史回测，你还没有运行自己的回测。'):'';
  paintResult(path,result);
  if($('studio'))studioResult(null,result);
}
function showElapsed(box,prefix=''){
  const tick=()=>{box.textContent=prefix+tr('Elapsed','已用时')+' '+Math.round((Date.now()-runStarted)/1000)+'s'};
  tick();runClock=setInterval(tick,1000);
}
function runProgress(job){
  clearInterval(runClock);
  const box=$('runProgress');if(!box)return;
  const busy=['queued','running','reconnecting'].includes(job.status);
  const label=job.status==='reconnecting'?reconnectText():stateLabel(job.status);
  const time=runStarted===null?'':`<small>${busy?'':tr('Took','用时')+' '+Math.round((Date.now()-runStarted)/1000)+'s'}</small>`;
  box.hidden=false;box.className='runProgress '+job.status;
  box.innerHTML=busy?`<div class="bar"><strong>${label}</strong>${time}</div><progress></progress>${job.status==='reconnecting'?'':`<small>${job.status==='queued'?tr('Waiting for a worker…','等待计算资源…'):tr('Running aqtrader backtest…','aqtrader 回测计算中…')}</small>`}`
   :job.status==='succeeded'?`<div class="bar"><strong>${ic('check')}${tr('Done','已完成')}</strong>${time}</div><button type="button" class="link" onclick="studioActions.panel('test')">${tr('View result','查看结果')} ${ic('arrow')}</button>`
   :`<div class="bar"><strong>${label}</strong></div><small>${esc(job.error||'')}</small>`;
  if(busy&&runStarted!==null)showElapsed(box.querySelector('.bar small'));
}
function runNotice(text){
  const box=runFeedback();
  if(text!==reconnectText())box.textContent=text;
  else if(box===$('runProgress'))runProgress({status:'reconnecting'});
  else if(runStarted!==null)showElapsed(box,text+' · ');
  else box.textContent=text;
}
async function runForm(form,version,serial,compare=false){
  if(ws.saving||form.querySelector('button.dark').disabled||serial!==viewSerial)return;
  const fields=new FormData(form);
  ws.forms.set(version.id,Object.fromEntries(fields));
  const choice=await chooseRunVersion(version);
  if(!choice||serial!==viewSerial||form.querySelector('button.dark').disabled)return;
  if(choice==='save'){
    if(!ws.src){studioActions.panel('code');if(!await openSource())return}
    if(serial===viewSerial)return saveVersion(compare?'compare':true);
    return;
  }
  const params=Object.fromEntries(Object.keys(version.limits).map(key=>[key,Number(fields.get(key))]));
  const body={params,start:fields.get('start'),end:fields.get('end'),version_id:version.version_id};
  const signal=stopTracking();
  runBusy(true);$('comparison').replaceChildren();$('jobState').textContent='';
  if(compare)return compareVersions(body,signal);
  runStarted=Date.now();runProgress({status:'queued'});
  try{
    const job=await submitJob(body,signal,runNotice);
    if(signal.aborted)return;
    $('runOutput').replaceChildren();$('runLabel')?.replaceChildren();ws.shown=null;activeRun=null;
    watch(job,serial,true,signal);
  }catch(error){if(!signal.aborted)watchError(error,serial)}
}
async function watch(job,serial,fresh=false,signal=tracking.signal){
  if(serial!==viewSerial||signal.aborted)return;
  const busy=['queued','running'].includes(job.status);
  runBusy(busy);
  $('jobState').textContent=stateLabel(job.status)+' · '+job.inputs.start+' — '+job.inputs.end+Object.entries(job.inputs.params).map(([key,value])=>' · '+key+' '+value).join('')+(job.error?' · '+job.error:'');
  if(fresh||busy)runProgress(job);
  else if($('runProgress'))$('runProgress').hidden=true;
  if(busy){
    waitForPoll(signal,600).then(()=>retryRead(()=>api('/backtests/'+job.id),signal,runNotice))
      .then(next=>watch(next,serial,true,signal),error=>{if(!signal.aborted)watchError(error,serial)});
  }else if(job.status==='succeeded'){
    let result;
    try{result=await api('/backtests/'+job.id+'/result')}
    catch(error){
      if(signal.aborted)return;
      if(!interrupted(error))return watchError(error,serial);
      resultUnavailable(runFeedback(),()=>watch(job,serial,fresh,signal));return;
    }
    if(signal.aborted)return;
    $('jobState').textContent=$('studio')?'':paramText(job.inputs.params);
    paintResult(job.id,result);studioResult(job,result,fresh);
  }else if(fresh&&job.status==='failed')studioFailed(job);
}
// The chosen range stays with its chart when the page is drawn again.
let chartRange={};
async function selectRange(range){
  const run=activeRun,{id,result,ranges}=run,turn=run.turn={},serial=viewSerial;
  const metrics=find('#runOutput .topMetrics'),buttons=find('#runOutput .presets');
  const focused=buttons.contains(document.activeElement);
  function highlight(selected){
    for(const button of buttons.children){
      const on=button.dataset.range===selected;
      button.classList.toggle('on',on);button.setAttribute('aria-pressed',String(on));
    }
  }
  highlight(range);
  if(!ranges.has(range)){
    metrics?.setAttribute('aria-busy','true');
    const path=id.startsWith('/')?id:'/backtests/'+id+'/result';
    const last=result.curve.at(-1).date,start=windowStart(last,range);
    try{
      const data=await api(path+'?start='+start);
      if(serial!==viewSerial||activeRun!==run||turn!==run.turn)return;
      if(data.range?.end!==last||!result.curve.some(point=>point.date===data.range.start))throw Error();
      ranges.set(range,data.range);
    }catch{
      if(serial!==viewSerial||activeRun!==run||turn!==run.turn||!buttons.isConnected)return;
      metrics?.removeAttribute('aria-busy');highlight(chartRange.range);
      toast(tr('Range metrics unavailable. Showing the previous range.','区间指标暂时无法读取，仍显示原区间。'));return;
    }
  }
  if(serial!==viewSerial||activeRun!==run||turn!==run.turn||!buttons.isConnected)return;
  paintResult(id,result,range);
  if(focused&&document.activeElement===document.body)find('#runOutput .presets .on').focus({preventScroll:true});
}
function paintResult(id,result,range=chartRange.id===id?chartRange.range:'All'){
  const {metrics:m,snapshot:s}=result;
  const available=presets.filter(key=>rangeFits(result.curve[0].date,result.curve.at(-1).date,key));
  const ranges=activeRun?.result===result?activeRun.ranges:new Map([['All',m.full]]);
  const restore=available.includes(range)&&!ranges.has(range)?range:null;
  if(restore||!available.includes(range))range='All';
  const selected=ranges.get(range);
  chartRange={id,range};
  const run=$('studio')&&ws.runs.get(id);
  // An older version on screen must not stand in for the version being published.
  if($('publish')&&!id.startsWith('/')&&(!run||run.version===ws.v?.version_id)){
    const preview=$('preview');
    if(preview)preview.dispatchEvent(new CustomEvent('completed',{detail:m}));
  }
  const curve=range==='All'?result.curve:result.curve.filter(point=>point.date>=selected.start);
  const keep=activeRun?.id===id?activeRun.curve[activeRun.day]?.date:null;
  activeRun={id,curve,result,ranges,offset:result.curve.length-curve.length,day:0,days:activeRun?.result===result?activeRun.days:new Map(),traded:new Set(result.trade_days)};
  // Dots and jumps only help when trading days are the exception.
  if(activeRun.traded.size>result.curve.length*.6)activeRun.traded.clear();
  const H=activeRun.h=$('runOutput').clientWidth>1000?150:200;
  const first=curve[0].date, last=curve.at(-1).date;
  const boundary=curve.findIndex(p=>p.date>m.oos_start);
  const spans=m.oos_start&&first<=m.oos_start&&m.oos_start<last;
  const headroom=spans?8:0; // SVG units above the plot for the OOS label.
  let lo=Infinity,hi=-Infinity;
  for(const p of curve){lo=Math.min(lo,p.nav,p.benchmark);hi=Math.max(hi,p.nav,p.benchmark)}
  const x=i=>72+i*708/Math.max(1,curve.length-1), y=n=>24+H-(n-lo)*H/(hi-lo||1);
  const line=k=>curve.map((p,i)=>x(i)+','+y(p[k])).join(' ');
  const costs=[['trades',tr('Trades','成交笔数'),m.trades],['total_fees',tr('Fees','累计费用'),whole(m.total_fees)],['total_slippage',tr('Slippage','累计滑点')+' · '+(m.slippage_bps??0)+' bp',whole(m.total_slippage)],['initial_cash',tr('Initial cash','初始资金'),whole(m.initial_cash)],['final_value',tr('Final value','期末价值'),whole(m.final_value)],['nav',tr('Final NAV','期末净值'),m.nav.toFixed(4)]];
  if(['fills-v1','aqtrader-v1'].includes(m.accounting_version))costs.unshift(['annual_turnover',tr('Annual turnover','年化换手率'),percentPlain(m.annual_turnover)],['annual_trades',tr('Trades / year','年均成交笔数'),m.annual_trades?.toFixed(1)??'—'],['total_cost',tr('Total cost','成本合计'),whole(m.total_cost)],['cost_initial',tr('Cost / capital','成本占初始资金'),percentPlain(m.cost_initial)],['cost_average',tr('Cost / avg. equity','成本占平均权益'),percentPlain(m.cost_average)]);
  const kind=id.startsWith('/papers')?tr('Paper trading','模拟交易'):id.startsWith('/')?tr('Shared backtest','共享历史回测'):tr('Personal backtest','个人历史回测');
  const facts=[kind,(s.synthetic?tr('Synthetic data','合成数据'):tr('Historical daily bars','历史日线行情'))+' · '+tr('Benchmark ','基准 ')+instrument(s.benchmark),m.oos_start?tr('OOS boundary ','样本外分界 ')+m.oos_start:''].filter(Boolean).join('\n');
  const labels=performanceFields();
  if(range!=='All')Object.assign(labels,{cumulative:tr('Period return','区间收益'),benchmark_return:tr('Benchmark return','基准收益')});
  const keys=['cumulative',range==='All'?'annualized':'benchmark_return','excess','max_drawdown','sharpe'];
  const benchmark=s.benchmark?.startsWith('index/')?indexLabel(s.benchmark.slice(6)):s.benchmark==='sh.000300'?tr('CSI 300','沪深 300'):s.names?.[s.benchmark]||s.benchmark;
  const top=selected?`<div class="topMetrics">${keys.map(key=>`<div><small>${metricLabel(key,labels[key],selected[key],benchmark)}</small><b class="${['max_drawdown','sharpe'].includes(key)?'':signed(selected[key])}">${metricShort(key,selected[key])}</b></div>`).join('')}</div>`:'';
  $('runOutput').innerHTML=`
    <div class="report"><div class="panel chartPanel">
    <div class="factLine"><span>${kind}</span><span>${first} — ${last}</span>${s.synthetic?'<b class="warning">'+tr('Synthetic data','合成数据')+'</b>':''}${tip('info',facts)}${costTag(m)}${id.startsWith('/papers/')?'':downloadButton('run')}</div>
    ${m.accounting_version==='aqtrader-v1'&&result.runnable!==false?'':'<b class="warning">'+tr('Legacy engine. This result is read-only.','旧引擎，不能再运行')+'</b>'}
    ${top}
    <div class="bar">
      <div class="row legend"><span><i></i>${tr('Strategy','策略')}</span><span class="base"><i></i>${instrument(s.benchmark)}</span><small id="hoverRead"></small></div>
      <div class="row presets">${available.map(r=>`<button data-range="${r}" aria-pressed="${r===range}" class="${r===range?'on':''}" onclick="selectRange('${r}')">${r==='All'?tr('All','全部'):r}</button>`).join('')}</div>
    </div>
    <svg id="navPlot" role="img" aria-label="${tr('Strategy and benchmark NAV','策略与基准净值')}"  viewBox="0 ${-headroom} 800 ${65+H+headroom}" style="width:100%;cursor:crosshair;display:block">
    ${[0,.25,.5,.75,1].map(r=>`<path stroke="var(--line)" d="M72 ${24+H-H*r}H780"/><text fill="currentColor" x="0" y="${24+H-H*r}" dy=".35em">${(lo+(hi-lo)*r).toFixed(2)}</text>`).join('')}
    ${spans?`<rect x="${x(boundary-0.5)}" y="24" width="${780-x(boundary-0.5)}" height="${H}" fill="var(--teal)" opacity=".08"/><path class="oosMark" stroke="#cd8538" stroke-width="2" stroke-dasharray="6 4" d="M${x(boundary-0.5)} 24V${24+H}"/><text x="${x(boundary-.5)}" text-anchor="${boundary>curve.length/2?'end':'start'}" y="18" fill="currentColor">OOS · ${m.oos_start}</text>`:''}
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
    <text x="72" y="${55+H}" fill="currentColor">${first}</text><text text-anchor="end" x="780" y="${55+H}" fill="currentColor">${last}</text></svg>
    <div class="dayNav" onkeydown="dayKeys(event)">
      <div class="row daySteps">${activeRun.traded.size?iconButton('first',tr('Previous day with trades','上一个有成交的交易日'),'jumpTrade(-1)'):''}${iconButton('left',tr('Previous day · ←','前一交易日 · ←'),'stepDay(-1)')}
        <input type="date" id="dayPicker" aria-label="${tr('Trading day','交易日')}" min="${first}" max="${last}" onchange="pickDate(this.value)">
        ${iconButton('right',tr('Next day · →','后一交易日 · →'),'stepDay(1)')}${activeRun.traded.size?iconButton('last',tr('Next day with trades','下一个有成交的交易日'),'jumpTrade(1)'):''}</div>
      <div id="dayFacts" class="dayFacts" aria-live="polite"></div></div>
    <div id="dayStrip" class="dayStrip" role="group" aria-label="${tr('Daily returns','每日收益')}"></div>
    <div id="dayInfo"></div></div></div>
    <details class="fold"><summary>${ic('chart')}<b>${tr('All metrics','全部指标')}</b>${m.oos?`<span>${tr('OOS','样本外')} <em class="${signed(m.oos.cumulative)}">${percentShort(m.oos.cumulative)}</em></span><span>${tr('Sharpe','夏普比率')} ${metricShort('sharpe',m.oos.sharpe)}</span>`:''}${ic('down')}</summary>${periodTable(m)}</details>
    <details class="fold"><summary>${ic('sliders')}<b>${tr('Costs & activity','交易与成本')}</b><span>${tr('Trades','成交')} ${m.trades}</span>${m.total_cost==null?'':`<span>${tr('Cost','成本')} ${whole(m.total_cost)}</span>`}${ic('down')}</summary>
    <div class="tiles">${costs.map(([key,label,value])=>`<div><small>${metricLabel(key,label)}</small><strong>${value}</strong></div>`).join('')}</div>${symbolList(s.names)}</details>`;
  if(restore)selectRange(restore);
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
  new ResizeObserver(([e])=>{
    const w=e.contentRect.width;
    if(!w||!e.target.isConnected)return;
    // The plot and day strip share a width. Convert 12.5 screen px to SVG
    // units, capped at 24 so labels fit the axes in narrow panels.
    plot.style.fontSize=Math.min(24,12.5*plot.viewBox.baseVal.width/w)+'px';
    if(Math.abs(w-width)>20){width=w;paintStrip()}
  }).observe($('dayStrip'));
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
    const names={...run.result.snapshot.names,...d.names};
    const label=s=>s==='sh.000300'?tr('CSI 300 Index','沪深300指数')+' '+tip('info',tr('Simulated instrument','模拟标的，不是可交易的股票')):instrument(s,names);
    const proportional=run.result.snapshot.participation!=null;
    const priceInfo=tip('info',run.result.snapshot.engine?.name==='aqtrader'?quoteHint():tr('Historical engine price in yuan','旧引擎价格，人民币'));
    const ledger=(icon,title,head,rows,empty)=>`<section><h3>${ic(icon)}${title}<span class="label">${rows.length}</span></h3>${rows.length?
      `<div class="scroll"><table><thead><tr>${head.map(h=>'<th>'+h+'</th>').join('')}</tr></thead><tbody>${rows.map(r=>'<tr>'+r.map(c=>'<td>'+c+'</td>').join('')+'</tr>').join('')}</tbody></table></div>`:`<p class="none">${empty}</p>`}</section>`;
    const symbol=tr('Instrument','标的'),quantity=tr('Quantity','数量')+(proportional?' '+tip('info',proportionalHint()):'');
    const held=[...d.positions].sort((a,b)=>b.weight-a.weight),most=Math.max(.0001,...held.map(p=>p.weight));
    panel.innerHTML=`<div class="dayGrid">${ledger('layers',tr('Holdings','持仓'),[symbol,tr('Weight','权重'),quantity,tr('Close','收盘价')+priceInfo],
      held.map(p=>[label(p.symbol),`<span class="weight" style="--w:${(p.weight/most*100).toFixed(1)}%">${percentPlain(p.weight)}</span>`,displayQuantity(p.quantity)+' '+(p.symbol==='sh.000300'?tr('units','份'):tr('shares','股')),Number(p.close).toFixed(2)]),tr('No positions','空仓'))}
      ${ledger('diff',tr('Trades','成交'),[symbol,tr('Side','方向'),quantity,tr('Price','价格')+priceInfo,tr('Cost','成本')],
      d.trades.map(t=>[label(t.symbol),t.side==='buy'?'<span class="pos">'+tr('Buy','买入')+'</span>':'<span class="neg">'+tr('Sell','卖出')+'</span>',
        t.symbol==='sh.000300'?displayQuantity(t.quantity)+tr(' units',' 份'):displayQuantity(t.lots)+tr(' lots',' 手'),Number(t.price).toFixed(2),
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
