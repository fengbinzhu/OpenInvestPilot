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
function estimateTime(seconds){
  if(!Number.isFinite(seconds)||seconds<=0)return '';
  const hours=seconds>=3600;
  const value=hours?Math.round(seconds/360)/10:Math.max(1,Math.round(seconds/60));
  const unit=hours?tr(value===1?'hour':'hours','小时'):tr(value===1?'minute':'minutes','分钟');
  return tr('About ','约 ')+value+' '+unit;
}
function roundEstimate(n,settings=false){
  const a={...ws.evolve.info?.estimate,...ws.evolve.billing},tests=n+3;
  const time=estimateTime(a.seconds_per_round?n*a.seconds_per_round:tests*a.seconds_per_test);
  const text=[tr(n===1?'1 round':n+' rounds',n+' 轮'),time].filter(Boolean);
  const warnings=[],details=[tr(`Backtests: ${tests} planned`,`预计回测 ${tests} 次`)];
  if(Number.isFinite(a.remaining_tests)){
    details.push(tr(`${a.remaining_tests} remaining`,`剩余 ${a.remaining_tests} 次`));
    if(a.remaining_tests<tests)warnings.push(tr(`Needs ${tests} backtests, ${a.remaining_tests} left`,`回测次数不足，需要 ${tests} 次，剩余 ${a.remaining_tests} 次`));
  }
  if(a.tokens_per_credit){
    const needed=n*a.tokens_per_round;
    const credits=Math.ceil(needed/a.tokens_per_credit);
    details.push(needed?tr(`About ${credits} credits`,`预计消耗 ${credits} credit`):tr('Credit estimate unavailable','暂无额度估算'));
    if(a.remaining_tokens===0||a.remaining_tokens<needed)warnings.push(tr('Insufficient AI credits','AI 额度不足'));
  }else if(a.free)details.push(tr('No platform credits charged','不扣平台额度'));
  if(!time)details.push(tr('Time estimate unavailable','暂无耗时估算'));
  const note=details.join(' · ');
  return text.join(' · ')+(settings?' · '+note:' '+tip('info',note))+
    (warnings.length?` <span class="bad">${warnings.join(' · ')}</span>`:'');
}
const roundScore=v=>v==null?'—':v<0.1?'&lt;0.1':v.toFixed(1);
const noBetter=()=>tr('No round beat the original.','没有哪一轮超过原策略');
function roundSummary(e){
  const last=e.items.at(-1),base=e.items[0],best=e.items.find(i=>i.n===e.best);
  const value=i=>`<span class="${signed(i.cumulative)}">${percentShort(i.cumulative)}</span>`;
  if(!last)return '';
  if(e.status==='succeeded'){
    if(!best?.n)return noBetter();
    return tr('Recommended: round '+best.n,'推荐第 '+best.n+' 轮')+' '+value(best)+tr(', original ','，原策略 ')+value(base);
  }
  return roundTitle(last.n)+' '+(last.error?tr('Failed','失败'):value(last));
}
function roundWarning(base,test){
  if(!base||!test||base.error||test.error)return '';
  const fields=roundFields();
  const weak=['annualized','max_drawdown','sharpe'].filter(k=>
    Number.isFinite(test[k])&&Number.isFinite(base[k])&&
    (k==='max_drawdown'?Math.abs(test[k])>Math.abs(base[k]):test[k]<base[k])
  ).map(k=>fields[k]);
  if(!weak.length)return '';
  const message=tr(`Worse than the original in the test period: ${weak.join(', ')}. It may only fit past data.`,`检验区间里不如原策略：${weak.join('、')}，可能只是贴合了过去的行情。`);
  return `<p class="roundWarning muted">${message}</p>`;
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
  if(key==='score')return roundScore(v);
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
      const cells=i.error?`<td colspan="6" class="roundFailure muted">${esc(evolveProblem(i.error).slice(0,80))}</td>`:Object.keys(fields).map(key=>metricCell(i,key)).join('');
      return `<tr class="${i.n===n?'current':''}"><th scope="row">${pick}<button class="sb" type="button" data-round="${i.n}" aria-pressed="${i.n===n}">${i.n?'#'+i.n:'0 · '+roundTitle(0)}${badge}</button></th>${cells}</tr>`;
    }).join('')}</tbody></table></div>`;
}
const roundColors=['--benchmark','--mk10','--mk20','--mk30'];
function roundPlot(series,labels,title,reference){
  const values=series.flat().filter(Number.isFinite);
  if(!values.length)return '';
  const low=Math.min(...values),high=Math.max(...values),range=high-low;
  const width=$('roundResults').clientWidth||584;
  const height=Math.max(172,Math.ceil(584*160/width));
  const x=k=>84+k/Math.max(1,labels.length-1)*488;
  const y=v=>height*(range ? .81-.73*(v-low)/range:.445);
  const row=(v,at)=>`<line x1="84" x2="576" y1="${at}" y2="${at}" stroke="var(--grid)"/><text x="74" y="${at+4}" text-anchor="end">${Number(v.toPrecision(3))}</text>`;
  const paths=series.map((points,j)=>{
    const color=`var(${reference!=null?'--blue':roundColors[j]})`;
    let d='',dots='';
    points.forEach((v,i)=>{
      if(!Number.isFinite(v))return;
      d+=(Number.isFinite(points[i-1])?'L':'M')+x(i)+' '+y(v);
      if(reference!=null||points.length===1)dots+=`<circle cx="${x(i)}" cy="${y(v)}" r="4" fill="${color}"><title>${esc(String(labels[i]))} · ${Number(v.toPrecision(6))}</title></circle>`;
    });
    return `<path fill="none" stroke="${color}" stroke-width="2" stroke-dasharray="${reference==null&&j===0?'5 4':'none'}" d="${d}"/>${dots}`;
  }).join('');
  const ticks=labels.map((name,i)=>{
    if(i&&i!==labels.length-1&&(reference==null||labels.length>21||i%Math.ceil(labels.length/10)))return '';
    return `<text x="${x(i)}" y="${height*.935}" text-anchor="${!i?'start':i===labels.length-1?'end':'middle'}">${esc(String(name))}</text>`;
  }).join('');
  return `<svg class="roundChart" viewBox="0 0 584 ${height}" role="img" aria-label="${esc(title)}">${row(high,y(high))}${range?row(low,y(low)):''}${reference==null?'':`<path stroke="var(--benchmark)" stroke-dasharray="5 4" d="M84 ${y(reference)}H576"/>`}${paths}${ticks}</svg>`;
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
  const actions=!n||item.error?'':saved?tr('Saved','已保存')+(saved.adopted?' · v'+saved.adopted:sb('open:'+saved.copied,tr('Open new strategy','打开新策略'),'s-btn')):btn('save',tr('Save as version','存为新版本'),'main')+btn('copy',tr('Save as new strategy','另存为新策略'));
  const mode=n?view.mode:'code';
  const code=`<div class="roundTabs">${(n?['base','parent','code']:['code']).map(k=>`<button class="sb" type="button" data-mode="${k}" aria-pressed="${k===mode}">${{base:tr('vs original','与原策略对比'),parent:tr('vs parent','与上一级对比'),code:tr('Full code','完整代码')}[k]}</button>`).join('')}</div><pre id="roundCode" tabindex="0"></pre>`;
  const base=e.test_result?.base||e.checks?.[0]?.result;
  const testRows=n&&base&&!base.error?[{...base,n:0}]:[];
  const automatic=evolveActive(e)&&(!n||(e.step==='checking'&&n===e.best));
  const holdout=item.error?'':`<div class="roundTest"><b>${tr('Test period','检验区间')}</b> <small class="muted">${e.test.join(' — ')}</small>
    ${test?.error||manual?.error?`<p class="bad">${esc(evolveProblem(test?.error||manual.error))}</p>`:test?roundSideBySide([...testRows,{...test,n}],true)+roundWarning(base,test):evolveActive(manual)?tr('Testing…','检验中…'):`<div class="s-acts">${tr('Untested','未检验')} ${automatic?'':btn('test',tr('Test this round','检验这一轮'))}</div>`}</div>`;
  return `<div class="roundDetail"><b>${roundTitle(n)}</b> ${n===e.best&&!item.error?`<span class="roundBadge">${tr('Recommended','推荐')}</span>`:''}
    <p class="${item.error?'muted':''}">${esc(item.error?evolveProblem(item.error):item.note||'')}</p><div class="s-acts">${actions}</div>${code}${holdout}</div>`;
}
// Keep SVG labels at the same size as other captions as the panel resizes.
const roundResize=new ResizeObserver(entries=>{
  for(const {target,contentRect} of entries){
    if(!target.isConnected){roundResize.unobserve(target);continue}
    if(!contentRect.width)continue;
    target.style.setProperty('--roundScale',584/contentRect.width);
    // A narrow panel still needs room for the four-value cursor and date axis.
    const height=Math.max(172,Math.ceil(584*160/contentRect.width));
    if(Math.abs(height-target.viewBox.baseVal.height)>2)redrawRoundChart(target);
  }
});
function redrawRoundChart(svg){
  requestAnimationFrame(()=>{
    if(svg.isConnected&&svg.clientWidth&&ws.panel==='test')paintRoundResults(true);
  });
}
function navCursor(chart,items,dates,series){
  const svg=chart.querySelector('svg');
  if(!svg||!dates.length)return;
  roundResize.observe(svg);
  const popup=document.createElement('div'),line=document.createElement('i');
  popup.className='roundPopup';popup.setAttribute('role','status');
  line.className='roundCursor';
  popup.hidden=line.hidden=true;
  chart.append(line,popup);
  svg.setAttribute('tabindex','0');
  let index=dates.length-1,timer,touch=null;
  function show(k){
    index=Math.max(0,Math.min(dates.length-1,k));
    const rect=svg.getBoundingClientRect(),bounds=chart.getBoundingClientRect();
    const x=rect.left-bounds.left+rect.width*(84+index/Math.max(1,dates.length-1)*488)/584;
    line.style.cssText=`left:${x}px;top:${rect.top-bounds.top+rect.height*.08}px;height:${rect.height*.73}px`;
    popup.innerHTML=`<b>${esc(dates[index])}</b>`+items.map((item,j)=>{
      const v=series[j][index];
      return `<div><i style="background:var(${roundColors[j]})"></i>${roundTitle(item.n)}<strong>${v==null?'—':v.toFixed(4)}</strong></div>`;
    }).join('');
    popup.hidden=line.hidden=false;
    const limit=bounds.width-popup.offsetWidth;
    popup.style.left=Math.max(0,Math.min(limit,x+12<=limit?x+12:x-12-popup.offsetWidth))+'px';
    popup.style.top=rect.top-bounds.top+2+'px';
  }
  function locate(clientX){
    const r=svg.getBoundingClientRect();
    show(Math.round(((clientX-r.left)*584/r.width-84)/488*(dates.length-1)));
  }
  function hide(){
    clearTimeout(timer);touch=null;
    popup.hidden=line.hidden=true;
  }
  svg.onpointerdown=event=>{
    if(event.pointerType!=='touch')return;
    hide();
    touch=event.pointerId;
    svg.setPointerCapture(touch);
    timer=setTimeout(()=>locate(event.clientX),240);
  };
  svg.onpointermove=event=>{
    if(event.pointerType!=='touch'||(event.pointerId===touch&&!popup.hidden))locate(event.clientX);
  };
  svg.onpointerleave=event=>{if(event.pointerType!=='touch')hide()};
  svg.onpointerup=event=>{if(event.pointerId===touch)hide()};
  svg.onpointercancel=svg.onblur=hide;
  svg.onkeydown=event=>{
    if(event.key==='Escape')hide();
    if(event.key==='ArrowLeft'||event.key==='ArrowRight'){
      event.preventDefault();show(index+(event.key==='ArrowLeft'?-1:1));
    }
  };
}

function foldedDiff(rows){
  const show=rows=>rows.map(r=>`<span class="${r.t==='+'?'s-plus':r.t==='-'?'s-minus':''}">${r.t} ${esc(r.s)}</span>`).join('\n');
  const blocks=[];
  let start=0;
  while(start<rows.length){
    if(rows[start].t!==' '){blocks.push(show([rows[start++]]));continue}
    let end=start;
    while(end<rows.length&&rows[end].t===' ')end++;
    const first=start+(start?3:0),last=end-(end<rows.length?3:0);
    if(first<last){
      if(start<first)blocks.push(show(rows.slice(start,first)));
      const n=last-first;
      blocks.push(`<details><summary>${tr(`${n} unchanged lines`,`${n} 行未改动`)}</summary>${show(rows.slice(first,last))}</details>`);
      if(last<end)blocks.push(show(rows.slice(last,end)));
    }else blocks.push(show(rows.slice(start,end)));
    start=end;
  }
  return blocks.join('\n');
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
      if(previous)codeBox.innerHTML=foldedDiff(lineDiff(lines(previous),lines(current)));
      else codeBox.textContent=current.code;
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
    navCursor(chart,items,dates,series);
  };
  await Promise.all([source(),curves().catch(err=>chart.textContent=err.message)]);
}
function paintRoundResults(force=false){
  const box=$('roundResults'),e=ws.evolutions.get(ws.evolve.current);
  if(!box)return;
  const active=e?.strategy===ws.v?.id&&e?.items?.length&&ws.panel==='test';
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
    ${e.status==='succeeded'&&!e.best?`<p class="muted">${noBetter()}</p>`:''}
    ${roundGrid(e,view,n)}${roundTrend(e,view)}
    <h4>${tr('Net value','净值')}</h4><div id="roundNav"></div>
    ${view.picks.length?roundSideBySide(items):''}${roundDetail(e,item,view)}`;
  const trend=box.querySelector(':scope > svg.roundChart');
  if(trend)roundResize.observe(trend);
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
    if(how.copy){
      if(!ws.list.some(s=>s.id===next.id))ws.list.unshift(next);
      $('studio').querySelector('.s-rail>div').innerHTML=studioLibrary();
      paintStudio();paintRoundResults();
      return;
    }
    ws.requestedRound={strategy:next.id,id:e.id};
    showPilot(next.id,true);
  }catch(err){
    if(err.data?.latest&&state===ws&&$('studio'))evolveConflict(e,err.data.latest,n);
    else toast(evolveProblem(err.message));
  }finally{e.adopting=false}
}
