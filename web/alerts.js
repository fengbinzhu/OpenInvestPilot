// Notices on the site: rebalancing of followed or simulated strategies and finished evolutions.
'use strict';
let inbox={unread:0,items:[],enabled:true};
async function loadAlerts(){
  if(!account)return paintBell();
  const who=owner;
  try{const found=await api('/alerts');if(who===owner)inbox=found}catch{/* The next check repairs it */}
  paintBell();
}
function clearAlerts(){inbox={unread:0,items:[],enabled:true};paintBell()}
function paintBell(){
  document.querySelectorAll('.bell').forEach(b=>{
    b.hidden=!account;
    const text=tr('Notifications','通知')+(inbox.unread?` · ${inbox.unread} `+tr('new','条未读'):'');
    b.innerHTML=ic('bell')+(inbox.unread?`<span class="count">${inbox.unread>99?'99+':inbox.unread}</span>`:'');
    b.dataset.tip=text;b.setAttribute('aria-label',text);
  });
}
function alertText(a){
  const name=`<b class="strategyName">${esc(a.name)}</b>`;
  if(a.kind==='evolve'){
    const text=a.status!=='succeeded'?tr('Evolution failed','自进化失败'):a.better?tr('Evolution finished, score ','自进化完成，得分 ')+`${a.from.toFixed(1)} → ${a.to.toFixed(1)}`:tr('Evolution finished, nothing better found','自进化完成，没有找到更好的版本');
    return [name,text];
  }
  const count=[a.buys&&tr('buy ','买入 ')+a.buys,a.sells&&tr('sell ','卖出 ')+a.sells].filter(Boolean).join(tr(', ','，'));
  const more=a.buys+a.sells-a.items.length;
  return [`${name}${a.account?`<span class="s-tag">${tr('Paper account','模拟账户')}</span>`:''}`,tr('Rebalances next session: ','下一交易日换仓：')+count,
    a.items.map(i=>`${esc(i.name||i.symbol)} ${percentPlain(i.current_weight)} → ${percentPlain(i.target_weight)}`).join(' · ')+(more>0?tr(` and ${more} more`,` 等 ${more+a.items.length} 只`):'')];
}
async function openAlerts(){
  await loadAlerts();
  if(!account)return;
  const d=$('modal'),{items}=inbox;
  d.innerHTML=`<div class="bar"><h2>${tr('Notifications','通知')}</h2><button class="ib" onclick="modal.close()" aria-label="${tr('Close','关闭')}">${ic('close')}</button></div>
    <div class="notices">${items.map((a,n)=>{const [head,text,sub]=alertText(a);return `<button type="button" class="sb notice ${a.seen?'':'new'}" data-n="${n}">${ic(a.kind==='evolve'?'loop':'sort')}<span><span>${head}</span><span>${text}</span>${sub?`<small>${sub}</small>`:''}</span><time>${a.kind==='rebalance'?a.day:ago(a.created)}</time></button>`}).join('')||`<p class="muted">${tr('Nothing yet. You are told here when a strategy you follow or simulate rebalances, and when an evolution finishes.','还没有通知。关注或模拟的策略要换仓、自进化完成时，会在这里提醒你。')}</p>`}</div>`;
  if(!d.open)d.showModal();
  d.querySelectorAll('.notice').forEach(b=>b.onclick=()=>{
    const a=items[+b.dataset.n];
    d.close();
    if(a.account)return go('My Pilot');
    showPilot(a.strategy_id,a.kind==='evolve');
  });
  if(!inbox.unread)return;
  try{await api('/alerts/read',{id:items[0].id});inbox.unread=0;paintBell()}catch{/* Stays unread */}
}
async function switchAlerts(b){
  const enabled=b.getAttribute('aria-checked')!=='true';
  try{await api('/me/alerts',{enabled});inbox.enabled=enabled;b.setAttribute('aria-checked',enabled)}catch(e){toast(e.message)}
}
setInterval(()=>{if(account&&!document.hidden)loadAlerts()},60000);
document.addEventListener('visibilitychange',()=>{if(account&&!document.hidden)loadAlerts()});
