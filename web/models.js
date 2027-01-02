// Loaded only in a signed-in Studio with AI or from account settings.
// The directory contains display metadata only. Credentials stay out of this state.
const platform='platform';
const providers=()=>({
  platform:tr('Platform models','平台提供'),openai:'OpenAI',openrouter:'OpenRouter',anthropic:'Anthropic',
  kimi_cn:tr('Kimi China','Kimi 中国站'),kimi_global:tr('Kimi International','Kimi 国际站'),
  custom:tr('Custom (OpenAI compatible)','自定义（OpenAI 兼容）')
});
const title=()=>tr('Models','模型'),chooseTitle=()=>tr('Choose a model','选择模型');
const useLabel=()=>tr('Use','使用'),manualLabel=()=>tr('Unverified','未验证');
const latest=()=>account&&!account.guest?account.username:null;
const style=document.createElement('link');
style.rel='stylesheet';style.href='/web/models.css';document.head.append(style);
let book=null,ownerId=null,sequence=0,loading=null,saving=false;
const directory=()=>ownerId&&ownerId===latest()?book:null;
const linkFor=provider=>directory()?.connections.find(row=>row.provider===provider);
const selected=(provider,model)=>directory()?.available&&book.selected?.provider===provider&&(!model||book.selected.model===model);
const shown=()=>book?.selected?.model?modelLabel(book.selected.model):chooseTitle();
const message=e=>{
  const key=e.data?.detail;
  return modelProblem(key)||({
    invalid_key:tr('Check the API key.','请检查密钥。'),
    manual_required:tr('The model list is unavailable. Enter the model name to save it as unverified.','未取得模型列表。请手填模型名，保存后标为未验证。'),
    oauth_unavailable:tr('OpenRouter authorization is unavailable here.','当前网址无法使用 OpenRouter 授权。'),
    balance:tr('The balance cannot be negative.','余额不能为负。'),
    unknown:tr('No matching record.','未找到对应记录。'),
    amount:tr('Enter a whole number of credits.','请填写整数额度。')
  })[key]||(e.status===429?tr('Too many attempts. Please wait.','操作频繁，请稍后重试。'):tr('Could not complete the request. Try again.','操作失败，请重试。'));
};

export function reset(){
  sequence++;ownerId=book=loading=null;saving=false;
  if($('modelPanel')){$('modal').close();$('modal').replaceChildren()}
  $('modelMenu')?.replaceChildren();paintButton();
}
function display(data,who){
  if(!who||who!==latest())return false;
  book=data;ownerId=who;paintButton();
  if(ws.evolve){
    const credit=book.selected?.provider===platform&&book.credits;
    ws.evolve.billing=credit?{tokens_per_credit:credit.tokens_per_credit,remaining_tokens:credit.balance,free:false}
      :{tokens_per_credit:null,remaining_tokens:null,free:true};
    if(ws.evolve.on)paintEvolve();
  }
  return true;
}
export function refresh(){
  if(saving)return Promise.resolve(directory());
  const who=latest();
  if(!who)return Promise.resolve(null);
  const id=++sequence;
  const request=api('/ai/models').then(data=>{
    if(sequence===id)display(data,who);
    return directory();
  }).finally(()=>{if(loading===request)loading=null});
  loading=request;
  return request;
}
export async function revision(){
  const data=directory()||await (loading||refresh());
  if(!data?.available||saving||data!==directory())throw {reason:'connection'};
  return data.revision;
}
async function write(path,body){
  const who=latest();
  if(!who||!directory()||saving)throw {data:{detail:'changed'}};
  saving=true;sequence++;loading=null;
  try{
    const result=await api('/ai/'+path,body);
    return display(result,who);
  }finally{if(who===latest())saving=false}
}

