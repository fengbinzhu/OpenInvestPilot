// Studio companion: a seal carved with a pixiu face.
'use strict';
function pixiu(cls=''){
  return `<svg class="pixiu ${cls}" viewBox="0 0 200 200" role="img" aria-label="${tr('Pixiu, the Studio companion','貔貅，工作台伙伴')}">
  <g class="all">
    <path class="stone" d="M17 13L62 10L118 12L183 11Q189 12 188 19L190 74L187 122L189 181Q189 189 181 188L128 190L74 187L19 189Q11 189 12 181L10 128L13 70L11 20Q11 14 17 13Z"/>
    <path class="cut horn" d="M100 76V34H123V52"/>
    <path class="cut" d="M114 76H169V34H141V56M86 76H31V34H59V56"/>
    <path class="cut" d="M100 90V124M88 124H112"/>
    <g class="eye"><path class="cut" d="M35 94H79V120H35Z"/><rect class="look" x="51" y="101" width="12" height="12"/></g>
    <g class="eye"><path class="cut" d="M121 94H165V120H121Z"/><rect class="look" x="137" y="101" width="12" height="12"/></g>
    <path class="cut" d="M31 134V168H169V134"/>
    <path class="cut teeth" d="M48 142H152M72 142V157M128 142V157"/>
  </g>
</svg>`;
}
// The eyes follow the pointer. One listener serves whichever companions are on the page.
document.addEventListener('pointermove',e=>{
  if(reducedMotion.matches||e.pointerType==='touch')return;
  for(const el of document.querySelectorAll('.pixiu')){
    const box=el.getBoundingClientRect();
    if(!box.width)continue;
    const x=e.clientX-box.left-box.width/2,y=e.clientY-box.top-box.height*.53,far=Math.hypot(x,y)||1,by=Math.min(1,far/160);
    el.style.setProperty('--x',(x/far*by*8).toFixed(2)+'px');el.style.setProperty('--y',(y/far*by*3).toFixed(2)+'px');
  }
},{passive:true});
document.addEventListener('click',e=>{
  const el=e.target.closest?.('.pixiu');
  if(!el||reducedMotion.matches)return;
  el.classList.remove('hop');void el.getBoundingClientRect();el.classList.add('hop');
});
