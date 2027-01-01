// AI chat in the Studio. The model proposes a whole file, the page shows it as unsaved changes,
// and only the user can save it.
'use strict';
const aiOn=()=>!!feed?.ai&&!account?.guest&&(!ws.v||ws.v.ai_allowed);
const talkOf=id=>{if(!ws.talks.has(id))ws.talks.set(id,{messages:[],code:null});return ws.talks.get(id)};
// Public pages never need to fetch an account's private directory.
let modelViews;
function loadModelViews(){
  return modelViews??=import('/web/models.js').catch(error=>{modelViews=null;throw error});
}
const modelLabel=name=>name==='glm-5.3-flash'?'GLM-5.3 Flash':name==='qwen4:35b'?'Qwen4 35B':name;
const modelProblem=reason=>({
  credits:tr('Your remaining credits are insufficient for this conversation.','剩余额度不足以完成这次对话。'),
  site_limit:tr('The platform has reached its daily limit.','今天的平台调用次数已用完。'),
  model:tr('Check the model name or select another model.','请检查模型名或选择其他模型。'),
  model_missing:tr('This model is unavailable. Choose another.','此模型不可用，请重新选择。'),
  connection:tr('Reconnect or choose another model.','请重新连接或选择其他模型。'),
  vault_off:tr('Personal models are unavailable.','暂未开放个人模型。'),
  consent:tr('Confirm sharing in Models first.','请先到模型设置确认授权。'),
  disabled:tr('The platform model is unavailable.','平台模型暂不可用。'),
  unauthorized:tr('Authentication failed. Check your API key.','认证失败，请检查密钥。'),
  unreachable:tr('Could not connect to the provider.','无法连接服务商。'),
  certificate:tr('The provider certificate is invalid.','服务商证书校验失败。'),
  redirect:tr('Redirects are blocked. Check the API address.','不接受重定向，请检查接口地址。'),
  dns:tr('Cannot resolve the API address.','接口地址无法解析。'),
  unsafe_address:tr('Use a public HTTPS address on port 443.','请使用公网 HTTPS 地址，端口为 443。'),
  interrupted:tr('The reply was interrupted.','回复中断了。'),
  restricted:tr('Protected code cannot be sent to AI.','受保护的代码不能发送给模型。'),
  changed:tr('The selected model changed. Check it before retrying.','模型选择已变化，请核对后重试。'),
  encoding:tr('The provider returned an unsupported response.','服务商响应格式不受支持。')
})[reason];
function openModels(options={}){
  loadModelViews().then(view=>view.manage(options)).catch(()=>toast(tr('Could not open Models.','模型设置加载失败。')));
}
studioActions.personalModels=()=>openModels({personal:true});
const creditAction=reason=>reason==='credits'?sb('personalModels',tr('Use your own model','改用自己的模型')):'';
function clearModels(){modelViews?.then(view=>view.reset()).catch(()=>{})}
function refreshModels(){modelViews?.then(view=>view.refresh()).catch(()=>{})}
async function modelRevision(){
  try{return await (await loadModelViews()).revision()}
  catch(e){throw Object.assign(new Error(e.reason||'connection'),{reason:e.reason||'connection'})}
}
const chatProblem=reason=>modelProblem(reason)||({
  service:tr('The AI service did not answer. Try again later.','AI 服务暂时没有响应，请稍后再试。'),
  busy:tr('The AI service is busy. Try again in a moment.','AI 服务繁忙，请稍后再试。'),
  timeout:tr('The AI took too long to answer.','AI 回答超时了。'),
  length:tr('The answer was cut off because it was too long. Ask for a smaller change.','回答太长，中途被截断。可以把要求拆小一点。'),
  network:tr('The connection was lost.','连接中断了。'),
  login:tr('Your session has expired. Log in again.','登录已过期，请重新登录。'),
  daily:tr('You have reached today’s message limit. You can still edit and backtest yourself.','今天的对话次数已用完，仍可手动修改和回测。'),
  minute:tr('Too many messages. Wait a minute.','发送太频繁，请稍等一分钟。'),
  off:tr('AI chat is not configured on this server.','服务器还没有配置 AI 对话。'),
  gone:tr('This version is no longer available. Reload the page.','这个版本已不可用，请刷新页面。'),
  size:tr('The code or the message is too long.','代码或消息太长。')
})[reason]||tr('Could not get a reply.','未能取得回复。');