function paintButton(){
  const button=$('modelPick');
  if(!button)return;
  const label=directory()?shown():chooseTitle();
  button.firstElementChild.textContent=label;
  const full=label+(directory()&&!book.available?tr(' · Unavailable',' · 不可用'):'');
  button.setAttribute('aria-label',chooseTitle()+' · '+full);
  button.title=full;button.classList.toggle('inactive',!!directory()&&!book.available);
}
function placeMenu(button,menu){
  const rect=button.getBoundingClientRect(),above=rect.top-14,below=innerHeight-rect.bottom-14;
  menu.style.maxHeight=Math.max(60,Math.max(above,below))+'px';
  menu.style.left=Math.max(8,Math.min(rect.left,innerWidth-menu.offsetWidth-8))+'px';
  menu.style.top=(above>=menu.offsetHeight||above>=below?rect.top-6-menu.offsetHeight:rect.bottom+6)+'px';
}
function modelOptions(provider,models){
  const names=providers();
  return models.map(model=>{
    const active=!!selected(provider,model);
    const subtitle=provider===platform?'':names[provider]+(linkFor(provider).verified?'':' · '+manualLabel());
    return `<button class="sb modelOption" type="button" data-use="${provider}" data-model="${esc(model)}" aria-pressed="${active}">
      <span>${esc(modelLabel(model))}${subtitle?`<small>${esc(subtitle)}</small>`:''}</span>${active?ic('check'):''}</button>`;
  }).join('');
}
function menuBody(){
  const mine=book.connections.filter(row=>row.usable&&row.models.length).map(row=>{
    const model=selected(row.provider)?book.selected.model:row.models[0];
    return modelOptions(row.provider,[model]);
  }).join('');
  return `<div class="modelGroup">${providers().platform}</div>${modelOptions(platform,book.platform)||off()}
    ${book.personal?`<div class="modelGroup">${tr('My models','我的模型')}</div>${mine}`:''}
    <button type="button" class="sb manageLink" data-manage>${ic('sliders')}${tr('Manage','管理')}</button>`;
}
export function bind(button){
  const menu=$('modelMenu');
  paintButton();refresh().catch(()=>{});
  const close=()=>{if(menu.matches(':popover-open'))menu.hidePopover()};
  menu.ontoggle=()=>button.setAttribute('aria-expanded',String(menu.matches(':popover-open')));
  button.onclick=async()=>{
    if(menu.matches(':popover-open'))return close();
    try{
      if(!directory())await (loading||refresh());
      if(!directory()||!menu.isConnected)return;
      menu.innerHTML=menuBody();
      menu.showPopover();placeMenu(button,menu);
      (menu.querySelector('[aria-pressed=true]')||menu.querySelector('button')).focus({preventScroll:true});
    }catch(e){toast(message(e))}
  };
  button.onkeydown=e=>{if(e.key==='ArrowDown'||e.key==='ArrowUp'){e.preventDefault();button.click()}};
  menu.onkeydown=e=>{
    if(e.key==='Escape'){e.preventDefault();close();button.focus();return}
    const nodes=[...menu.querySelectorAll('button')],i=nodes.indexOf(document.activeElement);
    const j={ArrowUp:i-1,ArrowDown:i+1,Home:0,End:nodes.length-1}[e.key];
    if(j===undefined)return;
    e.preventDefault();nodes[(j+nodes.length)%nodes.length].focus();
  };
  menu.onfocusout=e=>{if(e.relatedTarget&&!menu.contains(e.relatedTarget)&&e.relatedTarget!==button)close()};
  menu.onclick=async e=>{
    const item=e.target.closest('button');
    if(!item)return;
    close();button.focus({preventScroll:true});
    if(item.hasAttribute('data-manage'))return manage();
    try{await select(item.dataset.use,item.dataset.model)}
    catch(error){toast(message(error));refresh().catch(()=>{})}
  };
}
window.addEventListener('resize',()=>{
  const menu=$('modelMenu');
  if(menu?.matches(':popover-open'))placeMenu($('modelPick'),menu);
});
window.addEventListener('pagehide',()=>{for(const field of document.querySelectorAll('.modelPanel input[type=password]'))field.value=''});
const off=()=>`<small class="muted">${tr('Not configured','暂未配置')}</small>`;
async function select(provider,model){
  if(selected(provider,model))return true;
  const personal=provider!==platform,data={provider,model,connection_id:linkFor(provider)?.id||null};
  if(personal&&!book.consented){
    if(!confirm(tr('Your conversation and the code currently open will be sent to the selected provider.','对话内容和你当前打开的代码会发送给所选服务商。')))return false;
    data.consent=true;
  }
  return write('select',data);
}

// One expandable row per provider. Only the open row builds its model list.
const safeInput='autocomplete="off" autocapitalize="off" spellcheck="false"';
const field=(label,html)=>`<label><span>${label}</span>${html}</label>`;
const modelField=(value='',required=true)=>field(tr('Model name','模型名'),
  `<input name="model" ${safeInput} maxlength="160" value="${esc(value)}" ${required?'required':''}>`);
