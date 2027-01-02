// Notifications and tasks: one page for notices, running work and what has finished.
'use strict';
let inbox={unread:0,active:0,items:[],enabled:true},inboxTimer;
const inboxView={name:'all',picked:new Set(),items:[],more:false,turn:0,tasks:[],moreTasks:false};
const inboxViews=()=>({
  all:['bell',tr('All','全部')],unread:['mail',tr('Unread','未读')],rebalance:['sort',tr('Rebalancing','换仓')],evolve:['loop',tr('Evolution','自进化')],
  active:['play',tr('In progress','进行中')],finished:['check',tr('Finished','已结束')]
});
const isTaskView=name=>name==='active'||name==='finished';

async function loadAlerts(){
  clearTimeout(inboxTimer);
  if(!account)return paintBell();
  const who=owner;
  try{const found=await api('/alerts');if(who===owner)inbox=found}catch{/* The next check repairs it */}
  paintBell();
  clearTimeout(inboxTimer);
  // Running work ends soon, so look more often while there is some.
  inboxTimer=setTimeout(()=>{if(account&&!document.hidden)loadAlerts()},inbox.active?8000:60000);
}
document.addEventListener('visibilitychange',()=>{if(account&&!document.hidden)loadAlerts()});
function clearAlerts(){
  clearTimeout(inboxTimer);
  inbox={unread:0,active:0,items:[],enabled:true};
  Object.assign(inboxView,{name:'all',items:[],tasks:[],more:false,moreTasks:false});inboxView.picked.clear();
  paintBell();
}
function paintBell(){
  document.querySelectorAll('.bell').forEach(b=>{
    b.hidden=!account;
    b.classList.toggle('busy',!!inbox.active);
    const text=[tr('Notifications and tasks','通知与任务'),inbox.unread&&inbox.unread+tr(' unread',' 条未读'),inbox.active&&inbox.active+tr(' in progress',' 个任务进行中')].filter(Boolean).join(' · ');
    b.innerHTML=ic('bell')+(inbox.unread?`<span class="count">${inbox.unread>99?'99+':inbox.unread}</span>`:'');
    b.dataset.tip=text;b.setAttribute('aria-label',text);
  });
  for(const [k,n] of [['unread',inbox.unread],['active',inbox.active]]){
    const box=find(`.inboxSide [data-view=${k}] em`);
    if(box)box.textContent=n||'';
  }
}
function alertText(a){
  const name=`<b class="strategyName">${esc(a.name)}</b>`;
  if(a.kind==='evolve'){
    const text=a.status!=='succeeded'?tr('Evolution failed','自进化失败'):a.better?tr('Evolution finished, score ','自进化完成，得分 ')+`${a.from.toFixed(1)} → ${a.to.toFixed(1)}`:tr('Evolution finished, nothing better found','自进化完成，没有找到更好的版本');
    return [name,text];
  }
  const orders=x=>[x.buys&&tr('buy ','买入 ')+x.buys,x.sells&&tr('sell ','卖出 ')+x.sells].filter(Boolean).join(tr(', ','，'));
  const signal=signalTitle()+' · '+esc(signalDate(a.day));
  if(a.count>1)return [`${name}<span class="s-tag">${tr('Paper account','模拟账户')}</span>`,signal+tr(` · ${a.count} investments`,` · ${a.count} 笔投资`),
    a.papers.map(p=>`v${p.revision} · ${p.start}${tr(': ','：')}${orders(p)}`).join('<br>')+(a.count>a.papers.length?'<br>…':'')];
  const more=a.buys+a.sells-a.items.length;
  return [`${name}${a.account?`<span class="s-tag">${tr('Paper account','模拟账户')}</span>`:''}`,signal+tr(': ','：')+orders(a),
    a.items.map(i=>`${esc(i.name||i.symbol)} ${percentPlain(i.current_weight)} → ${percentPlain(i.target_weight)}`).join(' · ')+(more>0?tr(` and ${more} more`,` 等 ${more+a.items.length} 只`):'')];
}

