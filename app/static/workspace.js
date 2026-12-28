"use strict";
const $ = selector => document.querySelector(selector);
const escapeHTML = value => String(value ?? "").replace(/[&<>"']/g, ch => ({
  "&":"&amp;", "<":"&lt;", ">":"&gt;", '"':"&quot;", "'":"&#39;"
})[ch]);
const paths = {
  cloud:"M6 18a5 5 0 0 1-.3-10 7 7 0 0 1 13.2 2 4 4 0 0 1-.9 8H6Z",
  usage:"M3 20h18M6 16v-4M12 16V4M18 16V8",
  bell:"M5 10a7 7 0 1 1 14 0v4l2 3H3l2-3v-4M10 20a2 2 0 0 0 4 0",
  rooms:"M3 4h14v11H9l-5 4v-4H3zM17 9h4v10h-3v3l-4-3h-3",
  calendar:"M3 5h18v16H3zM7 3v4M17 3v4M3 10h18M8 14h2M14 14h2M8 17h2",
  board:"M3 4h18v16H3zM9 4v16M15 4v16M6 8v4M12 8v7M18 8v2",
  delegate:"M4 5h6v6H4zM14 14h6v6h-6zM7 11v6h4m-2-2 2 2-2 2M13 7h4v4",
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
function saveDraft(id,project,value){
  if(!value){
    drafts.get(id)?.delete(project);
    return;
  }
  if(!drafts.has(id))drafts.set(id,new Map());
  drafts.get(id).set(project,value);
}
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
    if((b.status==="archived")!==archive||![b.name,b.role,b.group_name,b.project].join(" ").toLowerCase().includes(search))continue;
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
  $("#account span").textContent=state.account||"ChatGPT 訂閱設定";
}
$("#search").oninput=roster;
function button(action, symbol, label, extra=""){
  return `<button class="action ${extra}" data-action="${action}">${icon(symbol)}${label}</button>`;
}
let memoryScope="private";
const scopeNames={private:"私人",project:"專案",global:"全域"};
function notes(scope){
  return current[scope==="private"?"memories":scope+"_memories"]||[];
}
function audience(scope,b){
  if(scope==="global")return "此工作台的所有 Bot 共用";
  if(scope==="project")return b.project?"「"+b.project+"」專案的 Bot 共用":"尚未加入專案";
  return "只有 "+b.name+" 使用";
}
function memoryPanel(b){
  const scope=memoryScope, memories=notes(scope), unassigned=scope==="project"&&!b.project;
  const label=scopeNames[scope]+"記憶";
  return `<section id="memories"><div class="line"><h3>記憶</h3><div>
    ${memories.length?`<button class="icon" data-action="export" aria-label="匯出${label}" title="匯出${label}">${icon("download")}</button>`:""}
    ${unassigned?"":`<button class="icon" data-action="remember" aria-label="新增${label}" title="新增${label}">${icon("plus")}</button>`}</div></div>
    <div class="scopes" role="group" aria-label="記憶範圍">${Object.entries(scopeNames).map(([key,name])=>
      `<button data-scope="${key}" aria-pressed="${scope===key}">${name}<span>${notes(key).length}</span></button>`).join("")}</div>
    <p class="audience">${escapeHTML(audience(scope,b))}</p>
    ${unassigned?`<div class="mem-empty">${icon("book")}加入專案後，就能和同專案的 Bot 共用記憶。<button data-action="project">設定專案</button></div>`:
      memories.map(m=>`<div class="memo"><div class="line"><small>${escapeHTML(m.category)} · ${date(m.updated_at)}</small>
      <button data-memory="${m.id}" class="icon" aria-label="編輯${label}">${icon("edit")}</button></div>
      <p>${escapeHTML(m.text)}</p></div>`).join("")||`<div class="mem-empty">${icon("book")}尚無${label}<button data-action="remember">新增${label}</button></div>`}
    </section>`;
}
function details(){
  const b=current.bot, archived=b.status==="archived";
  $("#details").innerHTML=`<div class="line"><h3>Bot 詳情</h3><button class="icon" data-action="panel" aria-label="收合詳情">${icon("x")}</button></div>
  <section class="profile"><button class="edit" data-action="edit">${icon("edit")}編輯</button>${avatar(b)}
  <h2>${escapeHTML(b.name)}</h2><p>${escapeHTML(b.role)}${b.group_name?" · "+escapeHTML(b.group_name):""}</p>
  ${b.project?`<button class="project" data-action="project">${icon("book")}<span>專案 · ${escapeHTML(b.project)}</span></button>`:""}
  <p class="brief">${escapeHTML(b.instructions||"尚未設定工作指示。")}</p></section>
  <section class="bot-model"><label for="bot-model">此 Bot 的模型</label>
  ${state.signed_in?'<select id="bot-model"></select>':`<p>${escapeHTML(b.preferred_model||"沿用工作台預設")}</p>
    <button data-action="account">連接 ChatGPT</button> <button data-action="gemini">連接 Gemini</button>`}</section>
  ${b.status==="active"?'<button class="agent-new" data-task-action="agent-new">新增自主任務</button>':""}
  ${b.status==="active"?`<button class="action" data-lib-action="profile" data-id="${escapeHTML(b.id)}">${icon("book")}Agent 檔案與 Skills</button>`:""}
  ${memoryPanel(b)}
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
  <small>${t.project!==undefined&&t.project!==current.bot.project?escapeHTML(t.project||"未加入專案")+" · ":""}${escapeHTML(t.model)}${t.tokens!=null?" · "+t.tokens+" tokens":""}</small></div>`;
}
function conversation(){
  const b=current.bot;
  const label=b.is_primary?icon("star")+"主助理":({paused:"已暫停",archived:"已封存"})[b.status];
  $("#heading").innerHTML=`<strong>${escapeHTML(b.name)}</strong>${label?`<span class="badge ${b.is_primary?"":"gray"}">${label}</span>`:""}`;
  document.title=b.name+" ｜ Doremi";
  const links=$("#chat-rooms"),discussions=current.discussions||[];
  links.hidden=!discussions.length;
  links.innerHTML='<small>接續討論</small>'+discussions.map(r=>
    `<button data-task-action="rooms" data-id="${escapeHTML(r.id)}">${icon("rooms")}${escapeHTML(r.name)}</button>`).join("");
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
function showUnread(count){
  const el=$("#unread-count");
  el.hidden=!count;el.textContent=count>99?"99+":count||"";
}
async function globalControl(){
  const stopped=state.stopped;
  const message=stopped?
    "解除後不會重送工作，也不會恢復排程或待審申請。使用模型前須再次確認用量。":
    "停止工作台目前的對話、任務和工具，暫停全部排程並作廢待審申請。保留待辦和既有成果。已送出的請求可能產生用量，另行開啟的 Codex 或其他應用須自行停止。";
  if(!confirm((stopped?"解除全域停止？":"確定全域停止？")+"\n\n"+message))return;
  const result=await api("control/"+(stopped?"resume":"stop"),{});
  closeDrawers();
  await load();
  notify(stopped?"已解除停止。請個別恢復所需排程。":`已全域停止，暫停 ${result.paused} 筆排程，作廢 ${result.revoked} 筆待審申請。`);
}
let savingModel=false;
function modelFor(bot){
  const id=bot?.preferred_model||state.current_model;
  return Object.hasOwn(state.models,id)?id:"";
}
function isGemini(id){
  return id?.startsWith("agy:");
}
function modelOptions(selected=state.current_model,first=null,chatgptOnly=false){
  if(chatgptOnly&&isGemini(selected))selected="";
  const prompt=first!==null?`<option value="">${escapeHTML(first)}</option>`:
    selected?"":'<option value="" disabled selected>請重新選擇模型</option>';
  return prompt+[false,true].map(google=>{
    if(google&&chatgptOnly)return "";
    const entries=Object.entries(state.models).filter(([id])=>isGemini(id)===google);
    if(!entries.length)return "";
    return `<optgroup label="${google?"Gemini · Antigravity CLI":"ChatGPT"}">`+entries.map(([id,name])=>
    `<option value="${escapeHTML(id)}" ${id===selected?"selected":""}>${escapeHTML(name)}</option>`).join("")+"</optgroup>";
  }).join("");
}
function teamModelField(){
  return `<label>本次模型<select name="model">${modelOptions("","依各 Bot 設定")}</select></label>
    <small id="team-models"></small>
    ${state.gemini_enabled?"<small>選用 Gemini 會將該步驟交給 Google 官方代理，每次啟動計一次。混用模型時，必要的交付成果會跨服務傳送。</small>":""}`;
}
// Keep the model choices shown at confirmation stable even if the roster refreshes.
function bindTeamModels(fixedIds){
  const form=$("#editor"), select=form.elements.model, hint=$("#team-models");
  const roster=new Map(state.bots.map(b=>[b.id,{name:b.name,model:modelFor(b)}]));
  const models=state.models;
  const ready=id=>isGemini(id)?state.gemini_enabled:state.chatgpt_enabled;
  function selection(validate){
    if(select.value){
      if(validate&&!ready(select.value))throw Error("請先確認所選方案的用量設定。");
      hint.textContent="所有成員本次統一使用此模型，個別設定不變。";
      return {model:select.value};
    }
    const ids=[...fixedIds,...new FormData(form).getAll("member")];
    const bot_models={};
    hint.textContent=ids.map(id=>{
      const b=roster.get(id);
      bot_models[id]=b?.model||"";
      return (b?.name||"未知 Bot")+" · "+(models[b?.model]||"模型不可用");
    }).join("\n");
    if(validate&&Object.values(bot_models).includes(""))throw Error("請調整不可用的 Bot 模型，或為本次統一選擇模型。");
    if(validate&&!Object.values(bot_models).every(ready))throw Error("請先確認各 Bot 所用方案的用量設定。");
    return {model:bot_models[ids[0]],bot_models};
  }
  form.addEventListener("change",()=>selection(false));
  selection(false);
  return ()=>selection(true);
}
function renderModels(){
  $("#model-connect").hidden=state.signed_in;
  $("#gemini-connect").innerHTML=icon("link")+(state.gemini_enabled?"Gemini 已連接 · 管理":"連接 Gemini");
  $("#gemini-connect").disabled=state.stopped||!!state.running;
  $("#workspace-model").hidden=!state.signed_in;
  $("#model").hidden=!state.enabled;
  const chosen=current.bot.preferred_model, effective=modelFor(current.bot);
  const inherit="沿用預設 · "+(state.models[state.current_model]||"請重選預設模型");
  const botOptions=modelOptions(chosen,inherit);
  for(const select of [$("#workspace-model"),$("#model"),$("#bot-model")]){
    if(!select)continue;
    const global=select.id==="workspace-model", id=global?state.current_model:effective;
    select.innerHTML=state.signed_in?(global?modelOptions():botOptions):"";
    if(!global&&state.signed_in&&chosen&&!effective){
      const missing=new Option("已無法使用 · "+chosen,chosen,false,true);
      missing.disabled=true;select.add(missing);
    }
    select.disabled=!state.signed_in||!!state.running||savingModel;
    select.title=id?state.models[id]+" · "+id:"請重新選擇模型";
    select.onchange=chooseModel;
  }
}
async function chooseModel(event){
  const model=event.target.value, global=event.target.id==="workspace-model", bid=active;
  if(savingModel||((global||model)&&!Object.hasOwn(state.models,model)))return;
  savingModel=true;
  for(const el of document.querySelectorAll("#workspace-model,#model,#bot-model"))el.disabled=true;
  try{
    const result=await api(global?"model":"bots/"+bid+"/model",{model});
    if(global)state.current_model=result.current_model;
    else{
      const bot=state.bots.find(b=>b.id===bid);
      if(bot)bot.preferred_model=result.preferred_model;
      if(active===bid)current.bot.preferred_model=result.preferred_model;
    }
  }catch(err){
    notify(err.message);
    await load().catch(e=>notify(e.message));
  }finally{
    savingModel=false;
    controls();
  }
}
function controls(){
  showUnread(state.unread);
  $("#global-stop").innerHTML=state.stopped?icon("play")+"解除停止":icon("stop")+"全域停止";
  $("#stop-banner").hidden=!state.stopped;
  document.body.classList.toggle("stopped",state.stopped);
  const b=current.bot, busy=!!state.running, disabled=b.status!=="active";
  $("#delegate").hidden=!b.is_primary;
  $("#invite").hidden=disabled;
  $("#invite").disabled=busy;
  const google=isGemini(modelFor(b));
  $("#connect").hidden=state.stopped||state.enabled;
  $("#connect").innerHTML=icon("link")+(state.signed_in?"確認用量設定":"連接 ChatGPT");
  renderModels();
  const missing=state.enabled&&!modelFor(b);
  text.disabled=disabled;
  text.placeholder=disabled?"請先重新啟用這個 Bot":"傳訊息給 "+b.name+"…";
  $("#send").disabled=state.stopped||((disabled||missing||savingModel)&&!busy);
  $("#send").innerHTML=icon(busy?"stop":"up");
  $("#send").title=busy?"停止目前工作":"送出訊息";
  $("#send").setAttribute("aria-label",$("#send").title);
  $("#mode").innerHTML=icon("lock")+(google?"Gemini · Antigravity CLI":state.chatgpt_enabled&&modelFor(b)?'Using ChatGPT plan · <a href="https://chatgpt.com/settings/usage" target="_blank" rel="noreferrer">管理用量</a>':"對話與記憶儲存在本機");
  const notice=$("#notice");
  const problem=google?"":missing||!state.enabled?state.gemini_error||state.reason:
    state.enabled&&!state.chatgpt_enabled?"請先到 ChatGPT 訂閱設定確認用量，或選用 Gemini。":"";
  notice.textContent=state.stopped?"工作台已全域停止，請從側欄解除停止。":problem||(missing?"上次選擇的模型已無法使用，請重新選擇。":disabled?"這個 Bot 已停用，可在詳情中重新啟用。":busy&&(!streaming||!current.turns.some(t=>t.id===state.running))?"有一項工作正在執行，可按停止鍵取消。":"");
  notice.hidden=!notice.textContent;
}
async function load(id=active){
  const seq=++version;
  clearTimeout(refresh);
  const next=await api("bots");
  const choice=next.bots.find(b=>b.id===id)||next.bots.find(b=>b.is_primary);
  const detail=await api("bots/"+choice.id);
  if(seq!==version)return;
  if(active!==choice.id||current.bot.project!==detail.bot.project){
    memoryScope="private";
    if(active)saveDraft(active,current.bot.project,text.value);
    text.value=drafts.get(choice.id)?.get(detail.bot.project)||"";
    archive=choice.status==="archived";
    text.style.height="";
  }
  active=choice.id;current=detail;state=next;
  history.replaceState(null,"","#"+(taskUI.route||active));
  roster();details();conversation();controls();
  await taskUI.render(seq);
  if(seq!==version)return;
  if(!streaming&&(state.running||taskUI.route==="routines"))
    refresh=setTimeout(()=>load().catch(e=>notify(e.message)),state.running?1200:5000);
  else if(!streaming&&state.next_due)
    refresh=setTimeout(()=>load().catch(e=>notify(e.message)),Math.max(2500,Math.min(3600000,state.next_due*1000-Date.now()+2200)));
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
    sessionStorage.setItem("returnTask",taskUI.route);
    sessionStorage.setItem("draftProject",current.bot.project);
    sessionStorage.setItem("draft",text.value);
  }
  form.submit();
}
async function usageSettings(){
  closeDrawers();
  const u=await api("usage"), bots=Object.values(u.bots);
  const left=(used,cap)=>cap?"剩 "+Math.max(0,cap-used)+" 次":"未設上限";
  const field=(name,title,value,hint)=>`<label class="limit-field"><span>${escapeHTML(title)}
    <small>${escapeHTML(hint)}</small></span><input type="number" name="${escapeHTML(name)}"
    min="0" max="999999" step="1" required value="${value}"></label>`;
  dialog("用量管理",`
    <div class="limit-today">
      <small>${u.day} · 台灣時間每日 00:00 重算</small>
      <h3>今日已用 ${u.used} 次 · ${left(u.used,u.daily)}</h3>
      <small>已回報 ${u.tokens.toLocaleString()} tokens · ${u.unknown} 次未回報</small>
    </div>
    <p>以下限額以本機請求次數計算，填 0 表示不限。取消、中斷或失敗仍保留已預留的次數。</p>
    ${field("daily","工作台每日上限",u.daily,"含訂閱測試與 Codex 審查")}
    ${field("per_task","每項任務累計上限",u.per_task,"跨日及手動繼續都會累計")}
    <h3 class="limit-bots">各 Bot 每日上限</h3>
    ${bots.map(b=>field(b.id,b.name,b.daily,"已用 "+b.used+" 次 · "+left(b.used,b.daily))).join("")}
    <small>僅統計此工作台啟用計數後的請求。Gemini 每次代理工作計一次，實際用量用 <code>agy usage</code> 查看。ChatGPT 請查看<a href="https://chatgpt.com/settings/usage" target="_blank" rel="noreferrer">官方用量 ↗</a>。</small>`,
    "儲存上限",async data=>{
      await api("usage",{daily:Number(data.daily),per_task:Number(data.per_task),
        bots:Object.fromEntries(bots.map(b=>[b.id,Number(data[b.id])]))});
      await load();
    });
}
function geminiAccount(){
  closeDrawers();
  if(state.stopped)return notify("請先解除全域停止。");
  if(state.gemini_enabled){
    const names=Object.entries(state.models).filter(([id])=>isGemini(id)).map(([,name])=>name);
    dialog("Gemini 訂閱設定",`<p>透過 Google Antigravity CLI 使用個人方案。請在主機執行 <code>agy usage</code> 查看用量。</p>
      <p>可選模型 · ${escapeHTML(names.join("、"))}</p>
      <small>中斷連接會撤銷使用 Gemini 的自動排程授權，保留模型偏好及 CLI 登入。要更新清單或切換帳號，請先中斷再重新連接。</small>`,
      "中斷連接",async()=>{await api("gemini/disconnect",{});await load();});
    return;
  }
  dialog("連接 Gemini",`<p>在執行工作台的電腦或 VM 上<a href="https://antigravity.google/docs/getting-started/" target="_blank" rel="noreferrer">安裝 Google Antigravity CLI ↗</a>。<br>本機登入　<code>agy login</code><br>遠端登入　<code>agy login --no-browser</code></p>
    <p>用 <code>agy usage</code> 查看額度，在 CLI 的 <code>/config</code> 關閉 <b>Use AI Credits</b>。Doremi 無法代查訂閱等級或費用開關。</p>
    <label class="check"><input type="checkbox" required name="personal">我已登入 Google 個人方案（如 AI Pro 或 Ultra），未使用 API Key 或 Google Cloud 專案。</label>
    <label class="check"><input type="checkbox" required name="credits_off">我已關閉 AI Credits 超額使用及自動購買。</label>
    <small>連接時只查登入狀態、用量及可用模型。選用 Gemini 後，Google 代理會收到該次工作內容。一對一對話包含角色、適用的記憶與近期對話。CLI 可能另存歷史，請使用沒有自訂掛鉤或外掛的環境。</small>`,
    "連接並讀取模型",async data=>{
      await api("gemini/connect",{personal:!!data.personal,credits_off:!!data.credits_off});
      await load();
    });
}
function account(){
  const usage='<a href="https://chatgpt.com/settings/usage" target="_blank" rel="noreferrer">查看官方用量 ↗</a>';
  const footer='<a href="/subscription">訂閱驗證頁</a><span class="spacer"></span>';
  if(state.stopped&&state.session){
    dialog("已全域停止","<p>使用模型前請先解除停止。你也可以登出目前帳號。</p>","登出",()=>auth("logout"),footer);
  }else if(!state.session){
    dialog("連接 ChatGPT",`<p>登入後可使用個人方案的內含額度與 Bot 對話。登入不會自動發送訊息。</p>
      <p>每次送出會把目前 Bot 的角色、全域記憶、所屬專案記憶、私人記憶與近期對話傳給 OpenAI。請勿輸入密碼或金鑰。</p>
      <p>${state.reason?escapeHTML(state.reason):"不使用 API Key，也不自動購買 Credits。"}</p>`, "Continue with ChatGPT",()=>auth("login"),footer);
  } else if(!state.chatgpt_signed_in||state.chatgpt_enabled){
    dialog("訂閱設定",`<p>${escapeHTML(state.account)}</p><p>${state.chatgpt_enabled?"本次登入已啟用訂閱對話。":escapeHTML(state.reason||"授權已過期，請登出後重新登入。")}</p>
      <p>${usage}</p><small>登出後會撤銷這次授權。本機角色、對話與記憶將會保留。</small>`,"登出",()=>auth("logout"),footer);
  } else {
    dialog("確認訂閱用量",`<p>${escapeHTML(state.account)}<br>${usage}</p>
      <p>選用 ChatGPT 的 Bot 共用這個帳號的額度。應用無法直接讀取費用開關，若無法確認，請勿啟用。</p>
      <label class="check"><input type="checkbox" required name="credits">已禁止此應用使用 Credits，或已將此應用每週用量上限設在 100% 以下。</label>
      <label class="check"><input type="checkbox" required name="purchase">已確認自動購買 Credits 關閉。</label>
      <small>啟用後仍需手動發送。訊息、全域記憶、所屬專案記憶、此 Bot 的私人記憶與近期對話會傳給 OpenAI。</small>`,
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
  <label>群組（僅供清單分類）<input name="group_name" list="groups" maxlength="40" value="${escapeHTML(b.group_name)}" placeholder="我的 Bot"></label>
  <datalist id="groups">${[...new Set(state.bots.map(x=>x.group_name).filter(Boolean))].map(g=>`<option value="${escapeHTML(g)}"></option>`).join("")}</datalist>
  <label>專案（共用記憶）<input name="project" list="projects" maxlength="60" value="${escapeHTML(b.project)}" placeholder="選擇或輸入專案名稱，留空不加入"></label>
  <datalist id="projects">${(state.projects||[]).map(p=>`<option value="${escapeHTML(p)}"></option>`).join("")}</datalist>
  <small>專案名稱相同的 Bot 共用專案記憶，英文區分大小寫。切換專案會保留舊對話，僅帶入目前專案的對話。</small>`,
  create?"建立 Bot":"儲存",async data=>{
    const result=await api(create?"bots":"bots/"+active,data);
    if(create)taskUI.leave();
    $("#search").value="";closeDrawers();await load(result.id);
  });
}
function memory(scope,m={}){
  const b=current.bot, base="bots/"+b.id+"/memories"+(m.id?"/"+m.id:"");
  const target=key=>key==="project"?{scope:key,project:b.project}:{scope:key};
  const label=scopeNames[scope]+"記憶";
  dialog(m.id?"編輯"+label:"新增記憶",`
   ${m.id?"":`<label>記憶範圍<select name="scope">${Object.entries(scopeNames).map(([key,name])=>
      `<option value="${key}" ${scope===key?"selected":""} ${key==="project"&&!b.project?"disabled":""}>${name}記憶${key==="project"&&!b.project?"（需先設定專案）":""}</option>`).join("")}</select></label>`}
   <p id="audience" aria-live="polite"></p>
   <label>類別<select name="category">${["偏好","事實","規則","備註"].map(x=>`<option ${m.category===x?"selected":""}>${x}</option>`).join("")}</select></label>
   <label>內容<textarea name="text" maxlength="1000" required rows="5" placeholder="例如：回覆時先提供結論，再列出依據。">${escapeHTML(m.text)}</textarea></label>
   <small>每則最多 1,000 字。發送訊息時會一併傳給 OpenAI，請勿儲存機密。</small>`,
   "儲存記憶",async data=>{
     const key=data.scope||scope;
     await api(base,{...data,...target(key)});memoryScope=key;await load();notify("已儲存"+scopeNames[key]+"記憶");
   },m.id?`<button type="button" class="danger" id="remove-memory">刪除記憶</button><span class="spacer"></span>`:"");
  const select=$("#editor [name=scope]");
  function describe(){$("#audience").textContent=audience(select?.value||scope,b)+"。";}
  if(select)select.onchange=describe;
  describe();
  if(m.id)$("#remove-memory").onclick=async()=>{
    if(!confirm("確定刪除這則"+label+"？"+audience(scope,b)+"，既有對話會保留。"))return;
    try{await api(base+"/delete",target(scope));modal.close();await load();}
    catch(err){notify(err.message);}
  };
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
    case "project":editBot(false);$("#editor [name=project]").focus();break;
    case "archive-list":archive=!archive;$("#search").value="";roster();break;
    case "remember":memory(memoryScope);break;
    case "quick-memory":memory("private");break;
    case "control":return globalControl();
    case "usage":return usageSettings();
    case "account":account();break;
    case "gemini":geminiAccount();break;
    case "logout":auth("logout");break;
    case "pin":await update({pinned:!b.pinned});break;
    case "primary":await update({is_primary:true});break;
    case "pause":await update({status:b.status==="active"?"paused":"active"});break;
    case "archive":await update({status:"archived"});break;
    case "copy":{
      const result=await api("bots/"+active+"/copy",{});
      $("#search").value="";await load(result.id);notify("已複製角色設定。副本未加入專案，僅使用全域記憶。");break;
    }
    case "delete":
      dialog("永久刪除 Bot",`<p>將刪除 ${escapeHTML(b.name)}、${current.turns.length} 筆對話和 ${current.memories.length} 則私人記憶，以及此 Bot 的 Agent 檔案、私人 Skills、各專案私人工作檔、工具授權、申請與回報。共用記憶、群組討論、協作任務、活動紀錄、既有備份與已分享、下載或匯出的檔案副本會保留。此操作無法復原。</p>
        <label>輸入完整名稱以確認<input name="confirm" required autocomplete="off"></label>`,
        "永久刪除",async data=>{await api("bots/"+active+"/delete",data); drafts.delete(active);active=null;text.value="";await load();closeDrawers();});break;
    case "export":{
      const url=URL.createObjectURL(new Blob([JSON.stringify(notes(memoryScope),null,2)],{type:"application/json"}));
      const a=document.createElement("a");a.href=url;a.download=(memoryScope==="global"?"global":memoryScope==="project"?b.project+"-project":b.name)+"-memories.json";a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);break;
    }
  }
}
document.addEventListener("click",async e=>{
  const target=e.target.closest("button");
  if(!target||!current)return;
  const d=target.dataset;
  try{
    if(d.bot){taskUI.leave();closeDrawers();await load(d.bot);}
    if(d.noticeAction)await notificationsUI.act(d.noticeAction,d.id);
    if(d.libAction)await libraryUI.act(d.libAction,d.id);
    if(d.toolAction)await actionsUI.act(d.toolAction,d.id);
    if(d.opsAction)await operationsUI.act(d.opsAction,d.id);
    if(d.syncAction)await syncUI.act(d.syncAction,d.id);
    if(d.taskAction)await taskUI.act(d.taskAction,d.id);
    if(d.scope){
      memoryScope=d.scope;
      $("#memories").outerHTML=memoryPanel(current.bot);
      $("#memories [aria-pressed=true]").focus({preventScroll:true});
    }
    if(d.memory)memory(memoryScope,notes(memoryScope).find(m=>m.id===d.memory));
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
    try{
      if(state.running.startsWith("task:")){
        if(confirm("確定取消目前的協作任務？"))await api("tasks/"+state.running.slice(5)+"/cancel",{});
      }else await api("turns/"+state.running+"/stop",{});
    }catch(err){notify(err.message);}
    return;
  }
  if(state.stopped)return notify("請先解除全域停止。");
  if(!state.enabled&&state.gemini_error){geminiAccount();return;}
  if(!state.enabled){account();return;}
  if(savingModel)return notify("正在儲存模型，請稍候。");
  if(!modelFor(current.bot))return notify("請先選擇可用的模型。");
  if(!isGemini(modelFor(current.bot))&&!state.chatgpt_enabled){account();return;}
  const prompt=text.value.trim();
  if(!prompt){text.focus();return;}
  const owner=active, project=current.bot.project, tid=crypto.randomUUID(), model=modelFor(current.bot);
  streaming=true;state.running=tid;controls();
  try{
    const res=await api("bots/"+owner+"/chat",{turn_id:tid,model,text:prompt,project},true);
    if(drafts.get(owner)?.get(project)?.trim()===prompt)saveDraft(owner,project,"");
    if(active===owner&&current.bot.project===project){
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
          if(active===owner&&current.bot.project===project&&current.turns.at(-1)?.id===tid){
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
  const project=sessionStorage.getItem("draftProject");
  if(returning&&project!==null)saveDraft(returning,project,sessionStorage.getItem("draft"));
  taskUI.restore(sessionStorage.getItem("returnTask")||location.hash.slice(1));
  sessionStorage.removeItem("returnTask");
  await load(returning||location.hash.slice(1));
  if(returning===active)resize();
  sessionStorage.removeItem("draft");sessionStorage.removeItem("draftProject");sessionStorage.removeItem("returnBot");
  if($('meta[name=welcome]').content==="1"){
    dialog("已連接 ChatGPT","<p>符合資格的請求會使用你的 ChatGPT 方案額度。你可以在 ChatGPT 設定中管理用量。</p>","繼續",()=>auth("welcome"));
  }else if(!state.stopped&&state.chatgpt_signed_in&&!state.chatgpt_enabled)account();
}
start().then(syncUI.watch).catch(err=>notify(err.message));
async function refreshNotices(){
  if(!state||document.hidden||streaming||state.running||modal.open)return;
  const seq=version;
  const next=await api("bots");
  if(seq!==version||streaming||modal.open)return;
  if(next.stopped!==state.stopped||next.running||taskUI.route==="notifications"||
      next.bots.find(b=>b.id===active)?.project!==current.bot.project||
      (!savingModel&&(next.current_model!==state.current_model||next.enabled!==state.enabled||
        next.gemini_enabled!==state.gemini_enabled||next.chatgpt_enabled!==state.chatgpt_enabled||
        next.chatgpt_signed_in!==state.chatgpt_signed_in||
        next.bots.some(b=>b.preferred_model!==state.bots.find(old=>old.id===b.id)?.preferred_model))))return load();
  showUnread(next.unread);
}
setInterval(()=>refreshNotices().catch(()=>{}),30000);
document.addEventListener("visibilitychange",()=>refreshNotices().catch(()=>{}));
