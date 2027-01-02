// Self-evolution in the Studio. The switch sits at the message box, the work runs on the server.
// One card in the chat follows the job, also after a reload.
'use strict';
const backtestError=e=>e==='Backtest limit reached for the last 24 hours. Try again later.'?tr(e,'过去 24 小时的回测次数已达上限，请稍后再试。'):e;
const evolveProblem=e=>e==='credits'?tr('Your remaining credits are insufficient for this round.','剩余额度不足以完成这一轮进化。'):modelProblem(e)||({
  'AI is not configured':tr('The AI service is not connected.','AI 服务还没有接入。'),
  'Another evolution is still running':tr('You already have an evolution running. Wait for it or cancel it first.','你已有一个自进化任务在运行，请等它完成或先取消。'),
  'Daily limit':tr('You have used all evolutions for today.','今天的自进化次数已用完。'),
  'Outside the available data':tr('The dates are outside the available data.','日期超出了已有数据的范围。'),
  'The test period must start after the training period':tr('The test period must start after the evolution period.','检验区间必须在进化区间之后。'),
  'The AI service did not answer':tr('The AI service did not answer. Try again later.','AI 服务没有响应，请稍后再试。'),
  'Already saved as a version':tr('This result was already saved.','这个结果已经保存过了。'),
  'No trades':tr('No trades','没有成交'),'No change':tr('No change','没有改动'),
  'Backtest timed out':tr('Backtest timed out','回测超时'),
  'No edit matched the code':tr('The AI gave no usable change','AI 没有给出可用的改动'),
  'The answer contained no strategy code':tr('The AI gave no usable change','AI 没有给出可用的改动')
})[e]||(e.startsWith('Use at least')?tr('Use at least 120 trading days to evolve and 60 to test.','进化区间至少 120 个交易日，检验区间至少 60 个。'):faultLine(backtestError(e)));
const evolveActive=e=>['queued','running'].includes(e?.status);
const evolveSpan=([a,b])=>a.slice(0,7).replace('-','.')+'–'+b.slice(0,7).replace('-','.');

