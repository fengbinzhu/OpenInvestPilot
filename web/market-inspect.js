import {price,change,formatVolume} from './market-info.js';

const tint=v=>v>0?'up':v<0?'down':'';
const clamp=(v,lo,hi)=>Math.max(lo,Math.min(v,hi));
const weekday=stamp=>tr(['Sun','Mon','Tue','Wed','Thu','Fri','Sat'][stamp],'周'+'日一二三四五六'[stamp]);

function describe(bar,market,line){
  const fmt=value=>price(value,market);
  const time=bar.time.includes('T')?bar.time.replace('T',' '):bar.time+' '+weekday(new Date(bar.time+'T00:00:00Z').getUTCDay());
  const relative=x=>bar.previous==null?0:Number(fmt(x))-Number(fmt(bar.previous));
  const delta=relative(bar.close);
  const move=bar.previous==null?'—':(delta>0?'+':'')+fmt(delta);
  const range=[
    [tr('Open','开盘'),tr('O','开'),bar.open],
    [tr('High','最高'),tr('H','高'),bar.high],
    [tr('Low','最低'),tr('L','低'),bar.low],
    [tr('Close','收盘'),tr('C','收'),bar.close],
  ];
  const rows=line?[
    [tr('Price','价格'),fmt(bar.close),tint(delta)],
    [tr('Average','均价'),fmt(bar.average),'mkMa10'],
  ]:[
    ...range.map(([name,,value])=>[name,fmt(value),tint(relative(value))]),
    [tr('Change','涨跌额'),move,tint(delta)],
  ];
  rows.push([tr('Volume','成交量'),formatVolume(bar.volume),'']);
  if(!line&&bar.turnover!=null)rows.push([tr('Turnover','换手率'),bar.turnover.toFixed(2)+'%','']);
  const head=`<time>${esc(time)}</time><strong class="${tint(bar.change)}">${change(bar.change)}</strong>`;
  const html=`<div class="mkWhen">${head}</div>`+rows.map(([name,value,color])=>
    `<div><span>${name}</span><strong class="${color}">${value}</strong></div>`).join('');
  const short=range.map(([,label,v])=>`<span>${label} <b class="${tint(relative(v))}">${fmt(v)}</b></span>`);
  const volume=`<span>${tr('Vol','量')} ${formatVolume(bar.volume,true)}</span>`;
  const turn=bar.turnover==null?'':`<span>${tr('T/O','换')} ${bar.turnover.toFixed(2)}%</span>`;
  const first=`<time>${esc(time.slice(5))}</time><b class="${tint(bar.change)}">${change(bar.change)}</b>`;
  const strip=line?`<div>${first}${volume}</div><div><span>${tr('Price','价格')} ${fmt(bar.close)}</span><span>${tr('Avg','均价')} ${fmt(bar.average)}</span></div>`:
    `<div>${first}${short[0]}${short[1]}</div><div>${short[2]}${short[3]}${volume}${turn}</div>`;
  return {html,strip};
}

// Price coordinates are local to the main pane. Put the box wholly on one
// side of the inspected bar and keep clear of both scales and all sub-panes.
export function inspector(box,market,line,pick,reset){
  const small=matchMedia('(max-width:760px)'),card=$('mkCross'),strip=$('mkMobile');
  const target=$('mkCanvas'),legend=strip.parentElement;
  const listeners=new AbortController();
  let visible=false,active=false,down,press,restore,vanish,previous,frame;
  function hide(instant=false){
    visible=false;previous=null;strip.hidden=true;legend.classList.remove('reading');
    cancelAnimationFrame(frame);
    card.classList.remove('visible');
    if(instant||reducedMotion.matches){clearTimeout(vanish);card.hidden=true}
    else if(!card.hidden&&!vanish)vanish=setTimeout(()=>{card.hidden=true;vanish=null},120);
  }
  function show(bar,{x,y,left=0,width,height,gap=16}){
    const mobile=small.matches;
    if(mobile&&!active)return;
    clearTimeout(vanish);vanish=null;
    const first=!visible;
    visible=true;
    if(previous!==bar){
      const {html,strip:compact}=describe(bar,market,line);
      if(mobile){
        strip.innerHTML=compact;strip.dataset.time=bar.time;
      }else{
        card.innerHTML=html;card.dataset.time=bar.time;
      }
      previous=bar;
    }
    if(mobile){
      strip.hidden=false;legend.classList.add('reading');
      return;
    }
    card.hidden=false;
    const right=width-x-gap-1,west=x-gap-left-1;
    const after=right>=200||right>=west;
    const size=Math.min(200,Math.floor(after?right:west));
    card.style.width=Math.max(1,size)+'px';
    card.classList.toggle('compact',size<193||height<220);
    card.classList.toggle('narrow',size<177);
    const offset=after?x+gap:x-gap-size;
    card.style.left=Math.round(offset)+'px';
    const h=card.offsetHeight;
    card.style.top=Math.round(clamp(y-h*.4,1,height-h-1))+'px';
    if(first){
      cancelAnimationFrame(frame);
      frame=requestAnimationFrame(()=>{if(visible)card.classList.add('visible')});
    }
  }
  function cancel(){
    clearTimeout(press);clearTimeout(restore);down=null;
    active=false;hide(true);
  }
  function end(){
    cancel();reset();
  }
  function start(e){
    if(!small.matches||e.pointerType!=='touch')return;
    if(!e.isPrimary||!target.contains(e.target)){end();return}
    end();
    const bounds=target.getBoundingClientRect();
    down={id:e.pointerId,x:e.clientX-bounds.left,y:e.clientY-bounds.top,bounds};
    press=setTimeout(()=>{
      if(!down)return;
      active=true;pick(down.x,down.y);
    },380);
  }
  function move(e){
    if(!down||e.pointerId!==down.id)return;
    const x=e.clientX-down.bounds.left,y=e.clientY-down.bounds.top;
    if(active){
      e.stopImmediatePropagation();
      pick(x,y);
    }else if(Math.hypot(x-down.x,y-down.y)>6){
      clearTimeout(press);down=null;
    }
  }
  function up(e){
    if(down?.id!==e.pointerId)return;
    clearTimeout(press);down=null;
    if(active)restore=setTimeout(end,2000);
  }
  for(const [name,fn] of Object.entries({pointerdown:start,pointermove:move,pointerup:up,pointercancel:up})){
    box.addEventListener(name,fn,{capture:true,signal:listeners.signal});
  }
  small.addEventListener('change',end,{signal:listeners.signal});
  return {show,hide,cancel,
    get mobile(){return small.matches},
    get active(){return active},
    keyboard(){
      if(small.matches){active=true;clearTimeout(restore);restore=setTimeout(end,2000)}
    },
    dispose(){listeners.abort();cancel();card.replaceChildren();strip.replaceChildren()},
  };
}
