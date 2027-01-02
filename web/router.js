// Header navigation and page rendering.
'use strict';
// The site menu lives in the header, and in the sidebar inside Studio. It flies between the two so nobody loses it.
let entering=null;
function navSpots(){
  const inside=document.body.classList.contains('studioOn'),spots={},shown=n=>n&&n.getClientRects().length>0;
  const add=(key,el,merged=false)=>{
    if(!shown(el))return;
    const range=document.createRange();range.selectNodeContents(el);
    const box=merged?el.getBoundingClientRect():range.getBoundingClientRect(),icon=el.querySelector('svg');
    spots[key]={el,merged,x:box.left-(!merged&&!shown(icon)?27:0),y:box.top+box.height/2,w:box.width};
  };
  if(inside){
    const root=$('studio');
    if(!root)return null;
    const all=q=>[...root.querySelectorAll(q)].find(shown),compass=all('.s-act [data-do="site:Explore"]'),fold=all('[data-do=fold]');
    for(const key of ['Home','Explore','Markets','Forum','My Pilot']){
      // The developer rail has compact icons instead of labels.
      const el=all('.s-item[data-do="site:'+key+'"]');
      if(el)add(key,el);else if(!compass)add(key,fold,true);else add(key,all('.s-act [data-do="site:'+key+'"]'),true);
    }
    add('Studio',root.querySelector('.s-mode'),true);
  }else [...$('nav').children].forEach((el,i)=>add(['Home','Explore','Markets','Forum','Studio','My Pilot'][i],el));
  return Object.keys(spots).length?spots:null;
}
function flyNav(from,into){
  const to=navSpots();
  if(!to)return;
  const names={Home:['home',tr('Home','首页')],Explore:['compass',tr('Explore','策略广场')],Markets:['candles',tr('Markets','行情')],Forum:['users',tr('Forum','论坛')],Studio:['work',tr('Studio','工作台')],'My Pilot':['pilot',tr('My Pilot','我的领航员')]};
  const calm=reducedMotion.matches||!document.body.animate,time=720;
  let last=0;
  if(!calm){
    if(into){
      find('.s-top').animate([{opacity:0},{opacity:1}],{duration:350});
      find('.s-main').animate([{opacity:0,transform:'translateY(10px)'},{opacity:1,transform:'none'}],{duration:450,easing:'ease-out'});
      for(const n of document.querySelectorAll('.s-rail,.s-act'))n.animate([{opacity:0,transform:'translateX(-30px)'},{opacity:1,transform:'none'}],{duration:420,easing:'cubic-bezier(.2,.75,.2,1)'});
    }else find('header').animate([{opacity:0},{opacity:1}],{duration:350});
    Object.keys(names).forEach((key,i)=>{
      const a=from[key],b=to[key];
      if(!a||!b)return;
      const delay=i*55,opts={duration:time,delay,fill:'both'},outer=document.createElement('div'),inner=document.createElement('div');
      last=Math.max(last,delay+time);
      outer.className='flyer';outer.setAttribute('aria-hidden','true');
      inner.innerHTML=ic(names[key][0])+'<span>'+names[key][1]+'</span>';
      outer.append(inner);document.body.append(outer);
      const spot=p=>p.merged?[p.x+p.w/2-inner.offsetWidth/2,p.y]:[Math.max(4,p.x-12),p.y],[ax,ay]=spot(a),[bx,by]=spot(b);
      // Separate easing per axis bends the straight line into an arc.
      outer.animate([{transform:`translateX(${ax}px)`},{transform:`translateX(${bx}px)`}],{...opts,easing:into?'cubic-bezier(.3,.1,.2,1)':'cubic-bezier(.65,0,.4,1)'});
      inner.animate([{transform:`translateY(${ay-17}px)`},{transform:`translateY(${by-17}px)`}],{...opts,easing:into?'cubic-bezier(.65,0,.4,1)':'cubic-bezier(.3,.1,.2,1)'});
      inner.animate([{opacity:a.merged?0:1,scale:a.merged?.4:1},{opacity:1,scale:1.06,offset:.5},{opacity:b.merged?0:1,scale:b.merged?.4:1}],opts).onfinish=()=>outer.remove();
      if(!b.merged){
        b.el.animate([{opacity:0},{opacity:0}],{duration:delay+time});
        if(into)b.el.animate([{backgroundColor:'var(--tint)'},{backgroundColor:'transparent'}],{duration:1500,delay:delay+time,easing:'ease-out'});
      }
    });
  }
  if(into)setTimeout(()=>navTip(to),last);
}
function navTip(spots){
  const spot=spots.Home,el=spot?.el;
  if(!el?.isConnected||localStorage.getItem('oip-nav-tip'))return;
  localStorage.setItem('oip-nav-tip','1');
  const tip=document.createElement('div'),box=el.getBoundingClientRect(),below=el.dataset.do==='fold';
  tip.className='navTip'+(below?' below':'');tip.setAttribute('role','status');
  tip.innerHTML=ic(below?'panel':'compass')+(spot.merged?tr('Site menu is in here','网站导航收在这里'):tr('The site menu is here now','网站导航移到这里了'));
  tip.style.left=(below?box.left:box.right+12)+'px';tip.style.top=(below?box.bottom+10:box.top+box.height/2-19)+'px';
  document.body.append(tip);
  const close=()=>{tip.remove();document.removeEventListener('pointerdown',close)};
  document.addEventListener('pointerdown',close);setTimeout(close,7000);
}
let marketView=null,marketSymbol=null,marketStyles;
const validMarketCode=code=>/^(?:SH|SZ)\.[0-9]{6}$/i.test(code)&&!/^(?:sh\.000|sz\.399)/i.test(code);
let scripts;
function chartLibrary(){
  if(!scripts)scripts=new Promise((resolve,reject)=>{
    const script=document.createElement('script');
    script.src='/web/vendor/lightweight-charts-5.4.0/lightweight-charts.standalone.production.js';
    script.integrity='sha256-xGyM8Ozm27LIJyIKw8T1MLg5dms/h+xgTG5KRYf0jL0=';
    script.onload=()=>window.LightweightCharts?.version()==='5.4.0'?resolve(window.LightweightCharts):script.onerror();
    script.onerror=()=>{scripts=null;script.remove();reject()};
    document.head.append(script);
  });
  return scripts;
}