function openInbox(name){inboxView.name=name;go('Notifications')}
function inboxPage(serial){
  const v=inboxView,views=inboxViews(),item=k=>`<button type="button" class="sb ${v.name===k?'on':''}" ${v.name===k?'aria-current="page"':''} data-view="${k}" onclick="openInbox('${k}')">${ic(views[k][0])}<span>${views[k][1]}</span><em></em></button>`;
  v.picked.clear();v.turn++;
  $('app').innerHTML=`<section class="inbox"><div class="inboxSide" role="navigation" aria-label="${tr('Notifications and tasks','通知与任务')}">
      <h3>${tr('Notifications','通知')}</h3>${['all','unread','rebalance','evolve'].map(item).join('')}
      <h3>${tr('Tasks','任务')}</h3>${['active','finished'].map(item).join('')}</div>
    <div class="inboxMain"><small class="username">${esc(displayName(account))}</small><h2>${isTaskView(v.name)?tr('Tasks','任务'):tr('Notifications','通知')} · ${views[v.name][1]}</h2><div class="inboxList" id="inboxList"></div></div></section>`;
  paintBell();
  const side=find('.inboxSide'),on=side.querySelector('.on');
  side.scrollLeft=on.offsetLeft-(side.clientWidth-on.offsetWidth)/2;  // On a phone the views are one scrolling row
  const finish=loadingState($('inboxList'));
  if(isTaskView(v.name))loadTasks(serial,false,finish);else loadNotices(serial,false,finish);
}
const inboxError=(e,serial)=>{if(serial!==viewSerial)return;if(e.status===401)return showError(e,serial);$('inboxList').innerHTML=`<p class="none">${esc(e.message)}</p>`};

// Notices
async function loadNotices(serial,older=false,finish=null){
  const v=inboxView,turn=v.turn,filter={unread:'unread=true',rebalance:'kind=rebalance',evolve:'kind=evolve'}[v.name];
  const query=[filter,older&&'before='+v.items.at(-1).id].filter(Boolean).join('&');
  try{
    const got=await api('/alerts'+(query?'?'+query:'')).finally(finish);
    if(serial!==viewSerial||turn!==v.turn)return;
    v.items=older?[...v.items,...got.items]:got.items;v.more=got.more;
    inbox.unread=got.unread;inbox.active=got.active;
    paintBell();paintNotices();
  }catch(e){if(older)toast(e.message);else inboxError(e,serial)}
}
function dayName(value){
  const day=new Date(value),today=new Date(),yesterday=new Date();yesterday.setDate(today.getDate()-1);
  return day.toDateString()===today.toDateString()?tr('Today','今天'):day.toDateString()===yesterday.toDateString()?tr('Yesterday','昨天'):day.toLocaleDateString(currentLang,{year:'numeric',month:'long',day:'numeric'});
}
function paintNotices(){
  const v=inboxView,box=$('inboxList'),n=v.picked.size,shown=v.items;
  if(!box)return;
  box.removeAttribute('aria-busy');
  if(!shown.length){
    box.innerHTML=`<div class="inboxNone">${ic('check')}<b>${v.name==='unread'?tr('All caught up','没有未读通知'):tr('Nothing yet','还没有通知')}</b><p>${tr('You are told here when a strategy you follow or simulate rebalances, and when an evolution finishes.','关注或模拟的策略要换仓、自进化完成时，会在这里提醒你。')}</p></div>`;return;
  }
  let day='';
  const act=(seen,icon,text)=>`<button type="button" class="sb" onclick="markNotices(inboxView.picked,${seen})">${ic(icon)}${text}</button>`;
  box.innerHTML=`<div class="inboxBar"><input type="checkbox" id="pickAll" aria-label="${tr('Select all','全选')}" ${n&&n===shown.length?'checked':''}>${n?`<b>${tr(n+' selected','已选 '+n+' 条')}</b>${act(true,'check',tr('Mark as read','标为已读'))}${act(false,'mail',tr('Mark as unread','标为未读'))}`:`<label for="pickAll">${tr('Select all','全选')}</label>`}<span class="s-gap"></span>${inbox.unread&&!n?`<button type="button" class="sb" onclick="readEverything()">${ic('check')}${tr('Mark all as read','全部标为已读')}</button>`:''}</div>
    ${shown.map(a=>{
      const [head,text,sub]=alertText(a),label=dayName(a.created),mark=a.seen?tr('Mark as unread','标为未读'):tr('Mark as read','标为已读');
      const title=label===day?'':`<h4>${day=label}</h4>`;
      return `${title}<div class="noticeRow ${a.seen?'':'new'} ${v.picked.has(a.id)?'picked':''}"><input type="checkbox" data-pick="${a.id}" aria-label="${tr('Select','选择')}" ${v.picked.has(a.id)?'checked':''}><button type="button" class="sb notice" data-open="${a.id}">${ic(a.kind==='evolve'?'loop':'sort')}<span><span>${head}</span><span>${text}</span>${sub?`<small>${sub}</small>`:''}</span></button><time title="${esc(new Date(a.created).toLocaleString(currentLang))}">${ago(a.created)}</time><button type="button" class="ib" data-mark="${a.id}" data-tip="${mark}" aria-label="${mark}">${ic(a.seen?'mail':'check')}</button></div>`}).join('')}
    ${v.more?`<button type="button" class="more" onclick="this.disabled=true;loadNotices(viewSerial,true)">${tr('Show more','显示更多')}</button>`:''}`;
  $('pickAll').indeterminate=n>0&&n<shown.length;
  $('pickAll').onchange=e=>{v.picked=new Set(e.target.checked?shown.map(a=>a.id):[]);paintNotices();$('pickAll').focus()};
  box.querySelectorAll('[data-pick]').forEach(c=>c.onchange=()=>{v.picked[c.checked?'add':'delete'](+c.dataset.pick);paintNotices();box.querySelector(`[data-pick="${c.dataset.pick}"]`)?.focus()});
  box.querySelectorAll('[data-mark]').forEach(b=>b.onclick=()=>{const a=shown.find(a=>a.id===+b.dataset.mark);hideTip();markNotices([a.id],!a.seen)});
  box.querySelectorAll('[data-open]').forEach(button=>{
    const alert=shown.find(item=>item.id===+button.dataset.open);
    if(alert.kind!=='evolve')button.dataset.tip=signalHint(alert.day);
    button.onclick=()=>openNotice(alert);
  });
}
async function markNotices(ids,seen){
  ids=[...ids];
  try{
    // The interface takes 500 at a time.
    for(let i=0;i<ids.length;i+=500)await api('/alerts/read',{ids:ids.slice(i,i+500),seen});
    // Rows stay where they are until the page is opened again, also under "Unread".
    for(const a of inboxView.items)if(ids.includes(a.id))a.seen=seen;
    inboxView.picked.clear();paintNotices();loadAlerts();
  }catch(e){toast(e.message)}
}
async function readEverything(){
  const last=Math.max(...inboxView.items.map(a=>a.id),...inbox.items.map(a=>a.id));
  try{
    await api('/alerts/read',{upto:last});
    for(const a of inboxView.items)a.seen=true;
    inbox.unread=0;paintBell();paintNotices();loadAlerts();
  }catch(e){toast(e.message)}
}
function openNotice(a){
  if(!a.seen)api('/alerts/read',{ids:[a.id]}).then(loadAlerts,()=>{/* Stays unread */});
  if(a.account){pilot=a.count===1?a.papers[0].id:null;return go('My Pilot',true)}
  showPilot(a.strategy_id,a.kind==='evolve');
}
async function switchAlerts(b){
  const enabled=b.getAttribute('aria-checked')!=='true';
  try{await api('/me/alerts',{enabled});inbox.enabled=enabled;b.setAttribute('aria-checked',enabled)}catch(e){toast(e.message)}
}

