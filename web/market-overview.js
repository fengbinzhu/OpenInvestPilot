// Aggregate data is separate from the chart library and from private account state.
import {price,change} from './market-info.js';
const phone=matchMedia('(max-width:760px)');
const etf='AShareETF';
const labels={
 SSE:['Shanghai Composite','上证指数'],SZCOMP:['Shenzhen Component','深证成指'],
 CSI300:['CSI 300','沪深300'],CSI500:['CSI 500','中证500'],CSI1000:['CSI 1000','中证1000'],
 CHINEXT:['ChiNext','创业板指'],CSI_ALL:['CSI All Share','中证全指'],
 broad:['Broad market','宽基'],credit_convertible:['Credit & convertible','信用及可转债'],
 futures:['Futures','期货'],gold:['Gold','黄金'],hk:['Hong Kong','港股'],money:['Money market','货币'],
 other_overseas:['Other international','其他海外'],rate_bond:['Government bonds','利率债'],
 sector_theme:['Sectors & themes','行业主题'],style_smartbeta:['Style & smart beta','风格策略'],us:['US','美股'],
 up:['Gainers','涨幅'],down:['Losers','跌幅'],amount:['Value','成交额'],turnover:['Turnover','换手率'],
 volume_ratio:['Vol. ratio','量比'],amplitude:['Range','振幅'],
};
const industries={'交通运输':'Transport','传媒':'Media','公用事业':'Utilities','农林牧渔':'Agriculture','医药生物':'Healthcare',
 '商贸零售':'Retail','国防军工':'Defense','基础化工':'Chemicals','家用电器':'Appliances','建筑材料':'Materials',
 '建筑装饰':'Construction','房地产':'Real estate','有色金属':'Metals','机械设备':'Machinery','汽车':'Autos','煤炭':'Coal',
 '环保':'Environment','电力设备':'Power equipment','电子':'Electronics','石油石化':'Oil & gas','社会服务':'Services',
 '纺织服饰':'Textiles','综合':'Diversified','美容护理':'Beauty','计算机':'Computers','轻工制造':'Light industry',
 '通信':'Telecom','钢铁':'Steel','银行':'Banks','非银金融':'Financials','食品饮料':'Food & drink'};
