// Per-job view state stays outside the polling payload. No code or chart is
// requested until the results panel is opened.
'use strict';
const roundTitle=n=>n?tr('Round '+n,'第 '+n+' 轮'):tr('Original','原策略');
const roundUrl=(e,n)=>'/evolutions/'+e.id+'/rounds/'+n;
const needsRoundPoll=e=>evolveActive(e)||Object.values(e?.checks||{}).some(evolveActive);
const roundFields=()=>({
  cumulative:tr('Return','累计收益'),annualized:tr('Annualized','年化'),
  max_drawdown:tr('Max drawdown','最大回撤'),sharpe:tr('Sharpe','夏普'),
  trades:tr('Trades','成交次数'),score:tr('Score','得分')
});
function roundEstimate(n){
  const a=ws.evolve.info?.estimate||{},tests=n+3;
  const seconds=a.seconds_per_round?n*a.seconds_per_round:tests*a.seconds_per_test;
  const text=[tr(n===1?'1 round':n+' rounds',n+' 轮'),tr('Up to '+tests+' tests before repairs','修复前最多 '+tests+' 次回测')];
  if(a.remaining_tests<tests)text.push(tr('Only '+a.remaining_tests+' left','仅剩 '+a.remaining_tests+' 次'));
  if(seconds)text.push((a.seconds_per_round?'':tr('Backtests ','回测'))+'≈ '+Math.ceil(seconds)+' s');
  if(a.tokens_per_credit&&a.tokens_per_round)text.push('≈ '+Math.ceil(n*a.tokens_per_round/a.tokens_per_credit)+' credit');
  else if(!seconds||a.tokens_per_credit)text.push(tr('Estimate unavailable','暂无估算'));
  return text.join(' · ');
}
function openRounds(id){
  ws.evolve.current=id;
  studioActions.panel('test');
  $('roundResults')?.scrollIntoView({block:'start'});
}
function roundMetric(item,key){
  const v=item[key];
  if(v==null)return '—';
  if(key==='trades')return v.toLocaleString();
  if(key==='score')return v.toLocaleString('en',{maximumSignificantDigits:5});
  if(key==='sharpe')return v.toFixed(2);
  return percentShort(v);
}
function metricCell(item,key){
  const cls=key==='score'?'muted':['cumulative','annualized'].includes(key)?signed(item[key]):'';
  return `<td class="${cls}">${roundMetric(item,key)}</td>`;
}
function roundGrid(e,view,n){
  const fields=roundFields();
  return `<div class="roundTable" tabindex="0"><table class="s-num">
    <thead><tr><th>${tr('Round','轮次')} ${tip('info',tr('Compare up to three rounds with the original.','最多勾选三轮，与原策略叠加对比。'))}</th>${Object.values(fields).map(k=>`<th>${k}</th>`).join('')}</tr></thead>
    <tbody>${e.items.map(i=>{
      const checked=view.picks.includes(i.n);
      const pick=i.n&&!i.error?`<input type="checkbox" data-pick-round="${i.n}" aria-label="${tr('Compare ','对比')+roundTitle(i.n)}" ${checked?'checked':view.picks.length>=3?'disabled':''}>`:'';
      const badge=i.n===e.best&&!i.error?`<span class="roundBadge" title="${tr('Recommended','推荐')}" aria-label="${tr('Recommended','推荐')}">★</span>`:'';
      const cells=i.error?`<td colspan="6" class="bad">${esc(evolveProblem(i.error).slice(0,80))}</td>`:Object.keys(fields).map(key=>metricCell(i,key)).join('');
      return `<tr class="${i.n===n?'current':''}"><th scope="row">${pick}<button class="sb" type="button" data-round="${i.n}" aria-pressed="${i.n===n}">${i.n?'#'+i.n:'0 · '+roundTitle(0)}${badge}</button></th>${cells}</tr>`;
    }).join('')}</tbody></table></div>`;
}
const roundColors=['--benchmark','--blue','--ink','--muted'];
function roundPlot(series,labels,title,reference){
  const values=series.flat().filter(Number.isFinite);
  if(!values.length)return '';
  const low=Math.min(...values),high=Math.max(...values),range=high-low;
  const x=k=>84+k/Math.max(1,labels.length-1)*488,y=v=>range?139-125*(v-low)/range:76;
  const row=(v,at)=>`<line x1="84" x2="576" y1="${at}" y2="${at}" stroke="var(--grid)"/><text x="74" y="${at+4}" text-anchor="end">${Number(v.toPrecision(3))}</text>`;
  const paths=series.map((points,j)=>{
    const color=`var(${roundColors[reference!=null?1:j]})`;
    let d='',dots='';
    points.forEach((v,i)=>{
      if(!Number.isFinite(v))return;
      d+=(Number.isFinite(points[i-1])?'L':'M')+x(i)+' '+y(v);
      if(reference!=null||points.length===1)dots+=`<circle cx="${x(i)}" cy="${y(v)}" r="4" fill="${color}"><title>${esc(String(labels[i]))} · ${Number(v.toPrecision(6))}</title></circle>`;
    });
    return `<path fill="none" stroke="${color}" stroke-width="2" stroke-dasharray="${reference==null&&j===0?'5 4':j===3?'2 3':'none'}" d="${d}"/>${dots}`;
  }).join('');
  const ticks=labels.map((name,i)=>{
    if(i&&i!==labels.length-1&&(labels.length>21||i%Math.ceil(labels.length/10)))return '';
    return `<text x="${x(i)}" y="161" text-anchor="${!i?'start':i===labels.length-1?'end':'middle'}">${esc(String(name))}</text>`;
  }).join('');
  return `<svg class="roundChart" viewBox="0 0 584 172" role="img" aria-label="${esc(title)}">${row(high,y(high))}${range?row(low,y(low)):''}${reference==null?'':`<path stroke="var(--benchmark)" stroke-dasharray="5 4" d="M84 ${y(reference)}H576"/>`}${paths}${ticks}</svg>`;
}
function roundTrend(e,view){
  const keys=['cumulative','max_drawdown','sharpe','score'],fields=roundFields(),key=view.metric;
  const multiplier=keys.indexOf(key)<2?100:1;
  const values=e.items.map(i=>i.error||i[key]==null?null:i[key]*multiplier);
  return `<div class="roundTabs">${keys.map(k=>`<button type="button" class="sb" data-metric="${k}" aria-pressed="${k===key}">${fields[k]}${['cumulative','max_drawdown'].includes(k)?' %':''}</button>`).join('')}</div>${roundPlot([values],e.items.map(i=>i.n),fields[key],values[0])}`;
}
function roundSideBySide(items,holdout=false){
  const fields=roundFields();
  if(holdout)delete fields.score;
  return `<div class="roundTable"><table class="s-num"><thead><tr><th></th>${items.map(i=>`<th>${roundTitle(i.n)}</th>`).join('')}</tr></thead>
   <tbody>${Object.entries(fields).map(([k,label])=>`<tr><th scope="row">${label}</th>${items.map(i=>metricCell(i,k)).join('')}</tr>`).join('')}</tbody></table></div>`;
}
function roundDetail(e,item,view){
  const n=item.n;
  const saved=e.saved?.[n],manual=e.checks?.[n];
  const test=e.test_result?.[n===0?'base':n===e.best?'best':'']||manual?.result;
  const btn=(key,label,cls='')=>`<button type="button" class="sb s-btn ${cls}" data-choice="${key}">${label}</button>`;
  const actions=!n||item.error?'':saved?tr('Saved','已保存')+(saved.adopted?' · v'+saved.adopted:''):btn('save',tr('Save as version','存为新版本'),'main')+btn('copy',tr('Save as new strategy','另存为新策略'));
  const mode=n?view.mode:'code';
  const code=`<div class="roundTabs">${(n?['base','parent','code']:['code']).map(k=>`<button class="sb" type="button" data-mode="${k}" aria-pressed="${k===mode}">${{base:tr('vs original','与原策略对比'),parent:tr('vs parent','与上一级对比'),code:tr('Full code','完整代码')}[k]}</button>`).join('')}</div><pre id="roundCode" tabindex="0"></pre>`;
  const base=e.test_result?.base||e.checks?.[0]?.result;
  const testRows=n&&base&&!base.error?[{...base,n:0}]:[];
  const holdout=item.error?'':`<div class="roundTest"><b>${tr('Test period','检验区间')}</b> <small class="muted">${e.test.join(' — ')}</small>
    ${test?.error||manual?.error?`<p class="bad">${esc(evolveProblem(test?.error||manual.error))}</p>`:test?roundSideBySide([...testRows,{...test,n}],true):evolveActive(manual)?tr('Testing…','检验中…'):`<div class="s-acts">${tr('Untested','未检验')} ${evolveActive(e)?'':btn('test',tr('Test this round','检验这一轮'))}</div>`}</div>`;
  return `<div class="roundDetail"><b>${roundTitle(n)}</b> ${n===e.best&&!item.error?`<span class="roundBadge">${tr('Recommended','推荐')}</span>`:''}
    <p>${esc(item.error?evolveProblem(item.error):item.note||'')}</p><div class="s-acts">${actions}</div>${code}${holdout}</div>`;
}
async function loadRoundFiles(box,e,item,view,items){
  const codeBox=$('roundCode'),chart=$('roundNav');
  // Reuse the current panel only, never share responses across accounts or visits.
  if(box.job!==e.id){box.job=e.id;box.files=new Map()}
  const cache=box.files;
  const request=(n,curve)=>{
    const url=roundUrl(e,n)+(curve?'/curve':'');
    if(!cache.has(url))cache.set(url,api(url).catch(err=>{cache.delete(url);throw err}));
    return cache.get(url);
  };
  const mode=item.n?view.mode:'code',ref=mode==='parent'?item.parent||0:0;
  const source=async()=>{
    codeBox.setAttribute('aria-busy','true');
    try{
      const [current,previous]=await Promise.all([request(item.n),mode==='code'?null:request(ref)]);
      if(!codeBox.isConnected)return;
      const lines=t=>t.code.replace(/\r\n/g,'\n');
      codeBox.innerHTML=previous?lineDiff(lines(previous),lines(current)).map(r=>`<span class="${r.t==='+'?'s-plus':r.t==='-'?'s-minus':''}">${r.t} ${esc(r.s)}</span>`).join('\n'):esc(current.code);
    }catch(err){codeBox.textContent=err.status===404?tr('No code saved','未保存代码'):err.message}
    finally{codeBox.removeAttribute('aria-busy')}
  };
  const curves=async()=>{
    const points=await Promise.all(items.map(i=>request(i.n,true).then(r=>r.curve)));
    if(!chart.isConnected)return;
    const dates=[...new Set(points.flatMap(p=>p?.map(x=>x[0])||[]))].sort();
    const series=points.map(p=>{
      const values=new Map(p||[]);
      return dates.map(d=>values.get(d)??null);
    });
    const legend=items.map((i,j)=>`<span><i style="background:var(${roundColors[j]})"></i>${roundTitle(i.n)}${points[j]?.length?'':tr(' · No curve saved',' · 未保存曲线')}</span>`).join('');
    chart.innerHTML=`<div class="roundLegend">${legend}</div>${roundPlot(series,dates,tr('Net value','净值'),null)}`;
  };
  await Promise.all([source(),curves().catch(err=>chart.textContent=err.message)]);
}
function paintRoundResults(force=false){
  const box=$('roundResults'),e=ws.evolutions.get(ws.evolve.current);
  if(!box)return;
  const active=e?.strategy===ws.v?.id&&e?.items?.length&&ws.panel==='test';
  $('studio').classList.toggle('hasRounds',!!active);
  if(!active){box.hidden=true;return}
  if(!devMode())$('studio').querySelector('.s-phead>b').textContent=tr('Results','结果');
  const view=e.view??={metric:'cumulative',mode:'base',picks:[]};
  const n=view.selected??e.best??0,item=e.items.find(i=>i.n===n)||e.items[0];
  const signature=JSON.stringify([e.id,e.items.length,e.status,e.best,e.test_result,e.checks,e.saved,view,currentLang]);
  if(!force&&box.signature===signature&&!box.hidden)return;
  box.signature=signature;box.hidden=false;
  const previous=box.querySelector('.roundTable'),left=previous?.scrollLeft||0,top=previous?.scrollTop||0;
  const ids=view.picks.length?view.picks:n&&!item.error?[n]:[];
  const items=[e.items[0],...ids.map(k=>e.items.find(i=>i.n===k))].filter(i=>i&&!i.error);
  box.innerHTML=`<h3>${tr('Evolution comparison','进化对比')} ${tip('info',tr('Only the evolution period is scored. Dashed line: original.','只比较进化区间，虚线为原策略。'))}</h3>
    <small class="muted">${tr('Evolution period','进化区间')} · ${e.train.join(' — ')}</small>
    ${roundGrid(e,view,n)}${roundTrend(e,view)}
    <h4>${tr('Net value','净值')}</h4><div id="roundNav"></div>
    ${view.picks.length?roundSideBySide(items):''}${roundDetail(e,item,view)}`;
  const table=box.querySelector('.roundTable');
  table.scrollLeft=left;table.scrollTop=top;
  box.onchange=event=>{
    const input=event.target.closest('[data-pick-round]');
    if(!input)return;
    const k=+input.dataset.pickRound;
    view.picks=input.checked?[...view.picks,k].slice(0,3):view.picks.filter(x=>x!==k);
    paintRoundResults();
    box.querySelector(`[data-pick-round="${k}"]`)?.focus({preventScroll:true});
  };
  box.onclick=event=>{
    const b=event.target.closest('button');
    if(!b)return;
    const a=b.dataset;
    if(a.round!=null){view.selected=+a.round;view.mode='base';view.picks=[]}
    else if(a.metric)view.metric=a.metric;
    else if(a.mode)view.mode=a.mode;
    else if(a.choice==='test')return checkRound(e,n);
    else if(a.choice)return saveRound(e,n,{copy:a.choice==='copy'});
    else return;
    paintRoundResults();
    const key=['round','metric','mode'].find(k=>a[k]!=null);
    box.querySelector(`[data-${key}="${a[key]}"]`)?.focus({preventScroll:true});
  };
  loadRoundFiles(box,e,item,view,items);
}
async function checkRound(e,n){
  if(e.requesting)return;
  e.requesting=true;
  try{
    const result=await api(roundUrl(e,n)+'/check',null);
    if(ws.evolutions.get(e.id)!==e)return;
    e.checks={...e.checks,[n]:result};
    paintRoundResults();watchEvolution(e.id);
  }catch(err){toast(evolveProblem(err.message))}
  finally{e.requesting=false}
}
async function saveRound(e,n,how){
  if(dirty())return toast(tr('Save or discard your unsaved changes first.','请先保存或放弃当前未保存的改动。'));
  if(e.adopting)return;
  e.adopting=true;
  const state=ws,item=e.items.find(i=>i.n===n);
  try{
    const note=(tr('Evolved · ','自进化 · ')+roundTitle(n)+' '+(item.note||'')).slice(0,500);
    const next=await api('/evolutions/'+e.id+'/adopt',{...how,round:n,note});
    e.saved={...e.saved,[n]:how.copy?{copied:next.id}:{adopted:next.revision}};
    if(state!==ws||ws.v?.id!==e.strategy)return;
    toast(tr('Saved','已保存'));
    if(how.copy){paintRoundResults();return}
    ws.requestedRound={strategy:next.id,id:e.id};
    showPilot(next.id,true);
  }catch(err){
    if(err.data?.latest&&state===ws&&$('studio'))evolveConflict(e,err.data.latest,n);
    else toast(evolveProblem(err.message));
  }finally{e.adopting=false}
}
