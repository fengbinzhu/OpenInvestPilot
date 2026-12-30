// The signed confirmation page works without loading the application or signing in.
'use strict';
let theme=matchMedia('(prefers-color-scheme: dark)').matches?'dark':'light';
try{theme=localStorage.getItem('oip-theme')||theme}catch{/* Storage may be disabled */}
document.documentElement.dataset.theme=theme;
