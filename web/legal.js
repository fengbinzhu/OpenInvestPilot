// The public pages own the legal copy. Legacy hash routes render their article.
'use strict';
async function legalPage(name,serial){
  const path=name==='Privacy'?'/privacy':'/terms';
  const lang=currentLang==='zh-CN'?'zh-CN':'en';
  const fallback=document.createElement('a');
  fallback.href=path;
  fallback.textContent=name==='Privacy'?tr('Privacy','隐私说明'):tr('Terms','使用条款');
  $('app').replaceChildren(fallback);
  try{
    const response=await fetch(path,{cache:'no-cache',credentials:'omit'});
    if(!response.ok)return;
    const doc=new DOMParser().parseFromString(await response.text(),'text/html');
    const article=doc.querySelector('article.publicDoc[lang="'+lang+'"]');
    if(article&&serial===viewSerial)$('app').replaceChildren(document.importNode(article,true));
  }catch{ /* The direct link remains available on a transient connection failure. */ }
}

const feedbackKinds=()=>({idea:['bulb',tr('Feature idea','功能建议')],experience:['star',tr('Experience','使用体验')],problem:['alert',tr('Problem','遇到问题')],other:['chat',tr('Other','其他')]});
const feedbackDraft={kind:'idea',text:''};
function feedbackPage(serial){
  $('app').innerHTML=`<article class="plain"><h2>${ic('chat')}${tr('Feedback','反馈')}</h2><p class="lead">${tr('Tell us what to add or what gets in your way.','想要什么功能，或者哪里不好用，都可以告诉我们。')}</p>
    <form id="feedbackForm" class="panel"><div class="kinds" role="radiogroup" aria-label="${tr('Type','类型')}">${Object.entries(feedbackKinds()).map(([k,[i,n]])=>`<label class="chip"><input type="radio" name="kind" value="${k}" ${k===feedbackDraft.kind?'checked':''}>${ic(i)}${n}</label>`).join('')}</div>
     <textarea name="text" rows="6" required maxlength="2000" aria-label="${tr('Your feedback','反馈内容')}" placeholder="${tr('What happened, or what would help? Do not include passwords.','发生了什么，或者怎样会更好？请不要填写密码。')}">${account||!owner?esc(feedbackDraft.text):''}</textarea>
     <div class="bar"><small id="feedbackState" role="status">${account?'':tr('Log in to send. Your text is kept.','登录后即可提交，已写的内容会保留')}</small><button class="dark">${ic('up')}${account?tr('Send','提交'):tr('Log in','登录')}</button></div></form>
    <div id="feedbackList"></div></article>`;
  const form=$('feedbackForm');
  form.oninput=()=>Object.assign(feedbackDraft,Object.fromEntries(new FormData(form)));
  form.onsubmit=e=>{
    e.preventDefault();
    if(!feedbackDraft.text.trim())return;
    if(!account)return backendAction(()=>go('Feedback'));
    sendFeedback();
  };
  if(account)feedbackList(serial);
}
async function sendFeedback(){
  const button=$('feedbackForm').querySelector('button.dark');
  button.disabled=true;
  try{
    const {kind,text}=feedbackDraft;
    await api('/feedback',{kind,text});
    if(feedbackDraft.text===text)feedbackDraft.text='';
    toast(tr('Sent. Thank you.','已提交，谢谢你的反馈'));
    if(page==='Feedback')render();
  }catch(e){
    button.disabled=false;
    if($('feedbackState'))$('feedbackState').textContent=e.status===429?tr('Too many messages. Try again in a minute.','提交太频繁，请一分钟后再试'):e.message;
  }
}
async function feedbackList(serial){
  try{
    const {all,items}=await api('/feedback');
    if(serial!==viewSerial||!items.length)return;
    const kinds=feedbackKinds();
    $('feedbackList').innerHTML=`<h3>${all?tr('All feedback','全部反馈'):tr('Sent by you','我提交的')} · ${items.length}</h3>${items.map(f=>`<section><i data-tip="${kinds[f.kind]?.[1]||''}">${ic(kinds[f.kind]?.[0]||'chat')}</i><div><small>${all?`<span class="username">${esc(displayName(f))}</span> ${uidLine(f)} · `:''}${new Date(f.created).toLocaleString(currentLang)}</small><p class="strategyName">${esc(f.text)}</p></div></section>`).join('')}`;
  }catch(e){if(serial===viewSerial)$('feedbackList').textContent=e.message}
}
