// Sign-in, verified email, password recovery and account settings.
'use strict';
const institutions=[...Object.entries({'National University of Singapore':'nus.jpg','NExT Research Center':'next.png','Asian Institute of Digital Finance':'aidf.jpg','Hefei University of Technology':'hfut.jpeg','University of Science and Technology of China':'ustc.jpg'}).map(([n,f])=>[n,'https://openfinarena.com/images/organizer/'+f]),...Object.entries({'Fudan University':'fudan.edu.cn','Tsinghua University':'tsinghua.edu.cn','Peking University':'pku.edu.cn','Renmin University of China':'ruc.edu.cn','The University of Hong Kong':'hku.hk','Nanyang Technological University':'ntu.edu.sg','Singapore Management University':'smu.edu.sg'}).map(([n,d])=>[n,'https://www.google.com/s2/favicons?sz=128&domain='+d])];
const seals={'Tsinghua University':'https://upload.wikimedia.org/wikipedia/commons/thumb/e/ec/Tsinghua_University_Logo.svg/250px-Tsinghua_University_Logo.svg.png','Renmin University of China':'https://upload.wikimedia.org/wikipedia/en/thumb/1/11/Renmin_University_of_China_logo.svg/250px-Renmin_University_of_China_logo.svg.png'};for(const entry of institutions)if(seals[entry[0]])entry[1]=seals[entry[0]];
const leadingInstitutions=['National University of Singapore','Nanyang Technological University','Singapore Management University'];institutions.sort(([a],[b])=>(leadingInstitutions.includes(a)?leadingInstitutions.indexOf(a):3)-(leadingInstitutions.includes(b)?leadingInstitutions.indexOf(b):3));
const brands={
  google:'M12.48 10.92v3.28h7.84c-.24 1.84-.853 3.187-1.787 4.133-1.147 1.147-2.933 2.4-6.053 2.4-4.827 0-8.6-3.893-8.6-8.72s3.773-8.72 8.6-8.72c2.6 0 4.507 1.027 5.907 2.347l2.307-2.307C18.747 1.44 16.133 0 12.48 0 5.867 0 .307 5.387.307 12s5.56 12 12.173 12c3.573 0 6.267-1.173 8.373-3.36 2.16-2.16 2.84-5.213 2.84-7.667 0-.76-.053-1.467-.173-2.053H12.48z',
  microsoft:'M1 1h10.500v10.500H1zM12.500 1H23v10.500H12.500zM1 12.500h10.500V23H1zM12.500 12.500H23V23H12.500z',
  github:'M12 .297c-6.63 0-12 5.373-12 12 0 5.303 3.438 9.8 8.205 11.385.6.113.82-.258.82-.577 0-.285-.01-1.04-.015-2.04-3.338.724-4.042-1.61-4.042-1.61C4.422 18.07 3.633 17.7 3.633 17.7c-1.087-.744.084-.729.084-.729 1.205.084 1.838 1.236 1.838 1.236 1.07 1.835 2.809 1.305 3.495.998.108-.776.417-1.305.76-1.605-2.665-.3-5.466-1.332-5.466-5.93 0-1.31.465-2.38 1.235-3.22-.135-.303-.54-1.523.105-3.176 0 0 1.005-.322 3.3 1.23.96-.267 1.98-.399 3-.405 1.02.006 2.04.138 3 .405 2.28-1.552 3.285-1.23 3.285-1.23.645 1.653.24 2.873.12 3.176.765.84 1.23 1.91 1.23 3.22 0 4.61-2.805 5.625-5.475 5.92.42.36.81 1.096.81 2.22 0 1.606-.015 2.896-.015 3.286 0 .315.21.69.825.57C20.565 22.092 24 17.592 24 12.297c0-6.627-5.373-12-12-12',
  wechat:'M9 2C4.4 2 1 5.1 1 9c0 2.2 1.2 4.2 3.3 5.5L3.6 17l3.1-1.5 1.3.3C7.3 11 11.4 7.6 16.9 8 16.3 4.5 13 2 9 2ZM5 7a1.1 1.1 0 1 1 2.2 0A1.1 1.1 0 0 1 5 7Zm6 0a1.1 1.1 0 1 1 2.2 0A1.1 1.1 0 0 1 11 7ZM16 9c-4 0-7 2.5-7 5.8s3 5.8 7 5.8l2.1-.3 2.7 1.4-.6-2.3c1.8-1 2.8-2.6 2.8-4.6C23 11.6 20 9 16 9Zm-3.3 4a1 1 0 1 1 2 0 1 1 0 0 1-2 0Zm5 0a1 1 0 1 1 2 0 1 1 0 0 1-2 0Z',
  apple:'M12.152 6.896c-.948 0-2.415-1.078-3.96-1.04-2.04.027-3.91 1.183-4.961 3.014-2.117 3.675-.546 9.103 1.519 12.09 1.013 1.454 2.208 3.09 3.792 3.039 1.52-.065 2.09-.987 3.935-.987 1.831 0 2.35.987 3.96.948 1.637-.026 2.676-1.48 3.676-2.948 1.156-1.688 1.636-3.325 1.662-3.415-.039-.013-3.182-1.221-3.22-4.857-.026-3.04 2.48-4.494 2.597-4.559-1.429-2.09-3.623-2.324-4.39-2.376-2-.156-3.675 1.09-4.61 1.09zM15.53 3.83c.843-1.012 1.4-2.427 1.245-3.83-1.207.052-2.662.805-3.532 1.818-.78.896-1.454 2.338-1.273 3.714 1.338.104 2.715-.688 3.559-1.701'
};
const providerNames=()=>({google:'Google',microsoft:'Microsoft',github:'GitHub',apple:'Apple',wechat:tr('WeChat','微信')});
const brandIcon=p=>`<svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path fill-rule="evenodd" d="${brands[p]}"/></svg>`;
let wanted='';  // The page to return to after a sign-in elsewhere
const comingSoon=n=>n+tr(' · Coming soon',' · 即将开放');
function providers(ready){
  const enabled=[],soon=[];
  for(const [p,n] of Object.entries(providerNames())){
    if(p!=='wechat'&&ready[p])enabled.push(`<button type="button" onclick="signInWith('${p}')">${brandIcon(p)}${tr('Continue with '+n,'使用 '+n+' 登录')}</button>`);
    else soon.push(`<span class="tip" role="img" aria-disabled="true" tabindex="0" data-tip="${comingSoon(n)}" aria-label="${comingSoon(n)}">${brandIcon(p)}</span>`);
  }
  return {
    top:enabled.length?`<div class="providers" id="providers">${enabled.join('')}</div><div class="or">${tr('or','或')}</div>`:'',
    bottom:`<div class="soonLogins">${soon.join('')}</div>`
  };
}
async function signInWith(p,link=false){
  try{
    const {url}=await api(link?`/me/logins/${p}/link`:`/auth/${p}/start`,null);
    try{sessionStorage.setItem('oip-return',afterLogin?wanted:location.hash)}catch{/* Opens Explore instead */}
    location.assign(url);
  }catch(e){toast(e.data?.site?tr('Open the site at ','请从这个地址打开网站：')+e.data.site:tr('Sign-in failed. Try again.','登录失败，请重试。'))}
}
// The provider sends the browser back with the outcome in the address.
function signInResult(){
  const result=new URLSearchParams(location.search).get('login');
  if(!result)return;
  let to='';
  try{to=sessionStorage.getItem('oip-return')||'';sessionStorage.removeItem('oip-return')}catch{/* Not available */}
  // Recover the requested route before starting its public requests. The
  // callback outcome controls navigation only. /me still establishes identity.
  const success=['ok','new','linked','used','verify_email'].includes(result);
  history.replaceState(null,'',location.pathname+(to.startsWith('#')?to:success?'#Explore':''));
  storage.setItem('oip-session',String(Date.now()));
  return ()=>{
    const prompt={
      email_login:tr('Sign in with your email first, then link Google in your account settings.','请先用邮箱登录，再到账户设置中绑定 Google。'),
      google_conflict:tr('This account is already linked to another Google account. Use the original sign-in method.','此账号已绑定另一个 Google 账号，请用原登录方式登录。'),
      verify_email:tr('Verify and link your email in account settings.','请到账户设置中验证并绑定邮箱。')
    }[result];
    if(typeof prompt==='string')return auth(false,prompt);
    const text={closed:tr('Registration is not available yet','注册暂未开放'),linked:tr('Linked','已绑定'),used:tr('Already linked to another account here','该账号已绑定其他用户'),expired:tr('Sign-in expired. Try again.','登录已过期，请重试'),cancelled:tr('Sign-in cancelled','已取消登录'),failed:tr('Sign-in failed. Try again.','登录失败，请重试')}[result];
    if(account&&['linked','used'].includes(result))auth();
    else if(!account&&!$('modal').open)return auth(false,text);
    if(text)toast(text);
  };
}
function paintLogins(mine,ready){
  const box=$('logins'),only=!mine.password&&mine.linked.length===1;
  box.innerHTML=Object.entries(providerNames()).map(([p,n])=>{
    const on=mine.linked.includes(p),available=ready[p]&&p!=='wechat';
    const text=on?only?tr(n+' is your only way to sign in',n+' 是唯一的登录方式，不能解绑'):tr('Unlink '+n,'解绑 '+n):available?tr('Link '+n,'绑定 '+n):comingSoon(n);
    if(on?only:!available)return `<span class="ib tip ${on?'on':''}" tabindex="0" role="img" aria-disabled="true" aria-label="${text}" data-tip="${text}">${brandIcon(p)}</span>`;
    return `<button type="button" class="ib ${on?'on':''}" aria-pressed="${on}" data-tip="${text}" aria-label="${text}" data-login="${p}">${brandIcon(p)}</button>`;
  }).join('');
  box.onclick=async e=>{
    const p=e.target.closest('[data-login]')?.dataset.login;
    if(!p)return;
    if(!mine.linked.includes(p))return signInWith(p,true);
    if(!confirm(tr('Unlink '+providerNames()[p]+'?','确认解绑 '+providerNames()[p]+'？')))return;
    try{await api('/me/logins/'+p+'/unlink',null);auth()}catch{toast(tr('Could not unlink. Try again.','解绑失败，请重试。'))}
  };
}
function accountTitle(title){
  return `<div class="bar"><h2 id="accountTitle">${title}</h2><button type="button" class="ib" onclick="modal.close()" aria-label="${tr('Close','关闭')}">${ic('close')}</button></div>`;
}
const mailTitle=()=>tr('Rebalancing emails','换仓邮件通知');
const mailLanguage=()=>tr('en','zh');
function accountSettings(ctx){
  const {settings,ready,mine,box}=ctx,d=$('modal'),has=!!box?.email;
  const canRemove=!account.automatic||mine.linked.length>0;
  const mailbox=settings.mail?`<div class="setting mailbox">${ic('mail')}<div>${tr('Email','邮箱')}<small class="username">${has?esc(box.email):tr('Not linked','未绑定')}</small></div>
    <div class="emailActions"><button class="sb" id="bindEmail">${has?tr('Change','更换'):tr('Link email','绑定邮箱')}</button>${has?`${canRemove?`<button class="sb" id="removeEmail">${tr('Remove','移除')}</button>`:''}<button class="sb" id="changePassword">${mine.password?tr('Change password','修改密码'):tr('Set password','设置密码')}</button>`:''}</div></div>`:'';
  const mailSwitch=settings.mail?`${tip('info',tr('One summary per day for strategies you follow or simulate.','汇总关注和模拟跟踪的策略，每天最多一封。'))}<button type="button" class="sb switch ready" id="mailSwitch" role="switch" aria-checked="${box.enabled}" aria-label="${mailTitle()}"></button>`:
    `<em class="soon">${tr('Coming soon','即将开放')}</em><span class="switch" role="switch" aria-checked="false" aria-disabled="true" aria-label="${mailTitle()}"></span>`;
  d.innerHTML=`<div class="accountBox">${accountTitle(`<span class="username">${esc(account.name||account.username)}</span>`)}
    <div class="setting">${ic('user')}<div>${tr('Nickname','昵称')}<small class="username">${esc(account.name||tr('Use default name','使用默认名称'))}</small></div><button class="rename" onclick="nameDialog(()=>{render();auth()})">${account.name?tr('Change','修改'):tr('Set','设置')}</button></div>
    ${mailbox}
    <div class="setting">${ic('bell')}<div>${tr('Rebalance notices','换仓提醒')}<small>${tr('On this site, for strategies you follow or simulate','站内提醒，针对关注或模拟的策略')}</small></div><button type="button" class="sb switch ready" role="switch" aria-checked="${inbox.enabled}" aria-label="${tr('Rebalance notices','换仓提醒')}" onclick="switchAlerts(this)"></button></div>
    <div class="setting">${ic('doc')}<div>${mailTitle()}${settings.mail?'':`<small>${tr('Needs a mail service first','需要先接入发信服务')}</small>`}</div>${mailSwitch}</div>
    <div class="setting">${ic('layers')}<div>${tr('Models','模型')}</div><button class="rename" id="manageModels" type="button" onclick="openModels({back:true})">${tr('Manage','管理')}</button></div>
    <div class="setting loginMethods">${ic('link')}<div>${tr('Sign-in accounts','登录方式')}${tip('info',tr('Link an account to sign in with it','绑定后可直接用它登录'))}</div><div class="logins" id="logins"></div></div>
    <button onclick="logout()">${tr('Log out','退出登录')}</button></div>`;
  paintLogins(mine,ready);
  if(!settings.mail)return;
  $('bindEmail').onclick=()=>accountForm(ctx,'bind');
  if(has){
    if(canRemove)$('removeEmail').onclick=()=>accountForm(ctx,'remove');
    $('changePassword').onclick=()=>accountForm(ctx,'reset',box.email);
  }
  $('mailSwitch').onclick=async function(){
    if(!has)return accountForm(ctx,'bind');
    this.disabled=true;
    try{
      const data=await api('/me/rebalance-mail',{enabled:!box.enabled,language:mailLanguage()});
      this.setAttribute('aria-checked',box.enabled=data.enabled);
    }catch(e){
      if(e.status===401)loginAgain();else toast(tr('Could not save. Try again.','保存失败，请重试。'));
    }finally{this.disabled=false}
  };
}