let marketModules;
function marketSheet(){
  if(!marketStyles)marketStyles=new Promise((resolve,reject)=>{
    const styles=document.createElement('link');
    styles.rel='stylesheet';styles.href='/web/markets.css';
    styles.onload=resolve;
    styles.onerror=()=>{marketStyles=null;styles.remove();reject()};
    document.head.append(styles);
  });
  return marketStyles;
}
function prepareMarkets(){
  marketSheet();
  if(!marketModules){
    // Let dependent modules and the verified local bundle share a network trip.
    for(const file of ['candles','market-data','market-info','market-line','market-inspect']){
      const link=document.createElement('link');
      link.rel='modulepreload';link.href='/web/'+file+'.js';document.head.append(link);
    }
    marketModules=import('/web/markets.js').catch(error=>{marketModules=null;throw error});
  }
  chartLibrary().catch(()=>{});
  return Promise.all([marketModules,marketStyles]);
}
function warmMarkets(e){
  if(e.pointerType==='touch'||navigator.connection?.saveData||matchMedia('(prefers-reduced-data: reduce)').matches)return;
  if(e.target.closest?.('[data-market-nav],[data-do="site:Markets"]'))prepareMarkets().catch(()=>{});
}
document.addEventListener('pointerover',warmMarkets);
document.addEventListener('focusin',warmMarkets);
async function openMarkets(serial,options){
  if(!marketSymbol){
    const saved=history.state?.overview;
    const app=$('app'),finish=loadingState(app,'detail');
    const controller=new AbortController();
    marketView={options:()=>null,dispose:()=>controller.abort()};
    const first=fetch('/api/markets/overview?market='+(saved?.venue==='AShareETF'?'AShareETF':'AShare'),{signal:controller.signal}).catch(()=>null);
    try{
      const [module]=await Promise.all([import('/web/market-overview.js'),marketSheet()]);
      if(serial!==viewSerial)return;
      marketView=module.mountOverview(app,saved,first,finish,controller);
    }catch{
      await finish();
      if(serial===viewSerial)showError(new Error(tr('Markets unavailable','行情暂不可用')),serial);
    }
    return;
  }
  const finish=loadingState($('app'),'detail');
  try{
    const [{mountMarkets}]=await prepareMarkets();
    await finish();
    if(serial===viewSerial)marketView=mountMarkets($('app'),marketSymbol,options);
  }catch{
    await finish();
    if(serial===viewSerial)$('app').innerHTML=`<p>${tr('Chart unavailable.','行情暂不可用。')} <button class="sb" onclick="location.reload()">${tr('Retry','重试')}</button></p>`;
  }
}
function paintAccount(){
  const button=$('account'),cta=$('cta');
  if(identityPending){
    button.disabled=!identityFailed;
    button.setAttribute('aria-busy',String(!identityFailed));
    button.textContent=identityFailed?tr('Retry','重试'):'';
    button.setAttribute('aria-label',identityFailed?tr('Retry sign-in check','重新检查登录状态'):tr('Loading','加载中'));
    return;
  }
  for(const el of [button,cta]){
    el.disabled=false;
    el.removeAttribute('aria-busy');
    el.removeAttribute('data-pending');
    el.removeAttribute('aria-label');
  }
  const name=displayName(account);
  button.className=name?'user':'guest';
  button.innerHTML=name?`<span class="avatar">${esc(name.slice(0,1).toUpperCase())}</span><span class="username">${esc(name)}</span>${ic('down')}`:tr('Log in','登录');
  button.title=name||'Log in · 登录';
  cta.innerHTML=(name?tr('Open Studio','进入工作台'):tr('Get started','开始使用'))+ic('arrow');
  paintBell();
}
function pageMetadata(){
  const labels={
    'A-Shares':tr('Strategy details','策略详情'),Compare:tr('Compare','对比'),
    Notifications:tr('Notifications','提醒'),Privacy:tr('Privacy Policy','隐私说明'),
    Terms:tr('Terms of Use','使用条款'),Feedback:tr('Feedback','反馈'),
    Missing:tr('Page not found','页面不存在')
  };
  const name=labels[page]||tr(page,zh[page]);
  document.title=name+' · OpenInvestPilot';
  const description=document.querySelector('meta[name=description]');
  description.content=page==='Home'?homeTitle()+' · '+homeSubtitle():
    currentLang==='en'?description.dataset.en:description.dataset.zh;
  for(const tag of document.querySelectorAll('meta[property="og:title"],meta[name="twitter:title"]'))tag.content=document.title;
  for(const tag of document.querySelectorAll('meta[property="og:description"],meta[name="twitter:description"]'))tag.content=description.content;
}
async function render(){
  pageMetadata();
  pendingFollows.clear();
  stopLoading($('app'));
  const marketOptions=page==='Markets'?(marketView?.options()||history.state?.marketOptions):null;
  marketView?.dispose();marketView=null;
  const leaving=document.body.classList.contains('studioOn'),flight=navSpots();
  document.querySelectorAll('.flyer,.navTip').forEach(n=>n.remove());
  $('app').inert=false;entering=null;
  $('searchDialog').close();stopScene();stopTune();++requestDay;
  clearTimeout(pollTimer);stopTracking();
  if($('versionChoice'))$('modal').close();
  const serial=++viewSerial;
  // Stay in the open section of My Pilot when the page is drawn again.
  if(page==='My Pilot'&&!pilot)openTab??=find('#app [id^=tab-][aria-pressed=true]')?.id.slice(4)||null;
  const current=page==='A-Shares'?'Explore':page==='Compare'?compareKeys.some(k=>k[0]==='b')?'My Pilot':'Explore':page;
  const menus=[['Home','home'],['Explore','compass'],['Markets','candles'],['Forum','users'],['Studio','work'],['My Pilot','pilot']];
  $('nav').innerHTML=menus.map(([n,icon])=>`<button ${n==='Markets'?'data-market-nav':''} class="${n===current?'on':''}" ${n===current?'aria-current="page"':''} onclick="go('${n}')">${ic(icon)}${n}</button>`).join('');
  paintAccount();
  $('footLinks').innerHTML=find('header .brand').outerHTML+
    `<a href="/terms">${ic('doc')}${tr('Terms','使用条款')}</a>
     <a href="/privacy">${ic('shield')}${tr('Privacy','隐私说明')}</a>
     <button class="sb" onclick="go('Feedback')">${ic('chat')}${tr('Feedback','反馈')}</button>`;
  delete document.documentElement.dataset.choosingLanguage;
  $('searchToggle').innerHTML=ic('search');paintBasket();
  const remote=page!=='Home';
  const target=remote?'#'+page.replace(' ','-')+(page==='Markets'&&marketSymbol?'/'+marketSymbol:pilot&&['A-Shares','Studio','My Pilot','Forum'].includes(page)?'/'+pilot:page==='Forum'&&forum.strategy?'/strategy/'+forum.strategy:page==='Compare'&&compareKeys.length?'/'+compareKeys.join(','):page==='My Pilot'&&openTab&&openTab!=='papers'?'/'+openTab:page==='Notifications'&&inboxView.name!=='all'?'/'+inboxView.name:''):'';
  const shell=remote&&page==='Studio';
  // Keep the header until the new Studio shell can receive its navigation.
  if(shell&&!leaving&&flight)entering=flight;
  document.body.classList.toggle('studioOn',shell&&!entering&&!identityPending);
  $('app').inert=!!entering;
  if(!entering)$('app').className=shell||page==='Home'?'':'wrap';
  if(leaving&&!shell)$('app').textContent='';
  if(leaving&&!shell&&flight)requestAnimationFrame(()=>{if(serial===viewSerial)flyNav(flight,false)});
  if(!shell&&serial>1)$('app').animate?.([{opacity:0.4,transform:'translateY(5px)'},{opacity:1,transform:'translateY(0)'}],{duration:reducedMotion.matches?0:220,easing:'ease-out'});
  if(page==='Missing'){
    $('app').innerHTML=`<article class="publicDoc missingPage"><strong>404</strong><h1>${tr('Page not found','页面不存在')}</h1><a href="/">${tr('Back to home','返回首页')}</a></article>`;
    return;
  }
  if(location.hash!==target)history.pushState(null,'',target||location.pathname+location.search);
  if(page==='Forum'&&!pilot)return forumPage(serial);
  const privateRoute=membersOnly.includes(page)||(page==='Compare'&&compareKeys.some(key=>key[0]==='b'));
  if(identityPending&&(privateRoute||page==='A-Shares'||page==='Feedback')){
    // The main view is already in place. Only continue this route if it
    // hasn't been superseded while access was being checked.
    const live=['Studio','My Pilot','A-Shares'].includes(page);
    const finish=loadingState($('app'),page==='Studio'?'editor':pilot||page==='Compare'?'detail':'rows');
    await identityReady;
    if(serial!==viewSerial)return;
    if(live&&(!privateRoute||account))return livePage(serial,false,finish);
    await finish();
    if(serial!==viewSerial)return;
    if(privateRoute&&!account)return readRoute();
  }
  if(!account&&privateRoute)return showError({status:401},serial);
  if(page==='Markets')return openMarkets(serial,marketOptions);
  if(page==='Feedback')return feedbackPage(serial);
  if(page==='Forum')return forumPage(serial);
  if(page==='Compare')return comparePage(serial);
  if(page==='Notifications')return inboxPage(serial);
  if(page==='Terms'||page==='Privacy')return legalPage(page,serial);
  if(remote)return livePage(serial);
  $('app').innerHTML=landing();
  if(serial===1)find('.home').classList.add('firstVisit');
  initScene();featured(serial);
}
function readRoute(){
  const [slug,id,about]=location.hash.slice(1).split('/');
  const link=location.hash;
  pilot=null;forum.strategy=null;
  page=['Explore','Markets','Studio','My-Pilot','A-Shares','Forum','Compare','Notifications','Terms','Privacy','Feedback'].includes(slug)?(slug==='My-Pilot'?'My Pilot':slug):!slug||slug==='Home'?'Home':'Missing';
  if(page==='Compare'){
    compareKeys=validKeys(decodeURIComponent(id||''));compareView.range='All';
    // Own backtests need the account they belong to.
    if(!identityPending&&!account&&compareKeys.some(k=>k[0]==='b')){
      const keys=compareKeys;
      page='Home';render();
      return backendAction(()=>{compareKeys=keys;go('Compare')},link);
    }
  }
  if(page==='Markets')marketSymbol=validMarketCode(id)?id.toUpperCase():null;
  if(page==='Notifications')inboxView.name=inboxViews()[id]?id:'all';
  if(page==='My Pilot')openTab=pilotTabs.includes(id)?id:'papers';
  const known=/^[a-z0-9_-]{1,36}$/;
  if(page==='Forum'&&id==='strategy'){if(known.test(about||''))forum.strategy=about}
  else if(['Studio','My Pilot','A-Shares','Forum'].includes(page)&&!(page==='My Pilot'&&pilotTabs.includes(id))&&known.test(id||''))pilot=id;
  if(!identityPending&&!account&&membersOnly.includes(page)){
    // Show the home page behind the login dialog and continue to the link afterwards.
    const to=page,at=pilot,about=forum.strategy;
    page='Home';pilot=forum.strategy=null;
    history.replaceState(null,'',location.pathname+location.search);
    render();
    return backendAction(()=>{pilot=at;forum.strategy=about;go(to,true)},link);
  }
  const saved=history.state?.marketReturn;
  const ready=render();
  if(saved&&saved.hash===location.hash)restoreInstrument(saved,ready,viewSerial);
}
window.addEventListener('hashchange',readRoute);

