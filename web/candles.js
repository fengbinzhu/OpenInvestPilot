// Exchange-local labels use a UTC time axis so the viewer's own time zone never shifts a session.
import {price,formatVolume} from './market-info.js';
import {inspector} from './market-inspect.js';

const minuteFrame=frame=>['1m','5m','15m','1h'].includes(frame);
const toTime=label=>Date.parse((label.length===10?label+'T00:00':label)+':00Z')/1000;
const axisString=time=>new Date(time*1000).toISOString().slice(0,16).replace('T',' ');
const moving=[5,10,20,30],volumeAverages=[5,10];
const up=bar=>bar.close>bar.open||(bar.close===bar.open&&bar.change>=0);
const boundary=(value,min,max)=>Math.max(min,Math.min(max,value));

export function makePlot(L,data,showMacd,indicate,requestPast){
  const target=$('mkCanvas'),box=$('mkFigure'),volumes=$('mkVolumes'),osc=$('mkOsc');
  const hi=$('mkHighest'),lo=$('mkLowest');
  const market=data.market,digits=market==='AShareETF'?3:2,intraday=minuteFrame(data.interval);
  const number=x=>price(x,market);
  const tick=(time,type)=>{
    const t=axisString(time);
    if(intraday&&type>=L.TickMarkType.Time)return t.slice(11);
    if(data.interval==='1M'||data.interval==='1w'||type<=L.TickMarkType.Month)return t.slice(0,7);
    return t.slice(5,10);
  };
  let colors,frame=0,disposed=false,hasMore=!!data.before;
  // A full week/month page may already fit on screen. Wait for an explicit
  // navigation gesture before downloading history behind its left edge.
  let historyIntent=intraday;
  let bars=data.bars,times=[],selected=-1,shown,setting=false;
  function palette(){
    const css=getComputedStyle(box);
    const v=name=>css.getPropertyValue('--'+name).trim();
    return {paper:v('paper'),grid:v('grid'),ink:v('ink'),text:v('muted'),axis:v('faint'),
      up:v('red'),down:v('green'),accent:v('blue'),font:v('sans'),ma:moving.map(n=>v('mk'+n))};
  }
  function appearance(){
    return {
      layout:{background:{type:L.ColorType.Solid,color:colors.paper},textColor:colors.axis,fontFamily:colors.font,fontSize:11,
        attributionLogo:false,panes:{separatorColor:colors.paper,separatorHoverColor:colors.paper,enableResize:false}},
      grid:{vertLines:{visible:false},horzLines:{color:colors.grid,style:L.LineStyle.Solid}},
      crosshair:{mode:L.CrosshairMode.Normal,
        vertLine:{color:colors.axis,width:1,style:L.LineStyle.Dashed,labelBackgroundColor:colors.ink},
        horzLine:{color:colors.axis,width:1,style:L.LineStyle.Dashed,labelVisible:true,labelBackgroundColor:colors.ink}},
    };
  }
  colors=palette();
  const chart=L.createChart(target,{
    ...appearance(),autoSize:true,
    rightPriceScale:{visible:true,borderVisible:false,autoScale:true,minimumWidth:46,scaleMargins:{top:.10,bottom:.10}},
    leftPriceScale:{visible:false},
    localization:{locale:currentLang==='en'?'en-US':'zh-CN',timeFormatter:t=>axisString(t).slice(0,intraday?16:10)},
    timeScale:{borderVisible:false,fixRightEdge:false,fixLeftEdge:!hasMore,timeVisible:intraday,secondsVisible:false,
      rightOffset:2,minBarSpacing:2,tickMarkFormatter:tick,shiftVisibleRangeOnNewBar:false,allowShiftVisibleRangeOnWhitespaceReplacement:false},
    // Candles follow the pointer. Leave wheel and pinch
    // scaling, including the gesture anchor, to Lightweight Charts.
    handleScroll:false,
    handleScale:{mouseWheel:true,pinch:true,axisPressedMouseMove:false,axisDoubleClickReset:true},
    kineticScroll:{mouse:false,touch:false},
  });
  const scale=chart.timeScale();
  const base={priceScaleId:'right',lastValueVisible:false,priceLineVisible:false};
  // Keep the native latest-price tag legible when an axis tick is close to it.
  const latestPrice=bars.at(-1).close;
  const priceFormat={type:'custom',formatter:number,minMove:1/10**digits,
    tickmarksFormatter:values=>{
      const gap=values.length>1?Math.abs(values[1]-values[0])*.46:0;
      return values.map(v=>Math.abs(v-latestPrice)<=gap?'':number(v));
    }};
  const volumeFormat={type:'custom',minMove:1,formatter:v=>formatVolume(v,true)};
  const candleColors=()=>({upColor:colors.paper,downColor:colors.down,borderUpColor:colors.up,borderDownColor:colors.down,
    wickUpColor:colors.up,wickDownColor:colors.down,priceLineColor:colors.accent});
  const candlesticks=chart.addSeries(L.CandlestickSeries,{...candleColors(),priceFormat,
    priceLineVisible:true,lastValueVisible:true,priceLineWidth:1,priceLineStyle:L.LineStyle.Dashed});
  function line(pane,color,format){
    return chart.addSeries(L.LineSeries,{...base,color,lineWidth:1,crosshairMarkerVisible:false,priceFormat:format},pane);
  }
  const means=moving.map((n,i)=>line(0,colors.ma[i],priceFormat));
  const volume=chart.addSeries(L.CandlestickSeries,{...base,...candleColors(),wickVisible:false,priceFormat:volumeFormat},1);
  const vmas=volumeAverages.map((n,i)=>line(1,colors.ma[i],volumeFormat));
  const precision=market==='AShareETF'||data.quote.price<10?4:2;
  const macdFormat={type:'price',precision,minMove:1/10**precision};
  const histogram=chart.addSeries(L.HistogramSeries,{...base,base:0,priceFormat:macdFormat},2);
  const diff=line(2,colors.ma[0],macdFormat),dea=line(2,colors.ma[1],macdFormat);
  const panes=chart.panes();
  panes[0].setStretchFactor(3.25);
  panes[1].setStretchFactor(1.15);
  panes[2].setStretchFactor(1);
  panes[2].setVisible(showMacd);
  volume.priceScale().applyOptions({scaleMargins:{top:.34,bottom:.04},borderVisible:false});
  histogram.priceScale().applyOptions({scaleMargins:{top:.31,bottom:.09},borderVisible:false});

  let trades=[],markers;
  function paintTrades(){
    if(data.interval!=='1d'||(!trades.length&&!markers))return;
    const available=new Set(bars.map(b=>b.time));
    // A halt or an unloaded date must never move a fill to a neighbouring candle.
    const items=trades.filter(([day])=>available.has(day)).map(([day,side])=>({
      time:toTime(day),position:side==='B'?'belowBar':'aboveBar',shape:'circle',size:.5,
      color:side==='B'?colors.up:colors.down,text:side,
    }));
    if(!markers)markers=L.createSeriesMarkers(candlesticks,items,{zOrder:'aboveSeries'});
    else markers.setMarkers(items);
  }
  function applySeries(){
    const candles=[],vol=[],oscillator=[];
    times=bars.map(b=>toTime(b.time));
    for(let i=0;i<bars.length;i++){
      const bar=bars[i],time=times[i],rise=up(bar);
      const edge=rise?colors.up:colors.down;
      const shape={time,color:rise?colors.paper:colors.down,borderColor:edge,wickColor:edge};
      const {open,high,low,close}=bar;
      candles.push({...shape,open,high,low,close});
      vol.push(bar.volume?{...shape,open:0,low:0,high:bar.volume,close:bar.volume}:{time});
      oscillator.push({time,value:bar.macd,color:bar.macd>=0?colors.up:colors.down});
    }
    const field=key=>bars.map((bar,i)=>bar[key]==null?{time:times[i]}:{time:times[i],value:bar[key]});
    candlesticks.setData(candles);paintTrades();
    means.forEach((series,i)=>series.setData(field('ma'+moving[i])));
    volume.setData(vol);
    vmas.forEach((series,i)=>series.setData(field('vma'+volumeAverages[i])));
    histogram.setData(oscillator);diff.setData(field('diff'));dea.setData(field('dea'));
  }

  let showingLast=true;
  const reader=inspector(box,market,false,(x,y)=>{
    finishPan();
    const logical=scale.coordinateToLogical(x);
    if(logical==null)return;
    const idx=boundary(Math.round(logical),0,bars.length-1);
    const point=candlesticks.coordinateToPrice(y);
    const value=y>=0&&y<chart.paneSize(0).height&&point!=null?point:bars[idx].close;
    chart.setCrosshairPosition(value,times[idx],candlesticks);
    read(idx,{x:scale.timeToCoordinate(times[idx]),y:candlesticks.priceToCoordinate(value)});
  },resetRead);
  function resetRead(){
    if(disposed)return;
    chart.clearCrosshairPosition();read(-1);
  }
  function read(index,point,paneIndex=0){
    const b=bars[index]||bars.at(-1);
    if(!b)return;
    const inspecting=index>=0&&index<bars.length&&!!point;
    selected=inspecting?index:-1;
    if(shown!==b){indicate(b);shown=b}
    let showLast=true;
    if(inspecting){
      const {width,height}=chart.paneSize(0);
      const x=scale.timeToCoordinate(times[index])??point.x;
      const y=paneIndex?height:(point.y??candlesticks.priceToCoordinate(b.close));
      const gap=Math.max(16,Math.ceil(scale.options().barSpacing*.45)+3);
      reader.show(b,{width,height,x,y,gap});
      const last=candlesticks.priceToCoordinate(latestPrice);
      // The horizontal price tag always wins when both labels would overlap.
      showLast=!!paneIndex||last==null||Math.abs(y-last)>21;
    }else reader.hide();
    if(showingLast!==showLast){
      showingLast=showLast;
      candlesticks.applyOptions({lastValueVisible:showLast});
    }
    drawSoon();
  }
  function crosshair(e){
    if(disposed||setting||box.inert||reader.mobile)return;
    const i=e.logical==null?-1:Math.round(e.logical);
    read(i,e.point,e.paneIndex);
  }
  function mark(el,index,field,side,w,h){
    const b=bars[index],x=scale.timeToCoordinate(times[index]),y=candlesticks.priceToCoordinate(b[field]);
    if(x==null||y==null||x<0||x>w){el.hidden=true;return}
    el.hidden=false;
    el.textContent=number(b[field]);
    const left=x>w/2;
    el.classList.toggle('toLeft',left);
    el.style.left=boundary(x+(left?-el.offsetWidth-3:3),1,w-el.offsetWidth-1)+'px';
    el.style.top=boundary(y+(side==='high'?-17:3),0,h-el.offsetHeight)+'px';
  }
  function drawSoon(){
    if(!disposed&&!frame)frame=requestAnimationFrame(draw);
  }
  function draw(){
    frame=0;
    if(disposed||!bars.length)return;
    const range=scale.getVisibleLogicalRange();
    if(!range)return;
    const {width:w,height:h}=chart.paneSize(0);
    volumes.style.right=osc.style.right=Math.max(0,box.clientWidth-w)+'px';
    volumes.style.top=h+3+'px';
    osc.style.top=h+chart.paneSize(1).height+4+'px';
    if(hasMore&&historyIntent&&range.from<18&&!setting&&!box.inert)requestPast();
    const a=Math.max(0,Math.ceil(range.from)),z=Math.min(bars.length-1,Math.floor(range.to));
    if(selected!==-1||a>z){hi.hidden=lo.hidden=true;return}
    let high=a,low=a;
    for(let i=a+1;i<=z;i++){
      if(bars[i].high>bars[high].high)high=i;
      if(bars[i].low<bars[low].low)low=i;
    }
    mark(hi,high,'high','high',w,h);
    mark(lo,low,'low','low',w,h);
    if(!hi.hidden&&!lo.hidden&&Math.abs(hi.offsetTop-lo.offsetTop)<16&&Math.abs(hi.offsetLeft-lo.offsetLeft)<hi.offsetWidth)
      lo.style.top=boundary(hi.offsetTop+18,1,h-lo.offsetHeight)+'px';
  }
  function lastRange(){
    const width=target.clientWidth;
    const desired=data.interval==='1w'?boundary(Math.floor((width-50)/7),12,104)
      :data.interval==='1M'?boundary(Math.floor((width-50)/10),12,60)
      :boundary(Math.round(width/7.5),30,160);
    return {from:Math.max(-.5,bars.length-desired-.5),to:bars.length+.9};
  }
  function latest(){
    historyIntent=intraday;
    reader.cancel();resetRead();
    scale.setVisibleLogicalRange(lastRange());
    drawSoon();
  }
  function adjust(range){
    const span=Math.min(bars.length+1.4,Math.max(4,range.to-range.from));
    const end=boundary(range.to,span-.5,bars.length+.9);
    const next={from:end-span,to:end};
    scale.setVisibleLogicalRange(next);
    return next;
  }
  const gestures=new AbortController();
  let pan=null;
  function finishPan(){
    if(!pan)return;
    if(box.hasPointerCapture(pan.id))box.releasePointerCapture(pan.id);
    box.classList.remove('panning');pan=null;
  }
  function startPan(e){
    if(!e.isPrimary){finishPan();return}
    const r=scale.getVisibleLogicalRange(),w=scale.width();
    if(e.button||!r||!w||!target.contains(e.target)||e.clientX-box.getBoundingClientRect().left>w)return;
    pan={id:e.pointerId,x:e.clientX,y:e.clientY,r,unit:(r.to-r.from)/w};
  }
  function slide(e){
    if(!pan||pan.id!==e.pointerId)return;
    const dx=e.clientX-pan.x,dy=e.clientY-pan.y;
    if(!pan.dragging){
      if(Math.abs(dy)>6&&Math.abs(dy)>Math.abs(dx)){finishPan();return}
      if(Math.abs(dx)<5)return;
      pan.dragging=true;box.setPointerCapture(pan.id);box.classList.add('panning');
      chart.clearCrosshairPosition();read(-1);
    }
    // All candles follow the pointer. Dragging right reveals earlier dates.
    const shift=-dx*pan.unit;
    if(shift<0){historyIntent=true;drawSoon()}
    // Keep the first bar fully visible at a page boundary. A negative
    // fractional index would turn into an extra candle on prepend.
    const delta=hasMore?Math.max(-pan.r.from,shift):shift;
    pan.r=adjust({from:pan.r.from+delta,to:pan.r.to+delta});
    pan.x=e.clientX;
  }
  for(const [name,handler] of Object.entries({pointerdown:startPan,pointermove:slide,
    pointerup:finishPan,pointercancel:finishPan,lostpointercapture:e=>{if(e.target===box)finishPan()}})){
    box.addEventListener(name,handler,{signal:gestures.signal});
  }
  function inspect(index){
    const i=boundary(index,0,bars.length-1),range=scale.getVisibleLogicalRange();
    if(!range)return;
    if(i<=range.from+1||i>=range.to-1){
      const shift=i<=range.from+1?i-range.from-2:i-range.to+2;
      adjust({from:range.from+shift,to:range.to+shift});
    }
    reader.keyboard();
    chart.setCrosshairPosition(bars[i].close,times[i],candlesticks);
    read(i,{x:scale.timeToCoordinate(times[i])??0,y:candlesticks.priceToCoordinate(bars[i].close)});
  }
  function keyEvent(e){
    const r=scale.getVisibleLogicalRange();
    if(!r||box.inert||e.altKey||e.ctrlKey||e.metaKey)return;
    const key=e.key,span=r.to-r.from;
    if(['Home','ArrowLeft','PageUp','-','ArrowDown'].includes(key)){
      historyIntent=true;drawSoon();
    }
    if(key==='End')latest();
    else if(key==='Home')inspect(0);
    else if(key==='ArrowLeft'||key==='ArrowRight'){
      const where=selected<0?Math.min(bars.length-1,Math.floor(r.to)):selected;
      inspect(where+(key==='ArrowLeft'?-1:1));
    }else if(['+','=','-','ArrowUp','ArrowDown'].includes(key)){
      const factor=key==='-'||key==='ArrowDown'?1.25:.8;
      adjust({from:r.to-span*factor,to:r.to});
    }else if(key==='PageUp'||key==='PageDown'){
      const by=(key==='PageUp'?-.78:.78)*span;
      adjust({from:r.from+by,to:r.to+by});
    }else if(key==='Escape'){chart.clearCrosshairPosition();read(-1)}
    else return;
    e.preventDefault();
  }
  function repaint(){
    if(disposed)return;
    const range=scale.getVisibleLogicalRange();
    colors=palette();setting=true;
    chart.applyOptions(appearance());
    candlesticks.applyOptions(candleColors());volume.applyOptions(candleColors());
    means.forEach((l,i)=>l.applyOptions({color:colors.ma[i]}));
    vmas.forEach((l,i)=>l.applyOptions({color:colors.ma[i]}));
    diff.applyOptions({color:colors.ma[0]});dea.applyOptions({color:colors.ma[1]});
    applySeries();
    if(range)scale.setVisibleLogicalRange(range);
    setting=false;drawSoon();
  }
  const theme=new MutationObserver(repaint);
  theme.observe(document.documentElement,{attributes:true,attributeFilter:['data-theme']});
  const size=new ResizeObserver(drawSoon);size.observe(target);
  box.addEventListener('keydown',keyEvent);
  box.addEventListener('wheel',()=>{historyIntent=true;drawSoon()},{passive:true,signal:gestures.signal});
  scale.subscribeVisibleLogicalRangeChange(drawSoon);
  chart.subscribeCrosshairMove(crosshair);
  setting=true;
  applySeries();
  setting=false;latest();
  return {
    latest,
    pause(){finishPan();resetRead();reader.cancel()},
    setTrades(events){trades=events;paintTrades();drawSoon()},
    prepend(previous,more){
      if(disposed)return;
      hasMore=more;historyIntent=intraday;
      const visible=scale.getVisibleLogicalRange(),first=bars[0].time;
      const prefix=previous.filter(b=>b.time<first);
      if(!prefix.length){hasMore=false;return}
      setting=true;
      bars=prefix.concat(bars);
      if(selected>=0)selected+=prefix.length;
      applySeries();
      scale.applyOptions({fixLeftEdge:!hasMore});
      if(visible){
        // Data was inserted before every displayed timestamp. Rebase both
        // the viewport and the live gesture before its next pointer move.
        const next={from:visible.from+prefix.length,to:visible.to+prefix.length};
        if(pan){
          pan.r=next;
          // The price labels may have changed the available plot width.
          if(scale.width())pan.unit=(next.to-next.from)/scale.width();
        }
        scale.setVisibleLogicalRange(next);
      }
      setting=false;drawSoon();
    },
    toggleMacd(value){
      panes[2].setVisible(value);drawSoon();
    },
    remove(){
      disposed=true;
      if(frame)cancelAnimationFrame(frame);
      gestures.abort();finishPan();reader.dispose();
      theme.disconnect();size.disconnect();box.removeEventListener('keydown',keyEvent);
      chart.unsubscribeCrosshairMove(crosshair);
      scale.unsubscribeVisibleLogicalRangeChange(drawSoon);
      markers?.detach();chart.remove();
    },
  };
}