// Load only on a form that needs verification. A failed load can be retried.
let widgetScript;
function loadWidget(url){
  if(window.turnstile)return Promise.resolve();
  if(!widgetScript)widgetScript=new Promise((resolve,reject)=>{
    const script=document.createElement('script');
    const fail=()=>{clearTimeout(timer);script.remove();widgetScript=null;reject()};
    const timer=setTimeout(fail,12000);
    script.src=url;script.async=true;
    script.onerror=fail;
    script.onload=()=>{clearTimeout(timer);if(window.turnstile)resolve();else fail()};
    document.head.append(script);
  });
  return widgetScript;
}
function verification(form,settings,initial){
  const panel=form.querySelector('.verification');
  let widget,action,token='',serial=0,timer,waiting;
  function finish(value){
    clearTimeout(timer);
    if(waiting){waiting(value);waiting=null}
  }
  function remove(){
    serial++;token='';
    if(widget!=null){window.turnstile.remove(widget);widget=null}
  }
  async function show(next){
    remove();action=next;
    panel.hidden=!settings.site||!next;
    if(panel.hidden)return;
    const turn=serial,live=()=>serial===turn&&form.isConnected;
    panel.innerHTML=`<div class="challenge"></div><div class="verifyNote"></div>`;
    const box=panel.firstElementChild,status=panel.lastElementChild;
    function failed(){
      if(!live())return;
      remove();finish(null);
      panel.innerHTML=`<span class="authError" role="alert">${tr('Verification could not load. Try again later.','无法加载人机验证，请稍后重试。')}</span><button type="button" class="sb">${tr('Retry','重试')}</button>`;
      panel.querySelector('button').onclick=()=>show(next);
    }
    try{
      await loadWidget(settings.script).finally(loadingState(status,'compact','<div class="loadRow"><i></i><b></b></div>'));
      if(!live())return;
      status.remove();
      widget=window.turnstile.render(box,{
        sitekey:settings.site,action:next,theme:document.documentElement.dataset.theme,
        language:tr('en','zh-cn'),size:box.clientWidth<300?'compact':'flexible',retry:'never',
        callback:value=>{if(live()){token=value;finish(value)}},
        'expired-callback':()=>{if(live())show(next)},
        'timeout-callback':failed,'error-callback':()=>{failed();return true}
      });
    }catch{failed()}
  }
  const watch=new MutationObserver(()=>{if(action)show(action)});
  watch.observe(document.documentElement,{attributes:true,attributeFilter:['data-theme','lang']});
  show(initial);
  return {
    async read(next){
      if(!settings.site||!next)return '';
      if(next!==action||!panel.querySelector('.challenge'))show(next);
      const value=token||await new Promise(resolve=>{
        waiting=resolve;timer=setTimeout(()=>finish(null),90000);
      });
      token='';
      return value;
    },
    reset(){show(initial)},
    close(){watch.disconnect();finish(null);remove()}
  };
}

