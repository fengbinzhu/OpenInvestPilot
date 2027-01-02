// The time axis contains exactly 240 exchange slots per day. A break in either
// series lifts the pen. Valid zero-volume quotes still have a price.
import {price,change,formatVolume} from './market-info.js';
import {inspector} from './market-inspect.js';

export const lineView=interval=>interval==='intraday'||interval==='5d';
const pad=n=>String(n).padStart(2,'0');
const clock=i=>{
  const minutes=i<120?571+i:781+i-120;
  return pad(Math.floor(minutes/60))+':'+pad(minutes%60);
};
const clamp=(v,min,max)=>Math.max(min,Math.min(max,v));

export function makeLine(data){
  const target=$('mkCanvas'),box=$('mkFigure'),legend=$('mkMA'),volumes=$('mkVolumes');
  const timeLine=document.createElement('canvas'),overlay=document.createElement('canvas');
  timeLine.className='mkLinePlot';overlay.className='mkLineCursor';
  target.append(timeLine,overlay);
  const market=data.market,days=data.sessions,daily=days.length===1;
  const fmt=x=>price(x,market);
  const samples=days.flatMap(day=>day.points.map((values,i)=>{
    if(!values)return null;
    const [close,average,volume]=values;
    return {time:day.date+'T'+clock(i),close,average,volume,previous:day.previous,
      change:day.previous>0?(close/day.previous-1)*100:null};
  }));
  const prices=samples.flatMap(p=>p?[p.close,p.average].filter(Number.isFinite):[]);
  prices.push(...days.map(d=>d.previous).filter(Number.isFinite));
  const low=Math.min(...prices),high=Math.max(...prices);
  const reference=days[0]?.previous,center=reference??(low+high)/2;
  const span=Math.max(Math.abs(high-center)*1.09,Math.abs(low-center)*1.09,market==='AShareETF'?.003:.03);
  const peak=Math.max(1,...samples.map(p=>p?.volume||0));
  const start=samples.findIndex(Boolean),end=samples.findLastIndex(Boolean);
  let w,h,x0,x1,y0,y1,volTop,volBottom,step,c,selected=-1,stopped=false;
  const x=i=>x0+(i+.5)*step,y=value=>y0+(center+span-value)*(y1-y0)/(2*span);
  const at=p=>p.time.replace('T',' ');
  const tone=d=>d>0?c.red:d<0?c.green:c.fg;

  function context(canvas){
    const dpr=window.devicePixelRatio||1;
    const width=Math.round(w*dpr),height=Math.round(h*dpr);
    if(canvas.width!==width||canvas.height!==height){canvas.width=width;canvas.height=height}
    const ctx=canvas.getContext('2d');
    ctx.setTransform(width/w,0,0,height/h,0,0);
    ctx.clearRect(0,0,w,h);
    ctx.font='11px '+c.sans;
    ctx.textBaseline='middle';
    return ctx;
  }
  function line(ctx,a,b,d,e,color,dash=[]){
    ctx.strokeStyle=color;ctx.lineWidth=1;ctx.setLineDash(dash);ctx.beginPath();ctx.moveTo(a,b);ctx.lineTo(d,e);ctx.stroke();
    ctx.setLineDash([]);
  }
  function label(ctx,text,a,b,color,align='left'){
    ctx.textAlign=align;ctx.fillStyle=color;ctx.fillText(text,a,b);
  }
  function series(ctx,key,color){
    let drawing=false;
    ctx.beginPath();ctx.strokeStyle=color;ctx.lineWidth=1.45;ctx.lineJoin='round';
    for(let i=0;i<samples.length;i++){
      const point=samples[i];
      if(i%240===0)drawing=false;
      if(point?.[key]==null){drawing=false;continue}
      const px=x(i),py=y(point[key]);
      if(drawing)ctx.lineTo(px,py);
      else{ctx.moveTo(px,py);ctx.lineTo(px+.15,py);drawing=true}
    }
    ctx.stroke();
  }
  // Paint scale text on the cursor layer so a date or price tag can
  // displace an entire tick instead of leaving half of its text visible.
  const pricesOnAxis=[],datesOnAxis=[];
  function dateTick(ctx,text,position,align='center'){
    const width=ctx.measureText(text).width;
    const left=position-(align==='center'?width/2:align==='right'?width:0);
    datesOnAxis.push({text,left,right:left+width});
  }
  function drawTicks(ctx,priceY,from,to){
    for(const {text,top} of pricesOnAxis){
      if(priceY==null||Math.abs(priceY-top)>18)label(ctx,text,w-2,top,c.muted,'right');
    }
    for(const {text,left,right} of datesOnAxis){
      if(from==null||right<from-3||left>to+3)label(ctx,text,left,h-8,c.muted);
    }
  }
  function draw(){
    if(stopped||!target.clientWidth||!target.clientHeight)return;
    w=target.clientWidth;h=target.clientHeight;
    const css=getComputedStyle(box),read=k=>css.getPropertyValue('--'+k).trim();
    c=Object.fromEntries(['paper','fg','muted','ink','grid','faint','blue','red','green','mk10','sans'].map(k=>[k,read(k)]));
    const ctx=context(timeLine);
    pricesOnAxis.length=datesOnAxis.length=0;
    const percent=v=>reference?change((v/reference-1)*100):'';
    x0=reference?Math.ceil(ctx.measureText(percent(center+span)).width+10):3;
    x1=w-Math.max(46,Math.ceil(ctx.measureText(fmt(center+span)).width+12),Math.ceil(ctx.measureText(formatVolume(peak,true)).width+8));
    y0=10;y1=Math.round((h-24)*.71);
    volTop=y1+29;volBottom=h-24;
    volumes.style.top=(y1+4)+'px';volumes.style.right='0';
    step=(x1-x0)/samples.length;
    const divisions=h>450&&span>(market==='AShareETF'?.004:.04)?4:2;
    for(let i=-divisions;i<=divisions;i++){
      const v=center+i*span/divisions,t=y(v);
      line(ctx,x0,t,x1,t,c.grid);
      if(reference)label(ctx,percent(v),x0-9,t,tone(i),'right');
      pricesOnAxis.push({text:fmt(v),top:t});
    }
    line(ctx,x0,volTop,x1,volTop,c.grid);
    line(ctx,x0,volBottom,x1,volBottom,c.grid);
    label(ctx,formatVolume(peak,true),w-2,volTop+4,c.muted,'right');
    for(const [i,day] of days.entries()){
      const left=x0+i*240*step,right=left+240*step;
      if(i)line(ctx,left,y0,left,volBottom,c.grid);
      if(day.previous!=null)line(ctx,left,y(day.previous),right,y(day.previous),c.faint,[4,4]);
      if(!daily)dateTick(ctx,day.date.slice(5),left+120*step);
      let prev=day.previous;
      for(let j=i*240;j<(i+1)*240;j++){
        const p=samples[j];
        if(!p)continue;
        if(p.volume){
          const a=Math.max(1,p.volume/peak*(volBottom-volTop));
          ctx.fillStyle=p.close>=(prev??p.close)?c.red:c.green;
          ctx.fillRect(x(j)-step*.34,volBottom-a,Math.max(.7,step*.68),a);
        }
        prev=p.close;
      }
    }
    if(daily){
      for(const i of w>450?[0,59,119,179,239]:[0,119,239]){
        const caption=i===119?'11:30/13:00':i===0?'09:30':clock(i);
        dateTick(ctx,caption,x(i),i===0?'left':i===239?'right':'center');
      }
    }
    series(ctx,'average',c.mk10);series(ctx,'close',c.ink);
    inspect(selected);
  }
  const reader=inspector(box,market,true,(x,y)=>inspectAt(x,y),()=>inspect(-1));
  function inspect(i,priceY){
    if(!c)return;
    selected=samples[i]?i:-1;
    const p=samples[selected]||samples[end],ctx=context(overlay);
    if(selected===-1)reader.hide();
    legend.innerHTML=`<span><b class="mkMa5">${tr('Price','价格')}</b> ${fmt(p.close)}</span>
      <span><b class="mkMa10">${tr('Avg','均价')}</b> ${fmt(p.average)}</span>`;
    volumes.textContent=tr('Vol ','成交量 ')+formatVolume(p.volume);
    if(selected===-1)return drawTicks(ctx);
    const a=x(selected),b=y(p.close),axis=clamp(priceY??b,y0,y1);
    line(ctx,a,y0,a,volBottom,c.faint,[3,3]);
    line(ctx,x0,axis,x1,axis,c.faint,[3,3]);
    ctx.fillStyle=c.ink;ctx.beginPath();ctx.arc(a,b,3,0,2*Math.PI);ctx.fill();
    const date=at(p).slice(daily?11:5),cw=ctx.measureText(date).width+12;
    const left=clamp(a-cw/2,0,w-cw);
    drawTicks(ctx,axis,left,left+cw);
    ctx.fillStyle=c.ink;ctx.fillRect(left,h-20,cw,20);
    label(ctx,date,left+cw/2,h-10,c.paper,'center');
    ctx.fillStyle=c.ink;ctx.fillRect(x1,axis-10,w-x1,20);
    label(ctx,fmt(center+span-2*span*(axis-y0)/(y1-y0)),(x1+w)/2,axis,c.paper,'center');
    reader.show(p,{x:a,y:axis,left:x0,width:x1,height:y1});
  }
  function inspectAt(a,b){
    if(!step||box.inert)return;
    inspect(a>=x0&&a<=x1?clamp(Math.floor((a-x0)/step),0,samples.length-1):-1,b);
  }
  function pointer(event){
    if(reader.mobile)return;
    const t=target.getBoundingClientRect();
    inspectAt(event.clientX-t.left,event.clientY-t.top);
  }
  function key(event){
    if(event.ctrlKey||event.metaKey||event.altKey||box.inert)return;
    if(['Home','End','ArrowLeft','ArrowRight'].includes(event.key))reader.keyboard();
    if(event.key==='Escape')inspect(-1);
    else if(event.key==='Home')inspect(start);
    else if(event.key==='End')inspect(end);
    else if(event.key==='ArrowLeft'||event.key==='ArrowRight'){
      const s=event.key==='ArrowRight'?1:-1;
      let i=(selected<0?end:selected)+s;
      while(i>start&&i<end&&!samples[i])i+=s;
      inspect(clamp(i,start,end));
    }else return;
    event.preventDefault();
  }
  const life=new AbortController(),options={signal:life.signal};
  target.addEventListener('pointermove',pointer,options);
  target.addEventListener('pointerleave',()=>{if(!reader.mobile)inspect(-1)},options);
  box.addEventListener('keydown',key,options);
  const size=new ResizeObserver(draw);size.observe(target);
  const theme=new MutationObserver(draw);
  theme.observe(document.documentElement,{attributes:true,attributeFilter:['data-theme']});
  draw();
  return {pause(){reader.cancel();inspect(-1)},remove(){
    stopped=true;life.abort();reader.dispose();size.disconnect();theme.disconnect();timeLine.remove();overlay.remove();
  }};
}
