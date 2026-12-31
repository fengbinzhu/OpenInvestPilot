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
    for(const key of ['Home','Explore','Forum','My Pilot']){
      // Developer mode only has the Explore icon, so the other entries have nowhere to go and just fade.
      const el=all('.s-item[data-do="site:'+key+'"]');
      if(el)add(key,el);else if(!compass)add(key,fold,true);else if(key==='Explore')add(key,compass,true);
    }
    add('Studio',root.querySelector('.s-mode'),true);
  }else [...$('nav').children].forEach((el,i)=>add(['Home','Explore','Forum','Studio','My Pilot'][i],el));
  return Object.keys(spots).length?spots:null;
}
function flyNav(from,into){
  const to=navSpots();
  if(!to)return;
  const names={Home:['home',tr('Home','首页')],Explore:['compass',tr('Explore','策略广场')],Forum:['users',tr('Forum','论坛')],Studio:['work',tr('Studio','工作台')],'My Pilot':['pilot',tr('My Pilot','我的领航员')]};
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
function render(){
  const leaving=document.body.classList.contains('studioOn'),flight=navSpots();
  document.querySelectorAll('.flyer,.navTip').forEach(n=>n.remove());
  $('app').inert=false;entering=null;
  $('searchDialog').close();stopScene();stopTune();miniObserver?.disconnect();listCurves.clear();++requestDay;
  clearTimeout(pollTimer);stopTracking();
  if($('versionChoice'))$('modal').close();
  const serial=++viewSerial;
  // Stay in the open section of My Pilot when the page is drawn again.
  if(page==='My Pilot'&&!pilot)openTab??=find('#app [id^=tab-][aria-pressed=true]')?.id.slice(4)||null;
  const current=page==='A-Shares'?'Explore':page==='Compare'?compareKeys.some(k=>k[0]==='b')?'My Pilot':'Explore':page;
  const menus=[['Home','home'],['Explore','compass'],['Forum','users'],['Studio','work'],['My Pilot','pilot']];
  $('nav').innerHTML=menus.map(([n,icon])=>`<button class="${n===current?'on':''}" ${n===current?'aria-current="page"':''} onclick="go('${n}')">${ic(icon)}${n}</button>`).join('');
  const name=account?.guest?tr('Guest','访客'):account?.username||'';
  $('account').className=name?'user':'guest';
  $('account').innerHTML=name?`<span class="avatar">${esc(name.slice(0,1).toUpperCase())}</span><span class="username">${esc(name)}</span>${ic('down')}`:'Log in';
  $('cta').innerHTML=(name?tr('Open Studio','进入工作台'):tr('Get started','开始使用'))+ic('arrow');
  $('footLinks').innerHTML=find('header .brand').outerHTML+[['doc','Terms','Terms'],['shield','Privacy','Privacy'],['chat','Feedback',tr('Feedback','反馈')]].map(([i,k,n])=>'<button class="sb" onclick="go(\''+k+'\')">'+ic(i)+n+'</button>').join('');
  $('account').title=name||'Log in · 登录';
  $('searchToggle').innerHTML=ic('search');paintBell();paintBasket();
  const remote=page!=='Home';
  const target=remote?'#'+page.replace(' ','-')+(pilot&&['A-Shares','Studio','My Pilot','Forum'].includes(page)?'/'+pilot:page==='Forum'&&forum.strategy?'/strategy/'+forum.strategy:page==='Compare'&&compareKeys.length?'/'+compareKeys.join(','):page==='My Pilot'&&openTab&&openTab!=='papers'?'/'+openTab:page==='Notifications'&&inboxView.name!=='all'?'/'+inboxView.name:''):'';
  const shell=remote&&page==='Studio';
  // Entering Studio keeps the old page, dimmed, until the shell can be drawn, so the menu has a place to fly to.
  if(shell&&!leaving&&flight)entering=flight;
  document.body.classList.toggle('studioOn',shell&&!entering);
  $('app').inert=!!entering;
  if(!entering)$('app').className=shell||page==='Home'?'':'wrap';
  if(leaving&&!shell)$('app').textContent='';
  if(leaving&&!shell&&flight)requestAnimationFrame(()=>{if(serial===viewSerial)flyNav(flight,false)});
  if(!shell)$('app').animate?.([{opacity:0.4,transform:'translateY(5px)'},{opacity:1,transform:'translateY(0)'}],{duration:reducedMotion.matches?0:220,easing:'ease-out'});
  if(location.hash!==target)history.pushState(null,'',target||location.pathname+location.search);
  if(!account&&membersOnly.includes(page))return showError({status:401},serial);
  if(page==='Feedback')return feedbackPage(serial);
  if(page==='Forum')return forumPage(serial);
  if(page==='Compare')return comparePage(serial);
  if(page==='Notifications')return inboxPage(serial);
  if(page==='Terms'||page==='Privacy'){$('app').innerHTML=legalPage(page);return}
  if(remote)return livePage(serial);
  $('app').innerHTML=landing();
  initScene();featured(serial);
}
function readRoute(){
  const [slug,id,about]=location.hash.slice(1).split('/');
  const link=location.hash;
  pilot=null;forum.strategy=null;
  page=['Explore','Studio','My-Pilot','A-Shares','Forum','Compare','Notifications','Terms','Privacy','Feedback'].includes(slug)?(slug==='My-Pilot'?'My Pilot':slug):'Home';
  if(page==='Compare'){
    compareKeys=validKeys(decodeURIComponent(id||''));compareView.range='All';
    // Own backtests need the account they belong to.
    if(!account&&compareKeys.some(k=>k[0]==='b')){
      const keys=compareKeys;
      page='Home';render();
      return backendAction(()=>{compareKeys=keys;go('Compare')},link);
    }
  }
  if(page==='Notifications')inboxView.name=inboxViews()[id]?id:'all';
  if(page==='My Pilot')openTab=pilotTabs.includes(id)?id:'papers';
  const known=/^[a-z0-9_-]{1,36}$/;
  if(page==='Forum'&&id==='strategy'){if(known.test(about||''))forum.strategy=about}
  else if(['Studio','My Pilot','A-Shares','Forum'].includes(page)&&!(page==='My Pilot'&&pilotTabs.includes(id))&&known.test(id||''))pilot=id;
  if(!account&&membersOnly.includes(page)){
    // Show the home page behind the login dialog and continue to the link afterwards.
    const to=page,at=pilot,about=forum.strategy;
    page='Home';pilot=forum.strategy=null;
    history.replaceState(null,'',location.pathname+location.search);
    render();
    return backendAction(()=>{pilot=at;forum.strategy=about;go(to,true)},link);
  }
  render();
}
window.addEventListener('hashchange',readRoute);
