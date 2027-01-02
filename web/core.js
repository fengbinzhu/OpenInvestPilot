// Shared helpers: storage, routing entry, icons, hints and API calls.
'use strict';
const $=id=>document.getElementById(id),esc=s=>String(s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const storage={getItem(k){try{return localStorage.getItem(k)}catch{return null}},setItem(k,v){try{localStorage.setItem(k,v)}catch{}}};
// Start the Chinese interface font with the first script. Titles can use
// the same file as navigation while the separate serif face is arriving.
if(document.documentElement.lang==='zh-CN')document.fonts?.load('400 14px "OIP Han Sans"','首页').catch(()=>{});
let page='Home',afterLogin=null;
// Unknown is distinct from a confirmed signed-out session.
let identityPending=true,identityFailed=false;
let confirmIdentity;
const identityReady=new Promise(done=>{confirmIdentity=done});
function afterIdentity(fn){
 const current=viewSerial;
 return identityReady.then(()=>{if(current===viewSerial)return fn()});
}
const membersOnly=['Studio','My Pilot','Forum','Notifications'];
function toast(s){
  const box=$('notice');
  box.textContent=s;
  // As a popover it is drawn above an open dialog.
  if(box.matches(':popover-open'))box.hidePopover();
  box.showPopover();
  clearTimeout(toast.t);toast.t=setTimeout(()=>box.hidePopover(),2600);
}
function go(n,keepPilot=false){
 if(n==='Markets'&&!keepPilot)marketSymbol=null;
 if(identityPending&&membersOnly.includes(n)&&n!=='Forum')return afterIdentity(()=>go(n,keepPilot));
 if(!account&&!identityPending&&membersOnly.includes(n))return backendAction(()=>go(n),'#'+n.replace(' ','-'));
 if(!keepPilot){pilot=null;forum.strategy=null;if(forum.drafts['']===forum.prefill)delete forum.drafts['']}
 page=n;render();scrollTo(0,0)}
$('modal').addEventListener('close',()=>{if(!account)afterLogin=null});
function hash(s){return [...s].reduce((h,c)=>(Math.imul(h,31)+c.charCodeAt(0))>>>0,17)}
const find = selector => document.querySelector(selector);
const paths={
candles:'M5 4v3m0 9v4M2.5 7h5v9h-5zM12 2v2m0 8v4M9.5 4h5v8h-5zM19 7v4m0 7v4M16.5 11h5v7h-5z',
maximize:'M9 4H4v5M15 4h5v5M4 15v5h5m6 0h5v-5',
minimize:'M9 4v5H4m11-5v5h5M4 15h5v5m6 0v-5h5',
latest:'M20 5v14M4 12h12m-6-6 6 6-6 6',
edit:'M4 20l1-4L16.500 4.500l3 3L8 19ZM14 7l3 3',
save:'M12 4v11m-5-4 5 5 5-5M4 20h16',
mail:'M4 5h16a1 1 0 0 1 1 1v12a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V6a1 1 0 0 1 1-1ZM3.500 6.500 12 13l8.500-6.500',
compare:'M12 3v18M4 8h4.500v9H4ZM15.500 5H20v12h-4.500Z',
stop:'M7 7h10v10H7Z',
image:'M4 4h16a1 1 0 0 1 1 1v14a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V5a1 1 0 0 1 1-1Zm-1 12 5-5 5 5 3-3 5 5M16.500 8.500h.01',
smile:'M22 12a10 10 0 1 1-20 0 10 10 0 0 1 20 0ZM8 14s1.500 2.500 4 2.500 4-2.500 4-2.500M9 9h.01M15 9h.01',
globe:'M22 12a10 10 0 1 1-20 0 10 10 0 0 1 20 0ZM2 12h20M12 2c3 3 4 6.500 4 10s-1 7-4 10c-3-3-4-6.500-4-10s1-7 4-10Z',
out:'M8 16 17 7M9 7h8v8',
heart:'M12 20.500 4.200 12.700a4.900 4.900 0 0 1 6.900-6.900l.9.9.9-.9a4.900 4.900 0 0 1 6.900 6.900Z',
link:'M10 14a4.500 4.500 0 0 0 6.400 0l3.200-3.200a4.500 4.500 0 0 0-6.400-6.400L12 5.600M14 10a4.500 4.500 0 0 0-6.400 0l-3.200 3.200a4.500 4.500 0 0 0 6.400 6.400l1.200-1.200',
at:'M16 12a4 4 0 1 1-8 0 4 4 0 0 1 8 0Zm0-4v5.500a2.500 2.500 0 0 0 5 0V12a9 9 0 1 0-4 7.500',
home:'M3 10 12 3l9 7v10a1 1 0 0 1-1 1h-5v-8H9v8H4a1 1 0 0 1-1-1Z',
compass:'M22 12a10 10 0 1 1-20 0 10 10 0 0 1 20 0ZM16.5 7.5l-3 6-6 3 3-6Z',
work:'m7 7-5 5 5 5m10-10 5 5-5 5M14 4l-4 16',
pilot:'M3 3h7v10H3zm11 0h7v6h-7zM3 17h7v4H3zm11-4h7v8h-7z',
search:'M18 10.5a7.5 7.5 0 1 1-15 0 7.5 7.5 0 0 1 15 0ZM16 16l5 5',
moon:'M20.8 14A9 9 0 0 1 10 3.2 9 9 0 1 0 20.8 14Z',
sun:'M17 12a5 5 0 1 1-10 0 5 5 0 1 1 10 0ZM12 2v2m0 16v2M2 12h2m16 0h2M5 5l1.4 1.4m11.2 11.2L19 19M5 19l1.4-1.4M17.6 6.4 19 5',
down:'m6 9 6 6 6-6',arrow:'M4 12h16m-7-7 7 7-7 7',back:'M20 12H4m7-7-7 7 7 7',
star:'m12 2 3.03 6.27 6.97.98-5.05 4.93L18.15 21 12 17.74 5.85 21l1.2-6.82L2 9.25l6.97-.98Z',
pause:'M9 5v14M15 5v14',play:'M6 4v16l14-8Z',close:'m6 6 12 12M6 18 18 6',check:'m4 12 5 5L20 6',copy:'M9 9h12v12H9ZM5 15H3V3h12v2',sort:'m3 8 4-4 4 4M7 4v16M13 16l4 4 4-4M17 20V4',
plus:'M12 5v14M5 12h14',bulb:'M9 18h6M10 21h4M8.5 15a6.5 6.5 0 1 1 7 0v3h-7Z',pulse:'M2 12h4l3-8 5 16 3-8h5',users:'M13 8a4 4 0 1 1-8 0 4 4 0 0 1 8 0ZM2 20c0-4 3-6 7-6s7 2 7 6M16 4.5a4 4 0 0 1 0 7M18 14.5c2.500.8 4 2.500 4 5.500',bell:'M6 16V10a6 6 0 1 1 12 0v6l2 2H4ZM10 21h4',shield:'M12 3l8 3v6c0 5-3.500 8-8 9-4.500-1-8-4-8-9V6Zm-3.500 9 2.500 2.500 4.500-5',layers:'m12 3 9 5-9 5-9-5Zm-9 9 9 5 9-5M3 16l9 5 9-5',loop:'M20 11a8 8 0 0 0-14.500-4L3 9.500M3 4v5.500h5.500M4 13a8 8 0 0 0 14.500 4l2.500-2.500M21 20v-5.500h-5.500',chat:'M4 5h16v11H9l-5 4Z',left:'m15 5-7 7 7 7',right:'m9 5 7 7-7 7',first:'M6 5v14M19 5l-8 7 8 7',last:'M18 5v14M5 5l8 7-8 7',clock:'M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0ZM12 7v5l3.500 2',alert:'M12 4 2.500 20h19ZM12 10v4m0 3v.3',reply:'M9 6 4 11l5 5M4 11h10c4 0 6 3 6 7',trash:'M4 7h16M9 7V4h6v3M6 7l1 14h10l1-14',doc:'M6 3h8l4 4v14H6ZM9 12h6M9 16h6',flag:'M5 21V4h13l-3 4 3 4H5',panel:'M4 5h16v14H4ZM9 5v14',file:'M6 3h8l4 4v14H6ZM14 3v4h4',diff:'M12 4v8M8 8h8M8 18h8',user:'M16 8a4 4 0 1 1-8 0 4 4 0 0 1 8 0ZM4 21c0-4 4-6 8-6s8 2 8 6',more:'M6 12a1 1 0 1 1-2 0 1 1 0 0 1 2 0ZM13 12a1 1 0 1 1-2 0 1 1 0 0 1 2 0ZM20 12a1 1 0 1 1-2 0 1 1 0 0 1 2 0Z',
terminal:'M3 4h18v16H3ZM7 9l3 3-3 3m6 0h4',lock:'M5 10h14v11H5zm3 0V7a4 4 0 1 1 8 0v3',info:'M22 12a10 10 0 1 1-20 0 10 10 0 0 1 20 0ZM12 11v5m0-9v.3',trend:'M3 17l6-6 4 4 8-9m-6 0h6v6',up:'M12 20V4M6 10l6-6 6 6',desc:'M12 4v16m-6-6 6 6 6-6', chart:'M4 3v17h17M8 14l4-5 3 3 6-7',sliders:'M4 7h4m4 0h8M4 17h8m4 0h4M12 7a2 2 0 1 1-4 0 2 2 0 0 1 4 0ZM16 17a2 2 0 1 1-4 0 2 2 0 0 1 4 0Z'};
function ic(n){return '<svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><path d="'+paths[n]+'"/></svg>'}

const colors=['#0b8a74','#7a63b8','#3d7ea6','#c9743a','#5e7f3f','#b0527a'];
const marks=[
'<path d="M2 25 14 5h6L8 25zm10 0L23 7l3.5 6L19 25zm11 0 5.5-9 3.5 9z"/>',
'<path d="m16 2 15 8-15 8L1 10zM1 14l15 8 15-8v4l-15 8-15-8zm0 8 15 8 15-8v3l-15 8-15-8z"/>',
'<path d="M16 2 29 7v9q-2 10-13 15Q5 26 3 16V7z"/><path d="M16 7v18q8-6 8-11v-4Z" fill="white" opacity=".8"/>',
'<path d="M4 27V15h5v12zm9 0V8h6v19zm10 0V3h6v24z"/>',
'<path d="M16 2a14 14 0 1 0 14 14H16zm4 0v10h10A12 12 0 0 0 20 2Z"/>',
'<path d="M16 1 31 16 16 31 1 16Zm0 8-7 7 7 7 7-7Z" fill-rule="evenodd"/>'];
function tile(i){return '<span class="tile" style="--c:'+colors[i]+'"><svg viewBox="0 0 33 34" fill="currentColor">'+marks[i]+'</svg></span>'}
// Hover, focus or tap hints. Icons carry the wording, so pages stay short.
const tip=(icon,text,cls='',label='')=>`<span class="tip ${cls}" tabindex="0" role="note" aria-label="${esc(text)}" data-tip="${esc(text)}">${ic(icon)}${label}</span>`;
const iconButton=(icon,text,act,cls='')=>`<button type="button" class="ib ${cls}" data-tip="${esc(text)}" aria-label="${esc(text)}" onclick="${act}">${ic(icon)}</button>`;
let tipFor=null,tipPinned=false;
function hideTip(){$('hint')?.remove();tipFor=null;tipPinned=false}
function positionTip(box){
  if(!box||!tipFor.isConnected)return hideTip();
  const rect=tipFor.getBoundingClientRect();
  if(rect.bottom<=0||rect.top>=innerHeight||rect.right<=0||rect.left>=innerWidth){
    if(!tipPinned||box.style.top)return hideTip();
    box.hidden=true;return;
  }
  box.hidden=false;
  const left=Math.max(8,Math.min(innerWidth-box.offsetWidth-8,rect.left+rect.width/2-box.offsetWidth/2));
  const above=rect.top-box.offsetHeight-8;
  box.style.left=left+'px';
  box.style.top=(above>8?above:rect.bottom+8)+'px';
}
function showTip(el,pin=false){
  if(el===tipFor){tipPinned||=pin;return}
  hideTip();
  const text=el.dataset.tip;
  if(!text)return;
  tipFor=el;tipPinned=pin;
  const box=document.createElement('div');
  box.id='hint';box.setAttribute('role','tooltip');box.textContent=text;
  (el.closest('dialog')||document.body).append(box);
  positionTip(box);
}
// Update the open tooltip in place, including a pinned touch or keyboard hint.
function updateHint(el,text){
  el.dataset.tip=text;
  el.setAttribute('aria-description',text);
  if(tipFor!==el)return;
  const box=$('hint');
  if(box){box.textContent=text;positionTip(box)}
}
function tipTarget(e){
  const el=e.target.closest?.('[data-tip],.ib[title],.round[title],.sceneBtn[title]');
  if(el?.title){el.dataset.tip=el.title;if(!el.getAttribute('aria-label'))el.setAttribute('aria-label',el.title);el.removeAttribute('title')}
  return el;
}
function hoverTip(event){
  if(event.pointerType==='touch')return;
  const el=tipTarget(event);
  if(el)showTip(el);else if(tipFor)hideTip();
}
document.addEventListener('pointerover',event=>{if(!tipPinned)hoverTip(event)});
document.addEventListener('pointermove',event=>{
  if(tipPinned&&(event.movementX||event.movementY)&&!tipFor.contains(event.target))hoverTip(event);
});
document.addEventListener('focusin',event=>{
  const el=tipTarget(event);
  // Moving focus can queue a scroll from the previous target. Follow the
  // focused control through that scroll, just as we do for tap hints.
  if(el?.matches('.tip,:focus-visible'))showTip(el,true);
});
document.addEventListener('focusout',hideTip);
document.addEventListener('click',event=>{
  const target=event.target.closest?.('.tip[data-tip]');
  if(target){event.preventDefault();showTip(target,true)}
});
document.addEventListener('pointerdown',e=>{if(!e.target.closest?.('.tip'))hideTip()});
document.addEventListener('scroll',()=>{
  if(!tipFor)return;
  if(tipPinned)positionTip($('hint'));else hideTip();
},{passive:true,capture:true});
document.addEventListener('keydown',e=>{if(e.key==='Escape')hideTip()});

function spark(arr,c,fill=true,mark=null){
 if(arr.length===1)arr=[arr[0],arr[0]];
 let k='shade'+sparkId++,max=Math.max(...arr),min=Math.min(...arr),d=arr.map((v,i)=>(i?'L':'M')+(i/(arr.length-1)*160).toFixed(2)+' '+(47-42*(v-min)/(max-min||1)).toFixed(2)).join(' ');
 return '<svg class="spark" viewBox="0 0 160 52" preserveAspectRatio="none" aria-hidden="true"><defs><linearGradient id="'+k+'" x2="0" y2="1"><stop stop-color="'+c+'" stop-opacity=".19"/><stop offset="1" stop-color="'+c+'" stop-opacity="0"/></linearGradient></defs>'+(fill?'<path d="'+d+'V52H0Z" fill="url(#'+k+')"/>':'')+'<path d="'+d+'" stroke="'+c+'" fill="none" stroke-width="'+(fill?1.8:1.45)+'" stroke-linejoin="round" vector-effect="non-scaling-stroke"/>'+(mark>0&&mark<1?'<rect class="oosZone" x="'+(mark*160).toFixed(2)+'" y="0" width="'+((1-mark)*160).toFixed(2)+'" height="52"/><path class="oosMark" d="M'+(mark*160).toFixed(2)+' 0V52" vector-effect="non-scaling-stroke"/>':'')+'</svg>'
}

let account=null, pilot=null, pilotCatalog=[], activeRun=null, pollTimer, viewSerial=0, requestDay=0;
const tr=(en,zh)=>currentLang==='en'?en:zh;
const percent=n=>(n*100).toFixed(3)+'%';
const stateLabel=s=>({cancelled:tr('Cancelled','已取消'),queued:tr('Queued','排队中'),running:tr('Running','运行中'),failed:tr('Failed','失败'),succeeded:tr('Succeeded','已完成')})[s];

function marketLabel(market){
  return market==='AShareETF'?tr('A-share ETF','A股ETF'):tr('A-shares','A股');
}
function tagLabel(tag){return tag==='ETF'?marketLabel('AShareETF'):tag}
// Home, Explore and the forum can overlap when someone navigates during
// startup. Reuse only in-flight reads, never a previous session's result.
const initialReads=new Map();
async function api(path,body,method='POST'){
  const stop=busyButton(actionButton);
  const share=identityPending&&body===undefined&&['/daily','/strategies'].includes(path);
  const request=share&&initialReads.get(path)||sendRequest(path,body,method);
  if(share)initialReads.set(path,request);
  try{return await request}
  finally{
    if(share&&initialReads.get(path)===request)initialReads.delete(path);
    stop();
  }
}
async function sendRequest(path,body,method){
  const session=account;
  const r=await fetch('/api'+path,body===undefined?{cache:path.endsWith('/shared')||path==='/daily'||path.split('?')[0]==='/strategies'?'no-cache':'no-store'}:{
    method,headers:{'X-OIP':'browser',...(body===null?{}:{'Content-Type':'application/json'})},
    body:body===null?undefined:JSON.stringify(body)
  });
  if(r.status===204)return;
  const data=r.ok?await r.json():await r.json().catch(()=>({}));
  // A response belonging to a previous session cannot sign the new one out.
  if(r.status===401&&session===account)sessionLost();
  if(r.status===202)loadAlerts();  // A task was queued
  if(!r.ok){
    const detail=r.status===429&&data.detail_zh?tr(data.detail,data.detail_zh):data.detail==='End date includes an unpublished trading day'
      ?tr(data.detail,'结束日期含未更新的交易日，请选择更早的日期。'):data.detail;
    throw Object.assign(new Error(detail||('HTTP '+r.status)),{status:r.status,data});
  }
  if(path.startsWith('/strategies')){
    for(const entry of Array.isArray(data)?data:[data]){
      if(!entry?.en)continue;
      entry.searchNames=[entry.name,entry.en.name,...entry.tags,...entry.en.tags];
      if(currentLang==='en')Object.assign(entry,entry.en);
    }
  }
  return data;
}

// Share one delayed placeholder per destination. Superseded views can
// cancel immediately. A visible placeholder stays for one stable paint.
const loadingHosts=new WeakMap();
function stopLoading(host){
  loadingHosts.get(host)?.cancel();
}
function placeholder(kind){
  if(kind==='posts')return '<div class="loadPost"><i></i><b></b><b></b></div>'.repeat(3);
  if(kind==='detail')return '<div class="loadTitle"></div><div class="loadMetrics">'+
    '<i></i>'.repeat(4)+'</div><div class="loadGraph"></div>';
  if(kind==='editor')return '<div class="loadEditor">'+'<b></b>'.repeat(8)+'</div>';
  return '<div class="loadRow"><i></i><b></b><b></b><b></b><b></b></div>'.repeat(kind==='compact'?3:6);
}
function loadingState(host,kind='rows',markup='',slot=host){
  stopLoading(host);
  const pane=document.createElement('div');
  pane.className='oipLoad load-'+kind;
  pane.innerHTML=`<span class="oipReader" role="status">${tr('Loading','加载中')}</span><div aria-hidden="true">${markup||placeholder(kind)}</div>`;
  slot.replaceChildren(pane);host.setAttribute('aria-busy','true');
  let shown=null,linger,promise,resolve;
  const timer=setTimeout(()=>{
    if(pane.isConnected){shown=performance.now();pane.classList.add('visible')}
  },150);
  function cancel(){
    clearTimeout(timer);clearTimeout(linger);
    if(loadingHosts.get(host)?.cancel===cancel){
      host.removeAttribute('aria-busy');loadingHosts.delete(host);
    }
    pane.remove();resolve?.();
  }
  function finish(){
    if(promise)return promise;
    clearTimeout(timer);
    const delay=shown===null||!pane.isConnected?0:Math.max(0,300-(performance.now()-shown));
    if(!delay){cancel();return Promise.resolve()}
    promise=new Promise(done=>{resolve=done;linger=setTimeout(cancel,delay)});
    return promise;
  }
  loadingHosts.set(host,{cancel,finish});
  return finish;
}

// Capture the initiating control for the current UI event only. Polling
// and background requests never select a button via document.activeElement.
let actionButton=null;
const pendingButtons=new WeakMap();
function noteButton(event){
  const target=event.submitter||event.target.closest?.('button');
  actionButton=target?.matches('button')?target:null;
  setTimeout(()=>{if(actionButton===target)actionButton=null},0);
}
document.addEventListener('click',noteButton,true);
document.addEventListener('submit',noteButton,true);
function busyButton(el){
  if(!el?.isConnected)return ()=>{};
  let state=pendingButtons.get(el);
  if(!state){
    const width=el.offsetWidth,color=getComputedStyle(el).color;
    state={uses:0,was:el.getAttribute('aria-busy'),shown:null};
    state.timer=setTimeout(()=>{
      if(!el.isConnected)return;
      state.shown=performance.now();
      el.style.setProperty('--button-width',width+'px');
      el.style.setProperty('--button-color',color);
      el.classList.add('oipWaiting');
    },150);
    pendingButtons.set(el,state);el.setAttribute('aria-busy','true');
  }
  clearTimeout(state.linger);state.uses++;
  return ()=>{
    if(--state.uses)return;
    clearTimeout(state.timer);
    function reset(){
      el.classList.remove('oipWaiting');el.style.removeProperty('--button-width');el.style.removeProperty('--button-color');
      if(state.was===null)el.removeAttribute('aria-busy');else el.setAttribute('aria-busy',state.was);
      pendingButtons.delete(el);
    }
    if(state.shown===null)reset();
    else state.linger=setTimeout(reset,Math.max(0,300-(performance.now()-state.shown)));
  };
}
