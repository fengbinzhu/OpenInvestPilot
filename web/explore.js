// Strategy lists, search and small curves.
'use strict';
// Retain all sortable metrics, with a narrower default directory on small screens.
function toggleColumns(button){
 const expanded=button.getAttribute('aria-pressed')!=='true';
 button.setAttribute('aria-pressed',String(expanded));
 button.classList.toggle('on',expanded);
 $('pilotHead').closest('table').classList.toggle('expanded',expanded)
}
const pilotTabs=['papers','follows','library','runs','posts'];
function setPilotSection(next){
 for(const key of pilotTabs){
   const selected=next===key;
   $('area-'+key).hidden=!selected;
   const b=$('tab-'+key);
   b.classList.toggle('on',selected);
   b.setAttribute('aria-pressed',String(selected));
   if(selected)b.parentNode.scrollLeft=b.offsetLeft-b.parentNode.offsetLeft-(b.parentNode.clientWidth-b.offsetWidth)/2;
 }
 // The address names the section, so a reload or a link opens it again.
 history.replaceState(null,'','#My-Pilot'+(next==='papers'?'':'/'+next));
 if(next==='runs'&&!$('runRows').children.length)loadRuns(runsView.q);
 if(next==='posts'&&!$('mineList').children.length)loadMine();
}
function portfolioNav(followed){
 const names={papers:tr('My account','我的账户'),follows:tr('Following','我的关注')+' · '+followed.length,library:tr('My strategies','我的策略'),runs:tr('Backtests','回测历史'),posts:tr('My posts','我的帖子')};
 return `<div class="titleRow"><h2>My Pilot</h2>
   </div><div class="marketTabs">${Object.entries(names).map(([k,t])=>`<button id="tab-${k}" onclick="setPilotSection('${k}')" class="${k==='papers'?'on':''}" aria-pressed="${k==='papers'}">${ic({papers:'pulse',follows:'star',library:'layers',runs:'clock',posts:'chat'}[k])}${t}</button>`).join('')}</div>`
}
function emptyPortfolio(msg){
 return `<div class="panel emptyPortfolio">${ic('chart')}<p>${msg}</p><button onclick="browseMarket()" class="dark">${tr('Explore strategies','探索策略')}${ic('arrow')}</button></div>`
}
function browseMarket(){
 go('Explore');
}
const glyph=v=>hash(v.id)%colors.length;
function cardCategory(v){
 const labels={'Timing':tr('Market timing','择时'),'Rotation':tr('Rotation','轮动'),'择时':tr('Market timing','择时'),'轮动':tr('Rotation','轮动'),'资产配置':tr('Asset allocation','资产配置'),'多因子选股':tr('Multi-factor stock selection','多因子选股')};
 const tag=v.tags?.find(t=>Object.hasOwn(labels,t));
 return esc(v.category||labels[tag]||tagLabel(v.tags?.[0])||marketLabel(v.market));
}
function identity(v){
 return tile(glyph(v))+'<div class="identity"><h3 class="strategyName">'+esc(v.name)+'</h3><small>'+sourceName(v)+' · '+cardCategory(v)+'</small></div>';
}
const pendingFollows=new Map();
function revealFollows(){
 for(const slot of document.querySelectorAll('[data-pending-follow]')){
  const v=pendingFollows.get(slot.dataset.pendingFollow);
  if(v)slot.outerHTML=followStar(v);
 }
 pendingFollows.clear();
}
function followStar(v){
 if(identityPending){
  pendingFollows.set(v.id,v);
  return `<span class="pendingStar" aria-hidden="true" data-pending-follow="${esc(v.id)}"></span>`;
 }
 const following=!!account&&v.following;
 const label=following?tr('Unfollow','取消关注'):tr('Follow','关注');
 return `<button aria-pressed="${!!following}" aria-label="${label}" title="${label}" class="ib star ${following?'chosen':''}"
   onclick="event.stopPropagation();backendAction(()=>followPilot('${v.id}',${!following}))">${ic('star')}</button>`;
}
function signed(n){return n>0?'pos':n<0?'neg':''}
const returnColor=value=>'--'+(signed(value)||'muted');
function tinyCurve(values,change,mark=null){
 if(!values?.length)return '—';
 return spark(values,`var(${returnColor(change)})`,true,mark);
}
function homeSelection(visible){
 const selected=visible.filter(v=>v.official&&v.featured_rank!=null);
 if(selected.length||visible.some(v=>v.official&&v.category))return selected.sort((a,b)=>a.featured_rank-b.featured_rank);
 // Demo installations have no catalogue. Their published examples stay accessible.
 return visible.filter(v=>v.synthetic).sort((a,b)=>Number(!!b.shared)-Number(!!a.shared)||a.id.localeCompare(b.id)).slice(0,6);
}
async function featured(serial){
 const box=$('homeStrategies'),listReady=loadingState(box);
 const heroReady=loadingState($('heroPreview'),'compact','<div class="loadRow"><i></i><b></b></div>');
 const finish=()=>Promise.all([heroReady(),listReady()]);
 homeItems=[];
 const ready=()=>{
  scene?.show(0);
  paintDemo([...homeItems].sort((a,b)=>(b.m.sharpe??-9)-(a.m.sharpe??-9))[0]);
 };
 try{
  const visible=(await api('/strategies').finally(finish)).filter(v=>isPublic(v)&&!v.hidden);
  if(serial!==viewSerial)return;
  const items=homeSelection(visible);
  box.innerHTML=items.map((v,i)=>featureCard({v,m:v.shared?.metrics?.full},'<span id="mini'+i+'"></span>')).join('')||'<p>'+tr('No public strategies yet.','暂无公开策略。')+'</p>';
  homeItems=items.flatMap((v,i)=>{
   const result=v.shared;
   $('mini'+i).innerHTML=miniature(result);
   return result?.curve?.length?[{v,result,m:result.metrics.full,synthetic:result.snapshot.synthetic,points:smoothCurve(result)}]:[];
  });
  if(homeItems.length)ready();
 }catch(e){if(serial===viewSerial)box.textContent=e.message}
}
async function quickSearch(){
 const d=$('searchDialog');
 d.innerHTML=`<div class="spread mb"><h3>${tr('Search strategies','搜索策略')}</h3><button class="ib" onclick="this.closest('dialog').close()" aria-label="Close · 关闭">${ic('close')}</button></div>
 <label class="field">${ic('search')}<input id="quickInput" placeholder="${tr('Name, ticker or tag','名称、代码或标签')}"></label><div class="pickList"></div>`;
 const input=$('quickInput'),list=d.querySelector('.pickList');
 d.showModal();input.focus();
 try{
  const catalog=await api('/strategies');
  if(identityPending)await identityReady;
  if(!input.isConnected)return;
  function populate(){
   list.replaceChildren();
   for(const v of catalog.filter(s=>!s.hidden&&[s.name,s.universe,s.benchmark,...(s.searchNames||[]),...(s.pool||[]),...(s.tags||[])].join(' ').toLowerCase().includes(input.value.trim().toLowerCase())).slice(0,30)){
    const b=document.createElement('button');b.className='pickResult';
    b.innerHTML=tile(glyph(v))+'<span class="strategyName">'+esc(v.name)+'</span><small>'+sourceName(v)+'</small>';
    b.onclick=()=>{d.close();showPilot(v.id)};
    list.append(b);
   }
   if(!list.children.length)list.textContent=tr('No matches','没有匹配的策略');
  }
  input.oninput=populate;input.onkeydown=e=>{if(e.key==='Enter'&&!e.isComposing)list.querySelector('button')?.click()};populate()
 }catch(e){list.textContent=e.message}
}
document.addEventListener('keydown',e=>{
 if((e.metaKey||e.ctrlKey)&&e.key.toLowerCase()==='k'&&!find('dialog[open]')){e.preventDefault();quickSearch()}
});
const performanceFields=()=>({
  cumulative:tr('Return','累计收益'),annualized:tr('Annualized','年化收益'),excess:tr('Excess','超额收益'),
  max_drawdown:tr('Max drawdown','最大回撤'),sharpe:tr('Sharpe','夏普比率'),volatility:tr('Volatility','波动率'),
  calmar:'Calmar',return_1m:'1M',return_3m:'3M',return_1y:'1Y',alpha:'Alpha',beta:'Beta',r_squared:'R²'
});
const metricHints={
  cumulative:['Total gain or loss over the period.','整个区间的总涨跌幅。'],
  annualized:['The return expressed as a yearly rate to compare different periods.','把总收益折算成平均每年的收益，方便比较长短不同的区间。'],
  benchmark_return:['The return of {name} over the same period.','同一区间内{name} 的涨跌幅。'],
  excess:['Strategy return minus benchmark return.','比基准多赚或少赚的部分。'],
  max_drawdown:['The biggest fall from a peak to a later low.','从历史高点到之后低点的最大跌幅。'],
  sharpe:['Return per unit of volatility. Higher is usually better.','每承担一份波动换来的回报，通常越高越好。'],
  volatility:['How much returns fluctuate. Higher means less stable.','收益上下起伏的程度，越高越不平稳。'],
  calmar:['Annualized return divided by maximum drawdown. Higher is usually better.','年化收益与最大回撤之比，通常越高越好。'],
  alpha:['Estimated return after accounting for market moves.','扣除大盘涨跌影响后，策略自身的收益估计。'],
  beta:['Sensitivity to the market. 1 moves in line with it; above 1 means larger swings.','对大盘的敏感度。1 表示大致同步，大于 1 表示波动更大。'],
  r_squared:['How much of the variation in returns the market explains.','收益变化中有多少能用大盘解释。'],
  annual_turnover:['How frequently holdings change each year. More trading usually costs more.','一年内买卖的频繁程度，越高交易成本通常越高。'],
  cost_initial:['Fees and slippage as a share of starting capital.','手续费和滑点合计占初始资金的比例。'],
  cost_average:['Fees and slippage as a share of average account value.','手续费和滑点合计占平均账户市值的比例。'],
  total_cost:['Fees plus slippage.','手续费和滑点的合计金额。'],
  total_fees:['Total commissions and taxes paid on trades.','交易支付的佣金和印花税等费用。'],
  total_slippage:['Estimated cost of filling at a worse price. 1 bp is 0.01%.','成交价偏离预期价格产生的估算成本。1 bp 等于 0.01%。'],
  nav:['Ending value divided by starting capital.','期末价值与初始资金的比值。'],
  trades:['Number of executed trades.','实际成交的交易笔数。'],
  annual_trades:['Average number of trades per year.','按每年平均折算的成交笔数。'],
  oos:['Performance after the cutoff date, using more recent data.','分界日之后的表现，用来观察策略在较新数据上的结果。']
};
function metricHint(key,value,benchmark){
  if(key==='full_cumulative')key='cumulative';
  if(key.startsWith('return_')){
    const months={return_1m:1,return_3m:3,return_1y:12}[key];
    return tr(`Total return over the last ${months} month${months===1?'':'s'}.`,`最近 ${months} 个月的总涨跌幅。`);
  }
  if(!metricHints[key])return '';
  let text=tr(...metricHints[key]);
  if(key==='benchmark_return')text=text.replace('{name}',()=>benchmark);
  if(key==='max_drawdown'){
    const values=Array.isArray(value)?value:[value];
    const falls=values.map(number=>{
      if(!Number.isFinite(number))return '—';
      const loss=Math.abs(number)*100000;
      return tr(whole(loss),loss>=1000?+(loss/10000).toFixed(1)+' 万':whole(loss));
    });
    if(values.some(Number.isFinite))text+='\n'+tr(`For every 100,000 at the peak, the biggest drop was about ${falls.join(' / ')}.`,`高点时每 10 万，最多回落约 ${falls.join(' / ')}。`);
  }
  return text;
}
function metricLabel(key,label,value,benchmark){
  const text=metricHint(key,value,benchmark);
  return text?`<span class="tip metricHint" tabindex="0" role="note" aria-label="${esc(label+' · '+text)}" data-tip="${esc(text)}">${esc(label)}</span>`:esc(label);
}
function metricText(key,value){
  if(value==null)return '—';
  return ['beta','sharpe','calmar','r_squared'].includes(key)?value.toFixed(3):percent(value);
}
const scopeNames=()=>({time_series:tr('Time series','时序'),cross_sectional:tr('Cross-sectional','截面')});
const cadenceNames=()=>({'1d':tr('Daily','每日'),'3d':tr('3-day','3 日'),'5d':tr('5-day','5 日'),'weekly:last':tr('Weekly','每周'),'monthly:last':tr('Monthly','每月')});
const cadenceKey=v=>v.rebalance_frequency==='daily'?'1d':v.rebalance_frequency;
function scopeTag(v){
 const value=scopeNames()[v.signal_type];
 const help=v.signal_type==='time_series'
    ?tr('Use a single asset’s own trend to decide whether to buy or stay in cash.','看单一标的自身走势，决定买入或空仓')
    :tr('Compare several assets at the same time and select the stronger ones.','同时比较多只标的，选出相对更好的');
 return value?`<span class="scopeLabel" tabindex="0" role="note" aria-description="${esc(help)}" data-tip="${esc(help)}">${value}</span>`:'—';
}
function cadenceHint(v){
 if(!v.official)return '';
 if(v.id==='single_broad_timing_510500')return tr('Checks each trading day and trades at the next open only when needed.','每个交易日检查一次，需要买卖时在次日开盘调仓');
 const key=cadenceKey(v);
 if(key==='1d')return tr('Rebalances at the open of every trading day.','每个交易日开盘时调仓');
 if(key==='3d'||key==='5d'){
   const parts=key[0];
   return tr(`Splits the capital into ${parts} equal parts and rebalances one per trading day over a ${parts}-day cycle.`,`资金分成${parts}份，每天调一份，${parts}日调仓`);
 }
 if(key==='weekly:last')return tr('Calculates after the close on the last trading day of each week and rebalances at the next open.','每周最后一个交易日收盘后计算，次日开盘调仓');
 if(key==='monthly:last')return tr('Calculates after the close on the last trading day of each month and rebalances at the next open.','每月最后一个交易日收盘后计算，次日开盘调仓');
 return '';
}
function cadenceTag(v){
 const key=cadenceKey(v),label=cadenceNames()[key]||{'quarterly:last':tr('Quarter-end','季末'),hs300:tr('CSI 300 review dates','沪深 300 调仓日')}[key]||key;
 const hint=cadenceHint(v);
 const attr=hint?` tabindex="0" role="note" aria-description="${esc(hint)}" data-tip="${esc(hint)}"`:'';
 return label?`<span class="cadenceLabel"${attr}>${esc(label)}</span>`:'—';
}
function strategyBadges(v){
 return `<div class="strategyBadges">${scopeTag(v)}${cadenceTag(v)}</div>`;
}
let pilotSort='sharpe',pilotDirection=-1;
const columns=['cumulative','annualized','excess','max_drawdown','sharpe','calmar','annual_turnover','cost_initial','return_1m','return_3m'];
const isPublic=v=>v.official||v.community;
const sourceName=v=>v.official?tr('Official','官方'):v.community?tr('Community','社区'):tr('Private','私有');
const placeholderTag=()=>`<b class="warning">${tr('Built-in template','内置模板')}</b>`;
const costTag=m=>m?.cost_initial>feed.cost_threshold?tip('alert',tr('High cost: ','高成本：成本占初始资金 ')+percentPlain(m.cost_initial)+tr(' of starting cash',''),'warn'):'';
const frozenTag=p=>p.frozen?`<p class="warning">${tr('Strategy withdrawn by its author','策略已被作者撤回')}</p>`:'';
// The API already samples the visible interval, including the last pre-cutoff close.
function miniature(result,change=result?.metrics?.full?.cumulative){
 const curve=result?.curve;
 if(!curve?.length)return '—';
 const cutoff=result.metrics?.oos_start,at=cutoff?curve.findIndex(p=>p.date>cutoff):-1;
 return tinyCurve(curve.map(p=>p.nav),change,at>0?(at-.5)/(curve.length-1):null);
}
// Keep independent search and filter state across route and language changes.
const browse={};
const browsing=()=>browse[page]??={q:''};
const filterKeys=['market','signalType','frequency','source'];
function pilotFilters(){
 const state=browsing();
 const select=(key,label,values)=>`<select id="${key}Filter" aria-label="${label}" onchange="filterPilots()">
   <option value="">${label}</option>${Object.entries(values).map(([k,n])=>`<option value="${k}" ${k===state[key]?'selected':''}>${n}</option>`).join('')}</select>`;
 return `<button type="button" id="filterToggle" aria-controls="pilotFilters" aria-expanded="false" onclick="togglePilotFilters()">${ic('sliders')}${tr('Filters','筛选')}<span id="filterCount"></span></button>
 <div id="pilotFilters">
  ${select('market',tr('Market','市场'),{AShare:marketLabel('AShare'),AShareETF:marketLabel('AShareETF')})}
  ${select('signalType',tr('Type','类型'),scopeNames())}
  ${select('frequency',tr('Rebalance','调仓'),cadenceNames())}
  ${select('source',tr('Source','来源'),{official:tr('Official','官方'),community:tr('Community','社区')})}
  <div class="mobileSort"><button type="button" onclick="sortPilots('signal_type')">${tr('Type','类型')}</button><button type="button" onclick="sortPilots('rebalance_frequency')">${tr('Rebalance','调仓')}</button></div>
 </div>
 <button id="clearPilotFilters" type="button" onclick="clearPilotFilters()" hidden>${tr('Clear','清除')}</button>`;
}
function togglePilotFilters(){
 const button=$('filterToggle');
 button.setAttribute('aria-expanded',String(button.getAttribute('aria-expanded')!=='true'));
}
function clearPilotFilters(){
 $('pilotSearch').value='';
 for(const key of filterKeys)$(key+'Filter').value='';
 filterPilots();$('pilotSearch').focus();
}
async function explorePage(serial){
  const app=$('app');
  // Search and filters stay mounted when either response arrives. Reserve
  // one line for the data date, without displaying a guessed publication.
  pilotCatalog=[];
  app.innerHTML='<div id="exploreStamp" class="asof" aria-hidden="true">&nbsp;</div>'+pilotList();
  const slot=$('pilotWait'),finish=loadingState(app,'rows','',slot);
  filterPilots();
  try{
    const [status,list]=await Promise.all([api('/daily'),api('/strategies')]).finally(finish);
    if(serial!==viewSerial)return;
    if(feed?.admin&&!status.admin)dropPrivateCode();
    feed=status;pilotCatalog=list;
    $('exploreStamp').outerHTML=asOf();
    slot.remove();filterPilots();
  }catch(e){showError(e,serial)}
}
function pilotList(){
 const {q}=browsing();
 const mine=page==='My Pilot',exploring=page==='Explore';
 const title=mine?tr('My strategies','我的策略'):tr('Explore strategies','策略广场');
 return `<section id="area-library" class="live" ${mine?'hidden':''}>
    <div class="titleRow"><h2>${title}</h2></div>
    <div class="bar dirTools ${exploring?'exploreTools':''}">
      <label class="field">${ic('search')}<input id="pilotSearch" value="${esc(q)}" placeholder="${tr('Name, ticker or tag','名称、代码或标签')}" oninput="filterPilots()"></label>
      ${exploring?pilotFilters():''}
      <div class="row">
      <button class="ib" onclick="toggleColumns(this)" aria-pressed="false" title="${tr('Show or hide all metrics','显示或收起全部指标')}">${ic('sliders')}</button>
      ${tip('info',tr('Sorted by out-of-sample results where available, otherwise by full-period results.','有样本外数据时按样本外排序，暂无时按全区间排序。'))}</div></div>
    ${exploring?'<div id="pilotWait"></div>':''}
    <div class="scroll"><table class="directory"><thead id="pilotHead"></thead><tbody id="pilotRows"></tbody></table></div></section>`;
}
function sortPilots(key){
  pilotDirection=key===pilotSort?-pilotDirection:['name','signal_type','rebalance_frequency'].includes(key)?1:-1;
  pilotSort=key; filterPilots();
}
function filterPilots(){
  const state=browsing();
  state.q=$('pilotSearch').value;
  const q=state.q.trim().toLowerCase(),fields=performanceFields();
  if(page==='Explore'){
    for(const key of filterKeys)state[key]=$(key+'Filter').value;
    const count=filterKeys.filter(k=>state[k]).length;
    $('filterCount').textContent=count||'';
    $('clearPilotFilters').hidden=!count&&!q;
    document.querySelectorAll('.mobileSort button').forEach((button,i)=>{
      const key=i?'rebalance_frequency':'signal_type';
      button.dataset.order=pilotSort===key?(pilotDirection===1?'↑':'↓'):'↕';
    });
  }
  if($('pilotWait'))return;
  fields.cost_initial=tr('Cost / capital','成本占比');fields.annual_turnover=tr('Annual turnover','年化换手率');
  fields.name=tr('Strategy','策略');fields.status=tr('Status','状态');fields.full_cumulative=tr('Full period','全区间');
  fields.signal_type=tr('Type','类型');fields.rebalance_frequency=tr('Rebalance','调仓');
  const cadences=Object.keys(cadenceNames());
  const sorted=key=>key===pilotSort?'sorted':'';
  const headingCell=key=>`<th data-metric="${key}" class="${sorted(key)}" aria-sort="${key!==pilotSort?'none':pilotDirection>0?'ascending':'descending'}"><button ${metricHint(key)?`data-tip="${esc(metricHint(key))}"`:''} onclick="sortPilots('${key}')">${fields[key]}${ic(key===pilotSort?pilotDirection>0?'up':'desc':'sort')}</button></th>`;
  const metricCell=key=>['annual_turnover','cost_initial'].includes(key)?headingCell(key).replace('</button>','<small class="basis">'+tr('Full','全区间')+'</small></button>'):headingCell(key);
  const groups=new Map(),whole=new Map(),unranked=[];
  for(const v of pilotCatalog){
    if(page==='Explore'&&(v.hidden||!isPublic(v)
      ||(state.market&&state.market!==v.market)||(state.source&&!v[state.source])
      ||(state.signalType&&state.signalType!==v.signal_type)
      ||(state.frequency&&state.frequency!==cadenceKey(v))))continue;
    if(page==='My Pilot'&&isPublic(v)&&!v.mine&&!v.latest&&!v.following&&!v.hidden)continue;
    if(![v.name,v.universe,v.benchmark,...(v.searchNames||[]),...v.pool,...v.tags].join(' ').toLowerCase().includes(q))continue;
    const j=isPublic(v)?v.shared:v.latest,m=j?.metrics,s=j?.snapshot,o=m?.oos;
    // Too few days after the boundary say little, so those strategies show the full period and are not ranked.
    const enough=!!o&&o.observations>=m.min_oos_observations;
    const cycle=cadences.indexOf(cadenceKey(v));
    const item={v,j,m,s,enough,signal_type:v.signal_type||null,rebalance_frequency:cycle<0?null:cycle,o:{...(enough?o:m?.full),annual_turnover:m?.annual_turnover,cost_initial:m?.cost_initial},name:v.name,status:j?.status||'',full_cumulative:m?.full?.cumulative??null};
    if(!v.hidden&&m?.full&&!m.oos&&s){
      const key=JSON.stringify([s.synthetic,s.start,s.end,m.initial_cash,m.accounting_version]);
      if(!whole.has(key))whole.set(key,[]);
      whole.get(key).push(item);continue
    }
    if(v.hidden||!enough){unranked.push(item);continue}
    // Compare like periods and costs. Excess is already measured against each strategy's benchmark.
    const fees=Object.entries(m.fees||{}).sort(([a],[b])=>a.localeCompare(b));
    const key=JSON.stringify([!!s.synthetic,m.accounting_version,m.oos_start,o.start,o.end,m.slippage_bps,m.initial_cash,fees]);
    if(!groups.has(key))groups.set(key,[]);
    groups.get(key).push(item);
  }
  const compare=(a,b)=>{
    const x=a[pilotSort]??a.o?.[pilotSort],y=b[pilotSort]??b.o?.[pilotSort];
    if(x==null||y==null)return (x==null)-(y==null);
    return pilotDirection*(typeof x==='string'?x.localeCompare(y):x-y);
  };
  function row({v,j,m,s,o,enough},rank){
    let note=j?stateLabel(j.status):tr('Awaiting update','等待更新');
    if(v.runnable===false)note=tr('Legacy engine · read only','旧引擎，不能再运行');
    else if(m&&!m.full)note=tr('Historical record','历史记录');
    else if(m&&!m.oos)note=tr('Full period','全区间');
    else if(m&&!enough)note=tr('Short sample','样本外过短')+' '+m.oos.observations+'/'+m.min_oos_observations;
    return `<tr onclick="if(!event.target.closest('.tip,.scopeLabel,.cadenceLabel[data-tip]'))showPilot('${v.id}')">
     <td><div class="sid">${tile(glyph(v))}<div class="identity">
      <button class="planname">${rank?rank+' · ':''}${esc(v.name)}</button>
      <small class="universe">${costTag(m)}${v.placeholder?tip('alert',tr('Made from a built-in template, not edited yet','由内置模板生成，尚未修改'),'warn'):''}${v.hidden?tip('lock',tr('Hidden','已隐藏')):''} ${sourceName(v)} · ${universe(v)}</small>
      ${strategyBadges(v)}</div><span class="rowTools">${isPublic(v)?followStar(v):''}${pickFor(v)}</span></div></td>
     <td data-metric="signal_type" class="${sorted('signal_type')}">${scopeTag(v)}</td>
     <td data-metric="rebalance_frequency" class="${sorted('rebalance_frequency')}">${cadenceTag(v)}</td>
     <td data-metric="full_cumulative" class="miniCell ${sorted('full_cumulative')}">${miniature(j)}${m?.full?`<small class="fullReturn ${signed(m.full.cumulative)}" title="${tr('Full-period cumulative return','全区间累计收益')}">${tr('Full','全区间')} ${percent(m.full.cumulative)}</small>`:''}</td>
     <td data-metric="status" class="${sorted('status')}">${j?.status==='succeeded'&&enough?tip('check',tr('Backtest finished, data through ','回测已完成，数据截至 ')+(j.asof||s.end),'state'):note}${s?.synthetic?'<small>'+tr('Synthetic','合成数据')+'</small>':''}</td>
     ${columns.map(k=>'<td data-metric="'+k+'" class="'+sorted(k)+' '+(['annualized','cumulative','excess'].includes(k)?signed(o?.[k]):'')+'">'+metricText(k,o?.[k])+'</td>').join('')}</tr>`;
  }
  const heading=label=>`<tr class="cohort"><td colspan="${columns.length+5}">${label}</td></tr>`;
  let html='';
  for(const rows of groups.values()){
    const {m,o}=rows[0];
    const hint=tr('Ranked over the same out-of-sample period with matching starting capital and fees. Each excess return uses its own benchmark.','按相同样本外区间、初始资金和费用口径排名。超额收益分别与各自基准比较。');
    html+=heading(tr('Out-of-sample metrics · ','样本外指标 · ')+m.oos_start+' — '+o.end+' · '+rows.length+' '+tr('strategies','条')+' '+tip('info',hint+'\n'+o.observations+tr(' days',' 日')+' · '+tr('Slippage ','滑点 ')+m.slippage_bps+' bp'));
    html+=rows.sort(compare).map((v,i)=>row(v,(v[pilotSort]??v.o[pilotSort])==null?null:i+1)).join('');
  }
  for(const rows of whole.values()){
    const {s}=rows[0];
    html+=heading(tr('Full-period metrics','全区间指标')+' · '+s.start+' — '+s.end+' · '+rows.length+' '+tr('strategies','条')+' '+tip('info',tr('No out-of-sample results. Each strategy uses its own benchmark.','暂无样本外结果，按全区间指标排序。各策略使用各自基准。')));
    html+=rows.sort(compare).map((v,i)=>row(v,(v[pilotSort]??v.o[pilotSort])==null?null:i+1)).join('');
  }
  if(unranked.length){
    const buckets=new Map();
    for(const item of unranked){
      const label=item.s?.start?item.s.start+' — '+item.s.end:'';
      if(!buckets.has(label))buckets.set(label,[]);
      buckets.get(label).push(item);
    }
    for(const [label,items] of buckets)html+=heading(tr('Not ranked','暂不排名')+' · '+tr('Metrics are full period ','右侧指标为全区间 ')+label)+items.sort(compare).map(v=>row(v,null)).join('');
  }
  $('pilotHead').innerHTML='<tr>'+headingCell('name')+headingCell('signal_type')+headingCell('rebalance_frequency')+headingCell('full_cumulative').replace('</button>','<small class="basis">'+tr('NAV · return','净值 · 累计')+'</small></button>')+headingCell('status')+columns.map(groups.size?metricCell:headingCell).join('')+'</tr>';
  $('pilotRows').innerHTML=html||heading(tr('No strategies here yet','暂无策略'));
}