// Tasks
async function loadTasks(serial,older=false,finish=null){
  const v=inboxView,turn=v.turn;
  try{
    const got=await api('/tasks?state='+v.name+(older?'&before='+v.tasks.at(-1).id:'')).finally(finish);
    if(serial!==viewSerial||turn!==v.turn)return;
    v.tasks=older?[...v.tasks,...got.items]:got.items;v.moreTasks=got.more;
    const ended=inbox.active>got.active;
    inbox.active=got.active;paintBell();paintTasks();
    if(ended)loadAlerts();
  }catch(e){
    if(older)toast(e.message);
    else if(finish||!v.tasks.length||e.status)return inboxError(e,serial);
  }
  if(v.name==='active'&&!older)setTimeout(()=>{if(serial===viewSerial&&turn===v.turn)loadTasks(serial)},v.tasks.length?2500:8000);
}
function took(from,to){
  const s=Math.max(0,Math.round((new Date(to)-new Date(from))/1000));
  return s<60?s+tr('s',' 秒'):s<3600?Math.floor(s/60)+tr('m',' 分')+(s<600&&s%60?' '+s%60+tr('s',' 秒'):tr('',' 钟').trim()):Math.floor(s/3600)+tr('h ',' 小时 ')+Math.floor(s%3600/60)+tr('m',' 分');
}
const taskKinds=()=>({backtest:['chart',tr('Backtest','回测')],evolve:['loop',tr('Evolution','自进化')],generate:['plus',tr('New strategy','生成策略')]});
function taskRow(t,n){
  const [icon,kind]=taskKinds()[t.kind],e=t.evolution,active=['queued','running'].includes(t.status),m=t.metrics?.full||t.metrics;
  const checking=t.inputs?.check_for;
  const about=checking?roundTitle(t.inputs.round):t.kind==='backtest'?`${t.inputs.start} — ${t.inputs.end}`:e?tr(`${e.rounds} rounds`,`共 ${e.rounds} 轮`):'';
  const state=t.status==='queued'?tr('Queued','排队中')+(t.position>1?tr(`, ${t.position-1} ahead`,`，前面还有 ${t.position-1} 个`):''):
    t.status==='running'?(checking?tr('Testing','正在检验'):e?e.step==='checking'?tr('Backtesting the best round','正在检验最好的一轮'):tr('Round ','第 ')+Math.min(e.rounds,e.round+1)+' / '+e.rounds+tr('',' 轮'):tr('Running','运行中'))+' · '+took(t.started||t.created,Date.now()):
    t.status==='failed'?tr('Failed','失败')+(t.error?tr(': ','：')+esc(e?evolveProblem(t.error):t.error):''):
    t.status==='cancelled'?tr('Cancelled','已取消'):
    (checking?tr('Test finished','检验完成'):e?e.better?tr('Score ','得分 ')+`${e.from.toFixed(1)} → ${e.to.toFixed(1)}`:tr('Nothing better found','没有找到更好的版本'):m?`${tr('Return ','累计收益 ')}<b class="${signed(m.cumulative)}">${percentShort(m.cumulative)}</b>`:tr('Done','已完成'))+(t.started&&t.finished?` · ${tr('took ','用时 ')}${took(t.started,t.finished)}`:'');
  const open=t.strategy_id||t.kind==='backtest'&&t.status==='succeeded'?`onclick="openTask(${n})"`:'disabled';
  return `<div class="taskRow ${t.status}"><button type="button" class="sb notice" ${open}>${ic(t.status==='failed'?'alert':icon)}<span><span><b class="strategyName">${esc(t.name||tr('New strategy','新策略'))}</b>${t.revision?`<span class="s-tag">v${t.revision}</span>`:''}</span><span>${kind}${about?' · '+about:''}</span>
    <small role="status">${state}</small>${active?`<progress ${t.status==='running'&&e&&!checking?`max="${e.rounds}" value="${e.round}"`:t.status==='queued'?'max="1" value="0"':''}></progress>`:''}</span></button><time title="${esc(new Date(t.created).toLocaleString(currentLang))}">${ago(t.created)}</time>${active?`<button type="button" class="cancel" onclick="cancelTask('${t.id}',this)">${tr('Cancel','取消')}</button>`:''}</div>`;
}
function paintTasks(){
  const v=inboxView,box=$('inboxList');
  if(!box)return;
  box.removeAttribute('aria-busy');
  const html=v.tasks.length?v.tasks.map(taskRow).join('')+(v.moreTasks?`<button type="button" class="more" onclick="this.disabled=true;loadTasks(viewSerial,true)">${tr('Show more','显示更多')}</button>`:''):
    `<div class="inboxNone">${ic(v.name==='active'?'play':'clock')}<b>${v.name==='active'?tr('Nothing is running','没有进行中的任务'):tr('No finished tasks','还没有结束的任务')}</b><p>${tr('Backtests and evolutions run in the background and are listed here. You can leave the page at any time.','回测和自进化在后台运行，会列在这里，可以随时离开页面。')}</p></div>`;
  // Replacing the rows every few seconds must not take the keyboard focus away.
  const at=[...box.querySelectorAll('button')].indexOf(document.activeElement);
  box.innerHTML=html;
  if(at>=0)box.querySelectorAll('button')[at]?.focus();
}
function openTask(n){
  const t=inboxView.tasks[n];
  if(t.kind==='backtest'&&!['queued','running'].includes(t.status))return openRun(t);
  if(t.kind==='evolve')ws.requestedRound={strategy:t.strategy_id,id:t.inputs.check_for||t.id};
  showPilot(t.strategy_id,true);
}
async function cancelTask(id,b){
  b.disabled=true;
  try{await api('/tasks/'+id+'/cancel',null);toast(tr('Cancelled','已取消'))}
  catch(e){if(e.status!==404)toast(e.message)}
  inboxView.turn++;loadTasks(viewSerial);
}
