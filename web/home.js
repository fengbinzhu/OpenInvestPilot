// Home page and decorative motion.
'use strict';
const institutions=[
  ['National University of Singapore','nus.jpg'],
  ['Nanyang Technological University','ntu.png'],
  ['Singapore Management University','smu.png'],
  ['NExT Research Center','next.png'],
  ['Asian Institute of Digital Finance','aidf.jpg'],
  ['Hefei University of Technology','hfut.jpg'],
  ['University of Science and Technology of China','ustc.jpg'],
  ['Fudan University','fudan.jpg'],
  ['Tsinghua University','tsinghua.svg'],
  ['Peking University','pku.png'],
  ['Renmin University of China','ruc.svg'],
  ['The University of Hong Kong','hku.png'],
];
const homeSteps=()=>[['bulb',tr('Idea','想法'),"go('Studio')"],['work',tr('Code','代码'),"go('Studio')"],['chart',tr('Backtest','回测'),"go('Studio')"],['pulse',tr('Simulate','模拟'),"go('My Pilot')"],['users',tr('Share','分享'),"browseMarket()"]];
const creedText=()=>tr('Start with an idea. Write it as code. Test it on history. Then let simulated trading prove it.','从一个想法开始，写成代码，用历史数据检验，再交给模拟交易证明。');
const homeTitle=()=>tr('Your Personal AI-Native Investment Pilot','为每个人打造专属的 AI 原生投资助手');
const homeSubtitle=()=>tr('From Democratizing Investment Access to Democratizing Investment Outcomes.','从投资机会平权到投资收益平权');
function landing(){
 const title=homeTitle(),split=title.indexOf(currentLang==='en'?' Investment':' AI');
 const head=(icon,label,extra=ic('arrow'))=>`<span class="head">${ic(icon)}${label}${extra}</span>`;
 const words=currentLang==='en'?creedText().split(/(?<= )/):[...creedText()];
 const logos=institutions.map(([n,file])=>`<div class="mark"><img src="/web/institutions/${file}" alt="" loading="lazy" decoding="async" fetchpriority="low" onerror="this.hidden=true"><strong>${n}</strong></div>`).join('');
 return `<div class="home"><section class="hero"><canvas id="field" aria-hidden="true"></canvas>
 <div class="heroText"><h1><span>${title.slice(0,split)}</span> <span>${title.slice(split+1)}</span></h1>
  <p class="heroSubtitle">${homeSubtitle()}</p>
  <form class="askBox" id="askForm"><input id="askInput" aria-label="${tr('Your idea','策略想法')}" placeholder="${tr('Describe an idea to test','描述想验证的策略想法')}"><button aria-label="${tr('Continue in Studio','去工作台继续')}" title="${tr('Continue in Studio','去工作台继续')}">${ic('up')}</button></form>
  <div class="quick"><button onclick="browseMarket()">${ic('compass')}${tr('Explore','策略广场')}</button><button onclick="go('Studio')">${ic('work')}${tr('Studio','工作台')}</button><button onclick="go('My Pilot')">${ic('pulse')}${tr('Simulate','模拟交易')}</button><button onclick="quickSearch()">${ic('search')}${tr('Search','搜索')}</button></div></div>
 <div class="heroFoot"><div id="heroPreview"></div><button class="heroCard" id="heroCard" hidden></button><div class="pager" id="pager"></div><button class="sceneBtn" onclick="toggleScene()" title="${tr('Play or pause','播放或暂停')}" aria-label="${tr('Play or pause','播放或暂停')}">${ic(paused?'play':'pause')}</button></div></section>
 <section class="band"><div class="wrap"><div class="flow reveal">${homeSteps().map(([i,n,act])=>`<button onclick="${act}"><i>${ic(i)}</i>${n}</button>`).join('')}</div></div></section>
 <section class="band"><div class="wrap"><h2 class="reveal">${tr('One workbench','一个工作台，全部搞定')}</h2><div class="bento">
  <button class="wide night reveal" id="demoBacktest" onclick="go('Studio')">${head('chart',tr('Backtest','历史回测'))}<span class="demoCurve"></span></button>
  <button class="mid reveal" onclick="go('Studio')">${head('work',tr('Code','策略代码'))}<code class="demoCode" id="demoCode" aria-label="${tr('Sample code','示意代码')}"></code></button>
  <button class="reveal" onclick="go('My Pilot')">${head('pulse',tr('Simulated trading','模拟交易'))}<span class="radar"><i></i><i></i><i></i><span>${ic('bell')}</span></span></button>
  <button class="reveal" onclick="browseMarket()">${head('users',tr('Community','策略社区'))}<span class="orbit"><i>${tile(0)}${tile(2)}${tile(3)}</i><i>${tile(1)}${tile(4)}${tile(5)}</i><span>${ic('compass')}</span></span></button>
  <button class="reveal" onclick="go('Studio')">${head('chat','Agent',`<em class="soon" id="aiSoon" style="font-style:normal">${tr('Coming soon','即将接入')}</em>`)}<span class="talk"><span>${ic('sliders')}1.2 → 1.0</span><span><i></i><i></i><i></i></span></span></button></div></div></section>
 <section class="band"><div class="wrap"><div class="bandHead reveal"><h2>${tr('Strategies','精选策略')}</h2><button class="round" onclick="browseMarket()" aria-label="${tr('View all','查看全部')}" title="${tr('View all','查看全部')}">${ic('arrow')}</button></div><div id="homeStrategies" class="cards" aria-live="polite"></div></div></section>
 <section class="band"><div class="wrap"><p class="creed" id="creed" aria-label="${creedText()}">${words.map(w=>`<span aria-hidden="true">${w}</span>`).join('')}</p>
  <div class="values reveal"><div>${ic('loop')}${tr('Keeps improving','持续进化')}</div><div>${ic('shield')}${tr('Reproducible','结果可复现')}</div><div>${ic('layers')}${tr('Every version traceable','版本可追溯')}</div></div></div></section>
 <section class="band"><div class="wrap"><h2 class="reveal">${tr('Members from','成员来自')}</h2></div><div class="logos"><div>${logos}${logos.replaceAll('class="mark"','class="mark" aria-hidden="true"')}</div></div></section>
 <div class="wrap"><section class="final"><canvas id="finale" aria-hidden="true"></canvas><h2>${tr('Test your first idea','验证你的第一个想法')}</h2><button onclick="go('Studio')">${tr('Open Studio','打开工作台')}${ic('arrow')}</button></section></div></div>`;
}
const reducedMotion=matchMedia('(prefers-reduced-motion: reduce)');
let scene=null,paused=reducedMotion.matches,observer,frame,sparkId=0;
function stopScene(){
 cancelAnimationFrame(frame);
 observer?.disconnect();
 scene=null;
}
function terrain(){scene?.draw()}
function toggleScene(){paused=!paused;scene.start()}
function canvasSize(el,ctx){
 const w=el.clientWidth,h=el.clientHeight,d=Math.min(devicePixelRatio,2);
 if(el.width!==Math.round(w*d)||el.height!==Math.round(h*d)){el.width=Math.round(w*d);el.height=Math.round(h*d)}
 ctx.setTransform(d,0,0,d,0,0);ctx.clearRect(0,0,w,h);return [w,h]
}
// Home hero: a halftone field whose dots form the real NAV curves of published strategies.
let homeItems=[];
function smoothCurve(result,count=160){
 const {curve}=result,values=Array.from({length:count},(_,i)=>curve[Math.round(i/(count-1)*(curve.length-1))]);
 const lo=Math.min(...values.map(p=>p.nav)),hi=Math.max(...values.map(p=>p.nav));
 return values.map(p=>({y:(p.nav-lo)/(hi-lo||1),date:p.date,nav:p.nav}));
}
function initScene(){
 const el=$('field'),hero=find('.hero'),ctx=el.getContext('2d'),finale=$('finale'),fctx=finale.getContext('2d');
 const type=getComputedStyle(document.documentElement);
 const labelFont=['--medium','--fs-sm','--sans'].map(key=>type.getPropertyValue(key)).join(' ');
 const flat=Array.from({length:160},(_,i)=>({y:.42+.2*Math.sin(i/17)+.16*Math.sin(i/7.3+1)+.16*i/160}));
 let from=flat,to=flat,shift=1,item=-1,t=0,last=0,hold=0,visible=true,mx=-999,my=-999,rings=[],intro=0,endSeen=false;
 const ease=x=>x<0?0:x>1?1:x*x*(3-2*x);
 const at=(c,u)=>{const p=u*(c.length-1),i=Math.min(c.length-2,Math.floor(p)),f=p-i;return c[i].y+(c[i+1].y-c[i].y)*f};
 const height=u=>{const k=ease(shift*1.7-u*.7);return at(from,u)+(at(to,u)-at(from,u))*k};
 function palette(){const night=document.documentElement.dataset.theme==='dark';return {ink:night?'241,239,231':'20,20,19',accent:night?'92,201,175':'11,107,91',text:night?'#f1efe7':'#141413',bg:night?'#21211e':'#fffefb'}}
 function draw(){
  const [w,h]=canvasSize(el,ctx);
  if(!w||!h)return;
  const {ink,accent,text,bg}=palette(),small=w<760,g=small?11:14,cols=Math.ceil(w/g)+1,rows=Math.ceil(h/g)+1;
  const top=h*(small?.62:.56),base=h*.93,levels=Array.from({length:6},()=>new Path2D()),hot=Array.from({length:3},()=>new Path2D());
  const play=(hold/7.5)%1;
  for(let c=0;c<cols;c++){
   const x=c*g,u=Math.min(1,x/w),line=base-height(u)*(base-top)+Math.sin(u*9+t*.8)*3;
   for(let r=0;r<rows;r++){
    let y=r*g+(c%2?g/2:0);
    const born=ease(intro*2.1-(1-y/h)*.55-Math.abs(u-.5)*.9);
    if(born<=0)continue;
    const depth=y-line;
    let size,heat=0;
    if(depth<-g*.6)size=.55+.3*Math.sin(x*.012+y*.016+t*.9);
    else{
     const wave=.5+.5*Math.sin(x*.017-t*1.5+y*.03);
     size=g*(.1+.3*Math.exp(-Math.max(0,depth)/(h*.085))+.07*wave);
     if(depth<g*.75){size=g*.36;heat=1}
    }
    const dx=x-mx,dy=y-my,near=dx*dx+dy*dy;
    if(near<25600){const pull=1-Math.sqrt(near)/160;size+=g*.24*pull*pull;if(pull>.42)heat=Math.max(heat,2)}
    for(const ring of rings){const d=Math.abs(Math.hypot(x-ring.x,y-ring.y)-(t-ring.t)*640);if(d<46){size+=(1-d/46)*g*.3*Math.max(0,1-(t-ring.t)/1.8);heat=Math.max(heat,2)}}
    size=Math.min(size,g*.47)*born;
    if(size<.25)continue;
    y-=(1-born)*46;
    const path=heat?hot[heat]:levels[depth<-g*.6?0:Math.max(1,Math.min(5,5-Math.floor(depth/(h*.055))))];
    path.moveTo(x+size,y);path.arc(x,y,size,0,6.3);
   }
  }
  levels.forEach((p,i)=>{ctx.fillStyle=`rgba(${ink},${[.17,.13,.2,.3,.44,.62][i]})`;ctx.fill(p)});
  ctx.fillStyle=`rgba(${accent},1)`;ctx.fill(hot[1]);ctx.fillStyle=`rgba(${accent},.75)`;ctx.fill(hot[2]);
  // Playhead: walks through the real dates and returns of the curve on screen.
  if(item>=0&&shift>=1&&intro>=1){
   const x=w*(.03+.94*play),u=x/w,y=base-height(u)*(base-top),p=to[Math.round(u*(to.length-1))];
   ctx.strokeStyle=`rgba(${accent},.55)`;ctx.lineWidth=1.2;ctx.beginPath();ctx.moveTo(x,y);ctx.lineTo(x,h);ctx.stroke();
   ctx.fillStyle=`rgba(${accent},.2)`;ctx.beginPath();ctx.arc(x,y,15+3*Math.sin(t*4),0,7);ctx.fill();
   ctx.fillStyle=`rgb(${accent})`;ctx.beginPath();ctx.arc(x,y,7,0,7);ctx.fill();
   ctx.font=labelFont;
   const label=p.date+'   '+percentShort(p.nav-1),lw=ctx.measureText(label).width+26,lx=Math.max(8,Math.min(w-lw-8,x-lw/2)),ly=y-54;
   ctx.fillStyle=bg;ctx.strokeStyle=`rgba(${ink},.16)`;ctx.beginPath();ctx.roundRect(lx,ly,lw,30,15);ctx.fill();ctx.stroke();
   ctx.fillStyle=text;ctx.fillText(label,lx+13,ly+19.5);
  }
  if(endSeen)drawEnd();
 }
 function drawEnd(){
  const [w,h]=canvasSize(finale,fctx),g=17,a=new Path2D(),b=new Path2D();
  for(let y=g/2;y<h;y+=g)for(let x=g/2;x<w;x+=g){
   const d=Math.hypot((x-w/2)/w*1.25,(y-h/2)/h),v=Math.sin(d*21-t*2.1),s=Math.max(.5,(v+.35)*3.6*Math.min(1,d*1.9));
   const p=v>.86&&d>.32?b:a;p.moveTo(x+s,y);p.arc(x,y,s,0,6.3);
  }
  fctx.fillStyle='rgba(246,243,234,.17)';fctx.fill(a);fctx.fillStyle='rgba(92,201,175,.62)';fctx.fill(b);
 }
 function show(i){
  if(!homeItems.length)return;
  item=(i+homeItems.length)%homeItems.length;
  const {v,points,m,synthetic}=homeItems[item];
  from=Array.from({length:160},(_,k)=>({y:height(k/159)}));to=points;shift=paused?1:0;hold=0;
  const cardBox=$('heroCard');
  cardBox.hidden=false;
  cardBox.innerHTML=tile(glyph(v))+`<span><b class="strategyName">${esc(v.name)}</b><small>${synthetic?tr('Synthetic data','合成数据'):tr('Historical backtest','历史回测')} · ${points[0].date.slice(0,4)}–${points.at(-1).date.slice(0,4)} · <span class="${signed(m.cumulative)}">${percentShort(m.cumulative)}</span></small></span>`;
  cardBox.onclick=()=>showPilot(v.id);
  $('pager').innerHTML=homeItems.map((x,k)=>`<button onclick="scene.show(${k})" aria-label="${esc(x.v.name)}" aria-current="${k===item}"></button>`).join('');
  if(paused){intro=1;draw()}
 }
 function loop(now){
  if(!el.isConnected)return;
  if((visible||endSeen)&&!document.hidden&&now-last>24){
   const dt=Math.min(.05,(now-last)/1000);last=now;t+=dt;intro=Math.min(1,intro+dt/1.5);
   if(shift<1)shift=Math.min(1,shift+dt/1.5);else if(item>=0){hold+=dt;if(hold>7.4)show(item+1)}
   rings=rings.filter(r=>t-r.t<1.8);
   if(visible)draw();else drawEnd();
  }
  if(!paused)frame=requestAnimationFrame(loop);
 }
 hero.onpointermove=e=>{const b=el.getBoundingClientRect();mx=e.clientX-b.left;my=e.clientY-b.top};
 hero.onpointerleave=()=>mx=my=-999;
 hero.onpointerdown=e=>{if(e.target.closest('button,input'))return;const b=el.getBoundingClientRect();rings.push({x:e.clientX-b.left,y:e.clientY-b.top,t})};
 observer=new IntersectionObserver(entries=>{for(const e of entries)if(e.target===hero)visible=e.isIntersecting;else{endSeen=e.isIntersecting;if(paused&&endSeen)drawEnd()}});
 observer.observe(hero);observer.observe(finale);
 function start(){cancelAnimationFrame(frame);if(paused){intro=shift=1}draw();if(!paused)frame=requestAnimationFrame(loop);const b=find('.sceneBtn');b.innerHTML=ic(paused?'play':'pause');b.setAttribute('aria-pressed',String(!paused))}
 scene={start,draw,show};start();
 // A paused canvas has no next frame to pick up the loaded font.
 document.fonts.ready.then(()=>{if(el.isConnected)draw()});
 homeMotion();
 const ask=$('askInput'),submit=find('#askForm button');
 api('/daily').then(status=>{
  if(!status.ai||!ask.isConnected)return;
  $('aiSoon')?.remove();
  ask.placeholder=tr('Describe an idea for an AI draft','描述策略想法，AI 帮你写出初稿');
  fields.set(ask,ask.placeholder);
  const label=tr('Generate strategy','生成策略');
  submit.className='generate';submit.removeAttribute('title');
  submit.setAttribute('aria-label',label);
  submit.dataset.tip=tr('Your idea will be sent to the AI service.','内容会发送给 AI 服务');
  ask.dataset.tip=submit.dataset.tip;
  ask.setAttribute('aria-description',submit.dataset.tip);
  submit.innerHTML=`<span>${label}</span>${ic('up')}`;
 }).catch(()=>{});
 $('askForm').onsubmit=e=>{
  e.preventDefault();
  const text=$('askInput').value.trim();
  if(!text)return go('Studio');
  // With AI connected the idea is sent right away, otherwise it waits in the message box.
  backendAction(()=>{studioActions.new(()=>{ws.texts.set('',text);ws.ask=true})});
 };
}
// Scroll effects: sections rise in, numbers count, the sample code types and the statement lights up.
let revealer;
function homeMotion(){
 revealer?.disconnect();
 revealer=new IntersectionObserver(entries=>{for(const e of entries)if(e.isIntersecting){
  e.target.classList.add('in');revealer.unobserve(e.target);
  if(e.target.contains($('demoCode')))typeCode();
  if(e.target.id==='demoBacktest')countUp(e.target);
 }},{threshold:.18});
 document.querySelectorAll('.home .reveal').forEach(n=>revealer.observe(n));
 lightCreed();
}
function typeCode(){
 const box=$('demoCode'),code=tr('# Buy when the 5-day average\n# crosses above the 20-day','# 5 日均线高于 20 日均线时买入')+"\nfast = close[-5:].mean()\nslow = close[-20:].mean()\n\nif fast > slow:\n    self.target_weight(symbol, weight=0.95)\nelse:\n    self.target_weight(symbol, weight=0.0)";
 if(reducedMotion.matches){box.innerHTML=highlightPy(code);return}
 let i=0;
 (function next(){if(!box.isConnected)return;i=Math.min(code.length,i+2);box.innerHTML=highlightPy(code.slice(0,i));if(i<code.length)setTimeout(next,34)})();
}
function countUp(root){
 root.querySelectorAll('[data-count]').forEach(n=>{
  const end=+n.dataset.count,show=x=>n.textContent=n.dataset.kind==='ratio'?x.toFixed(2):percentShort(x),t0=performance.now();
  if(reducedMotion.matches)return show(end);
  (function step(now){const k=Math.max(0,Math.min(1,(now-t0)/1900));show(end*(1-(1-k)**3));if(k<1&&n.isConnected)requestAnimationFrame(step)})(t0);
 });
}
function lightCreed(){
 const box=$('creed');
 if(!box)return;
 const r=box.getBoundingClientRect(),k=(innerHeight*.86-r.top)/(innerHeight*.42+r.height),spans=box.children;
 for(let i=0;i<spans.length;i++)spans[i].classList.toggle('lit',i<k*spans.length);
}
window.addEventListener('scroll',()=>{find('header').classList.toggle('scrolled',scrollY>8);if(page==='Home')lightCreed()},{passive:true});
document.addEventListener('pointermove',e=>{const c=e.target.closest?.('.home .card');if(c){const b=c.getBoundingClientRect();c.style.setProperty('--mx',e.clientX-b.left+'px');c.style.setProperty('--my',e.clientY-b.top+'px')}},{passive:true});
function paintDemo(item){
 const box=find('#demoBacktest .demoCurve');
 if(!box||!item)return;
 const {v,m,result}=item,curve=result.curve,step=Math.max(1,Math.floor(curve.length/320)),p=curve.filter((_,i)=>i%step===0||i===curve.length-1);
 const all=p.flatMap(d=>[d.nav,d.benchmark]),lo=Math.min(...all),hi=Math.max(...all);
 const line=k=>p.map((d,i)=>(i/Math.max(1,p.length-1)*800).toFixed(1)+','+(186-(d[k]-lo)/(hi-lo||1)*180).toFixed(1)).join(' ');
 box.innerHTML=`<svg viewBox="0 0 800 190" preserveAspectRatio="none" aria-hidden="true"><polyline points="${line('benchmark')}" fill="none" stroke="var(--benchmark)" stroke-width="1.2" stroke-dasharray="4 4" vector-effect="non-scaling-stroke"/><polyline class="nav" pathLength="1" points="${line('nav')}" fill="none" stroke="var(${returnColor(m.cumulative)})" stroke-width="2.4"/></svg>
  <span class="demoNums">${[['cumulative',tr('Return','累计收益')],['max_drawdown',tr('Max drawdown','最大回撤')],['sharpe',tr('Sharpe','夏普比率'),'ratio']].map(([k,n,kind])=>`<span><small>${n}</small><b class="${k==='cumulative'?signed(m[k]):''}" data-count="${m[k]??0}" data-kind="${kind||''}">${kind?'0.00':'0.00%'}</b></span>`).join('')}<small><span class="strategyName">${esc(v.name)}</span><br>${curve[0].date} — ${curve.at(-1).date}${item.synthetic?' · '+tr('Synthetic','合成数据'):''}</small></span>`;
 if($('demoBacktest').classList.contains('in'))countUp($('demoBacktest'));
}
function featureCard({v,m},graph){
 const num=(icon,label,value,cls='')=>`<span><small>${ic(icon)}${label}</small><b class="${cls}">${value}</b></span>`;
 return `<article class="card" onclick="showPilot('${v.id}')"><div class="spread"><div class="sid">${tile(glyph(v))}<div class="identity"><h3><button class="planname strategyName">${esc(v.name)}</button></h3><small>${sourceName(v)} · ${cardCategory(v)}</small></div></div>${followStar(v)}</div>
  <span class="thumb">${graph}</span><div class="nums">${num('trend',tr('Annualized','年化收益'),m?.annualized==null?'—':percentShort(m.annualized),signed(m?.annualized))}${num('desc',tr('Drawdown','最大回撤'),m?.max_drawdown==null?'—':percentShort(m.max_drawdown))}${num('shield',tr('Sharpe','夏普'),m?.sharpe?.toFixed(2)??'—')}<span class="go">${ic('arrow')}</span></div></article>`;
}

reducedMotion.addEventListener('change',e=>{paused=e.matches;scene?.start()});

