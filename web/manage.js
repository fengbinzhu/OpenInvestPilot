// Strategy menu in Studio: right click, the dots on a row, or F2 and Delete on the keyboard.
'use strict';
let ctxFrom=null;
function closeMenu(back){
  const box=$('ctx');
  if(!box)return;
  box.remove();
  if(back&&ctxFrom?.isConnected)ctxFrom.focus({preventScroll:true});
  ctxFrom=null;
}
// Groups of [icon, label, action, {key, bad, off}]. Empty entries and groups are left out.
function openMenu(groups,x,y,from){
  closeMenu();hideTip();
  ctxFrom=from;
  const acts=[],box=document.createElement('div');
  box.id='ctx';box.setAttribute('role','menu');
  box.innerHTML=groups.map(g=>g.filter(Boolean)).filter(g=>g.length).map(g=>'<div>'+g.map(([icon,label,act,{key='',bad,off}={}])=>
    `<button type="button" class="sb ${bad?'bad':''}" role="menuitem" data-n="${acts.push(act)-1}" ${off?`aria-disabled="true" data-tip="${esc(off)}"`:''}>${ic(icon)}<span>${label}</span><kbd>${key}</kbd></button>`).join('')+'</div>').join('');
  document.body.append(box);
  box.style.left=Math.max(8,Math.min(x,innerWidth-box.offsetWidth-8))+'px';
  box.style.top=Math.max(8,Math.min(y,innerHeight-box.offsetHeight-8))+'px';
  const rows=[...box.querySelectorAll('button')];
  box.oncontextmenu=e=>e.preventDefault();
  box.onclick=e=>{
    const b=e.target.closest('button');
    if(!b||b.getAttribute('aria-disabled'))return;
    closeMenu();acts[+b.dataset.n]();
  };
  box.onkeydown=e=>{
    const at=rows.indexOf(document.activeElement),to={ArrowDown:at+1,ArrowUp:at-1,Home:0,End:-1}[e.key];
    if(to!==undefined){e.preventDefault();rows.at(to%rows.length).focus()}
    else if(e.key==='Escape'||e.key==='Tab'){e.preventDefault();e.stopPropagation();closeMenu(true)}
  };
  rows[0].focus({preventScroll:true});
}
document.addEventListener('pointerdown',e=>{if(!e.target.closest?.('#ctx'))closeMenu()});
document.addEventListener('scroll',e=>{if(!e.target.closest?.('#ctx'))closeMenu()},{passive:true,capture:true});
window.addEventListener('resize',()=>closeMenu());
window.addEventListener('blur',()=>closeMenu());

