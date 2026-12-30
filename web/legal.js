// Terms, Privacy and Feedback.
'use strict';
// Terms, Privacy and Feedback. Keep the text in step with what the service really does.
const legalUpdated='2026-12-30';
const legalText=()=>({
  Terms:[tr('Terms','使用条款'),'doc',tr('OpenInvestPilot is for learning, research and discussion of quantitative strategies.','OpenInvestPilot 用于量化策略的学习、研究与交流。'),[
    ['pulse',tr('Simulation only','只有模拟，没有实盘'),tr('The platform offers historical backtests and paper trading. It does not connect to a broker, place real orders or hold money.','平台只提供历史回测和模拟交易，不连接券商，不提交真实订单，也不经手任何资金。')],
    ['info',tr('Not investment advice','不构成投资建议'),tr('Strategies, signals, forum posts and figures are for reference only. Past or simulated performance does not guarantee future returns. You are responsible for your own investment decisions.','平台上的策略、信号、论坛帖子和数据仅供参考。历史表现和模拟表现均不代表未来收益，投资决定由你自行作出并承担风险。')],
    ['chart',tr('Data and results','数据与结果'),tr('Market data may be late, incomplete or wrong. Backtests rely on assumptions about prices, fees and slippage, so real trading would differ.','行情数据可能延迟、缺失或有误。回测依赖成交价格、费用和滑点等假设，与真实交易会有差异。')],
    ['user',tr('Your account','账号'),tr('Keep your password safe and do not share your account. Let us know through the feedback page if you think someone else has used it.','请妥善保管密码，不要与他人共用账号。如果怀疑账号被他人使用，请通过反馈页告诉我们。')],
    ['users',tr('What you publish','你发布的内容'),tr('Strategies are private until you publish them. Once published, other members can view and copy that version, and its code if you make the code public. Copies made before you withdraw a strategy stay with their owners. Forum posts and replies accept images only, up to four per post or reply and 5 MB per image. Publish only what you have the right to share.','策略默认私有，由你决定是否发布。发布后，其他用户可以查看和复制该版本；如果你选择公开代码，代码也会可见。撤回发布后，他人此前复制的副本仍会保留。论坛帖子和回复只能附图片，每条最多 4 张，每张不超过 5 MB。请只发布你有权分享的内容。')],
    ['shield',tr('Acceptable use','使用规范'),tr('Do not attack the service, bypass code checks, access other people’s data, run code unrelated to strategies, or post unlawful, misleading or abusive content. We may remove content or suspend accounts that do.','不得攻击平台、绕过代码检查、获取他人数据或运行与策略无关的程序，也不得发布违法、误导或侵害他人的内容。违反时，我们可能移除内容或停用账号。')],
    ['loop',tr('Changes to the service','服务调整'),tr('This is an internal test version. Features may change or pause, and test data may be cleared. Keep your own copy of important code.','当前为内部测试版，功能可能调整或暂停，测试数据也可能被清理。重要代码请自行备份。')]]],
  Privacy:[tr('Privacy','隐私说明'),'shield',tr('What we store, why, and who can see it.','我们保存什么、用来做什么、谁能看到。'),[
    ['user',tr('Account','账号信息'),tr('We store your username, a one-way password hash if you use a password, and any nickname you set. For third-party sign-in, we keep the provider and your account ID there. Your GitHub login may become your username. We do not request an email address or password from those services.','我们保存用户名、设置过的昵称和密码的单向哈希值。使用第三方登录时，我们保存登录渠道和你在该平台的账号编号，GitHub 登录名可能会用作你的用户名。我们不向第三方登录平台索取你的邮箱或密码。')],
    ['mail',tr('Email','邮箱'),tr('We keep your verified email private and use it for sign-in, password recovery, security alerts and rebalancing emails you opt into. Our mail provider delivers these messages. You can change or remove your email and turn off notifications in your account. We briefly keep the requested address, a code hash and a source address hash to verify requests and limit abuse.','我们保存已验证的邮箱，用于登录、找回密码、安全提醒和你主动开启的换仓邮件通知。邮箱不公开，邮件由发信服务商投递。你可以在账户中更换或移除邮箱、关闭邮件通知。为验证请求和限制滥用，我们会短期保存申请验证的邮箱、验证码摘要和来源地址摘要。')],
    ['shield',tr('Human verification','人机验证'),tr('When enabled, Cloudflare Turnstile checks sign-in, registration and code requests. Cloudflare receives your IP address and browser signals during verification.','开启人机验证时，登录、注册和发送验证码会使用 Cloudflare Turnstile。验证期间 Cloudflare 会接收你的 IP 地址和浏览器信息。')],
    ['layers',tr('What you create','你创建的内容'),tr('We store strategies and their code, backtests, paper accounts, follows, forum posts and replies, images, likes and feedback. We also store audio and video attached to existing posts and replies so members can play them.','我们保存策略与代码、回测结果、模拟账户、关注、论坛帖子和回复、图片、点赞和反馈。已有帖子和回复所附的音频和视频也会保留，供登录用户播放。')],
    ['users',tr('Who can see it','谁能看到'),tr('The forum is open to signed-in members only. They can see your posts, replies, attachments, nickname and username. Strategies are visible to others only after you publish them. Your feedback is visible to you and the administrators. Staff who maintain the server can access stored data when needed to run or repair it.','论坛只对登录用户开放，他们能看到你的帖子、回复、附件、昵称和用户名。策略在你发布后才对他人可见。反馈只有你和管理员能看到。维护服务器的人员在运行和排查问题时可能接触到已保存的数据。')],
    ['lock',tr('Cookies and browser storage','Cookie 与浏览器存储'),tr('One sign-in cookie keeps you logged in for up to 24 hours. Signing in with another service uses a second cookie for up to 10 minutes. Language, theme and Studio layout are saved in your browser. We use no advertising or tracking cookies.','登录后使用一个 Cookie 保持登录状态，最长 24 小时。使用第三方登录时，会另有一个最长 10 分钟的临时 Cookie。语言、主题和工作台布局保存在你的浏览器中。我们不使用广告或跟踪 Cookie。')],
    ['terminal',tr('Logs','访问日志'),tr('Server logs may record IP address, time and requested address. They are used for security and troubleshooting.','服务器日志可能记录 IP 地址、访问时间和请求地址，用于安全防护和排查问题。')],
    ['compass',tr('Other websites','第三方网站'),tr('Some institution logos on the home page load from openfinarena.com, Google and Wikimedia. Those sites receive your IP address when the images load.','首页的部分机构标识从 openfinarena.com、Google 和 Wikimedia 加载，加载图片时这些网站会获得你的 IP 地址。')],
    ['chat',tr('AI features','AI 功能'),tr('When you use AI chat, your messages, the code you have open, the strategy details and its latest backtest figures are sent to a model service outside this site. Your username is not sent. We store only the time, the outcome and the amount of use, not the conversation. Self-evolution sends the code, its backtest figures and the direction you type in every round, and keeps the code, scores and notes of each round in your account. Do not enter personal or secret information.','使用 AI 对话时，你的消息、当前打开的代码、策略资料和最近一次回测指标会发送给平台以外的模型服务，不包含用户名。我们只保存使用时间、结果和用量，不保存对话内容。自进化每一轮都会发送策略代码、回测指标和你填写的方向，并在你的账号下保存各轮的代码、得分和说明。请不要输入个人信息或机密内容。')],
    ['trash',tr('Deleting your data','删除数据'),tr('You can delete your posts and replies and withdraw published strategies. Deleting a post or reply deletes its attachments. Deleting a post also hides its replies and deletes their attachments. Private strategies stay in Recently deleted until restored or permanently erased. Permanent deletion removes their versions, backtests, evolution records and notices. Copies, publications, shared files and settled account history remain. To delete your account, ask us through the feedback page.','你可以自行删除帖子和回复、撤回已发布的策略。删除帖子或回复时，附件会一并删除。删除帖子还会隐藏其回复并删除回复中的附件。私有策略移入最近删除后可恢复。彻底删除会永久移除其版本、回测、自进化记录和通知，保留副本、已发布的快照、共用文件和已结算的账户历史。如需删除账号，请通过反馈页联系我们。')]]]
});
function legalPage(name){
  const [title,icon,lead,items]=legalText()[name];
  return `<article class="plain"><h2>${ic(icon)}${title}</h2><p class="lead">${lead}</p>
    ${items.map(([i,h,body])=>`<section><i>${ic(i)}</i><div><h3>${h}</h3><p>${body}</p></div></section>`).join('')}
    <p class="muted">${tr('Internal test version, updated ','内部测试版，更新于 ')}${legalUpdated}</p></article>`;
}
const feedbackKinds=()=>({idea:['bulb',tr('Feature idea','功能建议')],experience:['star',tr('Experience','使用体验')],problem:['alert',tr('Problem','遇到问题')],other:['chat',tr('Other','其他')]});
const feedbackDraft={kind:'idea',text:''};
function feedbackPage(serial){
  $('app').innerHTML=`<article class="plain"><h2>${ic('chat')}${tr('Feedback','反馈')}</h2><p class="lead">${tr('Tell us what to add or what gets in your way.','想要什么功能，或者哪里不好用，都可以告诉我们。')}</p>
    <form id="feedbackForm" class="panel"><div class="kinds" role="radiogroup" aria-label="${tr('Type','类型')}">${Object.entries(feedbackKinds()).map(([k,[i,n]])=>`<label class="chip"><input type="radio" name="kind" value="${k}" ${k===feedbackDraft.kind?'checked':''}>${ic(i)}${n}</label>`).join('')}</div>
     <textarea name="text" rows="6" required maxlength="2000" aria-label="${tr('Your feedback','反馈内容')}" placeholder="${tr('What happened, or what would help? Do not include passwords.','发生了什么，或者怎样会更好？请不要填写密码。')}">${account||!owner?esc(feedbackDraft.text):''}</textarea>
     <div class="bar"><small id="feedbackState" role="status">${account?'':tr('Log in to send. Your text is kept.','登录后即可提交，已写的内容会保留')}</small><button class="dark">${ic('up')}${account?tr('Send','提交'):tr('Log in','登录')}</button></div></form>
    <div id="feedbackList"></div></article>`;
  const form=$('feedbackForm');
  form.oninput=()=>Object.assign(feedbackDraft,Object.fromEntries(new FormData(form)));
  form.onsubmit=e=>{
    e.preventDefault();
    if(!feedbackDraft.text.trim())return;
    if(!account)return backendAction(()=>go('Feedback'));
    sendFeedback();
  };
  if(account)feedbackList(serial);
}
async function sendFeedback(){
  const button=$('feedbackForm').querySelector('button.dark');
  button.disabled=true;
  try{
    const {kind,text}=feedbackDraft;
    await api('/feedback',{kind,text});
    if(feedbackDraft.text===text)feedbackDraft.text='';
    toast(tr('Sent. Thank you.','已提交，谢谢你的反馈'));
    if(page==='Feedback')render();
  }catch(e){
    button.disabled=false;
    if($('feedbackState'))$('feedbackState').textContent=e.status===429?tr('Too many messages. Try again in a minute.','提交太频繁，请一分钟后再试'):e.message;
  }
}
async function feedbackList(serial){
  try{
    const {all,items}=await api('/feedback');
    if(serial!==viewSerial||!items.length)return;
    const kinds=feedbackKinds();
    $('feedbackList').innerHTML=`<h3>${all?tr('All feedback','全部反馈'):tr('Sent by you','我提交的')} · ${items.length}</h3>${items.map(f=>`<section><i data-tip="${kinds[f.kind]?.[1]||''}">${ic(kinds[f.kind]?.[0]||'chat')}</i><div><small>${all?`<span class="username">${esc(f.author)}</span> · `:''}${new Date(f.created).toLocaleString(currentLang)}</small><p class="strategyName">${esc(f.text)}</p></div></section>`).join('')}`;
  }catch(e){if(serial===viewSerial)$('feedbackList').textContent=e.message}
}