function evolveTools(){
  return `<button type="button" class="sb s-pill" data-do="evolve" id="evolveSwitch"></button><button type="button" class="ib" data-do="evolveSettings" id="evolveSettings" title="${tr('Evolution settings','进化设置')}" aria-label="${tr('Evolution settings','进化设置')}">${ic('sliders')}</button>`;
}
function paintEvolve(){
  const b=$('evolveSwitch'),input=$('chatInput'),{on}=ws.evolve;
  if(!b)return;
  const rounds=ws.evolve.rounds||ws.evolve.info?.rounds||10;
  const hint=tr(`Improve the strategy for ${rounds} rounds in the background.`,`在后台改进 ${rounds} 轮。`);
  const estimate=$('roundEstimate');
  estimate.hidden=!on;
  estimate.textContent=roundEstimate(rounds);
  b.innerHTML=ic('loop')+tr('Evolve','自进化');
  b.setAttribute('aria-pressed',on);b.dataset.tip=hint;
  $('evolveSettings').hidden=!on;
  input.placeholder=on?ws.v?tr('Say which way to improve, or leave empty and send','可以写改进方向，也可以留空直接发送'):tr('Describe an idea. It evolves after you save it','描述策略想法，保存后开始自进化'):ws.v?tr('Describe the change you want','描述你想怎么改这个策略'):tr('Describe an idea to test','描述想验证的策略想法');
  fields.set(input,input.placeholder);  // Otherwise the translation puts the first text back
}
studioActions.evolve=()=>{ws.evolve.on=!ws.evolve.on;paintEvolve();paintProposal();$('chatInput').focus({preventScroll:true})};
studioActions.evolveSettings=()=>{
  const d=$('modal'),{info}=ws.evolve;
  if(!info)return toast(tr('Still loading. Try again in a moment.','还在加载，请稍后再试。'));
  const field=(name,label,value)=>`<label>${label}<input required type="date" name="${name}" min="${info.first}" max="${info.last}" value="${value}"></label>`;
  d.innerHTML=`<div class="bar"><h2>${tr('Evolution settings','进化设置')}</h2><button class="ib" onclick="modal.close()" aria-label="${tr('Close','关闭')}">${ic('close')}</button></div>
    <form id="evolveForm" class="editor">
    <div class="setting evoRounds">${ic('loop')}<div>${tr('Rounds','进化轮数')}</div><input type="range" min="1" max="20" name="rounds" value="${ws.evolve.rounds||info.rounds}" aria-label="${tr('Rounds','进化轮数')}"><b id="roundNumber"></b></div><p id="planEstimate" class="muted"></p>
    <fieldset><legend>${tr('Evolution period','进化区间')} ${tip('info',tr('Every round is scored here. The score averages the weakest years, so one lucky year is not enough.','每一轮都在这段时间打分。得分取表现最差的几年的平均，避免只靠某一年。'))}</legend>${field('a',tr('From','开始日期'),ws.evolve.train[0])}${field('b',tr('To','结束日期'),ws.evolve.train[1])}</fieldset>
    <fieldset><legend>${tr('Test period','检验区间')} ${tip('info',tr('Never used to choose a round. It shows whether the improvement also holds on later data.','不参与挑选，只用来看改进在之后的行情里是否仍然有效。'))}</legend>${field('c',tr('From','开始日期'),ws.evolve.test[0])}${field('d',tr('To','结束日期'),ws.evolve.test[1])}</fieldset>
    <p class="bad" role="alert" id="evolveErr"></p>
    <div class="row"><button type="button" id="evolveReset">${tr('Restore defaults','恢复默认')}</button><button class="dark">${tr('Done','完成')}</button></div></form>`;
  if(!d.open)d.showModal();
  const form=$('evolveForm');
  const slider=form.elements.rounds;
  slider.oninput=()=>{
    $('roundNumber').textContent=slider.value;
    $('planEstimate').textContent=roundEstimate(+slider.value);
  };
  slider.oninput();
  $('evolveReset').onclick=()=>{
    slider.value=info.rounds;slider.oninput();
    [...info.train,...info.test].forEach((x,i)=>form.elements['abcd'[i]].value=x);
  };
  form.onsubmit=e=>{
    e.preventDefault();
    const [a,b,c,f]=[...'abcd'].map(k=>form.elements[k].value);
    if(a>=b||b>=c||c>=f)return $('evolveErr').textContent=b>=c?evolveProblem('The test period must start after the training period'):tr('Each period must end after it starts.','每个区间的结束日期都要晚于开始日期。');
    Object.assign(ws.evolve,{train:[a,b],test:[c,f],rounds:+slider.value});paintEvolve();d.close();
  };
};

// Defaults and the latest evolution of the open strategy.
async function loadEvolution(serial){
  const state=ws,id=ws.v?.id||'';
  try{
    const info=await api('/evolutions'+(ws.v?.mine?'?strategy='+id:''));
    if(state!==ws||serial!==viewSerial)return;
    const [e]=info.jobs;
    ws.evolve.info=info;ws.evolve.train??=info.train;ws.evolve.test??=info.test;
    paintEvolve();
    if(e)showEvolution(id,e);
    const requested=ws.requestedRound;
    if(requested?.strategy===id){
      ws.requestedRound=null;
      const selected=requested.id===e?.id?e:await api('/evolutions/'+requested.id);
      if(state!==ws||serial!==viewSerial)return;
      showEvolution(id,selected);openRounds(selected.id);
    }
    if(serial===viewSerial&&ws.evolve.next?.id===id){
      const {goal}=ws.evolve.next;
      ws.evolve.next=null;startEvolve(goal);
    }
  }catch(e){if(serial===viewSerial)toast(e.message)}
}
function showEvolution(id,e){
  const known=ws.evolutions.get(e.id);
  if(known)Object.assign(known,e);
  else{
    ws.evolutions.set(e.id,e);
    say(id,()=>`<div data-evo="${e.id}">${evolutionCard(e)}</div>`);
  }
  ws.evolve.current=e.id;
  ws.evolutions.get(e.id).strategy=id;
  paintEvolution(e.id);
  if(needsRoundPoll(e))watchEvolution(e.id);
}
async function watchEvolution(id){
  const state=ws;
  if(ws.watching.has(id))return;
  ws.watching.add(id);
  try{
    // Leaving the Studio stops the requests, not the job. Coming back starts them again.
    while(state===ws&&$('studio')&&needsRoundPoll(ws.evolutions.get(id))){
      await new Promise(r=>setTimeout(r,2500));
      if(state!==ws||!$('studio'))break;
      try{
        const update=await api('/evolutions/'+id);
        if(state!==ws)return;
        const record=state.evolutions.get(id);
        if(!record||record.adopting||record.requesting)continue;
        Object.assign(record,update);paintEvolution(id);
      }
      catch(e){if(e.status)break}
    }
  }finally{state.watching.delete(id)}
  if(state===ws&&!evolveActive(ws.evolutions.get(id)))loadAlerts();
}
function paintEvolution(id){
  const box=$('chat')?.querySelector(`[data-evo="${id}"]`),e=ws.evolutions.get(id);
  if(ws.evolve.current===id)paintRoundResults();
  if(!box||!e)return;
  const open=box.querySelector('details')?.open,html=evolutionCard(e);
  if(e.html===html&&box.innerHTML)return;
  const scroll=$('chatScroll'),end=scroll.scrollHeight-scroll.scrollTop-scroll.clientHeight<80;
  e.html=html;box.innerHTML=html;
  if(open)box.querySelector('details').open=true;
  if(end)scroll.scrollTop=scroll.scrollHeight;
}

