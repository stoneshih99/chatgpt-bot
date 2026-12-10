"use strict";
const $ = selector => document.querySelector(selector);
const escapeHTML = value => String(value ?? "").replace(/[&<>"']/g, ch => ({
  "&":"&amp;", "<":"&lt;", ">":"&gt;", '"':"&quot;", "'":"&#39;"
})[ch]);
const paths = {
  plus: "M12 5v14M5 12h14", x:"M6 6l12 12M18 6 6 18",
  search:"M17 17l4 4M18 10.5a7.5 7.5 0 1 1-15 0 7.5 7.5 0 1 1 15 0",
  archive:"M3 4h18v4H3zM5 8v12h14V8M10 12h4",
  user:"M16 8a4 4 0 1 1-8 0 4 4 0 1 1 8 0M4 21v-2a5 5 0 0 1 5-5h6a5 5 0 0 1 5 5v2",
  panel:"M5 4h14q2 0 2 2v12q0 2-2 2H5q-2 0-2-2V6q0-2 2-2M15 4v16",
  menu:"M3 6h18M3 12h18M3 18h18", up:"M12 20V4m-7 7 7-7 7 7",
  book:"M5 3h14v18H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2M3 18q0-2 2-2h14M8 7h7M8 11h4",
  edit:"M15 5l4 4M4 20l4-1L21 6l-4-4L4 15z",
  link:"M9 15l6-6M10 7l2-2a5 5 0 1 1 7 7l-2 2M14 17l-2 2a5 5 0 1 1-7-7l2-2",
  pin:"M8 3h8l-1 7 4 4v1H5v-1l4-4zM12 15v6",
  star:"M12 2l3 6.5 7 1-5 5 1.2 7-6.2-3.4-6.2 3.4L7 14.5l-5-5 7-1z",
  sparkle:"M10 4q.8 8 8 9-7.2 1-8 9-1-8-8-9 7-1 8-9ZM19 1v6m-3-3h6",
  pause:"M8 5v14M16 5v14", play:"M6 4v16l14-8z", stop:"M6 6h12v12H6z",
  copy:"M9 9h12v12H9zM15 6V3H3v12h3", trash:"M3 6h18M6 6l1 15h10l1-15M9 6V3h6v3M10 10v7m4-7v7",
  clock:"M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0M12 7v5l3 2",
  list:"M9 6h12M9 12h12M9 18h12M3 5l1 1 2-2M3 11l1 1 2-2M3 17l1 1 2-2",
  lock:"M5 10h14v11H5zM8 10V7a4 4 0 1 1 8 0v3",
  download:"M12 3v12m-5-5 5 5 5-5M4 16v5h16v-5",
  check:"M4 12l5 5L20 6", back:"M4 12h16M11 5l-7 7 7 7"
};
function icon(key) {
  return '<svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="'+paths[key]+'"/></svg>';
}
document.querySelectorAll("[data-icon]").forEach(el => el.insertAdjacentHTML("afterbegin",icon(el.dataset.icon)));
const colors = [["#d5f2df","#14644d","#85d6ac"],["#eae5fc","#655191","#bfb0f0"],
                ["#ffebd3","#925323","#ffc277"],["#dfeafa","#355984","#9ebeea"],["#f9e0e4","#96485e","#ed9daf"]];
