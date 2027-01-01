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
  function preferred(){
    const chosen=location.hash.slice(1);
    const saved=preference('language');
    const locale=['en','zh-CN'].includes(saved)?saved:navigator.language;
    return ['en','zh'].includes(chosen)?chosen:/^zh(?:-|$)/i.test(locale)?'zh':'en';
  }
  function language(){
    const id=preferred();
    root.dataset.docLanguage=id;
    const article=document.getElementById(id);
    root.lang=article.lang;
    document.title=article.querySelector('h1').textContent+' · OpenInvestPilot';
    const description=document.querySelector('meta[name=description]');
    if(description){
      description.content=description.dataset[id];
      for(const tag of document.querySelectorAll('meta[property="og:title"],meta[name="twitter:title"]'))tag.content=document.title;
      for(const tag of document.querySelectorAll('meta[property="og:description"],meta[name="twitter:description"]'))tag.content=description.content;
    }
    for(const section of document.querySelectorAll('article.publicDoc'))section.hidden=section!==article;
    for(const link of document.querySelectorAll('.docLanguages a')){
      if(link.hash==='#'+id)link.setAttribute('aria-current','page');
      else link.removeAttribute('aria-current');
    }
    if(location.hash==='#'+id){
      try{localStorage.setItem('oip-language',article.lang)}catch{}
      window.scrollTo({top:0,behavior:'instant'});
    }
  }
  appearance();
  root.dataset.docLanguage=preferred();
  root.lang=root.dataset.docLanguage==='zh'?'zh-CN':'en';
  document.addEventListener('DOMContentLoaded',language,{once:true});
  scheme.addEventListener('change',appearance);
  window.addEventListener('hashchange',language);
})();
