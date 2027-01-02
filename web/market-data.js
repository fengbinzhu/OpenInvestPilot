// Public, first-page prices only. This module survives route changes in this tab.
// Personal data, strategy relations, cursors and search pages never enter the LRU.
const lifetime=5*60*1000,capacity=40;
export const saveData=()=>!!navigator.connection?.saveData||matchMedia('(prefers-reduced-data: reduce)').matches;
// Leave a small scroll margin beyond the initial visible range.
const pageSize={'1w':128,'1M':80};
export const barsPath=(code,interval,count=pageSize[interval]??480)=>`/${code}/bars?interval=${interval}&limit=${count}`;

async function fetchPage(path,signal,previous,warm){
  const headers=previous?.etag?{'If-None-Match':previous.etag}:{};
  const response=await fetch('/api/markets'+path,{credentials:'same-origin',cache:'no-store',headers,signal,
    priority:warm?'low':'high'});
  if(response.status===304&&previous)return previous;
  if(!response.ok)throw Object.assign(new Error('Quotes unavailable'),{status:response.status});
  return {data:await response.json(),etag:response.headers.get('ETag')};
}

export class QuotePages {
  constructor(){
    this.pages=new Map();
    this.jobs=new Map();
    this.counter=0;
    this.rev=null;
    this.day=null;
    this.changed=0;
    this.recent=[];
    this.pause=0;
  }
  ticket(){return ++this.counter}
  observe({revision,asof},ticket){
    // A slow response from a prior generation cannot roll back the whole cache.
    if(!revision||!asof)return false;
    if(this.rev===revision)return true;
    if(this.rev&&(asof<this.day||(asof===this.day&&ticket<this.changed)))return false;
    const next=!!this.rev;
    this.changed=ticket;this.day=asof;this.rev=revision;
    this.pages.clear();
    if(next)setTimeout(()=>this.onChange?.(revision),0);
    return true;
  }
  peek(path){
    const hit=this.pages.get(path);
    if(!hit)return null;
    this.pages.delete(path);this.pages.set(path,hit);
    return {data:hit.data,stale:performance.now()-hit.checked>=lifetime};
  }
  stop(job){
    this.jobs.delete(job.path);
    job.controller.abort();
  }
  cancel(except=null){
    for(const job of this.jobs.values()){
      if(job.path!==except)this.stop(job);
    }
  }
  // Hover and focus take precedence over speculative work in an idle callback.
  warm(path,priority=1){
    if(saveData()||navigator.onLine===false||this.jobs.has(path))return;
    const now=performance.now(),hit=this.pages.get(path);
    if(now<this.pause||(hit&&now-hit.checked<lifetime))return;
    this.recent=this.recent.filter(t=>now-t<5000);
    if(this.recent.length>=8)return;
    const active=[...this.jobs.values()].filter(job=>job.warm);
    if(active.length>=2){
      const low=active.find(job=>job.priority<priority);
      if(!low)return;
      this.stop(low);
    }
    this.recent.push(now);
    this.start(path,true,priority).catch(error=>{
      // No notifications or retries for speculative traffic.
      if(error.status===429)this.pause=performance.now()+60000;
    });
  }
  load(path){
    const current=this.jobs.get(path);
    if(current){
      current.warm=false;
      return current.promise;
    }
    return this.start(path,false,3);
  }
  start(path,warm,priority){
    const controller=new AbortController(),previous=this.pages.get(path);
    const job={controller,path,warm,priority,ticket:this.ticket()};
    job.promise=fetchPage(path,controller.signal,previous,warm).then(({data,etag})=>{
      if(controller.signal.aborted)throw new DOMException('Cancelled','AbortError');
      if(!this.observe(data,job.ticket))throw Object.assign(new Error('Stale quote'),{obsolete:true});
      this.pages.delete(path);
      this.pages.set(path,{data,etag,checked:performance.now()});
      if(this.pages.size>capacity)this.pages.delete(this.pages.keys().next().value);
      return data;
    }).finally(()=>{
      if(this.jobs.get(path)===job)this.jobs.delete(path);
    });
    this.jobs.set(path,job);
    return job.promise;
  }
}

export const quotes=new QuotePages();

// Keep the speculative queue bounded even on a busy scrolling list.
export function prefetch(root,selection,signal){
  let hover,hovered,idle;
  const hit=e=>e.target.closest?.('a[data-code],button[data-interval]');
  const path=el=>{
    const {symbol,interval}=selection();
    return barsPath(el.dataset.code||symbol,el.dataset.interval||interval);
  };
  function clearHover(){clearTimeout(hover);hovered=null}
  root.addEventListener('pointerover',e=>{
    const el=hit(e);
    if(e.pointerType==='touch'||!el||hovered===el||saveData())return;
    clearHover();hovered=el;
    hover=setTimeout(()=>{if(el.isConnected)quotes.warm(path(el))},80);
  },{signal});
  root.addEventListener('pointerout',e=>{
    if(hovered&&!hovered.contains(e.relatedTarget))clearHover();
  },{signal});
  root.addEventListener('focusin',e=>{
    const el=hit(e);
    if(el?.matches(':focus-visible'))quotes.warm(path(el));
  },{signal});
  root.addEventListener('pointerdown',e=>{
    const el=hit(e);
    if(el&&e.button===0){clearHover();quotes.warm(path(el),2)}
  },{signal,passive:true});
  function cancelIdle(){
    if(idle==null)return;
    if(window.cancelIdleCallback)cancelIdleCallback(idle);
    else clearTimeout(idle);
    idle=null;
  }
  signal.addEventListener('abort',()=>{cancelIdle();clearHover()},{once:true});
  return function afterPaint(){
    cancelIdle();
    if(signal.aborted||saveData())return;
    const next=()=>{
      idle=null;
      const {symbol,interval}=selection();
      if(signal.aborted||document.hidden||saveData()||!root.querySelector('#mkFigure[data-frame]:not([aria-busy])'))return;
      const rows=[...root.querySelectorAll('#mkList [data-code]')];
      const i=rows.findIndex(a=>a.dataset.code===symbol);
      if(rows[i+1])quotes.warm(barsPath(rows[i+1].dataset.code,interval),0);
      if(interval!=='1w')quotes.warm(barsPath(symbol,'1w'),0);
    };
    idle=window.requestIdleCallback?requestIdleCallback(next,{timeout:1500}):setTimeout(next,260);
  };
}