function connectForm(provider,link){
  const custom=provider==='custom',router=provider==='openrouter'&&book.oauth;
  const action=link?tr('Replace key','更换密钥'):tr('Connect','连接');
  return `<form class="modelForm" data-connect autocomplete="off">
    ${router?`<button class="routerAuth" type="button" data-authorize>${ic('out')}${tr('Authorize with OpenRouter','通过 OpenRouter 授权')}</button>`:''}
    ${custom?field(tr('API base URL','接口地址'),`<input type="url" name="address" ${safeInput} value="${esc(link?.address||'')}" maxlength="512" placeholder="https://…/v1" required>`):''}
    ${field(tr('API key','API 密钥'),`<input type="password" data-token autocomplete="off" spellcheck="false" autocapitalize="off" maxlength="2048" required>`)}
    <div data-manual ${custom?'':'hidden'}>${modelField(custom?link?.models[0]||'':'',custom)}</div>
    <p class="modelError" role="alert"></p>
    <div class="modelActions"><small>${tr('Checks the model list only.','只查询模型列表。')}</small><button class="dark">${action}</button></div></form>`;
}
function personalRow(provider,link){
  if(!link)return connectForm(provider,null);
  const disconnect=tr('Disconnect','断开连接');
  const current=selected(provider)?book.selected.model:link.models[0]||'';
  const modelPicker=link.verified?field(tr('Model','模型'),
    `<select name="model" required>${link.models.map(m=>`<option value="${esc(m)}" ${m===current?'selected':''}>${esc(modelLabel(m))}</option>`).join('')}</select>`):modelField(current);
  return `<div class="modelLink"><span>•••• ${esc(link.suffix)}</span>
    ${link.verified?'':`<small>${manualLabel()}</small>`}
    <button type="button" class="sb" data-replace aria-expanded="false">${tr('Replace key','更换密钥')}</button>
    <button type="button" class="ib" data-remove data-tip="${disconnect}" aria-label="${disconnect}">${ic('trash')}</button></div>
    ${link.address?`<small class="modelAddress">${esc(link.address)}</small>`:''}
    ${link.usable?`<form class="modelChoice" autocomplete="off" data-choice>${modelPicker}<button>${useLabel()}</button></form>`:
      `<p class="modelError" role="alert">${tr('Connection expired. Replace the key to reconnect.','连接已失效，请更换密钥重新连接。')}</p>`}
    <div hidden data-replacement>${connectForm(provider,link)}</div>`;
}
function row(provider,name){
  const main=provider===platform,on=!!selected(provider),link=linkFor(provider);
  const ok=main?book.platform.length>0:link?.usable;
  const status=on?tr('In use','使用中'):ok?tr('Connected','已连接'):tr('Not connected','未连接');
  const sub=on?`<small class="modelName">${esc(shown())}</small>`:'';
  return `<section class="modelRow" data-kind="${provider}">
    <button type="button" class="sb modelHead" aria-expanded="false" aria-controls="models-${provider}">
      <span>${name}${sub}</span><small class="${on?'using':ok?'linked':''}">${status}</small>${ic('down')}
    </button><div class="modelBody" id="models-${provider}" hidden></div></section>`;
}
function expand(panel,id,focus=false){
  hideTip();
  for(const item of panel.querySelectorAll('.modelRow')){
    const button=item.querySelector('.modelHead'),box=item.lastElementChild;
    const provider=item.dataset.kind,open=id===provider;
    button.setAttribute('aria-expanded',String(open));box.hidden=!open;
    if(!open){box.replaceChildren();continue}
    box.innerHTML=provider===platform?(modelOptions(platform,book.platform)||off()):personalRow(id,linkFor(id));
    if(focus)button.focus({preventScroll:true});
    button.scrollIntoView({block:'nearest'});
  }
}
function amount(n,unit){return (n/unit).toLocaleString(currentLang,{maximumFractionDigits:6})}
function creditBox(c){
  if(!c)return '';
  return `<div class="modelCredit"><span>${tr('Platform credits','平台剩余额度')}</span>
    <b>${amount(c.balance,c.tokens_per_credit)}</b>${tip('info',tr('One credit covers ','每个 credit 可用 ')+c.tokens_per_credit+tr(' tokens, including input and output.',' 个 token，包含输入和输出。'))}
    <button class="sb" type="button" data-reference>${tr('Copy UID','复制 UID')}</button></div>
    ${c.admin?`<details class="modelAdmin"><summary>${tr('Adjust credits','调整额度')}</summary>
      <form class="modelForm" data-admin autocomplete="off">
        ${field('UID','<input name="reference" inputmode="numeric" pattern="[1-9][0-9]{7}" maxlength="8" required>')}
        ${field(tr('Credit change · 0 to view history','增减额度，填 0 查看流水'),'<input name="delta" type="number" min="-1000000000" max="1000000000" step="1" value="0" required>')}
        <button>${tr('Apply','确定')}</button>
        <p class="modelError" role="alert"></p></form><div data-ledger></div></details>`:''}`;
}
async function adjust(form){
  const delta=Number(form.elements.delta.value),reference=form.elements.reference.value.trim();
  if(delta&&!confirm(tr('Adjust credits by ','确认调整额度 ')+(delta>0?'+':'')+delta+'?'))return;
  const data=await api('/ai/credits',{delta,reference});
  if(!form.isConnected||!directory())return;
  const labels={grant:tr('Initial','首次发放'),admin:tr('Adjustment','调整'),reserve:tr('Reserved','预留'),settle:tr('Settlement','结算'),refund:tr('Refund','退回'),timeout_refund:tr('Timeout refund','超时退回')};
  const fmt=v=>amount(v,data.tokens_per_credit);
  form.elements.delta.value=0;
  form.nextElementSibling.innerHTML=`<table><thead><tr><th>${tr('Time','时间')}</th><th>${tr('Entry','类型')}</th><th>${tr('Change','变动')}</th><th>${tr('Balance','余额')}</th></tr></thead>
    <tbody>${data.entries.map(entry=>`<tr><td>${esc(new Date(entry.time).toLocaleString(currentLang))}</td><td>${labels[entry.reason]||'—'}</td><td>${fmt(entry.delta)}</td><td>${fmt(entry.balance)}</td></tr>`).join('')}</tbody></table>`;
  if(reference===book.credits.reference){
    book.credits.balance=data.balance;
    $('modelPanel').querySelector('.modelCredit b').textContent=fmt(data.balance);
  }
}
const confirmReplace=()=>confirm(tr('Replace this connection? Tasks using it will stop.','更换连接会停止使用它的进化任务，继续吗？'));
const notice=({result})=>({
  connected:tr('OpenRouter connected. Select a model to use.','OpenRouter 已连接，请选择模型。'),
  failed:tr('OpenRouter authorization failed.','OpenRouter 授权失败。'),
  expired:tr('Authorization expired. Try again.','授权已过期，请重试。'),
  cancelled:tr('Authorization cancelled.','已取消授权。')
})[result]||'';
function renderPanel(panel,open='',note=''){
  panel.querySelector('.modelContent').innerHTML=`${creditBox(book.credits)}
    <p class="modelFeedback" role="status"></p>
    <div class="modelList">${Object.entries(providers()).filter(([id])=>book.personal||id===platform).map(([id,n])=>row(id,n)).join('')}</div>
    ${book.personal?'':`<small class="modelDisabled">${modelProblem('vault_off')}</small>`}`;
  panel.querySelector('.modelFeedback').textContent=note||(!book.available&&book.selected?modelProblem('connection'):'');
  if(open)expand(panel,open,true);
}