function evolutionCard(e){
  const active=evolveActive(e),done=e.items.length-1;
  const now=Math.min(e.rounds,Math.max(1,done+1));
  const step={thinking:tr('looking at earlier rounds','正在分析之前的结果'),writing:tr('writing code','正在改代码'),testing:tr('backtesting','正在回测'),repairing:tr('repairing the code','正在修正代码')}[e.step];
  const title=e.status==='queued'?tr('Waiting in line','排队中')+(e.position>1?` · ${e.position}`:''):e.status==='running'?e.step==='checking'?tr('Backtesting the best round','正在检验最好的一轮'):done<0?tr('Backtesting the original','正在回测原策略'):tr('Round ','第 ')+now+' / '+e.rounds+tr('',' 轮')+(step?' · '+step:''):{succeeded:tr('Evolution finished','自进化完成'),failed:tr('Evolution failed','自进化失败'),cancelled:tr('Evolution cancelled','自进化已取消')}[e.status];
  let html=`<div class="s-chip s-change s-evo"><div>${ic('loop')}<b role="status">${title}</b>${active?'<i class="evoLive"></i>':''}<span class="s-gap"></span>${tip('info',tr('Evolution ','进化 ')+evolveSpan(e.train)+tr(', test ','，检验 ')+evolveSpan(e.test)+(e.goal?'\n'+tr('Direction: ','方向：')+e.goal:'')+(active?'\n'+tr('Runs in the background. You can leave this page.','在后台运行，可以离开这个页面。'):''))}${active?sb('evo:cancel.'+e.id,tr('Cancel','取消')):''}</div>`;
  if(e.model?.model)html+=`<small class="muted modelName">${esc(modelLabel(e.model.model))}</small>`;
  const last=e.items.at(-1);
  html+=`<progress value="${Math.max(0,done)}" max="${e.rounds}"></progress><small>${Math.max(0,done)} / ${e.rounds}${last?` · ${roundTitle(last.n)} ${last.error?tr('Failed','失败'):`<span class="${signed(last.cumulative)}">${percentShort(last.cumulative)}</span>`}`:''}</small>`;
  if(last)html+=sb('evo:compare.'+e.id,tr('View comparison','查看对比'),'s-btn');
  if(e.status==='failed'){
    const reason=e.stopped||e.error||'';
    html+=`<p class="bad">${esc(evolveProblem(modelProblem(reason)?reason:e.error||''))}</p>${creditAction(reason)}`;
  }
  if(e.stopped==='service')html+=`<p class="muted">${tr('The AI service stopped answering, so it ended after ','AI 服务中途没有响应，只完成了 ')}${done}${tr(' rounds.',' 轮。')}</p>`;
  return html+'</div>';
}

