// The shell and the initial data requests run while the session is checked.
'use strict';
let identityAttempt=0;
async function checkIdentity(){
  if(!identityPending)return;
  const attempt=++identityAttempt;
  initialReads.clear();
  identityFailed=false;
  paintAccount();
  let user;
  try{user=await api('/me')}
  catch(e){
    if(attempt!==identityAttempt)return;
    if(e.status!==401){
      // Don't manufacture a logout on an outage. Keep public views usable,
      // leave private actions pending and allow a retry in the same page.
      identityFailed=true;
      paintAccount();
      toast(tr('Could not check your session. Please retry.','无法确认登录状态，请重试。'));
      return;
    }
  }
  if(attempt!==identityAttempt)return;
  identityPending=false;
  initialReads.clear();
  if(user)signedIn(user);
  paintAccount();
  revealFollows();
  confirmIdentity();
}
async function boot(){
  const result=new URLSearchParams(location.search).get('model_connect');
  const finish=signInResult();
  if(result)history.replaceState(history.state,'',location.pathname+location.hash);
  checkIdentity();
  readRoute();
  await identityReady;
  finish?.();
  if(result&&account&&!account.guest)openModels({result});
}
window.addEventListener('online',()=>{if(identityFailed)checkIdentity()});
boot();window.addEventListener('resize',terrain);