let closeAccount=()=>{};
$('modal').addEventListener('close',()=>{
  const d=$('modal');
  if(d.open)return;
  closeAccount();
  if(d.querySelector('.authBox,.accountBox'))d.replaceChildren();
});
async function auth(create=false,notice=''){
  closeAccount();
  const d=$('modal'),user=account;
  if(user?.guest){
    d.innerHTML=`<div class="authBox">${accountTitle(tr('Guest','访客'))}<p>${tr('Your trial lasts 30 days in this browser. Logging out ends the trial.','访客体验仅在本浏览器保留 30 天，退出后即结束。')}</p>
      <button class="dark" id="leaveGuest">${tr('Leave trial','退出体验')}</button></div>`;
    if(!d.open)d.showModal();
    $('leaveGuest').onclick=()=>logout();
    return;
  }
  const title=user?tr('Account','账户'):create?tr('Register','注册'):tr('Log in','登录');
  d.innerHTML=`<div class="authBox">${accountTitle(title)}<div></div></div>`;
  const pending=d.firstElementChild,finish=loadingState(pending.lastElementChild,'compact');
  if(!d.open)d.showModal();
  try{
    const [settings,ready,mine]=await Promise.all([
      api('/auth/settings'),api('/auth/providers').catch(()=>({})),user&&api('/me/logins')
    ]);
    const box=user&&settings.mail&&await api('/me/email');
    await finish();
    if(!pending.isConnected||!d.open)return;
    const ctx={settings,ready,mine,box};
    if(user){
      accountSettings(ctx);
      if(notice){
        const note=document.createElement('p');
        note.setAttribute('role','status');note.textContent=notice;
        $('accountTitle').parentElement.after(note);
      }
    }else accountForm(ctx,create?'register':'login','',null,notice);
  }catch(e){
    await finish();
    if(!pending.isConnected||!d.open)return;
    if(e.status===401&&user)return loginAgain();
    pending.lastElementChild.innerHTML=`${tr('Could not load.','加载失败。')} <button class="sb">${tr('Retry','重试')}</button>`;
    pending.lastElementChild.querySelector('button').onclick=()=>auth(create,notice);
  }
}
function nicknameError(err){
  return err.data?.code==='reserved_nickname'
    ?tr('That name is reserved. Choose another nickname.','该昵称为保留名称，请换一个。')
    :tr('Avoid email addresses, email prefixes and control characters.','昵称请勿包含邮箱、邮箱前缀或控制字符。');
}
function authError(err){
  const field=err.data?.field||'';
  if(err.status===429)return tr('Too many attempts. Try again later.','操作过于频繁，请稍后重试。');
  if(field==='turnstile')return err.status===503?tr('Verification is unavailable. Try again later.','暂时无法连接人机验证服务，请稍后重试。'):tr('Verification failed. Please try again.','人机验证未通过，请重试。');
  if(err.status===401)return tr('Incorrect email or password.','邮箱或密码不正确。');
  return ({
    email:tr('Enter a valid email address.','请填写有效的邮箱地址。'),
    code:tr('Invalid or expired code. Try again or request a new one.','验证码有误或已过期，请重试或重新发送。'),
    nickname:nicknameError(err),
    password:tr('Incorrect current password.','当前密码不正确。')
  })[field]||tr('Could not complete the request. Try again later.','未能完成操作，请稍后重试。');
}
function accountForm(ctx,flow,email='',requestId=null,notice=''){
  closeAccount();
  const {settings,ready,mine,box}=ctx,d=$('modal');
  const closed=!settings.mail||settings.registration===false;
  if(closed&&flow==='register')flow='login';
  const login=flow==='login',create=flow==='register',reset=flow==='reset',bind=flow==='bind',remove=flow==='remove';
  const first=settings.mail&&!requestId&&!login&&!remove,verify=!!requestId;
  const needsCurrent=(bind||remove)&&box?.email&&mine?.password;
  const title=login?tr('Log in','登录'):create?tr('Register','注册'):reset?(account?tr('Change password','修改密码'):tr('Forgot password','找回密码')):remove?tr('Remove email','移除邮箱'):box?.email?tr('Change email','更换邮箱'):tr('Link email','绑定邮箱');
  const submit=first?tr('Send code','发送验证码'):reset?tr('Set new password','设置新密码'):title;
  const links=login?providers(ready):{},initial=first?'send_code':login||create?flow:'';
  const passLabel=needsCurrent?tr('Current password','当前密码'):reset?tr('New password','新密码'):tr('Password','密码');
  // The single sign-in field still accepts legacy handles. Email input mode
  // supplies the keyboard without enforcing an address on existing accounts.
  const emailLabel=tr('Email','邮箱'),emailPrompt=tr('Enter your email','请输入邮箱');
  const error=id=>`<div id="${id}Error" class="authError" aria-live="polite"></div>`;
  const change=`<button class="sb" id="editEmail" type="button">${tr('Change','更换')}</button>`;
  const newPassword=create||reset;
  const passwordHelp=tr('Use 8–128 characters.','请使用 8–128 个字符。');
  const legal=`<p class="legalNote">${tr('By continuing you agree to our ','继续使用即适用我们的 ')}<button type="button" onclick="modal.close();go('Terms')">${tr('Terms','使用条款')}</button>${tr(' and ',' 与 ')}<button type="button" onclick="modal.close();go('Privacy')">${tr('Privacy','隐私说明')}</button></p>`;
  d.innerHTML=`<div class="authBox">${accountTitle(title)}
    ${links.top||''}
    <form id="loginForm" aria-labelledby="accountTitle" novalidate>
      ${notice?`<div role="status">${esc(notice)}</div>`:''}
      ${first?`<div><label for="email">${bind&&box.email?tr('New email','新邮箱'):emailLabel}</label>
        <input id="email" type="email" inputmode="email" placeholder="${emailPrompt}" autocomplete="email" autocapitalize="none" spellcheck="false" required value="${esc(email)}" aria-describedby="emailError">${error('email')}</div>`:''}
      ${remove?`<p>${tr('Remove ','确认移除 ')}<b class="username">${esc(box.email)}</b>${tr('? Rebalancing emails will stop.','？换仓邮件通知将同时关闭。')}</p>`:''}
      ${verify?`<div class="sentTo"><span>${tr('Code sent to ','验证码已发送到 ')}<b class="username">${esc(email)}</b></span>${change}</div>
        <div><label for="code">${tr('Verification code','验证码')}</label>
        <div class="codeLine"><input id="code" type="text" inputmode="numeric" autocomplete="one-time-code" maxlength="6" pattern="[0-9]{6}" required aria-describedby="codeError codeHint">
        <button id="resend" type="button" class="sb"></button></div>${error('code')}
        <small id="codeHint">${tr('No email? Check your spam folder.','没收到时，先看看垃圾邮件。')}</small></div>`:''}
      ${login?`<div><div class="fieldTitle"><label for="username">${emailLabel}</label></div>
        <input id="username" type="text" inputmode="email" placeholder="${emailPrompt}" autocomplete="username" autocapitalize="none" spellcheck="false" required maxlength="320" aria-describedby="usernameError">${error('username')}
        </div>`:''}
      ${!first&&(login||newPassword||needsCurrent)?`<div><div class="fieldTitle"><label for="pass">${passLabel}</label>${newPassword?tip('info',passwordHelp):''}
        ${login&&settings.mail?`<button class="sb" type="button" id="forgot">${tr('Forgot password?','忘记密码')}</button>`:''}</div>
        <div class="passwordLine"><input id="pass" type="password" required minlength="8" maxlength="128" autocomplete="${newPassword?'new':'current'}-password" aria-describedby="passError">
        <button class="ib" type="button" id="reveal"></button></div>${error('pass')}</div>`:''}
      ${create&&verify?`<div><label for="nickname">${tr('Nickname (optional)','昵称（选填）')}</label>
        <input id="nickname" autocomplete="nickname" maxlength="30" aria-describedby="nicknameError">${error('nickname')}</div>`:''}
      <div class="verification" hidden></div>
      <div class="authError" id="authErr" tabindex="-1" aria-live="polite"></div>
      <button id="authSubmit" type="submit" class="dark">${submit}</button>
    </form>
    <div class="authNav">${login&&closed?tr('Registration is not available yet','注册暂未开放'):`${login?tr('No account?','没有账号？'):create?tr('Already registered?','已有账号？'):''}
      <button class="sb" id="authBack">${login?tr('Register','注册'):account?tr('Back to account','返回账户'):create?tr('Log in','登录'):tr('Back to login','返回登录')}</button>`}</div>
    ${links.bottom||''}${login||create?legal:''}</div>`;
  const form=$('loginForm'),main=$('authSubmit'),resend=$('resend'),pass=$('pass'),username=$('username'),code=$('code');
  const check=verification(form,settings,initial);
  let countdown,busy=false,until=0;
  function tick(){
    const seconds=Math.max(0,Math.ceil((until-Date.now())/1000));
    resend.disabled=busy||seconds>0;
    resend.textContent=tr('Resend','重新发送')+(seconds?` (${seconds}s)`:'');
    if(!seconds)clearInterval(countdown);
  }
  function sent(id){
    requestId=id;until=Date.now()+60000;code.value='';code.focus();
    clearInterval(countdown);tick();countdown=setInterval(tick,1000);
  }
  function fieldError(id,message){
    const input=$(id),output=$(id+'Error');
    (output||$('authErr')).textContent=message;
    if(input&&output)input.setAttribute('aria-invalid','true');
    (input||$('authErr')).focus();
  }
  async function send(again=false){
    if(busy)return;
    form.querySelectorAll('.authError:not(.verification *)').forEach(el=>el.textContent='');
    form.querySelectorAll('[aria-invalid]').forEach(el=>el.removeAttribute('aria-invalid'));
    const sending=first||again;
    if(first){
      email=$('email').value.trim().toLowerCase();
      if(!email||!$('email').validity.valid||!email.includes('.'))return fieldError('email',authError({data:{field:'email'}}));
    }
    if(!sending){
      if(code&&!/^[0-9]{6}$/.test(code.value))return fieldError('code',tr('Enter the six-digit code.','请输入 6 位数字验证码。'));
      if(login&&!username.value.trim())return fieldError('username',emailPrompt);
      if(pass&&pass.value.length<8)return fieldError('pass',passwordHelp);
    }
    busy=true;main.disabled=true;form.setAttribute('aria-busy','true');
    if(resend)resend.disabled=true;
    (again?resend:main).textContent=sending?tr('Sending…','正在发送…'):login?tr('Logging in…','正在登录…'):tr('Submitting…','正在提交…');
    let used=false;
    try{
      const token=await check.read(sending?'send_code':initial);
      if(!form.isConnected||!d.open)return;
      if(token===null)return fieldError('authErr',tr('Complete verification and try again.','请完成人机验证后重试。'));
      used=!!token;
      const proof=token?{turnstile:token}:{},language=mailLanguage();
      if(sending){
        const data=await api(bind?'/me/email/code':'/auth/code',{email,language,...proof,...(bind?{}:{purpose:flow})});
        if(!form.isConnected||!d.open)return;
        if(again)sent(data.request_id);
        else accountForm(ctx,flow,email,data.request_id);
        return;
      }
      const data={...proof};
      if(code)Object.assign(data,{email,request_id:requestId,code:code.value});
      if(login)data[username.value.includes('@')?'email':'username']=username.value.trim();
      if(create&&verify)data.nickname=$('nickname').value.trim();
      if(pass)data.password=pass.value;
      if(!login&&!create)data.language=language;
      const result=await api(bind?'/me/email':remove?'/me/email/remove':'/auth/'+flow,data);
      if(login||create){
        signedIn(result);storage.setItem('oip-session',String(Date.now()));
        const next=afterLogin;afterLogin=null;
        if(form.isConnected)d.close();
        if(next)next();else render();
      }else if(reset){
        storage.setItem('oip-session',String(Date.now()));
        const message=tr('Password changed. Please log in again.','密码已修改，请重新登录。');
        if(account){sessionLost();loginAgain();toast(message)}
        else if(form.isConnected&&d.open)accountForm(ctx,'login','',null,message);
      }else if(form.isConnected&&d.open){
        account=await api('/me');render();auth();toast(remove?tr('Email removed','邮箱已移除'):tr('Email linked','邮箱已绑定'));
      }
    }catch(e){
      if(!form.isConnected||!d.open)return;
      if(e.status===401&&!login)return loginAgain();
      let id=e.data?.field;
      if(id==='password')id='pass';
      if(id==='email'&&!first)id=login?'username':'code';
      fieldError(id,authError(e));
    }finally{
      if(form.isConnected&&d.open){
        if(used)check.reset();
        busy=false;main.disabled=false;main.textContent=submit;form.removeAttribute('aria-busy');
        if(resend)tick();
      }
    }
  }
  if(pass){
    const reveal=$('reveal');
    function show(visible){
      const label=visible?tr('Hide password','隐藏密码'):tr('Show password','显示密码');
      pass.type=visible?'text':'password';
      reveal.setAttribute('aria-label',label);reveal.dataset.tip=label;
      reveal.innerHTML=`<svg class="icon" aria-hidden="true" viewBox="0 0 24 24"><path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12ZM15 12a3 3 0 1 1-6 0 3 3 0 0 1 6 0Z${visible?'M3 3l18 18':''}"/></svg>`;
    }
    show(false);reveal.onclick=()=>{hideTip();show(pass.type==='password')};
  }
  form.onsubmit=e=>{e.preventDefault();send()};
  if(verify){
    sent(requestId);
    resend.onclick=()=>send(true);
    $('editEmail').onclick=()=>accountForm(ctx,flow,email);
  }
  if($('forgot'))$('forgot').onclick=()=>accountForm(ctx,'reset',username.value.includes('@')?username.value:'');
  if($('authBack'))$('authBack').onclick=()=>account?auth():accountForm(ctx,login?'register':'login');
  // The keyboard can shrink the visual viewport without resizing the page.
  const viewport=window.visualViewport;
  function fit(){
    if(!viewport)return;
    d.style.setProperty('--auth-height',viewport.height+'px');
    d.style.setProperty('--auth-top',viewport.offsetTop+'px');
  }
  viewport?.addEventListener('resize',fit);viewport?.addEventListener('scroll',fit);fit();
  closeAccount=()=>{
    check.close();clearInterval(countdown);
    viewport?.removeEventListener('resize',fit);viewport?.removeEventListener('scroll',fit);
    d.style.removeProperty('--auth-height');d.style.removeProperty('--auth-top');
    if(pass)pass.value='';
    if(code)code.value='';
    closeAccount=()=>{};
  };
  d.scrollTop=0;
  form.querySelector('input')?.focus({preventScroll:true});
}
// Unsent work stays in memory when a session ends, but only the same user gets it back.
let owner=null;
function forget(){
  clearModels();
  pilot=activeRun=wallet=null;pilotCatalog=[];clearTimeout(runsView.timer);
  ws.reply?.abort();ws=newStudio();
  Object.keys(forum.media).forEach(dropPicks);
  Object.assign(forum,{drafts:{},prefill:undefined,catalog:[],strategy:null});forum.picked.clear();
  feedbackDraft.text='';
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
  account=null;ws.reply?.abort();clearModels();
  if(ws.v?.locked||feed?.admin)dropPrivateCode();
  paintAccount();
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
  if(identityPending)return checkIdentity();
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
  if(identityPending)return afterIdentity(()=>backendAction(fn,to));
  if(account)return fn();
  afterLogin=fn;wanted=to;
  if(!$('modal').open||!find('#modal .authBox'))auth();
}