async function startEvolve(goal){
  if(!aiOn())return;
  const state=ws,{v,src,evolve}=ws,note=(text,reason)=>say(v.id,()=>`<p class="bad">${esc(text)}</p>${creditAction(reason)}`);
  if(!v||evolve.starting)return;
  // A saved private strategy can start from its version id alone. Only
  // reopen the editor when there is an unsaved draft to restore first.
  if(!src&&state.drafts.has(v.version_id)){
    studioActions.panel('code');
    if(!await openSource()||state!==ws||ws.v!==v)return;
  }
  if(v.official||v.community||ws.src&&!ws.src.editable)return say(v.id,()=>`<p>${tr('This strategy is read only. Evolution works on a private copy.','这个策略只读，自进化会在你的私有副本上进行。')}</p>${ws.v?.id===v.id?`<div class="s-acts">${sb('evolveCopy:'+encodeURIComponent(goal),tr('Copy and evolve','复制并开始自进化'),'s-btn main')}</div>`:''}`);
  if(!evolve.info)return note(tr('Still loading. Try again in a moment.','还在加载，请稍后再试。'));
  if(dirty()){
    // Saving opens the new version, which then starts the evolution.
    evolve.next={id:v.id,goal};
    await saveVersion(false);
    if(ws.v?.version_id===v.version_id)evolve.next=null;
    return;
  }
  evolve.starting=true;
  try{
    const selection=await modelRevision();
    if(state!==ws||v!==ws.v)return;
    const e=await api('/versions/'+v.version_id+'/evolve',{selection,goal,rounds:evolve.rounds||evolve.info.rounds,train:evolve.train,test:evolve.test,lang:currentLang==='en'?'en':'zh'});
    if(state!==ws)return;
    evolve.on=false;paintEvolve();
    showEvolution(v.id,e);
  }catch(e){if(modelProblem(e.message))refreshModels();if(state===ws){
    const need=e.data?.required;
    note(need?tr(`Needs ${need} backtests, ${e.data.remaining} available.`,`需要 ${need} 次回测，剩余 ${e.data.remaining} 次。`):e.message==='credits'?tr('Insufficient credits for the selected rounds.','额度不足，请减少轮数或改用自己的模型。'):evolveProblem(e.message),e.message);
  }}
  finally{evolve.starting=false}
}
studioActions.evolveCopy=async goal=>{
  if(ws.making)return;
  ws.making=true;
  const state=ws,from=ws.v.id;
  try{
    const v=await api('/strategies/'+from+'/copy',null);
    if(state!==ws)return;
    moveChat(from,v.id);
    ws.evolve.next={id:v.id,goal:decodeURIComponent(goal)};
    showPilot(v.id,true);
  }catch(e){toast(e.message)}
  finally{state.making=false}
};
studioActions.evo=async(arg,how)=>{
  const [name,id]=arg.split('.'),e=ws.evolutions.get(id),state=ws;
  if(!e)return;
  try{
    if(name==='compare')return openRounds(id);
    if(name==='cancel'){
      if(!confirm(tr('Stop evolution? Completed rounds can still be viewed and saved.','停止自进化？已完成的轮次仍可查看和保存。')))return;
      await api('/evolutions/'+id+'/cancel',null);
      Object.assign(e,await api('/evolutions/'+id));paintEvolution(id);
    }
  }catch(err){toast(evolveProblem(err.message))}
};
// The strategy got a newer version while the evolution ran. Saving on top would drop those edits.
function evolveConflict(e,latest,n){
  const d=$('modal'),now='v'+latest.revision,best=tr('round ','第 ')+n+tr('',' 轮');
  d.innerHTML=`<div class="bar"><h2>${tr('This strategy has a newer version','策略已有新版本')} ${now}</h2><button class="ib" onclick="modal.close()" aria-label="${tr('Close','关闭')}">${ic('close')}</button></div>
    <p>${tr(`The evolution started before ${now}. Its result does not contain the edits made in ${now}.`,`自进化开始时还没有 ${now}，它的结果不包含 ${now} 里的修改。`)}</p>
    <div class="s-acts"><button type="button" data-pick="copy" class="dark">${tr('Save as a new strategy','另存为新策略')}</button><button type="button" data-pick="look">${tr('Compare with '+now,'与 '+now+' 对比')}</button><button type="button" data-pick="onto">${tr('Replace ','替换 ')}${now}</button></div>`;
  if(!d.open)d.showModal();
  d.querySelectorAll('[data-pick]').forEach(b=>b.onclick=async()=>{
    const pick=b.dataset.pick,state=ws;
    d.close();
    if(pick!=='look')return saveRound(e,n,pick==='copy'?{copy:true}:{onto:latest.version_id});
    try{
      const [a,c]=await Promise.all([api('/versions/'+latest.version_id+'/code'),api('/evolutions/'+e.id+'/rounds/'+n)]);
      if(state!==ws||!$('studio'))return;
      const text=x=>x.code.replace(/\r\n/g,'\n');
      peek({title:now+' → '+best,rows:lineDiff(text(a),text(c))});
    }catch(err){toast(err.message)}
  });
}