const label=k=>labels[k]?tr(...labels[k]):tr(industries[k]||k,k);
const sign=v=>v>0?'up':v<0?'down':'flat';
function money(v,precise=false){
  if(v==null)return '—';
  const n=v>=1e12?[1e12,tr('T',' 万亿')]:currentLang==='zh-CN'?
    (v>=1e8?[1e8,'亿']:[1e4,'万']):v>=1e9?[1e9,'B']:[1e6,'M'];
  return (v/n[0]).toFixed(precise||v>=1e12?2:1)+n[1];
}
function node(tag,cls='',content){
  const el=document.createElement(tag);
  if(cls)el.className=cls;
  if(content!=null)el.textContent=content;
  return el;
}
function button(cls,text,click){
  const b=node('button',cls,text);
  b.type='button';b.onclick=click;return b;
}
function hint(text){
  const b=button('sb tip moInfo','i',()=>b.focus());
  b.dataset.tip=text;b.setAttribute('aria-label',text);return b;
}
function tabs(keys,active,caption,choose){
  const el=node('div','presets row');
  el.setAttribute('role','group');el.setAttribute('aria-label',caption);
  for(const key of keys){
    const b=button('sb',key.startsWith('AShare')?marketLabel(key):label(key),()=>choose(key));
    b.dataset.key=key;
    b.setAttribute('aria-pressed',String(key===active));b.classList.toggle('on',key===active);
    el.append(b);
  }
  return el;
}
function indices(values){
  const strip=node('section','moIndices');
  strip.setAttribute('aria-label',tr('Indices','指数'));
  for(const [id,info] of Object.entries(values)){
    const item=node('div','panel moIndex'),line=info.points;
    const svg=document.createElementNS('http://www.w3.org/2000/svg','svg');
    const trace=document.createElementNS(svg.namespaceURI,'polyline');
    const min=Math.min(...line),span=Math.max(...line)-min||1;
    svg.setAttribute('viewBox','-1 -1 86 46');
    svg.setAttribute('aria-hidden','true');
    trace.setAttribute('points',line.map((v,i)=>`${i*84/(line.length-1)},${43-42*(v-min)/span}`).join(' '));
    svg.append(trace);
    item.append(node('span','',label(id)),node('b','',line.at(-1).toFixed(2)),node('span',sign(info.change),change(info.change)),svg);
    strip.append(item);
  }
  if(strip.childElementCount>5)strip.classList.add('many');
  return strip;
}
function distribution(data){
  const box=node('section','panel moBreadth');
  const title=node('div','moCounts'),band=node('div','moBand');
  for(const [k,text] of [['up',tr('Up','上涨')],['flat',tr('Flat','平')],['down',tr('Down','下跌')]]){
    const count=node('span');
    count.append(node(k==='flat'?'span':'b',k,data[k]),' '+text);
    title.append(count);
    const part=node('i',k);part.style.flexGrow=data[k];band.append(part);
  }
  const info=tr('Traded instruments with a previous close. Beijing Stock Exchange excluded.','涨跌家数仅计有前收盘价的成交标的，不含北交所。');
  title.children[1].append(hint(info));
  band.setAttribute('aria-hidden','true');
  const chart=node('div','moHistogram'),peak=Math.max(1,...data.bins);
  const ranges=['≤−7%','(−7%, −5%]','(−5%, −3%]','(−3%, 0%)','0%','(0%, 3%)','[3%, 5%)','[5%, 7%)','≥7%'];
  const ticks=['≤−7','−5','−3','<0','0','>0','3','5','≥7'];
  if(data.limits){
    for(const i of [0,8])ranges[i]+=tr(' excl. limits','（不含涨跌停）');
    ranges.unshift(tr('Limit down','跌停'));ranges.push(tr('Limit up','涨停'));
    ticks.unshift(tr('LD','跌停'));ticks.push(tr('LU','涨停'));
  }
  data.bins.forEach((v,i)=>{
    const bar=button('sb tip moBin '+sign(i-(ticks.length-1)/2),null,()=>bar.focus());
    const note=ranges[i]+' · '+v+tr(' instruments',' 家');
    bar.dataset.tip=note;bar.setAttribute('aria-label',note);
    const fill=node('i');fill.style.height=v?`max(3px,${v/peak*82}%)`:'0';
    bar.append(node('span','',v),fill,node('small','',ticks[i]));chart.append(bar);
  });
  const footer=node('div','moAmount'),diff=data.previous?100*(data.amount/data.previous-1):null;
  const delta=node('span','moDelta');
  delta.append(node('span','moLong',tr('vs previous session ','较上一交易日 ')),
    node('span','moShort',tr('vs prior ','较前一日 ')),change(diff));
  footer.append(node('span','',label('amount')),node('b','',money(data.amount)),delta);
  box.append(title,band,chart,footer);return box;
}

