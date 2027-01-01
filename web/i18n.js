// Chinese text, language and theme.
'use strict';
const zh={
 "Home":"首页",
 "Explore":"策略广场",
 "Markets":"行情",
 "Studio":"工作台",
 "Forum":"论坛",
 "My Pilot":"我的领航员",
 "National University of Singapore":"新加坡国立大学",
 "Nanyang Technological University":"南洋理工大学",
 "Singapore Management University":"新加坡管理大学",
 "Tsinghua University":"清华大学",
 "Renmin University of China":"中国人民大学",
 "Peking University":"北京大学",
 "Fudan University":"复旦大学",
 "The University of Hong Kong":"香港大学",
 "Hefei University of Technology":"合肥工业大学",
 "University of Science and Technology of China":"中国科学技术大学",
 "Asian Institute of Digital Finance":"亚洲数字金融研究所",
 "Max drawdown":"最大回撤",
 "Sharpe":"夏普比率",
 "Strategy":"策略",
 "Register":"注册",
 "Log in":"登录",
 "Log out":"退出登录",
 "Close":"关闭",
 "Create account":"注册账号",
 "Log in instead":"已有账号，去登录",
 "Follow":"关注",
 "Following":"已关注",
 "Open in Studio":"在工作台打开",
 "Backtest":"历史回测",
 "Holdings":"持仓",
 "Benchmark":"基准",
 "Weight":"权重",
 "Cash":"现金",
 "My strategies":"我的投资策略",
 "Private":"私有",
 "Community":"社区",
 "Official":"官方",
 "Publish to community":"发布到社区",
 "Historical backtest":"历史回测",
 "Run backtest":"运行回测",
 "Send":"发送",
 "Explore strategies":"探索策略",
 "Open Studio":"进入工作台",
 "Search":"搜索",
 "View strategy":"查看策略",
 "Annualized":"年化收益",
 "No public strategies yet.":"暂无公开策略。",
 "Chart unavailable":"曲线暂不可用",
 "Synthetic":"合成数据",
 "Return":"收益",
 "OpenInvestPilot is a community for learning and discussion. Strategies, opinions and performance figures shared here are for informational purposes only and do not constitute investment advice. Backtests and paper trading are simulations. Past performance does not guarantee future returns. Investing involves the risk of loss.":"本社区仅供投资者学习与交流。社区展示的策略、观点及收益数据仅供参考，不构成投资建议。回测与模拟交易结果均为模拟表现，过往业绩不保证未来收益。投资有风险，请独立判断，谨慎决策。",
 "Synthetic data":"模拟数据"
};
let currentLang=storage.getItem('oip-language')==='zh-CN'?'zh-CN':'en';
const originals=new WeakMap(),fields=new WeakMap();
function localized(value){
 const v=value.trim();if(!v)return value;
 let t=zh[v];
 if(!t){let m=v.match(/^([+←✧]?\s*)(.*?)(\s*[→↗↑↓✓✦]?)$/);if(m&&zh[m[2]])t=m[1]+zh[m[2]]+m[3]}
 if(!t)t=v.split(/( · | \/ )/).map(x=>zh[x]||x).join('');
 return value.replace(v,t)
}
function localize(){
 const w=document.createTreeWalker(document.body,NodeFilter.SHOW_TEXT);let n;
 while(n=w.nextNode()){if(!n.parentElement||n.parentElement.closest('script,style,textarea,pre,code,.publicDoc,.modelPanel,.modelName,#modelMenu,#modelPick,.s-ai,.s-me,#language,.bubble,.planname,.strategyName,.avatar,.username'))continue;
 const src=originals.get(n)||n.data;if(!originals.has(n))originals.set(n,src);
 const val=currentLang==='en'?src:localized(src);if(n.data!==val)n.data=val}
 for(const el of document.querySelectorAll('[placeholder]')){if(!fields.has(el))fields.set(el,el.placeholder);el.placeholder=currentLang==='en'?fields.get(el):localized(fields.get(el))}
}
async function setLanguage(lang){
  $('language').value=lang;
  currentLang=lang;
  document.documentElement.lang=lang;
  storage.setItem('oip-language',lang);
  localize();
  if(!viewSerial)return;
  if(['Home','Markets','Forum','Compare','Notifications','Terms','Privacy','Feedback'].includes(page)){render();return}
  const selectedTab=find('#app [id^=tab-][aria-pressed=true]')?.id.slice(4);
  const form=$('paramsForm')||$('generateForm');
  const values=form?new FormData(form):null;
  const next=render(),serial=viewSerial;
  await next;
  if(serial!==viewSerial)return;
  if(selectedTab&&$('tab-follows'))setPilotSection(selectedTab);
  if(values&&$(form.id)){
    for(const field of $(form.id).elements){
      if(!field.name||!values.has(field.name))continue;
      if(field.multiple){
        const selected=new Set(values.getAll(field.name));
        for(const choice of field.options)choice.selected=selected.has(choice.value);
      }else field.value=values.get(field.name);
    }
  }
}
$('language').value=currentLang;setLanguage(currentLang);
new MutationObserver(changes=>{
  // The chart is already localized. Moving the crosshair must not trigger
  // a full traversal of the page and the symbol directory on every frame.
  if(changes.some(change=>!change.target.closest?.('#markets')))localize();
}).observe(document.body,{childList:true,subtree:true});

const themeMedia=window.matchMedia('(prefers-color-scheme: dark)');
let themePreference=storage.getItem('oip-theme');
function syncTheme(){const night=themePreference?themePreference==='dark':themeMedia.matches;document.documentElement.dataset.theme=night?'dark':'light';const b=$('themeToggle'),cn=document.documentElement.lang==='zh-CN';b.innerHTML=ic(night?'sun':'moon');b.title=cn?(night?'切换到日间模式':'切换到夜间模式'):(night?'Switch to day mode':'Switch to night mode');b.setAttribute('aria-label',b.title);b.setAttribute('aria-pressed',String(night));terrain()}
function toggleTheme(){themePreference=document.documentElement.dataset.theme==='dark'?'light':'dark';storage.setItem('oip-theme',themePreference);syncTheme()}
$('language').addEventListener('change',syncTheme);themeMedia.addEventListener('change',syncTheme);syncTheme();
