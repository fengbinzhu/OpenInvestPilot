// Login, registration and logout.
'use strict';
const institutions=[...Object.entries({'National University of Singapore':'nus.jpg','NExT Research Center':'next.png','Asian Institute of Digital Finance':'aidf.jpg','Hefei University of Technology':'hfut.jpeg','University of Science and Technology of China':'ustc.jpg'}).map(([n,f])=>[n,'https://openfinarena.com/images/organizer/'+f]),...Object.entries({'Fudan University':'fudan.edu.cn','Tsinghua University':'tsinghua.edu.cn','Peking University':'pku.edu.cn','Renmin University of China':'ruc.edu.cn','The University of Hong Kong':'hku.hk','Nanyang Technological University':'ntu.edu.sg','Singapore Management University':'smu.edu.sg'}).map(([n,d])=>[n,'https://www.google.com/s2/favicons?sz=128&domain='+d])];
const seals={'Tsinghua University':'https://upload.wikimedia.org/wikipedia/commons/thumb/e/ec/Tsinghua_University_Logo.svg/250px-Tsinghua_University_Logo.svg.png','Renmin University of China':'https://upload.wikimedia.org/wikipedia/en/thumb/1/11/Renmin_University_of_China_logo.svg/250px-Renmin_University_of_China_logo.svg.png'};for(const entry of institutions)if(seals[entry[0]])entry[1]=seals[entry[0]];
const leadingInstitutions=['National University of Singapore','Nanyang Technological University','Singapore Management University'];institutions.sort(([a],[b])=>(leadingInstitutions.includes(a)?leadingInstitutions.indexOf(a):3)-(leadingInstitutions.includes(b)?leadingInstitutions.indexOf(b):3));
const brands={
  google:'M12.48 10.92v3.28h7.84c-.24 1.84-.853 3.187-1.787 4.133-1.147 1.147-2.933 2.4-6.053 2.4-4.827 0-8.6-3.893-8.6-8.72s3.773-8.72 8.6-8.72c2.6 0 4.507 1.027 5.907 2.347l2.307-2.307C18.747 1.44 16.133 0 12.48 0 5.867 0 .307 5.387.307 12s5.56 12 12.173 12c3.573 0 6.267-1.173 8.373-3.36 2.16-2.16 2.84-5.213 2.84-7.667 0-.76-.053-1.467-.173-2.053H12.48z',
  microsoft:'M1 1h10.500v10.500H1zM12.500 1H23v10.500H12.500zM1 12.500h10.500V23H1zM12.500 12.500H23V23H12.500z',
  github:'M12 .297c-6.63 0-12 5.373-12 12 0 5.303 3.438 9.8 8.205 11.385.6.113.82-.258.82-.577 0-.285-.01-1.04-.015-2.04-3.338.724-4.042-1.61-4.042-1.61C4.422 18.07 3.633 17.7 3.633 17.7c-1.087-.744.084-.729.084-.729 1.205.084 1.838 1.236 1.838 1.236 1.07 1.835 2.809 1.305 3.495.998.108-.776.417-1.305.76-1.605-2.665-.3-5.466-1.332-5.466-5.93 0-1.31.465-2.38 1.235-3.22-.135-.303-.54-1.523.105-3.176 0 0 1.005-.322 3.3 1.23.96-.267 1.98-.399 3-.405 1.02.006 2.04.138 3 .405 2.28-1.552 3.285-1.23 3.285-1.23.645 1.653.24 2.873.12 3.176.765.84 1.23 1.91 1.23 3.22 0 4.61-2.805 5.625-5.475 5.92.42.36.81 1.096.81 2.22 0 1.606-.015 2.896-.015 3.286 0 .315.21.69.825.57C20.565 22.092 24 17.592 24 12.297c0-6.627-5.373-12-12-12',
  apple:'M12.152 6.896c-.948 0-2.415-1.078-3.96-1.04-2.04.027-3.91 1.183-4.961 3.014-2.117 3.675-.546 9.103 1.519 12.09 1.013 1.454 2.208 3.09 3.792 3.039 1.52-.065 2.09-.987 3.935-.987 1.831 0 2.35.987 3.96.948 1.637-.026 2.676-1.48 3.676-2.948 1.156-1.688 1.636-3.325 1.662-3.415-.039-.013-3.182-1.221-3.22-4.857-.026-3.04 2.48-4.494 2.597-4.559-1.429-2.09-3.623-2.324-4.39-2.376-2-.156-3.675 1.09-4.61 1.09zM15.53 3.83c.843-1.012 1.4-2.427 1.245-3.83-1.207.052-2.662.805-3.532 1.818-.78.896-1.454 2.338-1.273 3.714 1.338.104 2.715-.688 3.559-1.701'
};
const providerNames={google:'Google',microsoft:'Microsoft',github:'GitHub',apple:'Apple'};
const brandIcon=p=>`<svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="${brands[p]}"/></svg>`;
let wanted='';  // The page to return to after a sign-in elsewhere
async function paintProviders(){
  let ready={};
  try{ready=await api('/auth/providers')}catch{/* The password form still works */}
  if($('providers'))$('providers').innerHTML=Object.entries(providerNames).map(([p,n])=>`<button type="button" ${ready[p]?`onclick="signInWith('${p}')"`:'disabled'} aria-label="${tr('Continue with '+n,'使用 '+n+' 登录')}">${brandIcon(p)}${n}${ready[p]?'':`<em class="soon">${tr('Soon','即将开放')}</em>`}</button>`).join('');
}
async function signInWith(p,link=false){
  try{
    const {url}=await api(link?`/me/logins/${p}/link`:`/auth/${p}/start`,null);
    try{sessionStorage.setItem('oip-return',afterLogin?wanted:location.hash)}catch{/* Opens Explore instead */}
    location.assign(url);
  }catch(e){toast(e.data?.site?tr('Open the site at ','请从这个地址打开网站：')+e.data.site:e.message)}
}
// The provider sends the browser back with the outcome in the address.
function signInResult(){
  const result=new URLSearchParams(location.search).get('login');
  if(!result)return;
  let to='';
  try{to=sessionStorage.getItem('oip-return')||'';sessionStorage.removeItem('oip-return')}catch{/* Not available */}
  history.replaceState(null,'',location.pathname+(to||(account?'#Explore':'')));
  storage.setItem('oip-session',String(Date.now()));
  return ()=>{
    const text={linked:tr('Linked','已绑定'),used:tr('Already linked to another account here','该账号已绑定其他用户'),expired:tr('Sign-in expired. Try again.','登录已过期，请重试'),cancelled:tr('Sign-in cancelled','已取消登录'),failed:tr('Sign-in failed. Try again.','登录失败，请重试')}[result];
    if(result==='new'&&account)return nameDialog(render);
    if(account&&['linked','used'].includes(result))auth();
    else if(!account){auth();if(text)$('authErr').textContent=text;return}
    if(text)toast(text);
  };
}
async function paintLogins(){
  let mine,ready;
  try{[mine,ready]=await Promise.all([api('/me/logins'),api('/auth/providers')])}catch{return}
  const box=$('logins');
  if(!box)return;
  const only=!mine.password&&mine.linked.length===1;
  box.innerHTML=Object.entries(providerNames).map(([p,n])=>{
    const on=mine.linked.includes(p),text=on?only?tr(n+' is your only way to sign in',n+' 是唯一的登录方式，不能解绑'):tr('Unlink '+n,'解绑 '+n):ready[p]?tr('Link '+n,'绑定 '+n):n+tr(' · coming soon',' · 即将开放');
    return `<button type="button" class="ib ${on?'on':''}" ${on?only:!ready[p]?'aria-disabled="true"':''} ${on&&only?'aria-disabled="true"':''} aria-pressed="${on}" data-tip="${text}" aria-label="${text}" data-login="${p}">${brandIcon(p)}</button>`}).join('');
  box.onclick=async e=>{
    const b=e.target.closest('[data-login]'),p=b?.dataset.login;
    if(!b||b.getAttribute('aria-disabled'))return;
    if(!mine.linked.includes(p))return signInWith(p,true);
    if(!confirm(tr('Unlink '+providerNames[p]+'?','确认解绑 '+providerNames[p]+'？')))return;
    try{await api('/me/logins/'+p+'/unlink',null);paintLogins()}catch(err){toast(err.message)}
  };
}
function auth(create=false){
  const d=$('modal');
  if(account){
    d.innerHTML=`<div class="bar"><h2 class="username">${esc(account.username)}</h2><button class="ib" onclick="modal.close()" aria-label="${tr('Close','关闭')}">${ic('close')}</button></div>
    <div class="setting">${ic('user')}<div>${tr('Nickname','昵称')}<small class="username">${esc(account.name||tr('Not set, the forum shows your username','未设置，论坛显示用户名'))}</small></div><button style="margin-left:auto" onclick="nameDialog(()=>{render();auth()})">${account.name?tr('Change','修改'):tr('Set','设置')}</button></div>
    <div class="setting">${ic('bell')}<div>${tr('Rebalance notices','换仓提醒')}<small>${tr('On this site, for strategies you follow or simulate','站内提醒，针对关注或模拟的策略')}</small></div><button type="button" class="sb switch ready" role="switch" aria-checked="${inbox.enabled}" aria-label="${tr('Rebalance notices','换仓提醒')}" onclick="switchAlerts(this)"></button></div>
    <div class="setting">${ic('doc')}<div>${tr('E-mail on rebalancing','换仓邮件通知')}<small>${tr('Needs a mail service first','需要先接入发信服务')}</small></div><em class="soon" style="font-style:normal">${tr('Coming soon','即将开放')}</em><span class="switch" role="switch" aria-checked="false" aria-disabled="true" aria-label="${tr('E-mail on rebalancing','换仓邮件通知')}"></span></div>
    <div class="setting">${ic('link')}<div>${tr('Sign-in accounts','登录方式')}<small>${tr('Link an account to sign in with it','绑定后可直接用它登录')}</small></div><div class="logins" id="logins"></div></div>
    <button onclick="logout()">Log out</button>`;
    paintLogins();
  }else{
    d.innerHTML=`<div class="bar"><h2>${create?'Create account':'Log in'}</h2><button onclick="modal.close()">×</button></div>
    <form id="loginForm"><label>${tr('Username','用户名')}<input id="username" autocomplete="username" required pattern="[A-Za-z0-9_]{2,32}" placeholder="2–32 · A–Z, 0–9, _"></label>
    <label>${tr('Password · 8+ characters','密码 · 至少 8 位')}<input id="pass" type="password" required minlength="8" maxlength="128" autocomplete="${create?'new':'current'}-password"></label>
    <button class="dark">${create?'Create account':'Log in'}</button> <button type="button" onclick="auth(${!create})">${create?'Log in instead':'Register'}</button><p role="alert" id="authErr"></p></form>
    <div class="providers" id="providers"></div>
    <p class="legalNote">${tr('By continuing you use the site under our ','继续使用即适用我们的 ')}<button type="button" onclick="modal.close();go('Terms')">Terms</button>${tr(' and ',' 与 ')}<button type="button" onclick="modal.close();go('Privacy')">Privacy</button></p>`;
    paintProviders();
    $('loginForm').onsubmit=async e=>{
      e.preventDefault();
      try{
        signedIn(await api('/auth/'+(create?'register':'login'),{username:$('username').value,password:$('pass').value}));
        storage.setItem('oip-session',String(Date.now()));
        const next=afterLogin; afterLogin=null; d.close();
        if(next)next();else go('Explore');
      }catch(err){$('authErr').textContent=err.message}
    };
  }
  if(!d.open)d.showModal();
}
// Unsent work stays in memory when a session ends, but only the same user gets it back.
let owner=null;
function forget(){
  pilot=activeRun=wallet=null;pilotCatalog=[];clearTimeout(runsView.timer);
  ws.reply?.abort();ws=newStudio();
  Object.keys(forum.media).forEach(dropPicks);
  Object.assign(forum,{drafts:{},prefill:undefined,catalog:[],strategy:null});forum.picked.clear();
  feedbackDraft.text='';commentDrafts.clear();
  for(const k in browse)delete browse[k];
  basket=[];compareKeys=[];compareView.data=null;Object.assign(runsView,{q:'',favorite:false,turn:null,items:[]});strategyRuns.items=[];paintBasket();
  clearAlerts();
}
// Returns whether another user was here before.
function signedIn(user){
  const changed=!!owner&&owner!==user.username;
  if(changed)forget();
  owner=user.username;account=user;
  loadAlerts();
  return changed;
}
function sessionLost(){
  if(!account)return;
  account=null;ws.reply?.abort();
  $('account').className='guest';$('account').textContent='Log in';
}
function loginAgain(){
  const who=owner,to=page,at=pilot,about=forum.strategy;
  afterLogin=()=>{
    if(owner!==who)return go('Explore');
    pilot=at;forum.strategy=about;go(to,true);
  };
  wanted=location.hash;
  auth();
}
// Tabs share one login. Follow a login or logout made in another tab.
window.addEventListener('storage',async e=>{
  if(e.key!=='oip-session')return;
  const before=account?.username;
  let user=null;
  try{user=await api('/me')}catch(err){if(err.status!==401)return}
  if(user?.username===before)return;
  if(!user)return render();
  const changed=signedIn(user);
  afterLogin=null;$('modal').close();
  if(changed)go('Explore');else render();
});
async function logout(){
  if(ws.drafts.size&&!confirm(tr('You have unsaved code. Log out and discard it?','还有未保存的代码，退出登录会丢失。确认退出？')))return;
  try{if(account)await api('/auth/logout',null)}
  catch(e){if(e.status!==401)return toast(e.message)}
  forget();account=owner=afterLogin=null;
  storage.setItem('oip-session',String(Date.now()));
  $('modal').close();go('Explore');
}
// `to` is where a sign-in at another site returns, because it reloads the page.
function backendAction(fn,to=location.hash){
  if(account)return fn();
  afterLogin=fn;wanted=to;auth();
}