// Partition the longest side at a contiguous turnover split near one half.
function partition(values,place,x=0,y=0,w=1,h=1){
  if(!values.length)return;
  if(values.length===1){place(values[0],x,y,w,h);return}
  const total=values.reduce((n,g)=>n+g.amount,0);
  let i=1,part=values[0].amount;
  while(i<values.length-1&&Math.abs(part+values[i].amount-total/2)<Math.abs(part-total/2)){
    part+=values[i++].amount;
  }
  const ratio=part/total;
  if(w>=h){
    partition(values.slice(0,i),place,x,y,w*ratio,h);
    partition(values.slice(i),place,x+w*ratio,y,w*(1-ratio),h);
  }else{
    partition(values.slice(0,i),place,x,y,w,h*ratio);
    partition(values.slice(i),place,x,y+h*ratio,w,h*(1-ratio));
  }
}
function heat(data,state,open,remember){
  const fund=data.market===etf,box=node('section','panel moHeat'),bar=node('div','moHead');
  const heading=node('h2','',fund?tr('ETF categories','ETF 分类'):tr('Industries','行业'));
  heading.append(hint(tr('Area shows traded value. Color shows the equal-weight return, capped at ±4%.','面积为成交额，颜色为等权平均涨跌幅，正负 4% 封顶。')));
  const grid=node('div','moMap');
  const more=button('sb moMore','',()=>{state.all=!state.all;remember();draw()});
  const note=node('div','moTouch');
  note.hidden=true;
  function draw(){
    grid.replaceChildren();note.hidden=true;
    more.hidden=!phone.matches||data.groups.length<=14;
    more.textContent=state.all?tr('Show less','收起'):tr('View all','查看全部');
    more.setAttribute('aria-expanded',String(state.all));
    grid.classList.toggle('all',data.groups.length>14&&!!state.all);
    const visible=phone.matches&&!state.all?data.groups.slice(0,14):data.groups;
    const W=grid.clientWidth,H=grid.clientHeight;
    if(!visible.length){grid.append(node('p','','—'));return}
    if(!W||!H)return;
    partition(visible,(g,x,y,w,h)=>{
      const name=label(g.name),pct=change(g.change);
      const desc=[name,pct,money(g.amount,true),g.count+tr(' instruments',' 只')].join(' · ');
      const b=button('sb moTile',null,e=>{
        if(e.pointerType==='touch'||(phone.matches&&e.detail)){
          const jump=button('sb',tr('Open list →','查看列表 →'),()=>open(g));
          note.replaceChildren(node('span','',desc),jump);note.hidden=false;
        }else open(g);
      });
      b.setAttribute('aria-label',desc);b.dataset.tip=desc;b.dataset.group=g.id;
      const value=Math.min(Math.abs(g.change||0),4);
      b.style.setProperty('--strength',(12+value*14)+'%');
      b.style.setProperty('--hue',g.change==null||g.change===0?'var(--faint)':g.change>0?'var(--red)':'var(--green)');
      Object.assign(b.style,{left:x+'px',top:y+'px',width:w+'px',height:h+'px'});
      const title=node('span','',name),detail=node('span','',pct);
      b.append(title,detail);grid.append(b);
      const fits=()=>b.scrollHeight<=b.clientHeight&&[...b.children].every(el=>
        el.clientWidth>0&&el.scrollWidth<=el.clientWidth&&el.scrollHeight<=el.clientHeight);
      if(!fits())b.classList.add('compact');
      if(!fits())detail.remove();
      if(!fits())b.replaceChildren();
    },0,0,W,H);
  }
  bar.append(heading,more);box.append(bar,grid,note);
  draw(); // Establish the final height before restoring the saved scroll position.
  const observer=new ResizeObserver(draw);observer.observe(grid);
  document.fonts.ready.then(()=>{if(grid.isConnected)draw()});
  return {box,dispose:()=>observer.disconnect()};
}
function instrument(row,open){
  const el=node('a','moLink');
  el.href='#Markets/'+row.symbol;
  el.append(node('span','',row.name),node('small','',row.symbol.slice(3)));
  el.onclick=e=>{
    if(e.metaKey||e.ctrlKey||e.shiftKey||e.altKey)return;
    e.preventDefault();open(row.symbol);
  };
  return el;
}
function ranking(data,state,open,remember){
  const box=node('section','panel moRanks'),head=node('div','moHead');
  const title=tr('Rankings','排行');
  const controls=tabs(Object.keys(data.ranks),state.rank,title,key=>{
    state.rank=key;state.expanded=false;paint();remember();
  });
  head.append(node('h2','',title),controls);
  const table=node('table','moTable'),more=button('sb moMore','',()=>{
    state.expanded=!state.expanded;paint();remember();
  });
  function paint(){
    const rank=state.rank,metric=['up','down'].includes(rank)?'amount':rank;
    for(const b of controls.children){
      b.classList.toggle('on',b.dataset.key===rank);
      b.setAttribute('aria-pressed',String(b.dataset.key===rank));
    }
    table.replaceChildren();
    const top=table.createTHead().insertRow();
    for(const text of [tr('Name','名称'),tr('Close','收盘'),tr('Change','涨跌幅'),label(metric),data.market===etf?tr('Category','分类'):tr('Industry','行业')]){
      top.append(node('th','',text));
    }
    const body=table.createTBody(),symbols=data.ranks[rank];
    for(const [i,key] of symbols.slice(0,state.expanded?50:10).entries()){
      const value=data.items[key],row=body.insertRow(),link=instrument({...value,symbol:key},open);
      link.prepend(node('small','moOrdinal',i+1));
      row.insertCell().append(link);
      row.insertCell().textContent=price(value.price,data.market);
      const diff=row.insertCell();
      diff.textContent=change(value.change);diff.className=sign(value.change);
      row.insertCell().textContent=metric==='amount'?money(value.amount):value[metric]==null?'—':value[metric].toFixed(2)+(metric==='volume_ratio'?'':'%');
      row.insertCell().textContent=value.sector?label(value.sector):'—';
      row.onclick=e=>{if(!e.target.closest('a'))open(key)};
    }
    more.hidden=symbols.length<=10;
    more.setAttribute('aria-expanded',String(state.expanded));
    more.textContent=state.expanded?tr('Show less','收起'):tr('Top 50','展开至 50 条');
  }
  paint();box.append(head,table,more);return box;
}
function popular(data,open){
  const box=node('section','panel moHeld');
  box.append(node('h2','',tr('Most held by strategies','策略持有最多')));
  for(const row of data.holders){
    const link=instrument(row,code=>open(code,{focusRelated:true}));
    link.append(node('span','moNumber',row.count+tr(' strategies',' 条策略')));
    box.append(link);
  }
  if(!data.holders.length)box.append(node('p','',tr('No shared holdings','暂无共同持仓')));
  return box;
}

