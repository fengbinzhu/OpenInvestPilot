// Starts the page. Load this file last.
'use strict';
async function boot(){
  try{signedIn(await api('/me'))}catch(e){if(e.status!==401)toast(e.message)}
  const result=new URLSearchParams(location.search).get('model_connect');
  if(result)history.replaceState(null,'',location.pathname+location.hash);
  const finish=signInResult();
  readRoute();
  finish?.();
  if(result&&account&&!account.guest)openModels({result});
}
boot();window.addEventListener('resize',terrain);
