// Forum posts, uploads and players.
'use strict';
// Forum. Drafts live here so that switching pages does not lose them.
const forum={sort:'hot',strategy:null,drafts:{},media:{},picked:new Map(),catalog:[]};
const postLimit=1000;
// Checked here for a quick answer. The server enforces size and total quota again.
const mediaRules={image:{size:5,count:4},video:{size:20,count:1,seconds:120},audio:{size:10,count:1,seconds:600}};
const emojis=[...'😀😂🥹😍🤔😎😭😱👍👎👏🙏💪🔥🚀📈📉💰🎯⚡🎉💡👀❤'];
const hues=[['#0f9d84','#0b5f8a'],['#7a5cd6','#c0508f'],['#e07a3f','#c23b5e'],['#3d7ea6','#5a55c9'],['#5e8f3f','#0f8a78'],['#c44f86','#e2894a'],['#2f6fd0','#17a3a3'],['#a8568f','#5b4bb8']];
const clock=s=>Math.floor(s/60)+':'+String(Math.floor(s%60)).padStart(2,'0');
function face(user,name,cls=''){
  const [a,b]=hues[hash(user)%hues.length];
  return `<span class="avatar face ${cls}" style="--a:${a};--b:${b}" aria-hidden="true">${esc([...(name||user)][0].toUpperCase())}</span>`;
}
function ago(value){
  const minutes=Math.floor((Date.now()-new Date(value))/60000);
  if(minutes<1)return tr('now','刚刚');
  if(minutes<60)return tr(minutes+'m',minutes+' 分钟');
  if(minutes<1440)return tr(Math.floor(minutes/60)+'h',Math.floor(minutes/60)+' 小时');
  if(minutes<10080)return tr(Math.floor(minutes/1440)+'d',Math.floor(minutes/1440)+' 天');
  return new Date(value).toLocaleDateString(currentLang);
}
// Splits text at "@name", longest names first, so one name inside another is not cut short.
function splitMentions(text,names){
  const parts=[],known=[...names].sort((a,b)=>b.length-a.length);
  let from=0,at=text.indexOf('@');
  while(at>=0){
    const name=known.find(n=>text.startsWith(n,at+1));
    if(name){
      if(at>from)parts.push({text:text.slice(from,at)});
      parts.push({name});from=at+1+name.length;
    }
    at=text.indexOf('@',Math.max(from,at+1));
  }
  if(from<text.length)parts.push({text:text.slice(from)});
  return parts;
}
function webLinks(text){
  const found=[];
  for(const m of text.matchAll(/https?:\/\/[^\s<>"'，。！？；：、（）【】《》]+/gi)){
    const raw=m[0].replace(/[.,;:!?)\]]+$/,'');
    try{found.push({raw,at:m.index,url:new URL(raw)})}catch{}
  }
  return found;
}
function plainText(text){
  let html='',from=0;
  for(const {raw,at,url} of webLinks(text)){
    const label=raw.replace(/^https?:\/\/(www\.)?/i,'');
    html+=esc(text.slice(from,at))+`<a class="at" href="${esc(url.href)}" target="_blank" rel="noopener noreferrer nofollow">${esc(label.length>42?label.slice(0,40)+'…':label)}</a>`;
    from=at+raw.length;
  }
  return html+esc(text.slice(from));
}
function postText(p){
  const ids=new Map(p.strategies.map(s=>[s.label,s.id]));
  return splitMentions(p.text,ids.keys()).map(x=>x.name===undefined?plainText(x.text):ids.get(x.name)?`<a class="at" href="#A-Shares/${esc(ids.get(x.name))}">@${esc(x.name)}</a>`:`<span class="at off" title="${tr('No longer public','该策略已不再公开')}">@${esc(x.name)}</span>`).join('');
}
function linkCard(p){
  const link=webLinks(p.text)[0];
  if(!link||p.media.length)return '';
  const host=link.url.hostname.replace(/^www\./,''),[a,b]=hues[hash(host)%hues.length];
  let path=link.url.pathname+link.url.search;
  try{path=decodeURIComponent(path)}catch{}
  return `<a class="linkCard" href="${esc(link.url.href)}" target="_blank" rel="noopener noreferrer nofollow"><i style="--a:${a};--b:${b}">${ic('globe')}</i><span><b class="strategyName">${esc(host)}</b><small class="strategyName">${esc(path==='/'?link.url.origin:path)}</small></span>${ic('out')}</a>`;
}
function mentioned(text){
  const byName=new Map();
  for(const v of forum.catalog)if(!byName.has(v.name))byName.set(v.name,v.id);
  for(const [name,id] of forum.picked)byName.set(name,id);
  return [...new Set(splitMentions(text,byName.keys()).filter(x=>x.name!==undefined).map(x=>x.name))].map(name=>({name,id:byName.get(name)}));
}
const curveOf=v=>v?.shared?`<span class="curve" data-path="/strategies/${esc(v.id)}/shared" data-change="${v.shared.metrics.full?.annualized??v.shared.metrics.cumulative??0}"></span>`:'';
function strategyQuote(id){
  const v=forum.catalog.find(x=>x.id===id);
  if(!v)return '';
  const m=v.shared?.metrics?.full;
  return `<a class="quote" href="#A-Shares/${esc(id)}" style="--c:${colors[glyph(v)]}"><span class="sid">${tile(glyph(v))}<span><b class="strategyName">${esc(v.name)}</b><small>${sourceName(v)} · ${v.kind==='cross'?tr('Cross section','截面选股'):tr('Timing','择时')}</small></span>
    ${m?.annualized==null?'':`<span class="end"><b class="${signed(m.annualized)}">${percentShort(m.annualized)}</b><small>${tr('Annualized','年化收益')}</small></span>`}</span>${curveOf(v)}</a>`;
}
function bars(peaks){
  const list=/^[0-9]{8,64}$/.test(peaks||'')?[...peaks]:Array(48).fill(2);
  return list.map(n=>`<i style="height:${14+n*9.5}%"></i>`).join('');
}
function audioBox(m,src){
  return `<div class="tune" data-src="${esc(src)}"><button type="button" class="sb" data-tune aria-label="${tr('Play or pause','播放或暂停')}">${ic('play')}</button><div><b class="strategyName">${esc(m.name||tr('Audio','音频'))}</b><div class="bars" data-seek>${bars(m.peaks)}</div></div><small class="time">${m.seconds?clock(m.seconds):''}</small></div>`;
}
function mediaBox(p){
  const list=p.media;
  if(!list.length)return '';
  const src=m=>'/api/media/'+encodeURIComponent(m.id);
  if(list[0].kind==='audio')return audioBox(list[0],src(list[0]));
  if(list[0].kind==='video'){
    const m=list[0],ratio=m.width&&m.height?Math.min(2.4,Math.max(.75,m.width/m.height)):16/9;
    return `<button type="button" class="sb clip" style="aspect-ratio:${ratio};max-width:${Math.round(520*ratio)}px" data-clip="${esc(src(m))}" aria-label="${tr('Play video','播放视频')}">${m.thumb?`<img src="data:image/jpeg;base64,${esc(m.thumb)}" alt="">`:''}<i>${ic('play')}</i>${m.seconds?`<small>${clock(m.seconds)}</small>`:''}</button>`;
  }
  const one=list.length===1&&list[0].width&&list[0].height?Math.min(2.4,Math.max(.8,list[0].width/list[0].height)):0;
  return `<div class="shots n${list.length}" ${one?`style="aspect-ratio:${one};max-width:${Math.round(520*one)}px"`:''}>${list.map((m,i)=>`<button type="button" class="sb" data-shot="${i}" aria-label="${tr('View image','查看图片')} ${i+1}"><img src="${esc(src(m))}" alt="" loading="lazy" decoding="async"></button>`).join('')}</div>`;
}
function postCard(p,view='list'){
  // An own reply in My posts stands alone, with the post it answers above it.
  const name=p.name||p.username,open=view==='list'||view==='brief',up=p.parent,nested=view==='reply'||up;
  const count=n=>`<span>${n||''}</span>`;
  return `<article class="post ${view}" data-post="${esc(p.id)}" ${open?`data-open="${esc(up?.id||p.id)}"`:''}>${face(p.username,p.name)}<div>
    <div class="by"><b class="username">${esc(name)}</b><span class="username">@${esc(p.username)}</span><time datetime="${esc(p.created)}" title="${esc(new Date(p.created).toLocaleString(currentLang))}">· ${ago(p.created)}</time></div>
    ${up?`<small class="above">${ic('reply')}<b class="username">${esc(up.name||'@'+up.username)}</b><span class="strategyName">${esc(up.text)||tr('Media','图片或音视频')}</span></small>`:''}${p.text?`<p class="strategyName">${postText(p)}</p>`:''}${mediaBox(p)}${linkCard(p)}
    ${view==='brief'?'':p.strategies.filter(s=>s.id).slice(0,2).map(s=>strategyQuote(s.id)).join('')}
    <div class="acts">${nested?'':`<button class="sb" data-reply="${esc(p.id)}" title="${tr('Reply','回复')}" aria-label="${tr('Reply','回复')} ${p.replies}">${ic('chat')}${count(p.replies)}</button>`}
     <button class="sb like ${p.liked?'on':''}" data-like="${esc(p.id)}" aria-pressed="${p.liked}" title="${tr('Like','点赞')}" aria-label="${tr('Like','点赞')} ${p.likes}">${ic('heart')}${count(p.likes)}</button>
     ${nested?'':`<button class="sb" data-link="${esc(p.id)}" title="${tr('Copy link','复制链接')}" aria-label="${tr('Copy link','复制链接')}">${ic('link')}</button>`}
     ${p.can_delete?`<button class="sb last" data-drop="${esc(p.id)}" title="${tr('Delete','删除')}" aria-label="${tr('Delete','删除')}">${ic('trash')}</button>`:''}</div></div></article>`;
}
function composer(key){
  const reply=!!key,tool=(name,icon,label)=>`<button type="button" class="sb" data-tool="${name}" title="${label}" aria-label="${label}">${ic(icon)}</button>`;
  return `<form class="compose" data-key="${esc(key)}">${face(account.username,account.name)}<div>
    <textarea rows="${reply?1:2}" maxlength="${postLimit}" aria-label="${reply?tr('Your reply','回复内容'):tr('Your post','帖子内容')}" placeholder="${reply?tr('Post your reply','写下你的回复'):tr('What are you thinking about? Type @ to mention a strategy','想聊点什么？输入 @ 可以提到策略')}">${esc(forum.drafts[key]||'')}</textarea>
    <div class="atList" role="listbox" hidden></div><div class="picks"></div><div class="linked"></div>
    <div class="emojis" hidden>${emojis.map(e=>`<button type="button" class="sb" data-emoji="${e}">${e}</button>`).join('')}</div>
    <small class="fault" role="alert"></small>
    <div class="acts">${tool('image','image',tr('Images: up to 4, compressed before upload','图片：最多 4 张，上传前自动压缩'))}${tool('video','video',tr('Video: up to 20 MB and 2 minutes','视频：不超过 20 MB、2 分钟'))}${tool('audio','mic',tr('Audio: up to 10 MB and 10 minutes','音频：不超过 10 MB、10 分钟'))}${tool('at','at',tr('Mention a strategy','提到策略'))}${tool('emoji','smile',tr('Emoji','表情'))}
     <span class="ring" hidden><svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="9" pathLength="100"/></svg><small></small></span><button class="dark">${reply?tr('Reply','回复'):tr('Post','发布')}</button></div>
    <input type="file" hidden></div></form>`;
}
const composerOf=key=>find(`.compose[data-key="${key}"]`);
function composerReady(key){
  const form=composerOf(key),list=forum.media[key]||[];
  if(form&&!form.dataset.busy)form.querySelector('.dark').disabled=list.some(m=>!m.id)||!((forum.drafts[key]||'').trim()||list.length);
}
function composerFault(key,text){const n=composerOf(key)?.querySelector('.fault');if(n)n.textContent=text}
function paintPicks(key){
  const box=composerOf(key)?.querySelector('.picks'),list=forum.media[key]||[];
  if(!box)return;
  box.className='picks n'+list.length;
  box.innerHTML=list.map((m,i)=>`<div class="pick ${m.kind} ${m.id?'':'busy'}">${m.kind==='image'?`<img src="${m.url}" alt="">`:m.kind==='video'?`<video src="${m.url}" muted playsinline preload="metadata"></video>`:`<div class="bars">${bars(m.meta?.peaks)}</div><b class="strategyName">${esc(m.name)}</b>`}
    ${m.id?'':`<span class="load"><i style="width:${m.progress||0}%"></i></span>`}<button type="button" class="sb" data-unpick="${i}" aria-label="${tr('Remove','移除')}">${ic('close')}</button></div>`).join('');
  composerReady(key);
}
function dropPicks(key){
  for(const m of forum.media[key]||[]){m.gone=true;m.xhr?.abort();URL.revokeObjectURL(m.url)}
  delete forum.media[key];
}
// Re-encoding shrinks photos and removes location data stored in the file.
async function shrink(file){
  const pic=await createImageBitmap(file),scale=Math.min(1,1920/Math.max(pic.width,pic.height));
  if(file.type==='image/gif')return {blob:file,meta:{width:pic.width,height:pic.height}};
  const canvas=document.createElement('canvas');
  canvas.width=Math.max(1,Math.round(pic.width*scale));canvas.height=Math.max(1,Math.round(pic.height*scale));
  const g=canvas.getContext('2d'),save=(type,q)=>new Promise(r=>canvas.toBlob(r,type,q));
  g.drawImage(pic,0,0,canvas.width,canvas.height);
  let blob=await save('image/webp',.82);
  if(blob?.type!=='image/webp'){
    g.globalCompositeOperation='destination-over';g.fillStyle='#fff';g.fillRect(0,0,canvas.width,canvas.height);
    blob=await save('image/jpeg',.84);
  }
  return {blob,meta:{width:canvas.width,height:canvas.height}};
}
function probe(tag,url,ready){
  return new Promise((done,fail)=>{
    const n=document.createElement(tag),timer=setTimeout(()=>fail(Error('timeout')),15000);
    n.muted=true;n.preload='auto';n.playsInline=true;
    n.onerror=()=>{clearTimeout(timer);fail(Error('decode'))};
    n[ready]=()=>{clearTimeout(timer);done(n)};
    n.src=url;
  });
}
async function inspectVideo(file,url){
  const v=await probe('video',url,'onloadeddata');
  if(!v.videoWidth)throw Error('decode');
  const meta={width:v.videoWidth,height:v.videoHeight,seconds:v.duration};
  // A tiny still travels with the post, so the feed downloads no video until someone plays it.
  await new Promise(r=>{v.onseeked=r;setTimeout(r,2500);v.currentTime=Math.min(1,(v.duration||0)/4)});
  const canvas=document.createElement('canvas'),scale=200/Math.max(v.videoWidth,v.videoHeight);
  canvas.width=Math.round(v.videoWidth*scale)||1;canvas.height=Math.round(v.videoHeight*scale)||1;
  canvas.getContext('2d').drawImage(v,0,0,canvas.width,canvas.height);
  const thumb=canvas.toDataURL('image/jpeg',.55).split(',')[1];
  if(thumb.length<=8000)meta.thumb=thumb;
  v.removeAttribute('src');v.load();
  return {blob:file,meta};
}
async function inspectAudio(file,url){
  const a=await probe('audio',url,'onloadedmetadata'),meta={seconds:a.duration,name:file.name.replace(/\.[^.]+$/,'').slice(0,80)};
  a.removeAttribute('src');
  try{
    const context=new OfflineAudioContext(1,1,8000),data=(await context.decodeAudioData(await file.arrayBuffer())).getChannelData(0);
    const size=Math.floor(data.length/48),step=Math.max(1,Math.floor(size/400));
    const levels=Array.from({length:48},(_,i)=>{let sum=0,n=0;for(let j=i*size;j<(i+1)*size;j+=step){sum+=data[j]**2;n++}return Math.sqrt(sum/(n||1))});
    const top=Math.max(...levels)||1;
    if(size)meta.peaks=levels.map(x=>Math.min(9,Math.round(x/top*9))).join('');
  }catch{}
  return {blob:file,meta};
}
function uploadMedia(item,blob,meta,key){
  return new Promise((done,fail)=>{
    const x=item.xhr=new XMLHttpRequest();
    x.open('POST','/api/media');x.setRequestHeader('X-OIP','browser');
    x.setRequestHeader('Content-Type',blob.type||'application/octet-stream');
    x.setRequestHeader('X-OIP-Media',encodeURIComponent(JSON.stringify(meta)));
    x.upload.onprogress=e=>{
      item.progress=Math.round(e.loaded/e.total*100);
      const bar=composerOf(key)?.querySelectorAll('.pick')[forum.media[key]?.indexOf(item)]?.querySelector('.load i');
      if(bar)bar.style.width=item.progress+'%';
    };
    x.onload=()=>{if(x.status===201)done(JSON.parse(x.responseText));else fail(Object.assign(Error('upload'),{status:x.status}))};
    x.onerror=()=>fail(Error('network'));x.onabort=()=>fail(Error('abort'));
    x.send(blob);
  });
}
async function addMedia(key,files){
  composerFault(key,'');
  for(const file of files){
    const kind=file.type.split('/')[0],rule=mediaRules[kind],list=forum.media[key]||=[];
    if(!rule||file.type==='image/svg+xml'){composerFault(key,tr('Only images, video and audio can be attached.','只支持图片、视频和音频'));continue}
    if(list.length&&(list[0].kind!==kind||list.length>=rule.count)){composerFault(key,tr('Attach up to four images, or one video or audio file.','每条最多 4 张图片，或 1 个视频，或 1 个音频'));break}
    const big=()=>Error(tr(`This ${kind} is larger than ${rule.size} MB.`,`${{image:'图片',video:'视频',audio:'音频'}[kind]}超过 ${rule.size} MB`));
    const item={kind,name:file.name,url:URL.createObjectURL(file),progress:0};
    list.push(item);paintPicks(key);
    try{
      if(file.size>(kind==='image'&&file.type!=='image/gif'?40:rule.size)*1048576)throw big();
      let ready;
      try{ready=await (kind==='image'?shrink(file):kind==='video'?inspectVideo(file,item.url):inspectAudio(file,item.url))}
      catch{throw Error(tr('The browser cannot open this file. Try JPG, PNG, MP4 or MP3.','浏览器无法打开这个文件，建议使用 JPG、PNG、MP4 或 MP3'))}
      if(rule.seconds&&Number.isFinite(ready.meta.seconds)&&ready.meta.seconds>rule.seconds+1)throw Error(tr(`Keep it under ${rule.seconds/60} minutes.`,`时长不能超过 ${rule.seconds/60} 分钟`));
      if(ready.blob.size>rule.size*1048576)throw big();
      if(!Number.isFinite(ready.meta.seconds))delete ready.meta.seconds;
      item.meta=ready.meta;
      if(item.gone)continue;
      item.id=(await uploadMedia(item,ready.blob,ready.meta,key)).id;
    }catch(e){
      if(item.gone)continue;
      list.splice(list.indexOf(item),1);URL.revokeObjectURL(item.url);
      composerFault(key,{413:tr('This file is too large.','文件太大'),415:tr('This file type is not supported.','不支持这种文件格式'),429:tr('You have reached today’s upload limit of 100 MB.','今天的上传量已达到 100 MB 上限'),507:tr('Media storage is full. Please tell an administrator.','媒体空间已满，请联系管理员'),401:tr('Please log in again.','请重新登录')}[e.status]||(['upload','network'].includes(e.message)?tr('Upload failed. Try again.','上传失败，请重试'):e.message));
    }
    if(!item.gone)paintPicks(key);
  }
}
function bindComposer(form){
  const key=form.dataset.key,area=form.querySelector('textarea'),list=form.querySelector('.atList'),input=form.querySelector('[type=file]'),faces=form.querySelector('.emojis');
  let options=[],active=0;
  const close=()=>{list.hidden=true;options=[]};
  const query=()=>/@([^@\n]{0,40})$/.exec(area.value.slice(0,area.selectionStart));
  const mark=()=>[...list.children].forEach((n,i)=>{n.setAttribute('aria-selected',i===active);n.classList.toggle('on',i===active)});
  const suggest=()=>{
    const found=query(),q=found?.[1].toLowerCase();
    options=found&&!forum.catalog.some(v=>q.startsWith(v.name.toLowerCase()))?forum.catalog.filter(v=>v.name.toLowerCase().includes(q)).slice(0,6):[];
    active=0;list.hidden=!options.length;
    list.innerHTML=options.map((v,i)=>`<button type="button" class="sb" role="option" data-i="${i}">${tile(glyph(v))}<span class="strategyName">${esc(v.name)}</span><small>${sourceName(v)}</small></button>`).join('');
    mark();
  };
  const paint=()=>{
    area.style.height='';area.style.height=area.scrollHeight+'px';
    const used=area.value.length,ring=form.querySelector('.ring');
    ring.hidden=!used;ring.classList.toggle('near',postLimit-used<=50);
    ring.querySelectorAll('circle')[1].style.strokeDasharray=used/postLimit*100+' 100';
    ring.querySelector('small').textContent=postLimit-used<=50?postLimit-used:'';
    form.querySelector('.linked').innerHTML=mentioned(area.value).map(s=>`<span class="strategyName">${ic('trend')}${esc(s.name)}</span>`).join('');
    composerReady(key);
  };
  const insert=(text,start=area.selectionStart)=>{
    area.setRangeText(text,start,area.selectionEnd,'end');
    forum.drafts[key]=area.value;paint();area.focus();
  };
  const pick=v=>{
    forum.picked.set(v.name,v.id);
    insert('@'+v.name+' ',query()?area.selectionStart-query()[0].length:undefined);close();
  };
  area.oninput=()=>{forum.drafts[key]=area.value;composerFault(key,'');paint();suggest()};
  area.onclick=suggest;
  area.onkeydown=e=>{
    if(e.isComposing)return;
    if((e.ctrlKey||e.metaKey)&&e.key==='Enter'){e.preventDefault();form.requestSubmit();return}
    if(list.hidden)return;
    if(e.key==='ArrowDown'||e.key==='ArrowUp'){e.preventDefault();active=(active+(e.key==='ArrowDown'?1:-1)+options.length)%options.length;mark()}
    else if(e.key==='Enter'||e.key==='Tab'){e.preventDefault();pick(options[active])}
    else if(e.key==='Escape'){e.preventDefault();close()}
  };
  area.onblur=()=>setTimeout(()=>{if(!form.contains(document.activeElement))close()},150);
  area.onpaste=e=>{const files=[...e.clipboardData.files];if(files.length){e.preventDefault();addMedia(key,files)}};
  form.ondragover=e=>{if([...e.dataTransfer.types].includes('Files')){e.preventDefault();form.classList.add('drop')}};
  form.ondragleave=e=>{if(!form.contains(e.relatedTarget))form.classList.remove('drop')};
  form.ondrop=e=>{form.classList.remove('drop');if(e.dataTransfer.files.length){e.preventDefault();addMedia(key,[...e.dataTransfer.files])}};
  input.onchange=()=>{addMedia(key,[...input.files]);input.value=''};
  list.onmousedown=e=>e.preventDefault();
  form.onclick=e=>{
    const b=e.target.closest('button');
    if(!b)return;
    const {tool,i,emoji,unpick}=b.dataset;
    if(i!==undefined)pick(options[+i]);
    else if(emoji)insert(emoji);
    else if(unpick!==undefined){
      const [m]=forum.media[key].splice(+unpick,1);
      m.gone=true;m.xhr?.abort();URL.revokeObjectURL(m.url);composerFault(key,'');paintPicks(key);
    }else if(tool==='emoji')faces.hidden=!faces.hidden;
    else if(tool==='at'){if(!query())insert('@');area.focus();suggest()}
    else if(tool){
      input.accept={image:'image/jpeg,image/png,image/webp,image/gif',video:'video/mp4,video/webm,video/quicktime',audio:'audio/*'}[tool];
      input.multiple=tool==='image';input.click();
    }
  };
  form.onsubmit=e=>{e.preventDefault();sendPost(key)};
  paint();paintPicks(key);
}
async function sendPost(key){
  const form=composerOf(key),button=form?.querySelector('.dark'),text=forum.drafts[key]||'',list=[...forum.media[key]||[]];
  if(!button||button.disabled)return;
  form.dataset.busy='1';button.disabled=form.inert=true;
  try{
    await api('/posts',{text,parent_id:key||undefined,strategies:mentioned(text).map(s=>s.id),media:list.map(m=>m.id)});
    // The form may have been drawn again meanwhile. Only what was sent goes away.
    if(forum.drafts[key]===text)delete forum.drafts[key];
    for(const m of list)URL.revokeObjectURL(m.url);
    forum.media[key]=(forum.media[key]||[]).filter(m=>!list.includes(m));
    if(!key)forum.sort='new';
    toast(key?tr('Reply posted','已回复'):tr('Posted','已发布'));
    if(page==='Forum')render();
  }catch(e){
    if(!form.isConnected){toast(e.message);return}
    delete form.dataset.busy;form.inert=false;composerReady(key);
    composerFault(key,e.status===429?tr('Too many posts. Try again in a minute.','发布太频繁，请一分钟后再试'):e.status===404?tr('This post was removed.','这条帖子已被删除'):e.status===400?tr('Check the mentioned strategies (up to five) and the attached files.','请检查提到的策略（最多 5 个）和附件'):e.message);
  }
}
function nameDialog(then){
  const d=$('modal');
  d.innerHTML=`<div class="bar"><h2>${tr('Nickname','昵称')}</h2><button class="ib" onclick="modal.close()" aria-label="${tr('Close','关闭')}">${ic('close')}</button></div>
    <form id="nameForm"><p>${tr('Shown in the forum next to @'+esc(account.username)+'. Leave it empty to use your username.','显示在论坛中 @'+esc(account.username)+' 的旁边。留空则使用用户名。')}</p>
    <label>${tr('Nickname','昵称')}<input id="nickname" autocomplete="nickname" maxlength="30" value="${esc(account.name||'')}"></label>
    <button class="dark">${tr('Save','保存')}</button><p role="alert" id="nameErr"></p></form>`;
  $('nameForm').onsubmit=async e=>{
    e.preventDefault();
    try{
      account=await api('/me/name',{name:$('nickname').value});
      d.close();then();
    }catch(err){$('nameErr').textContent=err.status===400?tr('This nickname contains unsupported characters.','昵称含有不支持的字符'):err.message}
  };
  if(!d.open)d.showModal();
  $('nickname').focus();
}
function showPost(id,reply){forum.focus=!!reply;pilot=id;go('Forum',true)}
function forumAbout(id){pilot=null;forum.strategy=id;page='Forum';render();scrollTo(0,0)}
function discuss(id,name){
  if(!forum.drafts['']?.trim()){forum.drafts['']=forum.prefill='@'+name+' ';forum.picked.set(name,id)}
  forumAbout(id);
}
function removePost(id){
  const d=$('modal');
  d.innerHTML=`<h2>${tr('Delete this?','确定删除？')}</h2><p>${tr('Attached files are deleted too, and replies to a deleted post are no longer shown. It cannot be restored.','附件会一并删除，帖子下面的回复也不再显示。删除后无法恢复。')}</p><div class="row"><button class="dark" id="dropPost">${tr('Delete','删除')}</button><button onclick="modal.close()">${tr('Cancel','取消')}</button></div>`;
  $('dropPost').onclick=async()=>{
    $('dropPost').disabled=true;
    try{
      await api('/posts/'+id+'/delete',null);d.close();toast(tr('Deleted','已删除'));
      if(page==='Forum'&&pilot===id)go('Forum');else render();
    }catch(e){d.close();toast(e.message)}
  };
  d.showModal();
}
async function likePost(id){
  const buttons=[...document.querySelectorAll(`[data-like="${id}"]`)],liked=!buttons[0].classList.contains('on');
  if(buttons[0].disabled)return;
  buttons.forEach(b=>{b.disabled=true;b.classList.toggle('on',liked);b.classList.toggle('burst',liked)});
  try{
    const r=await api('/posts/'+id+'/like',{liked});
    for(const b of buttons){
      b.classList.toggle('on',r.liked);b.setAttribute('aria-pressed',r.liked);
      b.setAttribute('aria-label',tr('Like','点赞')+' '+r.likes);
      b.querySelector('span').textContent=r.likes||'';
    }
  }catch(e){
    buttons.forEach(b=>{b.classList.toggle('on',!liked);b.classList.remove('burst')});
    toast(e.status===404?tr('This post was removed.','这条帖子已被删除'):e.message);
  }
  buttons.forEach(b=>b.disabled=false);
}
async function copyPostLink(id){
  const url=location.origin+location.pathname+'#Forum/'+id;
  try{await navigator.clipboard.writeText(url);toast(tr('Link copied','链接已复制'))}catch{toast(url)}
}
// One player for the page. Audio and video start loading only when someone presses play.
let tune=null;
function stopTune(){
  if(!tune)return;
  tune.audio.pause();tune.audio.removeAttribute('src');
  tune.box.querySelector('button').innerHTML=ic('play');tune.box.classList.remove('on');
  tune=null;
}
function playTune(box,at){
  if(tune?.box!==box){
    stopTune();
    const audio=new Audio(box.dataset.src),lines=[...box.querySelectorAll('.bars i')],button=box.querySelector('button');
    tune={box,audio};box.classList.add('on');
    audio.ontimeupdate=()=>{
      if(!audio.duration)return;
      lines.forEach((n,i)=>n.classList.toggle('done',(i+.5)/lines.length<=audio.currentTime/audio.duration));
      box.querySelector('.time').textContent=clock(audio.currentTime);
    };
    audio.onplay=()=>button.innerHTML=ic('pause');
    audio.onpause=()=>button.innerHTML=ic('play');
    audio.onerror=()=>{if(tune?.audio===audio){toast(tr('This audio cannot be played.','这段音频无法播放'));stopTune()}};
  }else if(at===undefined&&!tune.audio.paused)return tune.audio.pause();
  const {audio}=tune,seek=()=>{if(at!==undefined&&audio.duration)audio.currentTime=at*audio.duration};
  if(audio.readyState)seek();else audio.addEventListener('loadedmetadata',seek,{once:true});
  document.querySelectorAll('.clipOn').forEach(v=>v.pause());
  audio.play().catch(()=>{});
}
function lightbox(sources,at){
  const d=$('lightbox');
  const show=()=>d.innerHTML=`<img src="${esc(sources[at])}" alt=""><button class="sb x" data-x aria-label="${tr('Close','关闭')}">${ic('close')}</button>${sources.length>1?`<button class="sb prev" data-by="-1" aria-label="${tr('Previous','上一张')}">${ic('back')}</button><button class="sb next" data-by="1" aria-label="${tr('Next','下一张')}">${ic('arrow')}</button><small>${at+1} / ${sources.length}</small>`:''}`;
  const by=n=>{at=(at+n+sources.length)%sources.length;show()};
  d.onclick=e=>{const b=e.target.closest('[data-by]');if(b)by(+b.dataset.by);else if(e.target.tagName!=='IMG')d.close()};
  d.onkeydown=e=>{if(sources.length>1&&(e.key==='ArrowLeft'||e.key==='ArrowRight'))by(e.key==='ArrowLeft'?-1:1)};
  show();d.showModal();
}
document.addEventListener('click',e=>{
  const box=e.target.closest?.('.tune');
  if(box){
    const bar=e.target.closest('[data-seek]');
    if(bar){const r=bar.getBoundingClientRect();playTune(box,Math.min(.999,Math.max(0,(e.clientX-r.left)/r.width)))}
    else if(e.target.closest('[data-tune]'))playTune(box);
    return;
  }
  const post=e.target.closest?.('.post');
  if(!post)return;
  const b=e.target.closest('button');
  if(b){
    const {like,reply,link,drop,shot,clip}=b.dataset;
    if(like)likePost(like);
    else if(shot!==undefined)lightbox([...post.querySelectorAll('.shots img')].map(n=>n.src),+shot);
    else if(clip){
      const v=document.createElement('video');
      v.className='clipOn';v.controls=v.playsInline=true;v.src=clip;v.style.aspectRatio=b.style.aspectRatio;v.style.maxWidth=b.style.maxWidth;
      v.onplay=stopTune;v.onerror=()=>toast(tr('This video cannot be played.','这个视频无法播放'));
      b.replaceWith(v);v.play().catch(()=>{});
    }
    else if(link)copyPostLink(link);
    else if(drop)removePost(drop);
    else if(reply){const box=pilot===reply&&page==='Forum'&&find('.compose textarea');if(box)box.focus();else showPost(reply,true)}
  }else if(post.dataset.open&&!e.target.closest('a,video')&&!String(getSelection()))showPost(post.dataset.open);
});
// Own posts and replies, a section of My Pilot.
const minePosts={kind:'posts',next:null};
function openMine(kind){minePosts.kind=kind;openTab='posts';go('My Pilot')}
function mineArea(){
  return `<section class="live" id="area-posts" hidden><div class="bar"><div class="tabs" role="group" aria-label="${tr('Type','类型')}">${[['posts',tr('Posts','帖子')],['replies',tr('Replies','回复')]].map(([k,n])=>`<button type="button" data-mine="${k}" class="sb" onclick="minePosts.kind='${k}';loadMine()">${n}<small></small></button>`).join('')}</div>
    <button type="button" onclick="go('Forum')">${ic('users')}${tr('Open forum','去论坛')}</button></div><div id="mineList"></div></section>`;
}
async function loadMine(more){
  const v=minePosts,serial=viewSerial,kind=v.kind,box=$('mineList');
  document.querySelectorAll('[data-mine]').forEach(b=>{const on=b.dataset.mine===kind;b.classList.toggle('on',on);b.setAttribute('aria-pressed',on)});
  if(!more)box.innerHTML=`<p class="feedNote">${tr('Loading…','加载中…')}</p>`;
  const stale=()=>serial!==viewSerial||kind!==v.kind;
  try{
    const [got,sums]=await Promise.all([api('/posts/own?replies='+(kind==='replies')+'&offset='+(more?v.next:0)),api('/posts/mine')]);
    if(stale())return;
    v.next=got.next;
    forum.catalog=pilotCatalog.filter(s=>isPublic(s)&&!s.hidden);
    document.querySelectorAll('[data-mine]').forEach(b=>b.querySelector('small').textContent=sums[b.dataset.mine]||'');
    if(!more)box.innerHTML='';
    box.querySelector('.more')?.remove();
    box.insertAdjacentHTML('beforeend',got.items.filter(p=>!box.querySelector(`[data-post="${p.id}"]`)).map(p=>postCard(p)).join('')+(got.next==null?'':`<button type="button" class="sb more" onclick="this.disabled=true;loadMine(true)">${tr('Show more','加载更多')}</button>`));
    if(!box.children.length)box.innerHTML=`<p class="feedNote">${kind==='posts'?tr('You have not posted yet','你还没有发过帖子'):tr('You have not replied yet','你还没有回复过')}</p>`;
    watchCurves();
  }catch(e){if(!stale())if(more){toast(e.message);box.querySelector('.more').disabled=false}else box.innerHTML=`<p class="feedNote">${esc(e.message)}</p>`}
}
// Offers newer posts instead of moving the page while someone reads.
function watchPosts(serial,newest){
  setTimeout(async()=>{
    if(serial!==viewSerial)return;
    if(!document.hidden)try{
      const {items:[top]}=await api('/posts?sort=new&limit=1'+(forum.strategy?'&strategy='+encodeURIComponent(forum.strategy):''));
      if(serial!==viewSerial)return;
      if(top&&top.created>newest){
        $('feedNew').innerHTML=`<button class="sb">${face(top.username,top.name)}${tr('New posts','有新帖子')}${ic('up')}</button>`;
        $('feedNew').firstChild.onclick=()=>{forum.sort='new';render();scrollTo({top:0,behavior:'smooth'})};
        return;
      }
    }catch{}
    watchPosts(serial,newest);
  },45000);
}
function postOrder(sort){
  return `<div class="tabs postOrder" role="group" aria-label="${tr('Order','排序')}">${[['hot',tr('Popular','热门')],['new',tr('Latest','最新')]].map(([k,n])=>`<button class="sb ${sort===k?'on':''}" aria-pressed="${sort===k}" data-sort="${k}">${n}</button>`).join('')}</div>`;
}
async function forumPage(serial){
  const app=$('app'),id=pilot,[a,b]=hues[hash(account.username)%hues.length];
  app.innerHTML=`<div class="forum"><aside class="feedMe"><div class="banner" style="--a:${a};--b:${b}"></div>${face(account.username,account.name,'big')}<b class="username">${esc(account.name||account.username)}</b><small class="username">@${esc(account.username)}</small><div class="sums" id="mySums"></div><button class="sb" onclick="openMine('posts')">${ic('chat')}${tr('My posts','我的帖子')}</button><button class="sb" id="myName">${ic('sliders')}${account.name?tr('Change nickname','修改昵称'):tr('Set a nickname','设置昵称')}</button></aside>
    <section class="feed" aria-label="${tr('Forum','论坛')}"><div class="feedHead">${id||forum.strategy?iconButton('back',tr('All posts','返回论坛'),"go('Forum')"):''}<h2 id="feedTitle">${id?tr('Post','帖子'):tr('Forum','论坛')}</h2>
     ${id?'':`${postOrder(forum.sort)}${iconButton('user',tr('My posts','我的帖子'),"openMine('posts')",'mineLink')}`}</div>
     <div id="feedNew"></div><div id="feedTop">${id?'':composer('')}</div><div id="feedList">${'<div class="post ghost"><i></i><div><i></i><i></i><i></i></div></div>'.repeat(3)}</div></section>
    <aside class="feedSide" id="feedSide"></aside></div>`;
  app.querySelectorAll('[data-sort]').forEach(b=>b.onclick=()=>{forum.sort=b.dataset.sort;render()});
  $('myName').onclick=()=>nameDialog(render);
  const root=composerOf('');
  if(root)bindComposer(root);
  const query=offset=>'/posts?sort='+forum.sort+'&offset='+offset+(forum.strategy?'&strategy='+encodeURIComponent(forum.strategy):'');
  try{
    const [data,top,list,mine]=await Promise.all([api(id?'/posts/'+id:query(0)),api('/posts/trending'),api('/strategies'),api('/posts/mine')]);
    if(serial!==viewSerial)return;
    pilotCatalog=list;
    forum.catalog=list.filter(v=>isPublic(v)&&!v.hidden);
    $('mySums').innerHTML=[[mine.posts,tr('Posts','帖子'),'posts'],[mine.replies,tr('Replies','回复'),'replies'],[mine.likes,tr('Likes','获赞')]].map(([n,l,k])=>k?`<button type="button" class="sb" onclick="openMine('${k}')"><b>${n}</b><small>${l}</small></button>`:`<span><b>${n}</b><small>${l}</small></span>`).join('');
    $('feedSide').innerHTML=top.length?`<h3>${ic('trend')}${tr('Being discussed','正在热议')}</h3>${top.map((s,i)=>`<button class="sb" data-about="${esc(s.id)}"><i>${i+1}</i><span><b class="strategyName">${esc(s.name)}</b><small>${tr(s.posts+(s.posts===1?' post':' posts'),s.posts+' 条帖子')}</small></span>${curveOf(forum.catalog.find(v=>v.id===s.id))}</button>`).join('')}`:'';
    $('feedSide').onclick=e=>{const b=e.target.closest('[data-about]');if(b)forumAbout(b.dataset.about)};
    if(id){
      $('feedTop').innerHTML=postCard(data.post,'full')+composer(id);
      bindComposer(composerOf(id));
      const box=$('feedList');
      box.innerHTML='';
      const showReplies=({replies,next})=>{
        box.querySelector('.more')?.remove();
        box.insertAdjacentHTML('beforeend',replies.map(p=>postCard(p,'reply')).join('')+(next==null?'':`<button class="sb more">${tr('Show more replies','加载更多回复')}</button>`));
        const button=box.querySelector('.more');
        if(button)button.onclick=async()=>{
          button.disabled=true;
          try{const page=await api('/posts/'+id+'?offset='+next);if(serial===viewSerial)showReplies(page)}catch(e){button.disabled=false;toast(e.message)}
        };
      };
      showReplies(data);
      if(!box.children.length)box.innerHTML=`<p class="feedNote">${tr('No replies yet','还没有回复')}</p>`;
      if(forum.focus)composerOf(id).querySelector('textarea').focus();
      forum.focus=false;
      watchCurves();
      return;
    }
    if(forum.strategy){
      const v=forum.catalog.find(x=>x.id===forum.strategy);
      $('feedTitle').textContent=v?v.name:tr('Strategy','策略');$('feedTitle').className='strategyName';
      if(v)$('feedTop').insertAdjacentHTML('afterbegin',strategyQuote(v.id));
    }
    bindComposer(composerOf(''));
    const show=({items,next},more)=>{
      const box=$('feedList'),seen=new Set([...box.querySelectorAll('.post')].map(n=>n.dataset.post));
      if(!more)box.innerHTML='';
      box.querySelector('.more')?.remove();
      box.insertAdjacentHTML('beforeend',items.filter(p=>!more||!seen.has(p.id)).map(p=>postCard(p)).join('')+(next==null?'':`<button class="sb more">${tr('Show more','加载更多')}</button>`));
      if(!box.children.length)box.innerHTML=`<p class="feedNote">${forum.strategy?tr('No posts about this strategy yet','还没有讨论这个策略的帖子'):tr('No posts yet. Write the first one.','还没有帖子，来发第一条吧')}</p>`;
      [...box.querySelectorAll('.post')].slice(0,6).forEach((n,i)=>{if(!more&&!reducedMotion.matches)n.animate([{opacity:0,transform:'translateY(18px)'},{opacity:1,transform:'none'}],{duration:420,delay:i*60,easing:'cubic-bezier(.2,.75,.2,1)',fill:'backwards'})});
      watchCurves();
      const button=box.querySelector('.more');
      if(button)button.onclick=async()=>{
        button.disabled=true;
        try{const page=await api(query(next));if(serial===viewSerial)show(page,true)}catch(e){button.disabled=false;toast(e.message)}
      };
    };
    show(data);
    watchPosts(serial,new Date().toISOString());
  }catch(e){
    if(serial!==viewSerial)return;
    if(id)$('feedTop').innerHTML='';
    $('feedList').innerHTML=`<p class="feedNote">${id&&e.status===404?tr('This post was removed or does not exist.','这条帖子已被删除或不存在'):esc(e.message)}</p>`;
  }
}
function strategyPosts(v,serial){
  const box=$('strategyPosts');
  let sort='hot',request=0;
  box.innerHTML=`<div class="bar"><div class="row"><h3>${tr('Posts','帖子')}</h3>${postOrder(sort)}</div>
    <div class="row"><button class="sb" id="postWrite">${ic('chat')}${tr('Write a post','发帖讨论')}</button><button class="sb" id="postAll">${tr('View all','查看全部')}${ic('arrow')}</button></div></div>
    <div class="postList" aria-live="polite"></div>`;
  const list=box.querySelector('.postList'),buttons=box.querySelectorAll('[data-sort]');
  async function load(){
    const turn=++request;
    // Keep just enough height for the current scroll position near the page bottom.
    list.style.minHeight=Math.max(0,list.offsetHeight+scrollY+innerHeight-document.documentElement.scrollHeight)+'px';
    list.innerHTML=`<p class="feedNote">${tr('Loading…','加载中…')}</p>`;
    try{
      const {items}=await api('/posts?sort='+sort+'&limit=3&strategy='+encodeURIComponent(v.id));
      if(serial!==viewSerial||turn!==request)return;
      list.innerHTML=items.map(p=>postCard(p,'brief')).join('')||`<p class="feedNote">${tr('Nobody has posted about this strategy yet','还没有人讨论这个策略')}</p>`;
    }catch(e){
      if(serial!==viewSerial||turn!==request)return;
      list.innerHTML=`<p class="feedNote" role="alert">${tr('Could not load posts.','帖子加载失败。')} <button>${tr('Retry','重试')}</button></p>`;
      list.querySelector('button').onclick=load;
    }
  }
  for(const b of buttons)b.onclick=()=>{
    if(sort===b.dataset.sort)return;
    sort=b.dataset.sort;
    for(const item of buttons){item.classList.toggle('on',item===b);item.setAttribute('aria-pressed',item===b)}
    load();
  };
  $('postWrite').onclick=()=>discuss(v.id,v.name);
  $('postAll').onclick=()=>{forum.sort=sort;forumAbout(v.id)};
  load();
}