export function mountOverview(app,saved,first,finish,controller){
  const state={venue:'AShare',rank:'up',all:false,expanded:false,...saved};
  const root=node('section','mo'),head=node('div','moHeader'),time=node('span','moTime');
  root.id='marketOverview';
  const body=node('div','moBody');
  const search=node('div','moSearch'),input=node('input'),menu=node('div','moMenu');
  const markets=tabs(['AShare',etf],state.venue,tr('Market','市场'),venue=>load(venue));
  const notice=node('div','moNotice');
  notice.setAttribute('role','status');
  input.type='search';input.maxLength=60;input.autocomplete='off';input.id='moQuery';
  input.placeholder=tr('Name or ticker','名称或代码');
  input.setAttribute('aria-label',input.placeholder);
  input.setAttribute('role','combobox');input.setAttribute('aria-controls','moOptions');
  input.setAttribute('aria-autocomplete','list');
  menu.id='moOptions';menu.setAttribute('role','listbox');
  search.append(input,menu);
  head.append(node('h1','',tr('Markets','行情')),time,markets,search);
  body.append(...app.childNodes);
  root.append(head,notice,body);app.replaceChildren(root);
  const {signal}=controller;
  let ticket=0,searchId=0,timer,current=-1,rows=[],map,active,lookup,restoring=!!saved;
  function remember(){
    if(signal.aborted||location.hash!=='#Markets')return;
    history.replaceState({...history.state,overview:{...state,y:scrollY,q:input.value}},'',location.href);
  }
  function open(symbol,extra={}){
    remember();
    const opts={symbol,venue:state.venue,...extra};
    history.pushState({marketOptions:opts,viaOverview:true},'','#Markets/'+symbol);
    readRoute();scrollTo({top:0,behavior:'instant'});
  }
  async function group(g){
    const id=++searchId;
    try{
      const result=await api('/markets?'+new URLSearchParams({market:state.venue,group_id:g.id,limit:1}));
      if(id===searchId&&!signal.aborted&&result.items.length){
        open(result.items[0].symbol,{industry:{id:g.id,name:label(g.name),primary:true},openGroup:true});
      }
    }catch{if(id===searchId&&!signal.aborted)notice.textContent=tr('List unavailable','列表暂不可用')}
  }
  function close(){
    ++searchId;lookup?.abort();clearTimeout(timer);rows=[];current=-1;
    input.setAttribute('aria-expanded','false');menu.hidden=true;
    input.removeAttribute('aria-activedescendant');
  }
  function select(i){
    current=i;
    for(const [index,item] of [...menu.children].entries())item.setAttribute('aria-selected',String(index===i));
    input.setAttribute('aria-activedescendant','moOption'+i);menu.children[i]?.scrollIntoView({block:'nearest'});
  }
  function find(){
    close();
    if(!input.value.trim())return;
    const id=searchId;
    timer=setTimeout(async()=>{
      lookup=new AbortController();
      try{
        const params=new URLSearchParams({market:state.venue,q:input.value.trim(),limit:10,fallback:true});
        const response=await fetch('/api/markets?'+params,{signal:lookup.signal});
        if(!response.ok)throw new Error();
        const result=await response.json();
        if(id!==searchId||signal.aborted)return;
        rows=result.items;
        menu.replaceChildren();
        if(!rows.length)menu.append(node('p','',tr('No matches','没有匹配结果')));
        rows.forEach((r,i)=>{
          const item=instrument(r,s=>open(s,{venue:result.market}));
          item.setAttribute('role','option');item.id='moOption'+i;item.tabIndex=-1;
          item.append(node('span','moNumber '+sign(r.change),change(r.change)));
          menu.append(item);
        });
        menu.hidden=false;input.setAttribute('aria-expanded','true');
      }catch{
        if(id===searchId&&!signal.aborted){menu.hidden=false;menu.replaceChildren(node('p','',tr('Search unavailable','搜索暂不可用')))}
      }
    },120);
  }
  input.oninput=find;
  input.onfocus=find;
  input.onkeydown=e=>{
    if(e.key==='Escape'){close();return}
    if(!rows.length)return;
    if(e.key==='ArrowUp'||e.key==='ArrowDown'){
      e.preventDefault();
      select(current<0?(e.key==='ArrowUp'?rows.length-1:0):(current+(e.key==='ArrowUp'?-1:1)+rows.length)%rows.length);
    }else if(e.key==='Enter'){
      e.preventDefault();menu.children[Math.max(0,current)].click();
    }
  };
  document.addEventListener('pointerdown',e=>{if(!search.contains(e.target))close()},{signal});
  document.addEventListener('focusin',e=>{if(!search.contains(e.target))close()},{signal});
  input.value=state.q||'';close();
  async function load(venue,initial){
    const id=++ticket;
    active?.abort();active=new AbortController();
    close();notice.replaceChildren();
    body.setAttribute('aria-busy','true');
    try{
      const response=await (initial||fetch('/api/markets/overview?market='+venue,{signal:active.signal}));
      if(!response?.ok)throw new Error();
      const data=await response.json();
      await finish();
      if(signal.aborted||id!==ticket)return;
      state.venue=venue;
      for(const b of markets.children){
        b.classList.toggle('on',b.dataset.key===venue);
        b.setAttribute('aria-pressed',String(b.dataset.key===venue));
      }
      time.textContent=data.asof+tr(' close',' 收盘');
      map?.dispose();
      map=heat(data,state,group,remember);
      const top=node('div','moTop'),bottom=node('div','moBottom');
      top.append(distribution(data),map.box);
      bottom.append(ranking(data,state,open,remember),popular(data,open));
      body.replaceChildren(indices(data.indices),top,bottom);
      if(restoring){
        restoring=false;
        scrollTo({top:state.y||0,behavior:'instant'});
      }
    }catch{
      await finish();
      if(signal.aborted||id!==ticket)return;
      notice.append(tr('Overview unavailable. ','总览暂不可用 '),button('sb',tr('Retry','重试'),()=>load(venue)));
    }finally{
      if(id===ticket)body.removeAttribute('aria-busy');
    }
  }
  load(state.venue,first);
  return {options:()=>null,dispose(){controller.abort();active?.abort();close();map?.dispose()}};
}