// A small subset of Markdown. Everything is escaped first.
function prose(text){
  const inline=s=>esc(s).split(/(`[^`\n]+`)/).map(p=>/^`[^`]+`$/.test(p)?'<code>'+p.slice(1,-1)+'</code>':p.replace(/\*\*([^*\n]+)\*\*/g,'<b>$1</b>')).join('');
  return text.split(/^(```[^\n]*\n[\s\S]*?(?:\n```[ \t]*$|$(?![\s\S])))/m).map(part=>{
    if(part.startsWith('```'))return '<pre>'+esc(part.replace(/^```[^\n]*\n/,'').replace(/\n```[ \t]*$/,''))+'</pre>';
    let html='',list='';
    const close=()=>{if(list)html+=`</${list}>`;list=''};
    for(const line of part.split('\n')){
      const item=/^\s*(?:([-*•])|(\d+)[.)、])\s+(.*)/.exec(line),head=/^#{1,6}\s+(.*)/.exec(line);
      if(item){
        const kind=item[1]?'ul':'ol';
        if(list!==kind){close();html+=kind==='ol'?`<ol start="${item[2]}">`:'<ul>';list=kind}
        html+='<li>'+inline(item[3])+'</li>';
      }else if(line.trim()){close();html+=head?'<p><b>'+inline(head[1])+'</b></p>':'<p>'+inline(line)+'</p>'}
    }
    close();
    return html;
  }).join('');
}