// Preserve the selected trading day and the clicked row's position, including
// tables inside expanded signal panels. Modified clicks still open a normal link.
document.addEventListener('click',event=>{
  const link=event.target.closest('a[data-instrument]');
  if(!link||event.defaultPrevented||event.metaKey||event.ctrlKey||event.altKey||event.shiftKey||event.button)return;
  const code=link.dataset.instrument;
  if(!validMarketCode(code))return;
  event.preventDefault();event.stopPropagation();
  const peers=[...document.querySelectorAll(`a[data-instrument="${code}"]`)];
  const day=$('dayPicker')?.value,box=link.closest('.scroll,details p');
  const saved={hash:location.hash,day,code,ordinal:peers.indexOf(link),top:link.getBoundingClientRect().top,y:scrollY,
    opened:[...$('app').querySelectorAll('details')].flatMap((el,i)=>el.open?[i]:[]),
    wallet:link.closest('[data-pane]')?.dataset.pane,
    logged:link.closest('#walletLog')?walletView.items.length:0,
    left:box?.scrollLeft||0,scroll:box?.scrollTop||0};
  history.replaceState({...history.state,marketReturn:saved},'',location.href);
  marketSymbol=code;
  go('Markets',true);
},true);
async function restoreInstrument(saved,ready,serial){
  await ready;
  if(serial!==viewSerial)return;
  if(saved.wallet&&$('walletChart')){
    await walletView.ready;
    if(serial!==viewSerial)return;
    if(walletView.tab!==saved.wallet)await walletTab(saved.wallet);
    // A trade can be several pages into the history. Restore only the pages
    // that were actually open, and stop immediately on navigation or an error.
    while(serial===viewSerial&&walletView.items.length<Math.min(saved.logged,walletView.count)){
      const previous=walletView.items.length;
      await walletLog();
      if(walletView.items.length===previous)break;
    }
  }
  if(serial!==viewSerial)return;
  if(saved.day&&$('dayPicker')&&activeRun?.curve){
    const i=activeRun.curve.findIndex(p=>p.date===saved.day);
    if(i>=0)await selectDay(i);
  }
  if(serial!==viewSerial)return;
  $('app').querySelectorAll('details').forEach((el,i)=>{if(saved.opened.includes(i))el.open=true});
  // The view entrance moves the whole app a few pixels. Measure after it
  // settles so repeated round trips do not gradually shift the selected row.
  await Promise.allSettled($('app').getAnimations().map(a=>a.finished));
  await new Promise(requestAnimationFrame);
  if(serial!==viewSerial)return;
  const links=document.querySelectorAll(`a[data-instrument="${saved.code}"]`);
  const target=links[saved.ordinal];
  if(target){
    const box=target.closest('.scroll,details p');
    if(box){box.scrollLeft=saved.left;box.scrollTop=saved.scroll}
    target.focus({preventScroll:true});
    scrollTo({top:scrollY+target.getBoundingClientRect().top-saved.top,behavior:'instant'});
  }else scrollTo({top:saved.y,behavior:'instant'});
  history.replaceState({...history.state,marketReturn:null},'',location.href);
}
