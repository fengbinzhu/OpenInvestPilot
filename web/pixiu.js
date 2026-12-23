// The Studio companion: a small black and white pixiu, the mythical beast that guards wealth.
'use strict';
function pixiu(cls=''){
  const ink='#141413',white='#fffefb';
  // Curls of the mane, drawn as a ring of round locks behind the face.
  const locks=[[50,70,17],[44,94,17],[54,117,16],[170,70,17],[176,94,17],[166,117,16],[66,47,16],[154,47,16],[88,34,14],[132,34,14]];
  const curl=([x,y,r],side=x<110?1:-1)=>`<circle cx="${x}" cy="${y}" r="${r}"/><path class="line" d="M${x-side*r*.5} ${y+r*.25}a${r*.5} ${r*.5} 0 1 ${side>0?1:0} ${side*r*.75} ${-r*.1}"/>`;
  const wing=`<path d="M74 150C52 158 30 152 20 136c6 0 10-1 13-3-11-4-19-13-21-25 6 3 11 4 16 3-7-7-10-17-8-27 14 13 36 20 56 34Z"/><path d="M33 133c10 2 20 1 29-3M28 111c9 7 20 10 32 11" fill="none" stroke-width="3"/>`;
  const eye=x=>`<g class="eye"><ellipse cx="${x}" cy="84" rx="10.500" ry="12" fill="${ink}" stroke="none"/><g class="look"><circle cx="${x+3}" cy="79.500" r="4" fill="${white}" stroke="none"/><circle cx="${x-3.500}" cy="89" r="1.900" fill="${white}" stroke="none"/></g></g>`;
  return `<svg class="pixiu ${cls}" viewBox="0 0 220 208" role="img" aria-label="${tr('Pixiu, the Studio companion','貔貅，工作台伙伴')}">
  <ellipse class="shade" cx="110" cy="200" rx="62" ry="6"/>
  <g class="all" fill="${white}" stroke="${ink}" stroke-width="4" stroke-linecap="round" stroke-linejoin="round">
    <g class="tail"><path d="M148 190c24 4 46-8 50-30 3-18-8-33-24-33-13 0-21 10-18 20 3 9 14 10 18 3 5 8 1 20-10 24Z"/><path d="M160 180c13-1 23-9 25-21" fill="none" stroke-width="3"/></g>
    <g class="wing left">${wing}</g><g transform="matrix(-1 0 0 1 220 0)"><g class="wing right">${wing}</g></g>
    <path d="M80 122c-16 18-26 46-21 65 2 7 7 10 14 10h74c7 0 12-3 14-10 5-19-5-47-21-65Z"/>
    <g class="head">
      <path class="horn" fill="${ink}" stroke="${white}" stroke-width="3" d="M95 46c-6-18 3-36 25-42-4 7-4 12 1 17 6 7 7 16 2 25Z"/><path d="M99 33l22-4M103 21l13-3" stroke="${white}" stroke-width="3"/>
      <g fill="${white}" stroke="none">${locks.map(([x,y,r])=>`<circle cx="${x}" cy="${y}" r="${r+3}"/>`).join('')}</g><g fill="${ink}" stroke="none" class="mane">${locks.map(l=>curl(l)).join('')}</g>
      <path d="M58 58c-10-6-14-16-11-25 11 1 21 7 26 16ZM162 58c10-6 14-16 11-25-11 1-21 7-26 16Z"/>
      <path d="M110 40c34 0 56 19 56 49 0 31-24 53-56 53s-56-22-56-53c0-30 22-49 56-49Z"/>
      <path d="M99 48c2 7 6 10 11 10s9-3 11-10" stroke-width="3" fill="none"/>
      <path class="brow" fill="${ink}" stroke="none" d="M66 68c4-9 17-13 28-6 3 2 2 6-2 6-8-1-14 0-19 4-4 3-9 1-7-4ZM154 68c-4-9-17-13-28-6-3 2-2 6 2 6 8-1 14 0 19 4 4 3 9 1 7-4Z"/>
      ${eye(84)}${eye(136)}
      <path fill="${ink}" d="M101 97c0-4 4-6 9-6s9 2 9 6-5 8-9 8-9-4-9-8Z" stroke-width="2"/>
      <path class="mouth" fill="${ink}" d="M80 110c9 4 20 3 30-2 10 5 21 6 30 2-3 15-14 23-30 23s-27-8-30-23Z" stroke-width="3"/>
      <path fill="${white}" stroke="none" d="M88 113.500l9 .200-4 9ZM132 113.500l-9 .200 4 9Z"/><path fill="${white}" stroke="none" d="M97 129c4-6 22-6 26 0-7 3-19 3-26 0Z"/>
      <path d="M63 101c4-3 9-1 9 3s-5 5-7 2M157 101c-4-3-9-1-9 3s5 5 7 2" fill="none" stroke-width="3"/>
    </g>
    <path d="M62 196c-7 0-11-5-9-11 2-7 10-9 17-6 6 2 9 8 8 17ZM158 196c7 0 11-5 9-11-2-7-10-9-17-6-6 2-9 8-8 17Z"/><path d="M61 195v-6M68 195v-7M152 195v-7M159 195v-6" stroke-width="3"/>
    <g class="coin"><circle cx="110" cy="171" r="21" fill="${ink}"/><circle cx="110" cy="171" r="15.500" fill="none" stroke="${white}" stroke-width="2"/><path d="M104.500 165.500h11v11h-11Z" fill="${white}" stroke="none"/></g>
    <path d="M78 157c-2 12 2 20 11 21 6 0 8-5 5-9M142 157c2 12-2 20-11 21-6 0-8-5-5-9"/>
  </g></svg>`;
}
// The eyes follow the pointer. One listener serves whichever companions are on the page.
document.addEventListener('pointermove',e=>{
  if(reducedMotion.matches||e.pointerType==='touch')return;
  for(const el of document.querySelectorAll('.pixiu')){
    const box=el.getBoundingClientRect();
    if(!box.width)continue;
    const x=e.clientX-box.left-box.width/2,y=e.clientY-box.top-box.height*.4,far=Math.hypot(x,y)||1,by=Math.min(1,far/160);
    el.style.setProperty('--x',(x/far*by*3.5).toFixed(2)+'px');el.style.setProperty('--y',(y/far*by*3.5).toFixed(2)+'px');
  }
},{passive:true});
document.addEventListener('click',e=>{
  const el=e.target.closest?.('.pixiu');
  if(!el||reducedMotion.matches)return;
  el.classList.remove('hop');void el.getBoundingClientRect();el.classList.add('hop');
});