// Where a proposal stands: applied to the draft, still waiting, or out of date.
function proposal(r){
  if(!r.code||r.fault)return '';
  if(!r.version)return r.made?'made':r===ws.lastReply.get('')?'new':'old';
  if(ws.v?.version_id!==r.version||!ws.src||r!==ws.lastReply.get(r.id))return 'old';
  if(!ws.src.editable)return 'copy';
  return ws.draft===r.code?'applied':'waiting';
}
function againstDraft(r){
  if(r.now?.draft!==ws.draft){
    const rows=lineDiff(ws.draft,r.code);
    r.now={draft:ws.draft,rows,plus:rows.filter(x=>x.t==='+').length,minus:rows.filter(x=>x.t==='-').length};
  }
  return r.now;
}
function changeCard(r){
  const state=proposal(r);
  if(!state)return '';
  const act=(name,label,cls)=>sb('ai:'+name+'.'+r.n,label,cls);
  if(!r.version){
    const about=marketLabel(r.market)+(r.symbol?' · '+instrument(r.symbol):'');
    return `<div class="s-chip s-change"><div>${ic('file')}<b class="strategyName">${esc(r.name||tr('New strategy','新策略'))}</b><span class="s-gap"></span><span class="muted">${about}</span></div>
      <details><summary>${tr('View code','查看代码')} · ${r.code.split('\n').length-1} ${tr('lines','行')}</summary><pre>${highlightPy(r.code)}</pre></details>
      ${state==='new'?`<div class="s-acts">${act('make',tr('Save as my strategy','保存为我的策略'))}${ws.evolve.on?act('makeEvolve',tr('Save and evolve','保存并开始自进化'),'s-btn main'):act('makeRun',tr('Save and backtest','保存并回测'),'s-btn main')}</div>`:state==='made'?`<div class="muted">${tr('Saved to my strategies','已保存到我的策略')}</div>`:''}</div>`;
  }
  // Applying replaces the whole draft. If that would drop manual edits, the comparison comes first.
  const edited=state==='waiting'&&dirty()&&ws.draft!==r.base;
  const now=edited?againstDraft(r):r;
  const count=`<span class="s-plus">+${now.plus}</span><span class="s-minus">-${now.minus}</span>`;
  const label={applied:tr('In your draft, not saved','已放入草稿，尚未保存'),waiting:!edited?tr('Not applied','未采用'):r.taken?tr('You edited the draft after applying this','采用之后你又修改过草稿'):tr('Not applied, compared with your current draft','未采用，数字为与当前草稿相比'),copy:tr('This strategy is read only','这个策略只读'),old:''}[state];
  const buttons={
    applied:act('undo',tr('Undo','撤销'))+sb('panel:diff',tr('View changes','查看改动'))+sb('saveRun',tr('Save and backtest','保存并回测'),'s-btn main',ws.saving?'disabled':''),
    waiting:edited?act('review',tr('Compare with my draft','对比我的草稿'),r.taken?'s-btn':'s-btn main'):act('apply',tr('Apply','采用这份改动'),'s-btn main'),
    copy:act('copy',tr('Copy and apply','复制为私有策略并采用'),'s-btn main'),old:''
  }[state];
  return `<div class="s-chip s-change"><div>${ic('diff')}<code>strategy.py</code><span class="s-gap"></span>${count}</div>${label?`<div class="muted">${label}</div>`:''}${buttons?`<div class="s-acts">${buttons}</div>`:''}</div>`;
}
function replyBody(r){
  const busy=r.state==='busy',note=r.fixing?tr('Fixing a failed code check','代码没有通过检查，正在修正')+(r.lines?` · ${r.lines} `+tr('lines','行'):''):r.lines!=null?tr('Writing code','正在写代码')+` · ${r.lines} `+tr('lines','行'):r.text?'':tr('Thinking','正在思考')+(busy&&Date.now()-r.at>4000?` · ${Math.round((Date.now()-r.at)/1000)} `+tr('s','秒'):'');
  let html=prose(r.text);
  if(busy&&note)html+=`<p class="s-busy" role="status"><i></i>${note}</p>`;
  if(r.state==='stopped')html+=`<p class="muted">${tr('Stopped','已停止')}</p>`;
  if(r.state==='error'){
    const retry=ws.reply||r!==ws.lastReply.get(r.id)?'':sb('ai:retry.'+r.n,tr('Try again','重试'));
    const actions=creditAction(r.reason)+retry;
    html+=`<p class="bad">${chatProblem(r.reason)}</p>`+(actions?`<div class="s-acts">${actions}</div>`:'');
  }
  if(r.fault)html+=`<p class="bad">${tr('The proposed code failed the platform check and was not applied. ','这份代码没有通过平台检查，未采用。')}${esc(faultLine(r.fault))}</p>`;
  if(r.same)html+=`<p class="muted">${tr('The proposed code is the same as yours.','给出的代码与当前代码相同。')}</p>`;
  return html+changeCard(r);
}
function faultLine(text){
  const at=/^Line (\d+): ([\s\S]*)/.exec(text);
  return at?faultText([+at[1],serverFault(at[2])]):text;
}
// Only the reply itself is redrawn, so scrolling and selections elsewhere stay.
function paintReply(r){
  const box=$('chat')?.querySelector(`[data-reply="${r.n}"]`),scroll=$('chatScroll');
  if(!box)return;
  const html=replyBody(r);
  if(r.html===html&&box.innerHTML)return;
  const end=scroll.scrollHeight-scroll.scrollTop-scroll.clientHeight<80;
  r.html=html;box.innerHTML=html;
  if(end)scroll.scrollTop=scroll.scrollHeight;
}
function paintProposal(){
  const r=ws.lastReply.get(ws.v?.id||'');
  if(r)paintReply(r);
}
function paintSend(){
  const b=$('chatForm')?.querySelector('.s-send');
  if(!b)return;
  b.disabled=!!(ws.v?.locked||account?.guest)&&!ws.reply;
  $('studio').classList.toggle('busy',!!ws.reply);
  const label=ws.reply?tr('Stop','停止'):tr('Send','发送');
  b.innerHTML=ic(ws.reply?'stop':'up');b.title=label;b.setAttribute('aria-label',label);
}

