// Studio in agent and developer mode.
'use strict';
async function openGenerator(){
  const serial=viewSerial,d=$('modal');
  let data;
  try{data=await api('/studio')}catch(e){return toast(e.message)}
  if(serial!==viewSerial)return;
  d.innerHTML=`<div class="bar"><h2>${tr('Generate a private strategy','生成私有策略')}</h2><button class="ib" onclick="modal.close()" aria-label="${tr('Close','关闭')}">${ic('close')}</button></div>${data.placeholder?placeholderTag():''}
    <form id="generateForm" class="editor">
    <label>${tr('Market','市场')}<select name="market"><option value="AShare">${marketLabel('AShare')}</option><option value="AShareETF">${marketLabel('AShareETF')}</option></select></label>
    <label>${tr('Starter template','入门模板')}<select name="kind"><option value="time">${tr('Single instrument trend','单标的趋势')}</option><option value="cross">${tr('Constituent or A-share ETF rotation','成分股或A股ETF 轮动')}</option></select></label>
    <label id="groupPicker" hidden>${tr('Universe','股票池')}<select name="universe"></select></label>
    <div id="instrumentPicker">
    <label>${tr('Find by trading code','按交易代码筛选')}<input type="search" name="filter" placeholder="SH. / SZ." autocomplete="off"></label>
    <label><span id="poolHint"></span><select size="5" name="pool" required></select></label></div>
    ${data.placeholder?'':`<label>${tr('Constraints','约束说明')}<textarea name="constraints" maxlength="3000" placeholder="${tr('Leave empty to use the template','留空直接使用模板')}"></textarea></label>`}
    <button class="dark">${ic("play")}${tr('Create strategy','创建策略')}</button></form><div id="jobs" aria-live="polite"></div>`;
  if(!d.open)d.showModal();
  const fields=$('generateForm').elements;
  function instruments(){
    const group=fields.universe.value;
    $('instrumentPicker').hidden=!!group;
    fields.pool.disabled=!!group;
    fields.pool.required=!group;
  }
  function filter(){
    const q=fields.filter.value.trim().toLowerCase();
    for(const option of fields.pool.options)option.hidden=!option.selected&&!option.value.includes(q);
  }
  function choose(){
    const group=data.markets[fields.market.value],multi=fields.kind.value==='cross';
    $('groupPicker').hidden=!multi;
    fields.universe.innerHTML=`<option value="">${tr('Selected instruments','指定标的')}</option>`+group.universes.map(code=>`<option value="${esc(code)}">${esc(indexLabel(code))}</option>`).join('');
    fields.universe.disabled=!multi;
    fields.pool.multiple=multi;
    $('poolHint').textContent=multi?tr('Select two or more for rotation','可多选轮动标的'):tr('Select one instrument','选择一个标的');
    fields.pool.innerHTML=group.pool.map(c=>`<option value="${esc(c)}">${esc(c.toUpperCase())}</option>`).join('');
    fields.filter.value='';
    instruments();
  }
  fields.market.onchange=fields.kind.onchange=choose;
  fields.universe.onchange=instruments;
  fields.filter.oninput=filter;
  choose();
  $('generateForm').onsubmit=async e=>{
    e.preventDefault();
    const f=new FormData(e.target);
    e.submitter.disabled=true;
    try{
      const group=f.get('universe'),constraints=f.get('constraints')?.trim();
      const j=await api('/generations',{market:f.get('market'),pool:f.getAll('pool'),kind:f.get('kind'),constraints:constraints||'Template',template_only:!constraints,...(group?{universe:group}:{})});
      data.jobs.unshift(j);paintJobs();
    }catch(e){toast(e.message)}finally{e.submitter.disabled=false}
  };
  let timer;
  function paintJobs(){
    clearTimeout(timer);
    if(serial!==viewSerial||!$('jobs'))return;
    const active=j=>['queued','running'].includes(j.status);
    $('jobs').innerHTML=data.jobs.map(j=>`<article><strong>${stateLabel(j.status)}</strong> · #${j.id.slice(-6)} ${j.placeholder?placeholderTag():''}
       ${active(j)?`<p>${j.position?tr('Queue position ','排队位置 ')+j.position+' · ':''}${tr('Estimated up to ','预计最长 ')}${j.limit/3600} h <button data-cancel="${j.id}">${tr('Cancel','取消任务')}</button></p>`:esc(backtestError(j.error)||'')}
       ${j.project_id?`<button onclick="modal.close();showPilot('${j.project_id}',true)">${tr('Open strategy & automatic backtest','查看策略和自动回测')}</button>`:''}</article>`).join('');
    $('jobs').querySelectorAll('[data-cancel]').forEach(b=>b.onclick=async()=>{
      try{await api('/generations/'+b.dataset.cancel+'/cancel',null);await refresh()}catch(e){toast(e.message)}
    });
    if(data.jobs.some(active))timer=setTimeout(refresh,1000);
  }
  async function refresh(){
    if(serial!==viewSerial)return;
    try{
      for(const j of data.jobs)if(['queued','running'].includes(j.status))Object.assign(j,await api('/generations/'+j.id));
      paintJobs();
    }catch(e){toast(e.message)}
  }
  paintJobs();
}