// Check the current role again when returning to an open editor. Never restore a
// protected draft to a browser which has since lost access.
function dropPrivateCode(){
  document.querySelectorAll('.libraryPath').forEach(el=>el.remove());
  for(const entry of pilotCatalog)delete entry.library_path;
  ws.reply?.abort();ws=newStudio();
  if($('studio'))$('app').textContent='';
  if($('versionChoice'))$('modal').close();
}
async function refreshRole(){
  if(!feed?.admin||!account)return;
  try{
    const next=await api('/daily');
    if(!next.admin&&feed?.admin){feed=next;dropPrivateCode();render()}
  }catch{if(ws.v?.locked||document.querySelector('.libraryPath')){dropPrivateCode();render()}}
}
window.addEventListener('focus',refreshRole);
window.addEventListener('pageshow',e=>{if(e.persisted)refreshRole()});
setInterval(()=>{if(!document.hidden&&(ws.v?.locked||document.querySelector('.libraryPath')))refreshRole()},15000);
async function trialAction(fn){
  if(identityPending)return afterIdentity(()=>trialAction(fn));
  const login=()=>backendAction(async()=>{
    if(page!=='Studio')await render();
    return fn();
  });
  if(!account){
    if(!feed.guest_enabled)return login();
    try{
      signedIn(await api('/auth/guest',null));
      storage.setItem('oip-session',String(Date.now()));
      toast(tr('Guest trial · 30 days in this browser','访客体验 · 本浏览器保留 30 天'));
      if(page!=='Studio')await render();
    }catch(e){
      if(e.status===404){feed.guest_enabled=false;return login()}
      toast(e.message);return;
    }
  }
  return fn();
}
