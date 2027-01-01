// Both translations are readable and linked even when this enhancement is off.
'use strict';
(()=>{
  const root=document.documentElement,scheme=matchMedia('(prefers-color-scheme: dark)');
  function preference(name){
    try{return localStorage.getItem('oip-'+name)}catch{return null}
  }
  function appearance(){
    const theme=preference('theme');
    root.dataset.theme=theme==='dark'||(!theme&&scheme.matches)?'dark':'light';
  }
  function language(){
    const chosen=location.hash.slice(1);
    const locale=preference('language')||navigator.language;
    const id=['en','zh'].includes(chosen)?chosen:locale.startsWith('zh')?'zh':'en';
    const article=document.getElementById(id);
    root.lang=article.lang;
    document.title=article.querySelector('h1').textContent+' · OpenInvestPilot';
    for(const section of document.querySelectorAll('article.publicDoc'))section.hidden=section!==article;
    for(const link of document.querySelectorAll('.docLanguages a')){
      if(link.hash==='#'+id)link.setAttribute('aria-current','page');
      else link.removeAttribute('aria-current');
    }
    if(chosen===id){
      try{localStorage.setItem('oip-language',article.lang)}catch{}
      window.scrollTo({top:0,behavior:'instant'});
    }
  }
  appearance();language();
  scheme.addEventListener('change',appearance);
  window.addEventListener('hashchange',language);
})();