// Python highlighting with VS Code Dark+ token colours. Display only: code text is never modified.
const pyControl=new Set('if elif else for while return import from as try except finally raise with break continue pass yield await assert del global nonlocal async'.split(' '));
const pyStorage=new Set('def class lambda and or not in is True False None self cls'.split(' '));
function highlightPy(code){
  const re=/(#[^\n]*)|([rRbBfFuU]{0,2}(?:"""[\s\S]*?(?:"""|$)|'''[\s\S]*?(?:'''|$)|"(?:\\.|[^"\\\n])*"?|'(?:\\.|[^'\\\n])*'?))|(@[\w.]+)|(\b\d[\d_]*(?:\.\d*)?(?:[eE][+-]?\d+)?\b)|([A-Za-z_]\w*)/g;
  let out='',last=0,prev='',m;
  while((m=re.exec(code))){
    if(!m[0]){re.lastIndex++;continue}
    out+=esc(code.slice(last,m.index));last=re.lastIndex;
    const t=m[0],span=c=>'<span class="tk-'+c+'">'+esc(t)+'</span>';
    if(m[1])out+=span('com');else if(m[2])out+=span('str');else if(m[3])out+=span('fn');else if(m[4])out+=span('num');
    else{
      const call=/^\s*\(/.test(code.slice(last,last+40)),attr=code[m.index-1]==='.';
      out+=prev==='def'?span('fn'):prev==='class'?span('cls'):!attr&&pyControl.has(t)?span('ctl'):!attr&&pyStorage.has(t)?span('kw'):call?span('fn'):/^[A-Z]/.test(t)&&!/^[A-Z0-9_]+$/.test(t)?span('cls'):/^[A-Z0-9_]+$/.test(t)&&t.length>1?span('const'):span('var');
    }
    prev=m[5]?t:'';
  }
  return out+esc(code.slice(last));
}
// Studio. Agent mode is chat first, developer mode is code first. Both share one shell and one state,
// so switching modes only moves panels and keeps the strategy, chat, unsaved code and results.
const wide=window.matchMedia('(min-width:900px)');
const newStudio=()=>({mode:storage.getItem('oip-studio-mode')==='dev'?'dev':'agent',view:'files',panel:'',rail:wide.matches,side:window.matchMedia('(min-width:1200px)').matches,
  drafts:new Map(),chats:new Map(),forms:new Map(),list:[],gone:[],next:null,v:null,src:null,saved:'',draft:'',note:'',texts:new Map(),runs:new Map(),shown:null,saves:new Map(),peek:null,ask:false,changes:[],fault:null,saving:false,last:null,before:null,autorun:null,
  talks:new Map(),lastReply:new Map(),reply:null,replies:0,making:false,
  evolve:{on:false,info:null,train:null,test:null,next:null,starting:false},evolutions:new Map(),watching:new Set()});
let ws=newStudio();
const devMode=()=>ws.mode==='dev'&&wide.matches&&!!ws.v;
const talking=()=>!ws.v&&!!ws.chats.get('')?.length;
const dirty=()=>ws.draft!==ws.saved;
const sb=(act,label,cls='s-btn',extra='')=>`<button type="button" class="sb ${cls}" data-do="${act}" ${extra}>${label}</button>`;
const si=(act,icon,label,extra='')=>`<button type="button" class="ib" data-do="${act}" title="${label}" aria-label="${label}" ${extra}>${ic(icon)}</button>`;
const panels=()=>({code:tr('Code','代码'),diff:tr('Changes','改动'),test:tr('Backtest','回测'),info:tr('Details','策略资料')});

// Line diff. Each row keeps the old (a) and new (b) line numbers.
function lineDiff(before,after){
  const x=before.split('\n'),y=after.split('\n'),rows=[];
  let p=0,q=0;
  while(p<x.length&&p<y.length&&x[p]===y[p])p++;
  while(q<x.length-p&&q<y.length-p&&x[x.length-1-q]===y[y.length-1-q])q++;
  const n=x.length-p-q,m=y.length-p-q,same=(i,j)=>x[p+i]===y[p+j];
  const lcs=n*m<4e6?Array.from({length:n+1},()=>new Uint16Array(m+1)):null;
  if(lcs)for(let i=n-1;i>=0;i--)for(let j=m-1;j>=0;j--)lcs[i][j]=same(i,j)?lcs[i+1][j+1]+1:Math.max(lcs[i+1][j],lcs[i][j+1]);
  const keep=(a,b)=>rows.push({t:' ',a:a+1,b:b+1,s:y[b]});
  for(let i=0;i<p;i++)keep(i,i);
  for(let i=0,j=0;i<n||j<m;){
    if(lcs&&i<n&&j<m&&same(i,j)){keep(p+i++,p+j++)}
    else if(i<n&&(j>=m||!lcs||lcs[i+1][j]>=lcs[i][j+1]))rows.push({t:'-',a:p+i+1,b:p+j+1,s:x[p+i++]});
    else rows.push({t:'+',a:p+i,b:p+j+1,s:y[p+j++]});
  }
  for(let k=q;k>0;k--)keep(x.length-k,y.length-k);
  return rows;
}
// The textarea only holds LF. Unchanged lines get their original ending back, new lines follow the file.
function withLineEndings(rows,original){
  const raw=original.split('\n'),crlf=raw.filter(l=>l.endsWith('\r')).length*2>raw.length;
  const kept=rows.filter(r=>r.t!=='-');
  return kept.map((r,i)=>r.t===' '?raw[r.a-1]:r.s+(crlf&&i<kept.length-1?'\r':'')).join('\n');
}
// Quick local hints while typing. The server repeats every check when saving and has the final word.
function codeFault(code){
  const text=code.replace(/"""[\s\S]*?"""|'''[\s\S]*?'''|"(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*'|#[^\n]*/g,m=>m.replace(/[^\n]/g,' '));
  const lines=text.split('\n'),stack=[],pair={')':'(',']':'[','}':'{'};
  for(let i=0;i<lines.length;i++){
    const top=!stack.length;
    for(const ch of lines[i]){
      if('([{'.includes(ch))stack.push([ch,i+1]);
      else if(pair[ch]&&(stack.pop()||[])[0]!==pair[ch])return [i+1,tr('Unmatched bracket','括号不匹配')];
    }
    if(top&&!stack.length&&/^\s*(def|class|for|while|if|elif|else|try|except|finally|with)\b/.test(lines[i])&&!/\\\s*$/.test(lines[i])&&!lines[i].replace(/\([^()]*\)|\[[^\[\]]*\]/g,'').includes(':'))
      return [i+1,tr('Missing colon','行末缺少冒号')];
  }
  if(stack.length)return [stack.at(-1)[1],tr('Bracket is never closed','括号没有闭合')];
  if(!/^class\s+\w+\s*\([^)]*\bStrategy\b/m.test(text))return [1,tr('One class must inherit Strategy','须有一个继承 Strategy 的类')];
  if(!/^\s+def\s+(on_bar|on_bars|on_rebalance|on_cross_section)\s*\(/m.test(text))return [1,tr('Implement on_bar, on_bars, on_rebalance or on_cross_section','请实现 on_bar、on_bars、on_rebalance 或 on_cross_section')];
  return null;
}
// The server answers in English. These are the rules a strategy author is likely to meet.
function serverFault(text){
  if(currentLang==='en')return text;
  const rules=[
    [/^Import of (.+) is not allowed$/,'不允许导入 $1'],
    [/^(.+) is imported twice$/,'$1 重复导入'],
    [/^Only one class is allowed$/,'一份代码只能有一个策略类'],
    [/^Move this statement into a function or the class$/,'请把这行放进函数或策略类里'],
    [/^One class must inherit aqtrader\.Strategy$/,'须有一个继承 aqtrader.Strategy 的类'],
    [/^Implement on_bar.*$/,'请实现 on_bar、on_bars、on_rebalance 或 on_cross_section'],
    [/^Invalid signature for (.+)$/,'$1 的参数个数不对'],
    [/^Strategy callback and kind disagree$/,'不能在择时（on_bar）和截面或多标的之间切换，请新建策略'],
    [/^Unknown market field$/,'请使用当前市场已登记的字段'],
    [/^Use a single string literal$/,'请直接写一个字符串常量'],
    [/^Use registered fields.*$/,'因子表达式只支持已登记字段、数值和允许的运算'],
    [/^Only a literal FactorSpec.*|^Declare factors.*$/,'只支持 FactorSpec(expr="…") 字面量'],
    [/^Invalid rebalance frequency$/,'请检查调仓周期'],
    [/^Forbidden (?:name|attribute) (.+)$/,'出于安全限制，不能使用 $1'],
    [/^(\w+) is not allowed here$/,'这里不能使用 $1'],
    [/^Module attribute outside numerical allowlist$/,'这个库函数不在允许范围内'],
    [/^(getattr|hasattr) requires .*$/,'$1 只能直接读取固定名称的公开字段'],
    [/^Use LF or CRLF line endings$/,'换行符格式不正确'],
    [/^expected ':'$/,'行末缺少冒号'],
    [/^(?:unexpected indent|expected an indented block.*|unindent does not match.*)$/,'缩进不正确'],
    [/^'(.)' was never closed$/,'括号 $1 没有闭合'],
    [/^(?:invalid syntax.*)$/,'语法错误']
  ];
  const rule=rules.find(([r])=>r.test(text));
  return rule?text.replace(rule[0],rule[1]):text;
}
const currentFault=()=>ws.fault||(ws.src?.editable&&dirty()?codeFault(ws.draft):null);
const faultText=f=>f[0]?tr('Line ','第 ')+f[0]+tr(': ',' 行：')+f[1]:f[1];

// Only an open editor or diff needs a source file. Discard late responses.
async function openSource(){
  const state=ws,{v}=state,serial=viewSerial;
  if(!v?.readable||state.src)return state.src;
  if(state.loading)return state.loading;
  const current=()=>ws===state&&ws.v===v&&serial===viewSerial&&$('studio');
  state.loading=(async()=>{
    try{
      const finish=loadingState($('paneCode'),'editor');
      const src=await api('/versions/'+v.version_id+'/code').finally(finish);
      if(!current())return;
      state.src=src;state.saved=src.code.replace(/\r\n/g,'\n');
      state.draft=state.drafts.get(v.version_id)??state.saved;
      mountCode();
      $('compareSource').hidden=!src.base_id;
      paintStudio();paintChat();
      if(ws.panel==='code')$('paneCode').querySelector('textarea')?.focus({preventScroll:true});
      return src;
    }catch(error){
      if(current()){
        toast(error.message);
        ws.panel='test';studioLayout();
      }
    }finally{if(current())state.loading=null}
  })();
  return state.loading;
}
async function studioLive(serial,finish){
  const [list,gone,opened]=await Promise.all([api('/strategies'),account?.guest?[]:api('/strategies/deleted'),pilot?api('/strategies/'+pilot):null]);
  if(serial!==viewSerial)return;
  let v=opened;
  const visible=list.filter(s=>!s.hidden||s.id===pilot);
  if(!v&&ws.mode==='dev'&&wide.matches){
    const first=visible.find(s=>s.mine&&!s.community)||visible.find(s=>s.readable);
    if(first){
      pilot=first.id;history.replaceState(null,'','#Studio/'+pilot);
      v=await api('/strategies/'+pilot);
    }
  }
  await finish?.();
  if(serial!==viewSerial)return;
  if(ws.v?.id!==v?.id){ws.before=null;if(ws.panel==='info')ws.panel=''}
  if(ws.v?.version_id!==v?.version_id){ws.fault=null;ws.note=''}
  Object.assign(ws,{list:visible,gone,v,src:null,loading:null,last:null,shown:null,peek:null,saving:false,saved:'',draft:'',changes:[]});
  if(v&&!v.readable){
    ws.drafts.delete(v.version_id);ws.saves.delete(v.version_id);ws.before=null;
    if(!ws.panel||['code','diff'].includes(ws.panel))ws.panel='test';
    if(ws.view==='diff')ws.view='test';
  }
  if(!wide.matches)ws.rail=false;
  const flight=entering;entering=null;
  $('app').inert=false;$('app').className='';document.body.classList.add('studioOn');
  $('app').innerHTML=studioShell(v);
  bindStudio();
  if(v){
    bindTools(v);bindPublication(v);
    $('paramsForm').onsubmit=event=>{event.preventDefault();runForm(event.target,v,serial)};
    $('paramsForm').oninput=()=>ws.forms.set(v.id,Object.fromEntries(new FormData($('paramsForm'))));
    mountCode();
  }
  studioLayout();paintChat();paintSend();paintBell();
  if(!account?.guest&&(aiOn()||v?.mine&&v.ai_allowed)){paintEvolve();loadEvolution(serial)}
  if(flight)requestAnimationFrame(()=>{if(serial===viewSerial&&$('studio'))flyNav(flight,true)});
  if(!v){
    heroWave(serial);
    if(ws.ask&&aiOn()&&!ws.reply)$('chatForm').requestSubmit();
    ws.ask=false;
    return;
  }
  if(ws.next?.id===v.id){const {act}=ws.next;ws.next=null;act()}
  if(ws.autorun===v.version_id||ws.autorun?.compare===v.version_id){
    const compare=!!ws.autorun.compare;ws.autorun=null;submitBacktest(compare);
  }
  else if(v.latest)await watch(v.latest,serial);
  else if(isPublic(v)&&v.shared)await loadShared(v.id,serial);
  else $('jobState').textContent=tr('No backtest yet','还没有回测');
  if(serial===viewSerial&&ws.want?.strategy_id===v.id)await openRun(ws.want);
}
function studioRows(rows){
  return rows.map(s=>`<div class="s-row" data-strategy="${s.id}"><button type="button" class="sb s-item" data-do="open:${s.id}" aria-current="${s.id===ws.v?.id}" title="${esc(s.name)}">${ic('file')}<span class="strategyName">${esc(s.name)}</span>${ws.drafts.has(s.version_id)?`<span class="dot" title="${tr('Unsaved','未保存')}"></span>`:''}</button>${si('more:'+s.id,'more',tr('More','更多操作'),'aria-haspopup="menu"')}</div>`).join('');
}
function studioLibrary(){
  const groups=[[tr('My strategies','我的策略'),ws.list.filter(s=>s.mine)],[tr('Official','官方策略'),ws.list.filter(s=>s.official&&!s.mine)],[tr('Community','社区策略'),ws.list.filter(s=>s.community&&!s.mine)]];
  return groups.map(([name,rows],i)=>rows.length||!i?`<div class="s-label">${name}</div>${studioRows(rows)||`<div class="s-label">${tr('Copy one to start editing','复制一个策略后即可修改')}</div>`}${!i&&ws.gone.length?sb('bin',ic('trash')+`<span>${tr('Recently deleted','最近删除')}</span><span class="end">${ws.gone.length}</span>`,'s-item'):''}`:'').join('');
}
const legalLinks=()=>[['Terms','Terms'],['Privacy','Privacy'],['Feedback',tr('Feedback','反馈')]].map(([k,n])=>sb('site:'+k,n,'')).join('');
function settingsForm(v){
  const inputs=v.latest?.inputs,kept=ws.forms.get(v.id)||{},params=inputs?.params||v.params;
  const start=kept.start||inputs?.start||(v.synthetic?'2025-03-03':v.standard_start||'2021-01-01');
  const end=kept.end||inputs?.end||(v.synthetic?'2025-03-28':feed.asof||feed.available);
  return `<form id="paramsForm" class="runform"><h3>${tr('Backtest settings','回测参数')}</h3>
    ${Object.keys(v.limits).length?'':`<small>${tr('Read-only parameters. Choose a date range to run.','参数只读，可选择日期区间回测。')}</small>`}
    ${Object.entries(v.limits).map(([k,[lo,hi]])=>`<label>${esc(k)} · ${lo}–${hi}<input type="number" required min="${lo}" max="${hi}" name="${esc(k)}" value="${esc(kept[k]??params[k])}"></label>`).join('')}
    <label>${tr('From','开始日期')}<input required type="date" name="start" value="${esc(start)}"></label>
    <label>${tr('To','结束日期')}<input required type="date" name="end" value="${esc(end)}"></label>
    <button class="dark" ${v.runnable?'':'disabled'}>${ic('play')}${v.runnable?tr('Run backtest','运行回测'):tr('Legacy engine. Read only.','旧引擎，不能再运行')}</button><div id="runProgress" role="status" hidden></div></form>`;
}
function studioShell(v){
  const names=panels(),icons={code:'work',diff:'diff',test:'chart'};
  const locked=v?.locked;
  if(v&&!v.readable){delete icons.code;delete icons.diff}
  const nav=[['Home','home',tr('Home','首页')],['Explore','compass',tr('Explore','策略广场')],['Markets','candles',tr('Markets','行情')],['Forum','users',tr('Forum','论坛')],['My Pilot','pilot',tr('My Pilot','我的领航员')]];
  const views=[['files','file',tr('Strategies and code','策略与代码')],['diff','diff',names.diff],['test','chart',names.test]];
  return `<div id="studio">
  <div class="s-top">${si('fold','panel',tr('Toggle sidebar','收起或展开侧栏'))}<button type="button" class="brand s-brand" data-do="site:Home" aria-label="OpenInvestPilot">${find('header .brand svg').outerHTML}</button>
    <div class="s-mode" role="group" aria-label="${tr('Studio mode','工作台模式')}">${sb('mode:agent','Agent','')}${sb('mode:dev',tr('Developer','开发者'),'')}</div><span class="s-gap"></span>
    ${sb('language',currentLang==='en'?'中文':'EN','s-text')}${si('theme','moon',tr('Light or dark','切换深浅色'))}<button type="button" class="ib bell" data-do="alerts"></button>${v?si('more:'+v.id,'more',tr('More','更多操作'),'aria-haspopup="menu"'):''}</div>
  <div class="s-body">
    <div class="s-act" role="navigation" aria-label="${tr('Developer tools','开发者工具')}">${views.filter(([k])=>k!=='diff'||v?.readable).map(([k,i,n])=>si('view:'+k,i,n,`data-view="${k}"`)).join('')}<span class="s-gap"></span>${si('site:Explore','compass',tr('Back to site','返回网站'))}${si('site:Markets','candles',tr('Markets','行情'))}${si('account','user',tr('Account','账号'))}</div>
    <section class="s-side" aria-label="${tr('Sidebar','侧边栏')}"><div data-for="files"></div><div data-for="diff"></div><div data-for="test"><h2>${names.test}</h2><div id="sideForm"></div><div id="sideResult"></div></div></section>
    <aside class="s-rail" aria-label="${tr('Navigation','导航')}">${sb('new',ic('plus')+'<span>'+tr('New chat','新对话')+'</span>','s-item')}
      <div>${studioLibrary()}</div>
      <div class="s-foot-nav">${nav.map(([n,i,label])=>sb('site:'+n,ic(i)+'<span>'+label+'</span>','s-item')).join('')}${sb('account',ic('user')+'<span class="username">'+esc(displayName(account))+'</span>','s-item')}<div class="s-legal">${legalLinks()}</div></div></aside>
    <main class="s-main">${v?'':'<svg class="s-wave" id="wave" viewBox="0 0 1000 400" preserveAspectRatio="none" aria-hidden="true"></svg>'}
      <div class="s-head">${v?`<h1 class="strategyName" data-strategy="${v.id}">${esc(v.name)}</h1><span class="s-tag">v${v.revision}</span><span class="s-gap"></span><span class="row s-tools">${Object.entries(icons).map(([k,i])=>si('toggle:'+k,i,names[k],`data-tool="${k}"`)).join('')}</span>`:''}</div>
      <div class="s-scroll" id="chatScroll"><div class="s-thread" id="chat" aria-live="polite"></div></div>
      <div class="s-compose"><div class="s-pet">${pixiu()}</div><form class="s-box" id="chatForm"><textarea class="s-input" id="chatInput" ${locked||account?.guest?'disabled':''} rows="1" maxlength="4000" aria-label="${tr('Message','输入修改要求')}" placeholder="${locked?tr('Locked code is never sent to AI.','锁定代码不会发送给 AI。'):account?.guest?tr('Guest trial','访客体验'):v?tr('Describe the change you want','描述你想怎么改这个策略'):tr('Describe an idea to test','描述想验证的策略想法')}"></textarea>
        <small class="muted" id="roundEstimate" hidden></small><div class="s-bar">${locked?'':aiOn()?!v||v.readable?modelButton()+evolveTools():'':`<span class="s-tag">${tr('AI not connected','AI 未接入')}</span>`}<span class="s-about">${v?universe(v)+tr(' · data to ','，数据至 ')+(feed.asof||feed.available||'—'):tr('A-share and A-share ETF daily bars through ','A股和A股ETF 日线，数据至 ')+(feed.asof||feed.available||'—')}</span><button class="sb s-send" aria-label="${tr('Send','发送')}">${ic('up')}</button></div></form>
        <div class="s-note">${!locked&&!account?.guest&&aiOn()?tr('AI can be wrong. Messages and code are sent to the model service. ','AI 可能出错，对话和代码会发送给模型服务。'):''}${tr('Past performance does not predict the future. Not investment advice.','历史表现不代表未来，不构成投资建议。')}</div></div>
      ${v?'':`<div class="s-samples">${studioSamples()}</div>`}</main>
    ${v?`<section class="s-panel" aria-label="${tr('Workspace','工作区')}"><div class="s-grip" id="grip"></div>
      <div class="s-phead"><div class="s-tabs" role="tablist"></div><b></b><span class="s-sub"></span><span class="s-gap"></span>${si('panel:','close',tr('Close','关闭'))}</div>
      <div class="s-panes"><div class="s-pane" id="paneCode"></div><div class="s-pane" id="paneDiff"></div>
        <div class="s-pane" id="paneTest"><div class="s-pad"><div id="paneForm">${settingsForm(v)}</div>${sb('compare',tr('Backtest both versions','与来源版本同区间对比'),'s-btn','id="compareSource" hidden')}${runsFold()}<p id="jobState" role="status"></p><div id="comparison" class="scroll"></div><div id="runLabel"></div><div id="runOutput"></div><section id="roundResults" hidden></section></div></div>
        <div class="s-pane" id="paneInfo"><div class="s-pad">${paperForm(v)}<div>${sourceName(v)} · v${v.revision} · ${universe(v)}${v.profile_draft?' · '+tr('Draft, pending review','草稿，待组内确认'):''}</div><div>${plainProfile(v)}</div>${publication(v)}${adminForm(v)}</div></div></div>
      <div class="s-foot"></div></section>`:''}
  </div><div class="s-status"></div></div>`;
}
function studioSamples(){
  const mine=ws.list.filter(s=>s.mine&&!s.community&&!s.locked).slice(0,2),official=ws.list.find(s=>s.official&&s.ai_allowed);
  const row=(act,label,hint)=>sb(act,`<span>${label}</span><span>${hint}</span>`,'');
  const name=s=>'<span class="strategyName">'+esc(s.name)+'</span>';
  return mine.map(s=>row('edit:'+s.id,tr('Continue with ','继续修改 ')+name(s),tr('Code','代码'))).join('')
    +(official?row('open:'+official.id,tr('Look at ','查看官方策略 ')+name(official),tr('Backtest','回测')):'')
    +(account?.guest?'':row('generate',tr('Generate a private strategy','生成私有策略'),tr('Start with an A-share or A-share ETF template','从 A股或 A股ETF 模板开始')));
}
// Decorative background, drawn from a published strategy curve.
function heroWave(serial){
  const points=ws.list.find(s=>s.official&&s.shared?.curve?.length)?.shared.curve;
  if(!points||serial!==viewSerial||!$('wave'))return;
  $('wave').innerHTML=[['nav','--blue',300],['benchmark','--benchmark',210]].map(([k,color,height])=>{
    const y=points.map(p=>p[k]),lo=Math.min(...y),hi=Math.max(...y);
    return `<path stroke="var(${color})" d="M${y.map((n,i)=>(i/Math.max(1,y.length-1)*1000).toFixed(1)+' '+(370-(n-lo)/(hi-lo||1)*height).toFixed(1)).join('L')}"/>`;
  }).join('');
}
function modelButton(){
  return `<button id="modelPick" type="button" class="sb s-pill" aria-expanded="false" aria-controls="modelMenu"><span>${tr('Model','模型')}</span>${ic('down')}</button><div id="modelMenu" popover="auto" role="group" aria-label="${tr('Choose a model','选择模型')}"></div>`;
}
function bindStudio(){
  const root=$('studio'),pick=$('modelPick');
  if(pick)loadModelViews().then(view=>{if(pick.isConnected)view.bind(pick)}).catch(()=>{pick.onclick=()=>openModels()});
  root.onclick=e=>{
    const b=e.target.closest('[data-do]');
    if(!b)return;
    const cut=b.dataset.do.indexOf(':'),act=cut<0?b.dataset.do:b.dataset.do.slice(0,cut);
    studioActions[act](cut<0?'':b.dataset.do.slice(cut+1));
  };
  bindManage(root);
  const input=$('chatInput'),fit=()=>{input.style.height='';input.style.height=Math.min(160,input.scrollHeight)+'px'};
  const at=ws.v?.id||'';
  input.value=ws.texts.get(at)||'';fit();
  input.oninput=()=>{ws.texts.set(at,input.value);fit()};
  input.onkeydown=e=>{if(e.key==='Enter'&&!e.shiftKey&&!e.isComposing){e.preventDefault();if(!ws.reply)$('chatForm').requestSubmit()}};
  $('chatForm').onsubmit=e=>{
    e.preventDefault();
    if(ws.reply)return ws.reply.abort();
    if(ws.v?.locked||account?.guest)return;
    const text=input.value.trim(),evolve=ws.evolve.on&&aiOn()&&!!ws.v?.readable;
    if(!text&&!evolve)return;
    input.value='';ws.texts.delete(at);fit();
    say(ws.v?.id||'',()=>`<div class="s-me">${text?esc(text):tr('Evolve this strategy','对这个策略进行自进化')}</div>`);
    if(evolve)return startEvolve(text);
    if(aiOn()&&(!ws.v||ws.v.readable))return sendChat(text);
    if(aiOn())return say(ws.v.id,()=>`<p>${tr('The source code of this strategy is private, so the AI cannot read or change it.','这个策略的源码未公开，AI 无法读取或修改。')}</p>`);
    say(ws.v?.id||'',()=>`<p>${tr('The AI service is not connected yet, so this message was not sent to any model.','AI 对话服务还没有接入，这条消息没有发送给任何模型。')} ${ws.v?tr('You can still edit the code yourself, save a version and run a backtest.','你仍然可以直接修改代码、保存版本并运行回测。'):tr('Pick a strategy to edit its code and run a backtest.','你可以先打开一个策略，修改代码并运行回测。')}</p>${ws.v?.readable?`<div class="s-acts">${sb('panel:code',tr('Open code','打开代码'))}</div>`:''}`);
  };
  const grip=$('grip');
  if(grip)grip.onpointerdown=e=>{
    grip.setPointerCapture(e.pointerId);
    grip.onpointermove=m=>{
      const flipped=!devMode()&&$('studio').classList.contains('hasRounds');
      const width=flipped?m.clientX-grip.parentNode.getBoundingClientRect().left:innerWidth-m.clientX;
      ws[devMode()?'chat':'width']=devMode()?Math.max(290,Math.min(innerWidth-700,width)):Math.max(360,Math.min(innerWidth-600,width));
      studioWidths();
    };
    grip.onpointerup=grip.onpointercancel=()=>{grip.onpointermove=null};
  };
}
function studioWidths(){
  const style=$('studio').style;
  if(ws.chat)style.setProperty('--chat',ws.chat+'px');
  if(ws.width)style.setProperty('--panel',ws.width+'px');
}
const studioActions={
  fold(){const key=devMode()?'side':'rail';ws[key]=!ws[key];studioLayout()},
  mode(m){
    if(m==='dev'&&!wide.matches)return toast(tr('Developer mode needs a wider screen','开发者模式需要更宽的屏幕'));
    ws.mode=m;storage.setItem('oip-studio-mode',m);
    if(m==='dev'&&ws.v?.readable)ws.panel='code';
    if(m==='dev'&&!ws.v)return render();
    if(m==='agent'&&ws.panel==='code')ws.panel='';
    studioLayout();
  },
  language(){setLanguage(currentLang==='en'?'zh-CN':'en');syncTheme()},
  theme(){toggleTheme()},
  account(){auth()},
  alerts(){openInbox('all')},
  site(n){go(n)},
  new(then){if(ws.reply&&ws.lastReply.get('')?.state==='busy')ws.reply.abort();for(const m of [ws.chats,ws.talks,ws.lastReply])m.delete('');if(!wide.matches)ws.rail=false;ws.mode='agent';if(then)then();go('Studio')},
  open(id){if(!wide.matches)ws.rail=false;showPilot(id,true)},
  edit(id){ws.panel='code';showPilot(id,true)},
  panel(p){ws.panel=p;ws.peek=null;studioLayout();if(p==='code')$('paneCode').querySelector('textarea')?.focus({preventScroll:true})},
  result(key){showRun(ws.runs.get(key))},
  saved(key){peek(ws.saves.get(key))},
  toggle(p){studioActions.panel(ws.panel===p?'':p)},
  view(k){if(ws.view===k&&ws.side)ws.side=false;else{ws.view=k;ws.side=true}studioLayout()},
  jump(n){jumpTo(+n)},
  copy(){if(ws.v.can_copy)copyPilot(ws.v.id)},
  paper(){studioActions.panel('info');$('paneInfo').scrollTop=0;openPaper()},
  publish(){studioActions.panel('info');if($('preview'))$('preview').open=true;($('preview')||$('withdraw')).scrollIntoView({block:'start'})},
  generate(){if(!account?.guest)openGenerator();else auth()},
  compare(){submitBacktest(true)},
  save(){saveVersion(false)},
  saveRun(){saveVersion(true)},
  discard(){
    if(!confirm(tr('Discard all unsaved changes?','确认放弃所有未保存的改动？')))return;
    ws.drafts.delete(ws.v.version_id);ws.draft=ws.saved;ws.fault=null;ws.note='';
    mountCode();studioLayout();
  }
};
wide.addEventListener('change',()=>{ws.rail=wide.matches;studioLayout()});
window.addEventListener('beforeunload',e=>{if(ws.drafts.size)e.preventDefault()});

// Apply mode, open panel and sidebars. Nothing is rebuilt here, so typed text and results stay.
function studioLayout(){
  const root=$('studio');
  if(!root)return;
  const dev=devMode(),{v}=ws;
  if(dev&&!ws.panel)ws.panel=v?.readable?'code':'test';
  if(v&&['code','diff'].includes(ws.panel)){
    if(!v.readable)ws.panel='test';
    else if(!ws.src)openSource();
  }
  if(ws.panel!=='diff')ws.peek=null;
  root.className=[dev?'dev':'agent',v?'':'home',talking()?'talking':'',v&&ws.panel?'open':'',ws.rail?'':'norail',ws.side?'':'nods'].join(' ');
  studioWidths();paintSend();
  root.querySelectorAll('.s-mode button').forEach(b=>b.setAttribute('aria-pressed',b.dataset.do===(dev?'mode:dev':'mode:agent')));
  if(!v)return;
  (dev?$('sideForm'):$('paneForm')).append($('paramsForm'));
  root.querySelectorAll('.s-pane').forEach(p=>p.hidden=p.id.slice(4).toLowerCase()!==ws.panel);
  root.querySelectorAll('.s-side>div').forEach(d=>d.hidden=d.dataset.for!==ws.view);
  root.querySelectorAll('[data-view]').forEach(b=>b.setAttribute('aria-pressed',ws.side&&b.dataset.view===ws.view));
  root.querySelector('.s-phead>b').textContent=panels()[ws.panel]||'';
  paintStudio();
  if(v)paintRoundResults();
}
// Everything that depends on the draft, the check result or the latest run.
function paintStudio(){
  const root=$('studio'),{v,src}=ws;
  if(!root||!v)return;
  const names=panels(),fault=currentFault(),changed=dirty();
  if(ws.peek?.reply&&proposal(ws.peek.reply)!=='waiting')ws.peek=null;
  const seen=ws.panel==='diff'&&ws.peek;
  const countOf=rows=>`<span class="s-plus">+${rows.filter(r=>r.t==='+').length}</span> <span class="s-minus">-${rows.filter(r=>r.t==='-').length}</span>`;
  const count=countOf(ws.changes);
  const dot=`<span class="dot" title="${tr('Unsaved','未保存')}"></span>`;
  root.querySelectorAll('[data-tool]').forEach(b=>{
    b.setAttribute('aria-pressed',b.dataset.tool===ws.panel);
    b.querySelector('.dot')?.remove();
    if(changed&&b.dataset.tool==='diff')b.insertAdjacentHTML('beforeend',dot);
  });
  const tabs=[...(v.readable?['code','diff']:[]),'test',...(ws.panel==='info'?['info']:[])];
  root.querySelector('.s-tabs').innerHTML=tabs.map(k=>sb('panel:'+k,(k==='code'?'strategy.py':k==='test'?tr('Result','回测结果'):names[k])+(k==='code'&&changed?dot:''),'',`role="tab" aria-selected="${k===ws.panel}"`)).join('');
  root.querySelector('.s-sub').innerHTML=seen?countOf(seen.rows):ws.panel==='diff'&&changed?count:ws.panel==='code'?(src?src.editable?'':tr('Read only','只读'):''):'';
  if(ws.panel==='diff')paintDiff();
  root.querySelectorAll('.s-gut i').forEach((n,i)=>n.classList.toggle('bad',fault?.[0]===i+1));

  const foot=root.querySelector('.s-foot');
  foot.hidden=!src||!['code','diff'].includes(ws.panel)||ws.panel==='diff'&&!changed&&!seen;
  const state=fault?faultText(fault):changed?tr('Unsaved changes','有未保存的改动'):tr('No unsaved changes','没有未保存的改动');
  foot.innerHTML=!src?'':seen?`<span class="msg">${seen.reply?tr('Applying replaces your draft. You can undo it.','采用后会替换当前草稿，之后可以撤销。'):seen.old!==undefined&&!seen.rows.some(r=>r.t!==' ')?tr('Same code as the current version','与当前版本的代码相同'):''}</span>${sb('panel:diff',seen.reply?tr('Keep my draft','保留我的草稿'):tr('Current changes','查看当前改动'))}${seen.reply?sb('ai:apply.'+seen.reply.n,tr('Apply','采用这份改动'),'s-btn main'):seen.old!==undefined&&src.editable&&seen.rows.some(r=>r.t!==' ')?sb('restore',tr('Restore this version','恢复这个版本'),'s-btn main'):''}`:!src.editable?`<span class="msg">${tr('Copy first to edit','复制为私有策略后才可编辑')}</span>${v.can_copy?sb('copy',tr('Make private copy','复制为私有策略'),'s-btn main'):''}`
    :`<span class="msg ${fault?'bad':''}" role="status">${esc(state)}</span>${changed?`<input class="s-memo" maxlength="500" aria-label="${tr('Change summary','变更摘要')}" placeholder="${tr('Change summary (optional)','变更摘要（可不填）')}" value="${esc(ws.note)}">
      ${sb('discard',tr('Discard','放弃'))}${ws.panel==='code'?sb('panel:diff',tr('View changes','查看改动')):''}${sb('save',tr('Save','保存'),'s-btn',ws.saving?'disabled':'')}${sb('saveRun',ws.saving?tr('Saving…','保存中…'):tr('Save and backtest','保存并回测'),'s-btn main',ws.saving?'disabled':'')}`:sb('saveRun',tr('Backtest','运行回测'))}`;
  const memo=foot.querySelector('.s-memo');
  if(memo)memo.oninput=()=>ws.note=memo.value;
  const area=root.querySelector('.s-code');
  if(area)area.readOnly=!src.editable||ws.saving;

  const [files,changes]=root.querySelectorAll('.s-side>div');
  const outline=ws.draft.split('\n').map((l,i)=>[/^(\s*)(?:class|def)\s+(\w+)/.exec(l),i+1]).filter(x=>x[0]);
  files.innerHTML=`<h2>${tr('Strategies and code','策略与代码')}${aiOn()?si('new','plus',tr('New chat','新对话')):si('generate','plus',tr('Generate a private strategy','生成私有策略'))}</h2>${studioLibrary()}
    ${src?`<div class="s-label">${tr('Outline','代码结构')}</div>${outline.map(([m,n])=>sb('jump:'+n,`<span><code>${m[2]}</code></span><span class="end">${n}</span>`,'s-item',m[1]?'style="padding-left:24px"':'')).join('')}`:''}
    ${v.history?`<div class="s-label">${tr('Versions','版本')}</div>${v.history.map(r=>sb('version:'+r.version_id,`<span>v${r.revision}</span><span class="strategyName">${esc(r.note||'')}</span><span class="end">${r.metrics?.full?percentShort(r.metrics.full.cumulative):''}</span>`,'s-item',`title="${esc(r.note||'')}" ${r.readable&&r.version_id!==v.version_id?'':'disabled'}`)).join('')}`:''}`;
  changes.innerHTML=`<h2>${names.diff}</h2>${changed?sb('panel:diff',ic('file')+'<span>strategy.py</span><span class="end">'+count+'</span>','s-item')+`<div class="s-label">${tr('Not saved yet','还没有保存')}</div>`:src?.diff?sb('panel:diff',ic('file')+'<span>strategy.py</span>','s-item')+`<div class="s-label">${tr('Compared with source','与来源版本相比')}</div>`:`<div class="s-label">${tr('No changes','没有改动')}</div>`}`;
  paintLatest();paintProposal();
  if($('paramsForm').querySelector('button.dark').disabled)runBusy(true);
  root.querySelector('.s-status').innerHTML=`<span class="strategyName">${esc(v.name)} v${v.revision}</span><span class="${fault?'bad':''}">${fault?esc(faultText(fault)):src?.editable?changed?tr('Local check passed','本地检查通过'):tr('Checks passed on save','已通过规范检查'):tr('Read only','只读')}</span><span>${changed?tr('Unsaved','未保存'):tr('Saved','已保存')}</span><span class="s-gap"></span><span>${feed.synthetic?tr('Synthetic data','合成数据'):tr('Daily bars','日线')}${tr(' to ','，至 ')}${feed.asof||feed.available||'—'}</span>${legalLinks()}`;
}
const percentShort=n=>n==null?'—':(n>0?'+':'')+(n*100).toFixed(2)+'%';

function mountCode(){
  const pane=$('paneCode'),{src}=ws;
  if(!src&&ws.v.readable)return;
  if(!src){pane.innerHTML=`<div class="s-empty">${ic('lock')} ${tr('Source code is private. Backtests remain available.','源码未公开，仍可运行回测。')}</div>`;return}
  pane.innerHTML=`<div class="s-ed"><pre class="s-gut" aria-hidden="true"></pre><div class="s-lay"><pre aria-hidden="true"></pre><textarea class="s-code" spellcheck="false" wrap="off" autocapitalize="off" aria-label="${tr('Strategy code','策略代码')}"></textarea></div></div>`;
  const area=pane.querySelector('textarea');
  area.value=ws.draft;
  area.oninput=()=>{
    ws.draft=area.value;ws.fault=null;
    if(dirty())ws.drafts.set(ws.v.version_id,ws.draft);else ws.drafts.delete(ws.v.version_id);
    paintSource();paintStudio();
  };
  area.onkeydown=e=>{
    if(e.key==='Tab'&&!e.shiftKey&&!area.readOnly){e.preventDefault();document.execCommand('insertText',false,'    ')}
    if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==='s'){e.preventDefault();saveVersion(false)}
  };
  paintSource();
}
function paintSource(){
  const pane=$('paneCode'),lines=ws.draft.split('\n');
  ws.changes=lineDiff(ws.saved,ws.draft);
  pane.querySelector('.s-lay pre').innerHTML=highlightPy(ws.draft)+'\n';
  pane.querySelector('.s-gut').innerHTML=lines.map((l,i)=>`<i>${i+1}</i>`).join('');
}
function jumpTo(line){
  if(ws.panel!=='code')studioActions.panel('code');
  const area=$('paneCode').querySelector('textarea');
  if(!area)return;
  const at=area.value.split('\n').slice(0,line-1).reduce((n,l)=>n+l.length+1,0);
  area.focus({preventScroll:true});area.setSelectionRange(at,at);
  $('paneCode').scrollTop=Math.max(0,(line-4)*21);
}
// Shows another comparison in the changes panel, for example an earlier save.
function peek(what){ws.panel='diff';ws.peek=what;studioLayout();$('paneDiff').scrollTop=0}
function paintDiff(){
  let rows=ws.changes,title='';
  if(ws.peek){
    rows=ws.peek.rows;title=`<div class="s-pad" style="padding-bottom:0;font-family:inherit">${ws.peek.title}</div>`;
  }else if(!dirty()){
    rows=[];
    title=ws.src?.base_id?`<div class="s-pad" style="padding-bottom:0;font-family:inherit">${tr('Saved version compared with its source','当前版本与来源版本的差异')}${ws.v.note?' · <span class="strategyName">'+esc(ws.v.note)+'</span>':''}</div>`:'';
    let a=0,b=0;
    for(const line of (ws.src?.diff||'').split('\n').slice(2)){
      const h=/^@@ -(\d+)(?:,\d+)? \+(\d+)/.exec(line);
      if(h){a=+h[1];b=+h[2];continue}
      const t=line[0];
      if(!'+- '.includes(t||'x'))continue;
      rows.push({t,a,b,s:line.slice(1)});
      if(t!=='+')a++;
      if(t!=='-')b++;
    }
  }
  const near=new Set();
  rows.forEach((r,i)=>{if(r.t!==' ')for(let k=i-3;k<=i+3;k++)near.add(k)});
  if(!near.size){$('paneDiff').innerHTML=title+`<div class="s-empty">${ws.peek?tr('No differences','没有差异'):tr('No changes yet. Edit the code and the differences appear here.','还没有改动。修改代码后，差异会显示在这里。')}</div>`;return}
  let html='',last=-9;
  rows.forEach((r,i)=>{
    if(!near.has(i))return;
    const n=r.t==='-'?r.a:r.b;
    if(i!==last+1||i&&r.t===' '&&rows[i-1].t===' '&&r.b!==rows[i-1].b+1)html+=`<div class="hunk">${tr('From line ','第 ')}${n}${tr('',' 行起')}</div>`;
    last=i;
    html+=`<div class="${r.t==='+'?'plus':r.t==='-'?'minus':''}"><i>${n}</i><code>${r.t} ${highlightPy(r.s)}</code></div>`;
  });
  $('paneDiff').innerHTML=title+`<div class="s-diff">${html}</div>`;
}

// Saving always creates a new private version. The server validates the whole file first.
async function saveVersion(run){
  const state=ws,{v,src}=ws,serial=viewSerial;
  if(!src?.editable||ws.saving)return;
  if(!dirty())return run?submitBacktest():toast(tr('No changes to save','代码没有改动'));
  const rows=ws.changes,changed=rows.filter(r=>r.t!==' '),plus=changed.filter(r=>r.t==='+').length,minus=changed.length-plus;
  const ai=ws.lastReply.get(v.id);
  const note=ws.note.trim()||(ai&&proposal(ai)==='applied'?aiNote(ai):'')||tr('Edited around line ','修改第 ')+changed[0].b+tr('',' 行附近')+` (+${plus} -${minus})`;
  ws.saving=true;paintStudio();
  try{
    const next=await api('/versions/'+v.version_id+'/edit',{note,code:withLineEndings(ws.changes,src.code)});
    if(state!==ws)return;
    ws.drafts.delete(v.version_id);
    ws.saves.set(next.version_id,{title:`v${v.revision} → v${next.revision} · <span class="strategyName">${esc(note)}</span>`,rows});
    say(v.id,()=>`<p>${tr('Saved as ','已保存为 ')}v${next.revision}</p>${sb('saved:'+next.version_id,`${ic('file')}<code>strategy.py</code><span class="strategyName">${esc(note)}</span><span class="s-gap"></span><span class="s-plus">+${plus}</span><span class="s-minus">-${minus}</span>`,'s-chip')}`);
    if(serial!==viewSerial)return;
    if(ws.last?.job)ws.before={revision:v.revision,...ws.last};
    if(run){
      ws.autorun=run==='compare'?{compare:next.version_id}:next.version_id;
      if(run==='compare')ws.panel='test';
      if(devMode()){ws.view='test';ws.side=true}else ws.panel='test';
    }
    await render();
  }catch(e){
    if(serial!==viewSerial)return toast(e.message);
    const at=/^Line (\d+): ([\s\S]*)/.exec(e.message);
    ws.fault=at?[+at[1],serverFault(at[2])]:[0,e.status===409?tr('A newer version was saved elsewhere. Copy your changes, then reload.','别处已保存了新版本。请先复制你的改动，再刷新页面。'):e.message];
    ws.saving=false;ws.panel='code';studioLayout();
    if(at)jumpTo(+at[1]);
  }finally{ws.saving=false}
}
function chooseRunVersion(version){
  const draft=ws.drafts.get(version.version_id);
  if(draft===undefined)return 'saved';
  const dialog=$('modal'),fault=codeFault(draft);
  if(dialog.open)return null;
  dialog.returnValue='';
  dialog.innerHTML=`${dialogHead(tr('Unsaved changes','有未保存的改动'))}
    ${fault?`<p class="bad" role="alert">${esc(faultText(fault))}</p>`:''}
    <form method="dialog" id="versionChoice" class="row">
      <button class="dark" value="save" ${fault?'disabled':'autofocus'}>${tr('Save and backtest','保存并回测')}</button>
      <button value="saved" ${fault?'autofocus':''}>${tr(`Run v${version.revision} only`,`只回测 v${version.revision}`)}</button></form>`;
  dialog.showModal();
  return new Promise(resolve=>dialog.addEventListener('close',()=>resolve(dialog.returnValue),{once:true}));
}
function submitBacktest(compare=false){
  const form=$('paramsForm');
  if(!form||form.querySelector('button.dark').disabled)return;
  if(devMode()){ws.view='test';ws.side=true}else ws.panel='test';
  studioLayout();
  if(form.reportValidity())runForm(form,ws.v,viewSerial,compare);
}
async function compareVersions(body,signal){
  const {v,src}=ws,box=$('comparison'),serial=viewSerial;
  const notice=text=>{box.textContent=text};
  $('runProgress').hidden=true;
  notice(tr('Submitting both versions…','正在提交两个版本…'));
  try{
    const jobs=await runBatch([src.base_id,v.version_id].map(version_id=>({...body,version_id})),signal,notice);
    async function load(){
      let results;
      try{results=await Promise.all(jobs.map(job=>api('/backtests/'+job.id+'/result')))}
      catch(error){
        if(signal.aborted)return;
        if(interrupted(error))resultUnavailable(box,load);else watchError(error,serial);
        return;
      }
      if(signal.aborted)return;
      const [source,current]=results;
      box.innerHTML=`<table class="directory"><thead><tr><th>${esc(body.start)} — ${esc(body.end)}</th><th>${tr('Source','来源')}</th><th>v${v.revision}</th></tr></thead><tbody>${Object.entries(performanceFields()).map(([key,label])=>`<tr><td>${metricLabel(key,label,results.map(result=>result.metrics.full[key]))}</td><td>${metricText(key,source.metrics.full[key])}</td><td>${metricText(key,current.metrics.full[key])}</td></tr>`).join('')}</tbody></table><button class="more" onclick="openCompare(['b:${jobs[0].id}','b:${jobs[1].id}'])">${ic('compare')}${tr('Full comparison','完整对比')}</button>`;
      paintResult(jobs[1].id,current);studioResult({...jobs[1],status:'succeeded'},current);
      $('jobState').textContent=tr('Both backtests finished','两个版本均已完成回测');
    }
    await load();
  }catch(error){
    if(!signal.aborted){
      notice(error.message);
      if(error.status===401)watchError(error,serial);
    }
  }finally{if(!signal.aborted)runBusy(false)}
}

// Chat holds what the user typed and what really happened: saved versions and finished backtests.
function say(id,html){
  if(!ws.chats.has(id))ws.chats.set(id,[]);
  ws.chats.get(id).push(html);
  if((ws.v?.id||'')===id)paintChat(true);
}
function miniCurve(result){
  const {curve}=result,all=curve.flatMap(p=>[p.nav,p.benchmark]),lo=Math.min(...all),hi=Math.max(...all);
  const line=(k,color,width,extra='')=>`<polyline points="${curve.map((p,i)=>(i/Math.max(1,curve.length-1)*700).toFixed(1)+','+(81-(p[k]-lo)/(hi-lo||1)*78).toFixed(1)).join(' ')}" fill="none" stroke="var(${color})" stroke-width="${width}" vector-effect="non-scaling-stroke" ${extra}/>`;
  return `<svg class="s-mini" viewBox="0 0 700 84" preserveAspectRatio="none" aria-hidden="true">${line('benchmark','--benchmark',1,'stroke-dasharray="4 3"')}${line('nav',returnColor((result.metrics.full||result.metrics).cumulative),2)}</svg>`;
}
// Puts one finished run in the result panel, together with the version it belongs to.
function showRun(run){
  studioActions.panel('test');
  if(run===ws.shown)return;
  paintResult(run.key,run.result);paintShown(run);
}
function paintShown(run){
  ws.shown=run;
  const inputs=run.job?.inputs;
  if(run.job)$('jobState').textContent='';
  $('runLabel').innerHTML=`<b>v${run.revision}</b><span>${esc(paramText(inputs?.params))}</span>${run===ws.last||!ws.last?'':`<span class="s-tag">${tr('Earlier result','较早的结果')}</span>${sb('result:'+ws.last.key,tr('Latest result','查看最近结果'))}`}`;
}
function resultCard(run,label){
  const {result}=run,m=result.metrics.full||result.metrics;
  return sb('result:'+run.key,`<span class="line s-num"><b>${label}</b><span>${tr('Return','累计收益')} <span class="${signed(m.cumulative)}">${percentShort(m.cumulative)}</span></span><span>${tr('Max drawdown','最大回撤')} ${percentShort(m.max_drawdown)}</span><span>${tr('Sharpe','夏普比率')} ${m.sharpe==null?'—':m.sharpe.toFixed(2)}</span><span>${result.curve[0].date} — ${result.curve.at(-1).date}</span></span>${miniCurve(result)}`,'s-chip s-result');
}
function paintChat(follow){
  const box=$('chat');
  if(!box)return;
  const log=ws.chats.get(ws.v?.id||'')||[];
  $('studio').classList.toggle('talking',talking());
  const latest=!ws.v?'':ws.last?`<div class="s-latest">${resultCard(ws.last,ws.last.job?tr('Latest backtest','最近一次回测'):tr('Shared backtest','共享历史回测'))}</div>`:'';
  const hero=`<div class="s-hero">${pixiu()}<h2>${tr('What do you want to test today?','今天想验证什么策略？')}</h2><p>${tr('Describe an idea, or continue from an existing strategy','用一句话描述想法，或从已有策略继续改')}</p></div>`;
  const hint=ws.v&&!log.length?`<p class="muted">${ws.src&&!ws.src.editable?tr('Read only. Make a private copy to edit the code.','这个策略只读，复制为私有策略后即可修改代码。'):ws.v.readable?aiOn()?tr('Say what to change, or edit the code yourself. Nothing is saved until you confirm.','说出想怎么改，或直接编辑代码。确认之后才会保存。'):tr('Open the code to edit it. Saved versions and backtests are listed here.','打开代码即可修改，保存的版本和回测结果会记录在这里。'):tr('The source code is private. You can still run backtests.','源码未公开，仍可运行回测。')}</p>${ws.v.can_copy&&ws.src&&!ws.src.editable?`<div class="s-acts">${sb('copy',tr('Make private copy','复制为私有策略'))}</div>`:''}`:'';
  box.innerHTML=(ws.v?(ws.v.placeholder?`<p>${placeholderTag()}</p>`:'')+latest+hint:log.length?'':hero)+log.map(f=>'<div>'+f()+'</div>').join('');
  if(follow)$('chatScroll').scrollTop=$('chatScroll').scrollHeight;
}
function paintLatest(){
  const box=$('sideResult');
  if(!box)return;
  if(!ws.last){box.innerHTML='';return}
  const {job,result}=ws.last,m=result.metrics.full||result.metrics;
  box.innerHTML=`<div class="s-label">${job?tr('Latest result','最近结果'):tr('Shared backtest','共享历史回测')} · v${ws.v.revision}</div><div style="padding:0 8px">${miniCurve(result)}</div>
    <dl class="s-num"><dt>${tr('Return','累计收益')}</dt><dd class="${signed(m.cumulative)}">${percentShort(m.cumulative)}</dd><dt>${tr('Max drawdown','最大回撤')}</dt><dd>${percentShort(m.max_drawdown)}</dd><dt>${tr('Sharpe','夏普比率')}</dt><dd>${m.sharpe==null?'—':m.sharpe.toFixed(2)}</dd><dt>${tr('Trades','成交笔数')}</dt><dd>${result.metrics.trades}</dd></dl>${sb('result:'+ws.last.key,tr('Full result and daily holdings','完整结果与每日持仓'))}`;
}
// Called for every finished backtest. `fresh` marks a run the user just started.
function studioResult(job,result,fresh){
  const paper=$('paperForm'),drawdown=result.metrics.full?.max_drawdown;
  if(paper&&job&&(!$('studio')||!ws.v.shared)){
    if(Number.isFinite(drawdown))paper.dataset.drawdown=drawdown;
    else delete paper.dataset.drawdown;
    paper.oninput?.();
  }
  if(!$('studio'))return;
  const {v,before}=ws,run={key:job?job.id:'/strategies/'+v.id+'/shared',job,result,revision:v.revision,version:v.version_id};
  ws.runs.set(run.key,run);ws.last=run;paintShown(run);
  const label='v'+v.revision+tr(' backtest finished',' 回测完成');
  if(fresh){
    if($('runsFold')?.open)loadStrategyRuns();
    let text='';
    if(before&&before.revision!==v.revision&&['start','end'].every(k=>before.job.inputs[k]===job.inputs[k])&&JSON.stringify(before.job.inputs.params)===JSON.stringify(job.inputs.params)){
      const a=before.result.metrics,b=result.metrics;
      text=`v${before.revision} → v${v.revision}${tr(', same settings: return ','，相同设置下累计收益 ')}${percentShort(a.cumulative)} → ${percentShort(b.cumulative)}${tr(', trades ','，成交笔数 ')}${a.trades} → ${b.trades}`;
    }
    const idle=result.metrics.trades===0;
    say(v.id,()=>(text?`<p>${text}</p>`:'')+resultCard(run,label)+(idle?`<p>${tr('No trades were made. The signal may never have fired, or one lot of 100 shares costs more than the available cash.','这次回测没有成交。可能是信号没有触发，也可能是一手 100 股的金额超过了可用资金。')}</p>`:''));
  }else paintChat();
  paintLatest();
}