const known=id=>ws.list.find(s=>s.id===id)||(ws.v?.id===id?ws.v:null);
const ownDraft=v=>v.mine&&!v.community;
// Some entries work on the open strategy only, so it is opened first.
function whenOpen(id,act){
  if(ws.v?.id===id)return act();
  ws.next={id,act};showPilot(id,true);
}
function strategyMenu(id,x,y,from){
  const v=known(id),here=ws.v?.id===id;
  if(!v)return;
  const act=(name,...rest)=>()=>whenOpen(id,()=>studioActions[name](...rest)),pick=pickOf(v),picked=pick&&basket.some(b=>b.key===pick.key),others=basket.filter(b=>b.key!==pick?.key);
  const closed=!v.readable&&tr('The source code is private','源码未公开');
  openMenu([
    [!here&&['file',tr('Open','打开'),()=>studioActions.open(id)],
     ['work',tr('Open code','打开代码'),()=>here?studioActions.panel('code'):studioActions.edit(id),{off:closed}],
     ['info',tr('Details','策略资料'),act('panel','info')],
     ownDraft(v)&&['clock',tr('Version history','版本历史'),act('versions')]],
    [v.runnable&&['play',tr('Run backtest','运行回测'),act('run')],
     v.runnable&&['pulse',tr('Simulated investment','模拟投资'),act('paper')],
     ['compare',picked?tr('Remove from comparison','移出对比'):tr('Select for comparison','选择以对比'),()=>pickToggle({dataset:pick}),{off:!pick&&tr('No backtest result yet','还没有回测结果')}],
     pick&&others.length>0&&others.length<comparedMost&&['compare',others.length===1?tr('Compare with ','与已选项对比：')+`<span class="strategyName">${esc(others[0].name)}</span>`:tr(`Compare with ${others.length} selected`,`与已选的 ${others.length} 项对比`),()=>openCompare([...others.map(b=>b.key),pick.key])]],
    [v.can_copy&&['copy',v.mine?tr('Duplicate','创建副本'):tr('Make private copy','复制为私有策略'),()=>copyPilot(id)],
     ['save',tr('Download code','下载代码'),()=>takeCode(v,true),{off:closed}],
     ['doc',tr('Copy code','复制代码'),()=>takeCode(v,false),{off:closed}],
     isPublic(v)&&['link',tr('Copy link','复制链接'),()=>copyText(location.origin+location.pathname+'#A-Shares/'+id,tr('Link copied','链接已复制'))]],
    [isPublic(v)&&['star',v.following?tr('Unfollow','取消关注'):tr('Follow','关注'),()=>followPilot(id,!v.following)],
     isPublic(v)&&['chat',tr('Posts in the forum','论坛中的讨论'),()=>forumAbout(id)],
     v.mine&&(v.community||v.runnable&&(!v.locked||v.readable))&&['up',v.community?tr('Withdraw publication','撤回发布'):tr('Publish to community','发布到社区'),act('publish')]],
    ownDraft(v)?[['edit',tr('Rename','重命名'),()=>renameStrategy(v),{key:'F2'}],['trash',tr('Delete','删除'),()=>deleteStrategy(v),{key:'Del',bad:true}]]:[]
  ],x,y,from);
}
function bindManage(root){
  root.oncontextmenu=e=>{
    const row=e.target.closest('[data-strategy]');
    if(!row)return;
    e.preventDefault();
    // From the keyboard there is no pointer position.
    const r=row.getBoundingClientRect(),mouse=e.clientX||e.clientY;
    strategyMenu(row.dataset.strategy,mouse?e.clientX:r.left+24,mouse?e.clientY:r.bottom,row.querySelector('button')||row);
  };
  root.onkeydown=e=>{
    const row=e.target.closest('[data-strategy]'),v=row&&known(row.dataset.strategy);
    if(!v||!ownDraft(v)||!['F2','Delete'].includes(e.key))return;
    e.preventDefault();
    (e.key==='F2'?renameStrategy:deleteStrategy)(v);
  };
}
async function copyText(text,done){
  try{await navigator.clipboard.writeText(text);toast(done)}catch{toast(tr('The browser did not allow copying','浏览器不允许复制'))}
}
async function takeCode(v,file){
  try{
    // The open strategy may have edits that are not saved yet.
    const source=await api('/versions/'+v.version_id+'/code');
    const code=ws.v?.version_id===v.version_id&&ws.src?ws.draft:source.code;
    if(!file)return copyText(code,tr('Code copied','代码已复制'));
    saveFile(v.name+' v'+v.revision,code);
  }catch(e){toast(e.message)}
}
function saveFile(name,code,ext='.py',type='text/x-python'){
  const a=document.createElement('a');
  a.href=URL.createObjectURL(new Blob([code],{type}));
  a.download=name.replace(/[\\/:*?"<>|\x00-\x1f]+/g,'_')+ext;
  a.click();setTimeout(()=>URL.revokeObjectURL(a.href),10000);
}
const dialogHead=title=>`<div class="bar"><h2>${title}</h2><button class="ib" type="button" onclick="modal.close()" aria-label="${tr('Close','关闭')}">${ic('close')}</button></div>`;
function renameStrategy(v){
  const d=$('modal');
  d.innerHTML=`${dialogHead(tr('Rename','重命名'))}<form id="renameForm"><label>${tr('Name','名称')}<input name="name" required maxlength="128" value="${esc(v.name)}"></label><p role="alert" class="bad"></p><button class="dark">${tr('Save','保存')}</button></form>`;
  const form=$('renameForm'),input=form.elements.namedItem('name');
  form.onsubmit=async e=>{
    e.preventDefault();
    const name=input.value.trim();
    if(name===v.name)return d.close();
    try{await api('/strategies/'+v.id,{name},'PATCH');d.close();render()}
    catch(err){form.querySelector('.bad').textContent=err.message}
  };
  d.showModal();input.select();
}
function deleteStrategy(v){
  const d=$('modal'),edits=ws.drafts.has(v.version_id);
  d.innerHTML=`${dialogHead(tr('Delete this strategy?','删除这个策略？'))}<p><b class="strategyName">${esc(v.name)}</b></p><p>${tr('It moves to “Recently deleted”, where you can restore it with all versions and backtests. Running tasks are cancelled.','会移到“最近删除”，之后可以连同全部版本和回测一起恢复。正在运行的任务会取消。')}${edits?' <b>'+tr('Unsaved edits are lost.','未保存的改动会丢失。')+'</b>':''}</p><p role="alert" class="bad"></p>
    <div class="row"><button class="dark" id="dropStrategy">${tr('Delete','删除')}</button><button type="button" onclick="modal.close()">${tr('Cancel','取消')}</button></div>`;
  $('dropStrategy').onclick=async()=>{
    $('dropStrategy').disabled=true;
    try{
      await api('/strategies/'+v.id+'/delete',null);
      ws.drafts.delete(v.version_id);
      const keys=[pickOf(v)?.key];basket=basket.filter(b=>!keys.includes(b.key));
      d.close();toast(tr('Moved to Recently deleted','已移到“最近删除”'));
      if(ws.v?.id===v.id){ws.panel='';go('Studio')}else render();
    }catch(e){
      d.querySelector('.bad').textContent=e.status===409?tr('A simulated investment still uses this strategy. Sell it in My Pilot first.','还有模拟投资在使用这个策略，请先在“我的领航员”中卖出。'):e.message;
    }
  };
  d.showModal();$('dropStrategy').focus();
}
studioActions.more=id=>{
  const b=document.activeElement,r=b.getBoundingClientRect();
  strategyMenu(id,r.left,r.bottom+4,b);
};
studioActions.run=()=>submitBacktest();
studioActions.bin=()=>{
  const d=$('modal');
  d.innerHTML=`${dialogHead(tr('Recently deleted','最近删除'))}<div class="verList">${ws.gone.map(s=>`<div><span><b class="strategyName">${esc(s.name)}</b><small>${ago(s.deleted)}</small></span><button type="button" data-back="${s.id}">${ic('reply')}${tr('Restore','恢复')}</button>${iconButton('trash',tr('Delete forever','彻底删除'),`confirmPurge('${s.id}')`)}</div>`).join('')}</div><button class="bad" type="button" onclick="confirmPurge()">${tr('Empty trash','全部清空')}</button>`;
  d.querySelectorAll('[data-back]').forEach(b=>b.onclick=async()=>{
    b.disabled=true;
    try{await api('/strategies/'+b.dataset.back+'/restore',null);d.close();toast(tr('Restored','已恢复'));showPilot(b.dataset.back,true)}
    catch(e){b.disabled=false;toast(e.message)}
  });
  d.showModal();
};
function confirmPurge(id){
  const d=$('modal'),targets=ws.gone.filter(s=>!id||s.id===id);
  if(!targets.length)return;
  const title=id?tr('Delete forever','彻底删除'):tr('Empty trash','全部清空');
  d.innerHTML=`${dialogHead(title)}<p><b class="strategyName">${id?esc(targets[0].name):tr('All deleted strategies','最近删除的全部策略')+' · '+targets.length}</b></p>
    <p>${tr('All versions, unshared code, backtests, files, evolution records and related notifications will be erased. Copies, publications and settled account history remain. This cannot be undone.','将删除所有版本、未共用的代码、回测及文件、自进化记录和相关通知。副本、已发布的快照和已结算的账户历史保留。此操作不可恢复。')}</p>
    <p role="alert" class="bad"></p><div class="row"><button type="button" id="purgeCancel">${tr('Cancel','取消')}</button><button class="dark" id="purgeConfirm">${title}</button></div>`;
  $('purgeCancel').onclick=studioActions.bin;
  $('purgeCancel').focus();
  $('purgeConfirm').onclick=async e=>{
    const button=e.currentTarget;
    button.disabled=true;
    try{
      const {versions,jobs}=await api('/strategies/'+(id?id+'/purge':'purge-deleted'),id?null:{expected:targets.map(s=>s.id)});
      for(const t of targets)for(const m of [ws.chats,ws.texts,ws.forms,ws.talks,ws.lastReply])m.delete(t.id);
      for(const v of versions){ws.drafts.delete(v);ws.saves.delete(v)}
      const keys=new Set(jobs.map(j=>'b:'+j));
      for(const j of jobs)ws.runs.delete(j);
      if(keys.has('b:'+activeRun?.id))activeRun=null;
      basket=basket.filter(b=>!keys.has(b.key));
      compareKeys=compareKeys.filter(k=>!keys.has(k));
      if(compareView.data?.items.some(i=>keys.has(i.key)))compareView.data=null;
      strategyRuns.items=strategyRuns.items.filter(r=>!keys.has('b:'+r.id));
      ws.gone=ws.gone.filter(s=>!targets.includes(s));
      runsView.items=runsView.items.filter(r=>!targets.some(t=>t.id===r.color_id));
      d.close();toast(tr('Permanently deleted','已彻底删除'));render();
    }catch(err){
      button.disabled=false;
      const messages={'Trash changed':tr('Trash changed. Refresh and check the list again.','最近删除的内容已变动，请刷新后重新核对。'),'Active task':tr('Wait for running tasks to finish.','请等待任务结束后再删除。'),'Sell the simulated investment first':tr('Sell the simulated investment first.','请先卖出模拟投资。'),'Settlement unavailable':tr('Account history unavailable. Nothing was deleted.','无法读取账户历史，未删除。')};
      if(button.isConnected)d.querySelector('.bad').textContent=messages[err.message]||err.message;
    }
  };
}
studioActions.versions=()=>{
  const d=$('modal'),{v}=ws;
  d.innerHTML=`${dialogHead(tr('Version history','版本历史'))}<div class="verList">${v.history.map(r=>{
    const now=r.version_id===v.version_id,m=r.metrics?.full||r.metrics;
    return `<div><span><b>v${r.revision}${now?` <span class="s-tag">${tr('Current','当前')}</span>`:''}</b><small class="strategyName">${esc(r.note||'')}</small></span>${m?`<b class="${signed(m.cumulative)}" data-tip="${tr('Return of the latest backtest','最近一次回测的累计收益')}">${percentShort(m.cumulative)}</b>`:''}
      ${now||!r.readable?'':iconButton('diff',tr('Compare with the current version, then restore if you like','与当前版本对比，可选择恢复'),`modal.close();studioActions.version('${r.version_id}')`)}${r.readable?iconButton('save',tr('Download code','下载代码'),`takeCode({name:ws.v.name,version_id:'${r.version_id}',revision:${r.revision}},true)`):''}</div>`}).join('')}</div>`;
  d.showModal();
};
// Shows what going back to an earlier version would change. Restoring only fills the draft.
studioActions.version=async id=>{
  const serial=viewSerial,r=ws.v.history.find(x=>x.version_id===id);
  try{
    const old=(await api('/versions/'+id+'/code')).code.replace(/\r\n/g,'\n');
    if(serial!==viewSerial)return;
    peek({title:`v${ws.v.revision} → v${r.revision}${r.note?` · <span class="strategyName">${esc(r.note)}</span>`:''}`,rows:lineDiff(ws.saved,old),old,revision:r.revision});
  }catch(e){toast(e.message)}
};
studioActions.restore=()=>{
  const {old,revision}=ws.peek;
  if(dirty()&&!confirm(tr('Replace your unsaved changes?','确认替换未保存的改动？')))return;
  ws.peek=null;ws.note=tr('Back to v','恢复到 v')+revision;
  setDraft(old);studioLayout();
  toast(dirty()?tr('In your draft. Save to keep it.','已放入草稿，保存后生效'):tr('Same as the current version','与当前版本相同'));
};