const presets = {
  "主助理": [["拆解任務","請把以下目標拆成具體任務，列出優先順序和驗收條件："],["整理重點","請整理以下內容的重點與待辦事項："],["規劃今天","請依照重要性，協助我安排今天的工作："]],
  "研究分析": [["比較方案","請比較下列方案的證據與取捨："],["檢查來源","請判斷以下資料的可信度："],["整理研究","請整理研究結論與限制："]],
  "軟體工程": [["分析問題","請分析下列錯誤及可能原因："],["審查程式碼","請審查以下程式碼，列出具體風險："],["設計測試","請設計測試案例："]],
  "品質驗證": [["重現步驟","請整理這個問題的重現步驟："],["檢查邊界","請找出以下功能的邊界案例："],["驗收清單","請建立以下功能的驗收清單："]]
};
function avatar(b) {
  const k = Object.keys(presets).indexOf(b.role), col=colors[k<0?4:k];
  const face = k===1 ? '<circle cx="18" cy="26" r="5"/><circle cx="30" cy="26" r="5"/><path d="M23 26h2"/>'
    : k===2 ? '<path d="m19 22-5 4 5 4m10-8 5 4-5 4"/>'
    : k===3 ? '<path d="m16 26 5 5 11-11"/>'
    : '<path stroke-width="3.7" d="M17.5 23v4m13-4v4"/><path d="M21 31q3 3 6 0"/>';
  return `<span class="avatar" style="--bg:${col[0]}"><svg aria-hidden="true" viewBox="0 0 48 48" stroke="${col[1]}" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" fill="none">
    <path d="M24 14V9"/><circle cx="24" cy="7" r="2.5" fill="${col[2]}"/>
    <rect x="3" y="21" width="42" height="10" rx="4" fill="${col[2]}"/>
    <rect x="7" y="13" width="34" height="26" rx="${k===2?6:11}" fill="${col[2]}"/>
    <rect x="10" y="16" width="28" height="19" rx="8" fill="#fff" stroke="none"/>${face}</svg></span>`;
}
const csrf=$('meta[name=csrf]').content;
const modal=$("#modal"), content=$("#content"), chat=$("#chat"), text=$("#text");
let state, current, active, archive=false, toastTimer, version=0, streaming=false, refresh;
const drafts=new Map();
const compact=matchMedia("(max-width:960px)");
const mobile=matchMedia("(max-width:680px)");
function notify(message) {
  if(modal.open){
    const error=$("#content .error");
    if(error){error.hidden=false;error.textContent=message;return;}
  }
  $("#toast").hidden=false;$("#toast").textContent=message;
  clearTimeout(toastTimer);toastTimer=setTimeout(()=>$("#toast").hidden=true,4500);
}
async function api(path, data, raw=false) {
  const r=await fetch("/api/"+path, data===undefined?{}:{
    method:"POST",headers:{"Content-Type":"application/json","X-CSRF":csrf},body:JSON.stringify(data)
  });
  if(!r.ok) {
    const detail=(await r.json().catch(()=>({}))).detail;
    throw new Error(typeof detail==="string"?detail:"輸入內容無效，請確認欄位長度及必填項目。");
  }
  return raw?r:r.json();
}
function panel(show) {
  $("#details").hidden=!show;
  $("#panel-btn").setAttribute("aria-expanded",show);
  $("#sidebar").classList.remove("open");
  $("#shade").hidden=!(show&&compact.matches);
}
function closeDrawers(){
  $("#sidebar").classList.remove("open");$("#shade").hidden=true;
  if(compact.matches)panel(false);
}
compact.addEventListener("change",()=>panel(!compact.matches));
mobile.addEventListener("change",closeDrawers);
$("#shade").onclick=closeDrawers;
document.addEventListener("keydown",e=>{if(e.key==="Escape"&&!modal.open)closeDrawers()});
function roster(){
  const search=$("#search").value.trim().toLowerCase();
  const groups=new Map();
  for(const b of state.bots){
    if((b.status==="archived")!==archive||![b.name,b.role,b.group_name].join(" ").toLowerCase().includes(search))continue;
    const group=archive?"已封存":b.is_primary?"主助理":b.pinned?"已釘選":b.group_name||"我的 Bot";
    if(!groups.has(group))groups.set(group,[]);
    groups.get(group).push(b);
  }
  $("#roster").innerHTML=[...groups].map(([title,bots])=>
    `<div class="group">${escapeHTML(title)}</div>`+bots.map(b=>
      `<button class="bot ${b.id===active?'current':''}" data-bot="${b.id}" aria-current="${b.id===active}">
      ${avatar(b)}<div><strong>${escapeHTML(b.name)}</strong><small>${b.status==="paused"?"已暫停 · ":""}${escapeHTML(b.role)}</small></div>
      ${b.is_primary?icon("star"):b.pinned?icon("pin"):""}</button>`).join("")
  ).join("")||'<p class="group">沒有符合的 Bot</p>';
  $("#archives").innerHTML=archive?icon("back")+"返回所有 Bot":icon("archive")+'已封存 <span id="count">'+state.bots.filter(b=>b.status==="archived").length+'</span>';
  $("#account span").textContent=state.account||"訂閱設定";
}
$("#search").oninput=roster;
function button(action, symbol, label, extra=""){
  return `<button class="action ${extra}" data-action="${action}">${icon(symbol)}${label}</button>`;
}
function details(){
  const b=current.bot, archived=b.status==="archived", memories=current.memories;
  $("#details").innerHTML=`<div class="line"><h3>Bot 詳情</h3><button class="icon" data-action="panel" aria-label="收合詳情">${icon("x")}</button></div>
  <section class="profile"><button class="edit" data-action="edit">${icon("edit")}編輯</button>${avatar(b)}
  <h2>${escapeHTML(b.name)}</h2><p>${escapeHTML(b.role)}${b.group_name?" · "+escapeHTML(b.group_name):""}</p>
  <p class="brief">${escapeHTML(b.instructions||"尚未設定工作指示。")}</p></section>
  <section><div class="line"><h3>私人記憶 <small>　${memories.length}</small></h3><div>
  ${memories.length?`<button class="icon" data-action="export" aria-label="匯出記憶" title="匯出記憶">${icon("download")}</button>`:""}
  <button class="icon" data-action="remember" aria-label="新增記憶" title="新增記憶">${icon("plus")}</button></div></div>
  ${memories.map(m=>`<div class="memo"><div class="line"><small>${escapeHTML(m.category)} · ${date(m.updated_at)}</small>
  <button data-memory="${m.id}" class="icon" aria-label="編輯記憶">${icon("edit")}</button></div>
  <p>${escapeHTML(m.text)}</p></div>`).join("")||`<div class="mem-empty">${icon("book")}只讓這個 Bot 記住你的偏好。<button data-action="remember">新增記憶</button></div>`}</section>
  <section>${!archived&&!b.is_primary?button("pin","pin",b.pinned?"取消釘選":"釘選 Bot"):""}
  ${button("copy","copy","複製 Bot")}
  ${!b.is_primary&&b.status==="active"?button("primary","star","設為主助理"):""}
  ${!b.is_primary?button("pause",b.status==="active"?"pause":"play",b.status==="active"?"暫停 Bot":"重新啟用"):""}
  ${!b.is_primary&&!archived?button("archive","archive","封存 Bot"):""}
  ${archived?button("delete","trash","永久刪除","danger"):""}</section>`;
}
function date(value){
  return new Date(value.replace(" ","T")+"Z").toLocaleString("zh-TW",{month:"numeric",day:"numeric",hour:"2-digit",minute:"2-digit",hour12:false});
}
function turnHTML(t) {
  return `<div class="turn"><div class="prompt">${escapeHTML(t.prompt)}</div>
  <div class="by">${avatar(current.bot)}<b>${escapeHTML(current.bot.name)}</b><small>${t.created_at?date(t.created_at):"回覆中…"}</small></div>
  <div class="answer">${escapeHTML(t.reply||(t.status==="running"?"思考中…":""))}</div>
  ${t.error?`<p class="error">${escapeHTML(t.error)}</p>`:""}
  <small>${escapeHTML(t.model)}${t.tokens!=null?" · "+t.tokens+" tokens":""}</small></div>`;
}
function conversation(){
  const b=current.bot;
  const label=b.is_primary?icon("star")+"主助理":({paused:"已暫停",archived:"已封存"})[b.status];
  $("#heading").innerHTML=`<strong>${escapeHTML(b.name)}</strong>${label?`<span class="badge ${b.is_primary?"":"gray"}">${label}</span>`:""}`;
  document.title=b.name+" ｜ Doremi";
  if(current.turns.length){
    chat.innerHTML='<div class="thread">'+current.turns.map(turnHTML).join("")+"</div>";
    chat.scrollTop=chat.scrollHeight;
  } else {
    const suggestions=presets[b.role]||[["整理重點","請整理以下內容："],["擬定計畫","請擬定一份可執行的計畫："]];
    chat.innerHTML=`<div class="empty"><div class="hero">${avatar(b)}${icon("sparkle")}${icon("sparkle")}</div>
    <h1>${b.is_primary?"今天想先處理什麼？":"和 "+escapeHTML(b.name)+" 開始對話"}</h1>
    <p>${b.is_primary?"把目標交給我，我會幫你整理下一步。":escapeHTML(b.role)+" · 這段對話只會在此 Bot 中延續。"}</p>
    <div class="suggestions">${suggestions.map(([name,prompt],i)=>`<button data-prompt="${escapeHTML(prompt)}">${icon(["list","edit","clock"][i])}${name}</button>`).join("")}</div></div>`;
  }
}
function controls(){
  const b=current.bot, busy=!!state.running, disabled=b.status!=="active";
  $("#connect").hidden=state.enabled;
  $("#connect").innerHTML=icon("link")+(state.signed_in?"確認用量設定":"連接 ChatGPT");
  const model=$("#model"),old=model.value;
  model.hidden=!state.enabled;
  model.replaceChildren(...Object.entries(state.models).map(([slug,name])=>new Option(name,slug)));
  if(Object.hasOwn(state.models,old))model.value=old;
  model.disabled=busy;
  text.disabled=disabled;
  text.placeholder=disabled?"請先重新啟用這個 Bot":"傳訊息給 "+b.name+"…";
  $("#send").disabled=disabled&&!busy;
  $("#send").innerHTML=icon(busy?"stop":"up");
  $("#send").title=busy?"停止目前工作":"送出訊息";
  $("#send").setAttribute("aria-label",$("#send").title);
  $("#mode").innerHTML=icon("lock")+(state.enabled?'Using ChatGPT plan · <a href="https://chatgpt.com/settings/usage" target="_blank" rel="noreferrer">管理用量</a>':"對話與記憶儲存在本機");
  const notice=$("#notice");
  notice.textContent=state.reason||(disabled?"這個 Bot 已停用，可在詳情中重新啟用。":busy&&(!streaming||!current.turns.some(t=>t.id===state.running))?"有一項工作正在執行，可按停止鍵取消。":"");
  notice.hidden=!notice.textContent;
}
async function load(id=active){
  const seq=++version;
  clearTimeout(refresh);
  const next=await api("bots");
  const choice=next.bots.find(b=>b.id===id)||next.bots.find(b=>b.is_primary);
  const detail=await api("bots/"+choice.id);
  if(seq!==version)return;
  if(active!==choice.id){
    if(active)drafts.set(active,text.value);
    text.value=drafts.get(choice.id)||"";
    archive=choice.status==="archived";
    text.style.height="";
  }
  active=choice.id;current=detail;state=next;
  history.replaceState(null,"","#"+active);
  roster();details();conversation();controls();
  if(state.running&&!streaming)refresh=setTimeout(()=>load().catch(e=>notify(e.message)),1200);
}
function dialog(title, body, save, onSave, extra=""){
  $("#modal h2").textContent=title;
  content.innerHTML=`<form id="editor">${body}<div class="error" hidden></div>
  <div class="actions">${extra}<button type="button" data-action="dismiss">取消</button>
  <button type="submit" class="solid ${save==="永久刪除"?"remove":""}">${save}</button></div></form>`;
  $("#editor").onsubmit=async event=>{
    event.preventDefault();
    const btn=event.submitter;
    if(btn)btn.disabled=true;
    try{await onSave(Object.fromEntries(new FormData(event.target)));modal.close();}
    catch(e){notify(e.message);}
    finally{if(btn)btn.disabled=false;}
  };
  modal.showModal();
  content.querySelector("input,textarea,select,button[type=submit]")?.focus();
}
function auth(action){
  const form=$("#auth");
  form.action="/"+action;
  if(action==="login"){
    sessionStorage.setItem("returnBot",active);
    if(text.value)sessionStorage.setItem("draft",text.value);
  }
  form.submit();
}
function account(){
  const usage='<a href="https://chatgpt.com/settings/usage" target="_blank" rel="noreferrer">查看官方用量 ↗</a>';
  const footer='<a href="/subscription">訂閱驗證頁</a><span class="spacer"></span>';
  if(!state.session){
    dialog("連接 ChatGPT",`<p>登入後可使用個人方案的內含額度與 Bot 對話。登入不會自動發送訊息。</p>
      <p>每次送出會把目前 Bot 的角色、私人記憶與近期對話傳給 OpenAI。請勿輸入密碼或金鑰。</p>
      <p>${state.reason?escapeHTML(state.reason):"不使用 API Key，也不自動購買 Credits。"}</p>`, "Continue with ChatGPT",()=>auth("login"),footer);
  } else if(!state.signed_in||state.enabled){
    dialog("訂閱設定",`<p>${escapeHTML(state.account)}</p><p>${state.enabled?"本次登入已啟用訂閱對話。":escapeHTML(state.reason||"授權已過期，請登出後重新登入。")}</p>
      <p>${usage}</p><small>登出後會撤銷這次授權。本機角色、對話與記憶將會保留。</small>`,"登出",()=>auth("logout"),footer);
  } else {
    dialog("確認訂閱用量",`<p>${escapeHTML(state.account)}<br>${usage}</p>
      <p>本次登入的所有 Bot 共用 ChatGPT 額度。應用無法直接讀取費用開關，若無法確認，請勿啟用。</p>
      <label class="check"><input type="checkbox" required name="credits">已禁止此應用使用 Credits，或已將此應用每週用量上限設在 100% 以下。</label>
      <label class="check"><input type="checkbox" required name="purchase">已確認自動購買 Credits 關閉。</label>
      <small>啟用後仍需手動發送。訊息、此 Bot 的私人記憶與近期對話會傳給 OpenAI。</small>`,
      "啟用對話",async data=>{
        await api("enable",{credits:!!data.credits,purchase:!!data.purchase});
        await load();notify("已啟用，可送出訊息。");
      },'<button type="button" data-action="logout">登出</button><span class="spacer"></span>');
  }
}
function editBot(create){
  const b=create?{}:current.bot;
  dialog(create?"新增 Bot":"編輯 Bot",`
  <label>名稱<input name="name" maxlength="80" required placeholder="例如：Producer" value="${escapeHTML(b.name)}"></label>
  <label>角色<input name="role" maxlength="120" required placeholder="例如：專案管理" value="${escapeHTML(b.role)}"></label>
  <label>工作指示<textarea rows="4" name="instructions" maxlength="4000" placeholder="說明這個 Bot 的目標與回答方式，請勿填入機密。">${escapeHTML(b.instructions)}</textarea></label>
  <label>群組（選填）<input name="group_name" list="groups" maxlength="40" value="${escapeHTML(b.group_name)}" placeholder="我的 Bot"></label>
  <datalist id="groups">${[...new Set(state.bots.map(x=>x.group_name).filter(Boolean))].map(g=>`<option value="${escapeHTML(g)}"></option>`).join("")}</datalist>`,
  create?"建立 Bot":"儲存",async data=>{
    const result=await api(create?"bots":"bots/"+active,data);
    $("#search").value="";closeDrawers();await load(result.id);
  });
}
function memory(m={}){
  dialog(m.id?"編輯私人記憶":"新增私人記憶",`
   <p>只提供給 ${escapeHTML(current.bot.name)}。每次對話都會帶入，請勿儲存金鑰、密碼或登入資料。</p>
   <label>類別<select name="category">${["偏好","事實","規則","備註"].map(x=>`<option ${m.category===x?"selected":""}>${x}</option>`).join("")}</select></label>
   <label>內容<textarea name="text" maxlength="1000" required rows="5" placeholder="例如：回覆時先提供結論，再列出依據。">${escapeHTML(m.text)}</textarea></label>`,
   "儲存記憶",async data=>{
     await api("bots/"+active+"/memories"+(m.id?"/"+m.id:""),data); await load();notify("已儲存私人記憶");
   },m.id?`<button type="button" class="danger" data-remove="${m.id}">刪除記憶</button><span class="spacer"></span>`:"");
  $("#editor textarea").focus();
}
async function update(data){
  await api("bots/"+active,data);
  if(data.status)archive=data.status==="archived";
  await load();
}
async function action(key){
  const b=current.bot;
  switch(key){
    case "dismiss":modal.close();break;
    case "menu":panel(false);$("#sidebar").classList.add("open");$("#shade").hidden=false;break;
    case "close":closeDrawers();break;
    case "panel":panel($("#details").hidden);break;
    case "new":editBot(true);break;
    case "edit":editBot(false);break;
    case "archive-list":archive=!archive;$("#search").value="";roster();break;
    case "remember":memory();break;
    case "account":account();break;
    case "logout":auth("logout");break;
    case "pin":await update({pinned:!b.pinned});break;
    case "primary":await update({is_primary:true});break;
    case "pause":await update({status:b.status==="active"?"paused":"active"});break;
    case "archive":await update({status:"archived"});break;
    case "copy":{
      const result=await api("bots/"+active+"/copy",{});
      $("#search").value="";await load(result.id);notify("已複製角色設定，未複製對話與記憶。");break;
    }
    case "delete":
      dialog("永久刪除 Bot",`<p>將刪除 ${escapeHTML(b.name)}、${current.turns.length} 筆對話和 ${current.memories.length} 則記憶。既有備份不受影響。此操作無法復原。</p>
        <label>輸入完整名稱以確認<input name="confirm" required autocomplete="off"></label>`,
        "永久刪除",async data=>{await api("bots/"+active+"/delete",data); drafts.delete(active);active=null;text.value="";await load();closeDrawers();});break;
    case "export":{
      const url=URL.createObjectURL(new Blob([JSON.stringify(current.memories,null,2)],{type:"application/json"}));
      const a=document.createElement("a");a.href=url;a.download=b.name+"-memories.json";a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);break;
    }
  }
}
document.addEventListener("click",async e=>{
  const target=e.target.closest("button");
  if(!target||!current)return;
  const d=target.dataset;
  try{
    if(d.bot){closeDrawers();await load(d.bot);}
    if(d.memory)memory(current.memories.find(m=>m.id===d.memory));
    if(d.remove){
      if(!confirm("刪除這則私人記憶？既有對話紀錄會保留。"))return;
      await api("bots/"+active+"/memories/"+d.remove+"/delete",{});modal.close();await load();
    }
    if(d.action)await action(d.action);
    if(d.prompt){text.value=d.prompt;text.focus();resize();}
  }catch(err){notify(err.message);}
});
function resize(){text.style.height="auto";text.style.height=text.scrollHeight+"px";}
text.oninput=resize;
text.onkeydown=e=>{
  if(e.key==="Enter"&&!e.shiftKey&&!e.isComposing&&e.keyCode!==229){
    e.preventDefault();if(!state.running)$("#compose").requestSubmit();
  }
};
$("#compose").onsubmit=async e=>{
  e.preventDefault();
  if(!current)return;
  if(state.running){
    try{await api("turns/"+state.running+"/stop",{});}catch(err){notify(err.message);}
    return;
  }
  if(!state.enabled){account();return;}
  const prompt=text.value.trim();
  if(!prompt){text.focus();return;}
  const owner=active, tid=crypto.randomUUID(), model=$("#model").value;
  streaming=true;state.running=tid;controls();
  try{
    const res=await api("bots/"+owner+"/chat",{turn_id:tid,model,text:prompt},true);
    drafts.delete(owner);
    if(active===owner){
      if(text.value.trim()===prompt){text.value="";resize();}
      current.turns.push({id:tid,prompt,model,status:"running"});conversation();controls();
    }
    let buffer="", answer="";
    const reader=res.body.pipeThrough(new TextDecoderStream()).getReader();
    while(true){
      const chunk=await reader.read();
      if(chunk.done)break;
      buffer+=chunk.value;
      const lines=buffer.split("\n");buffer=lines.pop();
      for(const line of lines){
        const event=JSON.parse(line);
        if(event.delta){
          answer+=event.delta;
          if(active===owner&&current.turns.at(-1)?.id===tid){
            const follow=chat.scrollHeight-chat.scrollTop-chat.clientHeight<100;
            const output=$("#chat .turn:last-child .answer");
            if(output)output.textContent=answer;
            if(follow)chat.scrollTop=chat.scrollHeight;
          }
        }
        if(event.error)notify(event.error);
      }
    }
  }catch(err){notify(err.message);}
  finally{
    streaming=false;
    await load().catch(err=>notify(err.message));
  }
};
async function start(){
  panel(!compact.matches);
  const returning=sessionStorage.getItem("returnBot");
  await load(returning||location.hash.slice(1));
  if(returning===active){text.value=sessionStorage.getItem("draft")||"";resize();}
  sessionStorage.removeItem("draft");sessionStorage.removeItem("returnBot");
  if($('meta[name=welcome]').content==="1"){
    dialog("已連接 ChatGPT","<p>符合資格的請求會使用你的 ChatGPT 方案額度。你可以在 ChatGPT 設定中管理用量。</p>","繼續",()=>auth("welcome"));
  }else if(state.signed_in&&!state.enabled)account();
}
start().catch(err=>notify(err.message));