const aiNote=r=>(tr('AI: ','AI：')+r.ask.replace(/\s+/g,' ')).slice(0,200);
function setDraft(code){
  ws.draft=code;ws.fault=null;
  if(dirty())ws.drafts.set(ws.v.version_id,code);else ws.drafts.delete(ws.v.version_id);
  mountCode();
}
function applyProposal(r){
  Object.assign(r,{before:ws.draft,note:ws.note,taken:true});
  ws.peek=null;
  ws.note=aiNote(r);
  setDraft(r.code);
  if(wide.matches)ws.panel='diff';
  studioLayout();
}
async function sendChat(text){
  if(!aiOn()||ws.v&&!ws.v.ai_allowed)return;
  if(ws.v&&!ws.src){
    studioActions.panel('code');
    if(!await openSource())return;
  }
  const state=ws,id=ws.v?.id||'',talk=talkOf(id),prior=ws.lastReply.get(id);
  const r={n:++ws.replies,id,version:ws.v?.version_id||null,kind:null,base:ws.draft,ask:text,text:'',lines:null,state:'busy',at:Date.now()};
  // Kept until the answer is complete, so a failed message is not repeated to the model.
  const messages=[...talk.messages,{role:'user',text}].slice(-20);
  const body={messages};
  if(r.version)Object.assign(body,{version_id:r.version,code:r.base});else if(talk.code)body.code=talk.code;
  const abort=state.reply=new AbortController();
  state.lastReply.set(id,r);
  say(id,()=>`<div data-reply="${r.n}" class="s-ai">${r.html=replyBody(r)}</div>`);
  if(prior)paintReply(prior);
  paintSend();
  let queued=false;
  const show=()=>{if(!queued&&state===ws){queued=true;setTimeout(()=>{queued=false;if(state===ws)paintReply(r)},60)}};
  const clock=setInterval(show,1000);
  try{
    body.selection=await modelRevision();
    const reply=await fetch('/api/chat',{method:'POST',signal:abort.signal,headers:{'X-OIP':'browser','Content-Type':'application/json'},body:JSON.stringify(body)});
    if(reply.status===401)sessionLost();
    if(!reply.ok){
      const {detail}=await reply.json().catch(()=>({}));
      throw {reason:modelProblem(detail)?detail:{400:'size',401:'login',404:'gone',413:'size',503:'off'}[reply.status]||(reply.status===429?detail==='Daily limit'?'daily':'minute':'service')};
    }
    const reader=reply.body.pipeThrough(new TextDecoderStream()).getReader();
    let rest='',done=false;
    while(!done){
      const part=await reader.read();
      if(part.done)throw {reason:'network'};
      const lines=(rest+part.value).split('\n');
      rest=lines.pop();
      for(const line of lines.filter(Boolean)){
        const e=JSON.parse(line);
        if(e.type==='text'){r.text+=e.text;r.lines=null}
        else if(e.type==='writing')r.lines=e.lines;
        else if(e.type==='fixing'){r.fixing=true;r.lines=null}
        else if(e.type==='code')Object.assign(r,{code:e.code?.replace(/\r\n/g,'\n'),fault:e.fault,kind:e.kind,market:e.market,name:e.name,summary:e.summary,symbol:e.symbol});
        else if(e.type==='error')throw {reason:e.reason};
        else if(e.type==='done')done=true;
      }
      show();
    }
    r.state='done';
  }catch(e){
    r.state=e.name==='AbortError'?'stopped':'error';
    r.reason=e.reason||'network';
    if(modelProblem(r.reason))refreshModels();
    r.code=null;r.fault=null;
  }finally{clearInterval(clock)}
  state.reply=null;
  if(state!==ws)return;
  if(r.state==='done'){
    // The current file is sent with every message, so the history only needs the words.
    talk.messages=[...messages,{role:'assistant',text:r.text.trim()||'(Proposed a new file.)'}].slice(-20);
    if(r.code&&!r.fault){
      // A code block always ends with a line break, the file may not.
      if(r.version&&!r.base.endsWith('\n'))r.code=r.code.replace(/\n$/,'');
      if(!r.version)talk.code=r.code;
      else if(r.code===r.base){r.same=true;r.code=null}
      else{
        const rows=lineDiff(r.base,r.code);
        r.plus=rows.filter(x=>x.t==='+').length;r.minus=rows.filter(x=>x.t==='-').length;
        // Never overwrite something typed while the answer was on its way.
        if(ws.v?.version_id===r.version&&ws.src?.editable&&!ws.saving&&ws.draft===r.base)applyProposal(r);
      }
    }
  }
  paintSend();paintReply(r);
}
// A failed run is reported in the chat, where the AI can be asked to repair it.
function studioFailed(job){
  if(!$('studio')||!ws.v)return;
  const version=ws.v.version_id;
  say(ws.v.id,()=>`<p class="bad">${tr('Backtest failed: ','回测失败：')}${esc(job.error||'')}</p>${aiOn()&&ws.src?.editable&&ws.v.version_id===version?`<div class="s-acts">${sb('fix:'+(job.error||''),tr('Ask AI to fix it','让 AI 修正'))}</div>`:''}`);
}
studioActions.fix=error=>{
  if(ws.reply)return;
  const text=tr('The backtest failed with this error. Please fix it: ','回测失败，请修正。报错：')+error;
  say(ws.v.id,()=>`<div class="s-me">${esc(text)}</div>`);
  sendChat(text);
};
async function makeStrategy(r,run){
  if(ws.making)return;
  ws.making=true;
  const state=ws;
  try{
    const v=await api('/strategies',{code:r.code,market:r.market||'AShare',name:r.name||tr('New strategy','新策略'),...(r.symbol?{symbol:r.symbol}:{})});
    if(state!==ws)return;
    r.made=true;
    moveChat('',v.id);
    if(run==='evolve')ws.evolve.next={id:v.id,goal:''};
    else if(run){ws.autorun=v.version_id;ws.panel='test'}
    showPilot(v.id,true);
  }catch(e){toast(faultLine(e.message))}
  finally{ws.making=false}
}
async function copyWith(r){
  if(ws.making)return;
  ws.making=true;
  const state=ws;
  try{
    const from=ws.v.id,v=await api('/strategies/'+from+'/copy',null);
    if(state!==ws)return;
    ws.drafts.set(v.version_id,r.code);
    moveChat(from,v.id);
    Object.assign(r,{id:v.id,version:v.version_id,before:r.base});
    ws.panel=wide.matches?'diff':'';
    showPilot(v.id,true);
  }catch(e){toast(e.message)}
  finally{ws.making=false}
}
// The conversation follows a strategy that was just created from it.
function moveChat(from,to){
  for(const map of [ws.chats,ws.talks,ws.lastReply])if(map.has(from)){map.set(to,map.get(from));map.delete(from)}
}
studioActions.ai=arg=>{
  const [name,n]=arg.split('.'),r=[...ws.lastReply.values()].find(x=>x.n===+n);
  if(!r)return;
  if(name==='apply')applyProposal(r);
  if(name==='review')peek({title:tr('Your draft compared with the AI version','当前草稿与 AI 版本的差异'),rows:againstDraft(r).rows,reply:r});
  if(name==='undo'){r.taken=false;setDraft(r.before);ws.note=r.note||'';studioLayout()}
  if(name==='copy')copyWith(r);
  if(name==='make'||name==='makeRun')makeStrategy(r,name==='makeRun');
  if(name==='makeEvolve')makeStrategy(r,'evolve');
  if(name==='retry'&&!ws.reply){r.state='stopped';paintReply(r);sendChat(r.ask)}
};