export async function manage(options={}){
  const who=latest();
  if(!who)return auth();
  const dialog=$('modal');
  closeAccount();hideTip();
  dialog.innerHTML=`<div class="accountBox modelPanel" id="modelPanel">${accountTitle(title())}
    <div class="modelContent"></div></div>`;
  const panel=$('modelPanel');
  if(options.back){
    const back=document.createElement('button');
    back.className='ib';back.type='button';back.setAttribute('aria-label',tr('Back to account','返回账户'));
    back.innerHTML=ic('back');back.onclick=()=>auth();panel.firstElementChild.prepend(back);
  }
  if(!dialog.open)dialog.showModal();
  panel.querySelector('button').focus();
  const live=()=>panel.isConnected&&dialog.open&&who===latest();
  let busy=false;
  const perform=async (button,fn,form=null)=>{
    if(busy||!live())return;
    busy=true;button.disabled=true;panel.setAttribute('aria-busy','true');
    const feedback=form?.querySelector('[role=alert]')||panel.querySelector('.modelFeedback');
    feedback.classList.remove('modelError');feedback.textContent='';
    try{await fn()}
    catch(error){
      if(!live())return;
      if(error.data?.detail==='changed'){
        try{await refresh();if(live())renderPanel(panel,'',message(error));return}catch{/* Use the inline error below. */}
      }
      if(error.data?.detail==='manual_required'&&form){
        form.querySelector('[data-manual]').hidden=false;
        form.elements.model.required=true;form.elements.model.focus();
      }else if(form?.hasAttribute('data-connect'))form.querySelector('[data-token]').value='';
      feedback.classList.add('modelError');feedback.textContent=message(error);feedback.scrollIntoView({block:'nearest'});
    }finally{busy=false;button.disabled=false;panel.removeAttribute('aria-busy')}
  };
  panel.addEventListener('click',event=>{
    const button=event.target.closest('button[type=button]');
    if(!button||busy||!directory())return;
    const provider=button.closest('.modelRow')?.dataset.kind,link=linkFor(provider);
    if(button.matches('.modelHead')){
      expand(panel,button.getAttribute('aria-expanded')==='true'?'':provider);return;
    }
    if(button.hasAttribute('data-reference'))return perform(button,async()=>{
      await navigator.clipboard.writeText(book.credits.reference);toast(tr('Copied','已复制'));
    });
    if(button.hasAttribute('data-replace')){
      const box=button.closest('.modelBody').querySelector('[data-replacement]');
      box.hidden=!box.hidden;button.setAttribute('aria-expanded',String(!box.hidden));
      const key=box.querySelector('[data-token]');
      if(!box.hidden)key.focus();else key.value='';
      return;
    }
    if(button.hasAttribute('data-authorize'))return perform(button,async()=>{
      if(link&&!confirmReplace())return;
      const data=await api('/ai/openrouter/start',{previous:link?.id});
      const target=new URL(data.url);
      if(target.origin!=='https://openrouter.ai'||target.pathname!=='/auth')throw new Error();
      if(live())location.assign(target.href);
    });
    if(button.hasAttribute('data-remove'))return perform(button,async()=>{
      if(!confirm(tr('Disconnect and delete the key? Tasks using it will stop.','断开连接并删除密钥？使用它的进化任务会停止。')))return;
      if(await write('connections/'+link.id+'/delete',{})&&live())renderPanel(panel,provider,tr('Disconnected','已断开'));
    });
    if(button.hasAttribute('data-use'))return perform(button,async()=>{
      if(await select(provider,button.dataset.model)&&live())renderPanel(panel,provider);
    });
  });
  panel.addEventListener('submit',event=>{
    event.preventDefault();
    const form=event.target,button=event.submitter||form.querySelector('button:not([type])');
    if(busy||!directory())return;
    const provider=form.closest('.modelRow')?.dataset.kind,link=linkFor(provider);
    perform(button,async()=>{
      if(form.hasAttribute('data-admin'))return adjust(form);
      const model=form.elements.model.value.trim();
      if(form.hasAttribute('data-choice')){
        if(await select(provider,model)&&live())renderPanel(panel,provider);
        return;
      }
      if(link&&!confirmReplace())return;
      const key=form.querySelector('[data-token]');
      const ok=await write('connections',{provider,key:key.value.trim(),address:form.elements.address?.value.trim(),model,previous:link?.id});
      key.value='';
      if(ok&&live())renderPanel(panel,provider,selected(provider)?'':tr('Connected. Choose a model to use.','已连接，请选择模型。'));
    },form);
  });
  try{
    const finish=loadingState(panel.querySelector('.modelContent'),'compact');
    if(await refresh().finally(finish)&&live()){
      const personal=options.personal&&book.personal;
      const linked=personal&&book.connections.find(c=>c.usable)?.provider;
      renderPanel(panel,options.result&&book.personal?'openrouter':linked||'',notice(options));
      if(personal&&!linked)panel.querySelector('.modelRow:not([data-kind=platform]) .modelHead')?.focus();
      else if(!linked)dialog.scrollTop=0;
    }
  }catch(e){
    if(!live())return;
    panel.lastElementChild.innerHTML=`<p role="alert" class="modelError">${esc(message(e))}</p><button>${tr('Retry','重试')}</button>`;
    panel.lastElementChild.querySelector('button').onclick=()=>manage(options);
  }
}
