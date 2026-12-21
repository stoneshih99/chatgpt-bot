"use strict";
const operationsUI=(()=>{
  const esc=value=>escapeHTML(value);
  const button=(key,label,id="",style="")=>`<button type="button" data-ops-action="${key}" data-id="${esc(id)}" class="${style}">${label}</button>`;
  const when=timestamp=>new Date(timestamp*1000).toLocaleString("zh-TW",{hour12:false});
  const cadence={once:"單次",daily:"每 24 小時",weekly:"每 7 天"};
  const status={queued:"待辦",running:"執行中",completed:"已完成",blocked:"已阻塞",interrupted:"已中斷",cancelled:"已取消",failed:"失敗"};
  const names=team=>team.map(b=>esc(b.name)).join("、");
  const choices=team=>`<fieldset class="members"><legend>參與成員 · 選 1 至 3 位</legend>${team.map((b,i)=>
    `<label class="check"><input type="checkbox" name="member" value="${esc(b.id)}" ${i<3?"checked":""}>
    <b>${esc(b.name)}</b><small>${esc(b.role)}</small></label>`).join("")}</fieldset>`;
  let room, routines=[];
  function selected(){
    const members=new FormData($("#editor")).getAll("member");
    if(!members.length||members.length>3)throw Error("請選 1 至 3 位成員。");
    return members;
  }
  function newRoom(){
    const lead=state.bots.find(b=>b.is_primary);
    const team=state.bots.filter(b=>!b.is_primary&&b.project===lead.project&&b.status==="active");
    if(!team.length)throw Error("請先啟用至少一位與主助理同專案的協作 Bot。");
    dialog("新增群組",`<label>群組名稱<input name="name" maxlength="80" required placeholder="例如：版本規劃"></label>
      <p>${esc(lead.name)} 主持 · ${esc(lead.project||"未加入專案")}</p>${choices(team)}
      <small>每輪可指定發言成員，由主助理彙整。建立群組不會使用模型。</small>`,"建立群組",async data=>{
        const result=await api("rooms",{name:data.name,primary:lead.id,project:lead.project,members:selected()});
        await taskUI.act("rooms",result.id);
      });
  }
  function message(){
    if(!state.enabled)return account();
    const item=room,id=crypto.randomUUID();
    dialog("發送群組訊息",`<label>訊息<textarea name="text" maxlength="4000" rows="4" required></textarea></label>
      ${choices(item.team.slice(1))}${teamModelField()}
      <p class="call-limit">本輪最多執行 <b>${item.team.length} 步</b>。每位勾選成員依序發言，再由 ${esc(item.team[0].name)} 彙整。</p>
      <small>將使用所選方案額度。訊息、角色設定、全域與專案記憶和本群組最近 6 輪完成的討論（最多 12,000 字）會傳給所選服務（OpenAI 或 Google）。</small>`,
      "確認送出",async data=>{
        await api("rooms/"+item.id+"/messages",{id,text:data.text,members:selected(),...selection()});
        await load();
      });
    const selection=bindTeamModels([item.team[0].id]);
  }
  function roomList(items){
    return `<div class="ops-head"><p>邀請同專案的 Bot 依序討論，主助理負責彙整。</p>${button("new",icon("plus")+"新增群組","","solid")}</div>`+
      (items.length?items.map(r=>`<button class="ops-row room-link" data-task-action="rooms" data-id="${r.id}">
        <span>${icon("rooms")}</span><div><h2>${esc(r.name)}</h2><small>${esc(r.project||"未加入專案")} · ${names(r.team)}</small></div></button>`).join(""):
      `<div class="board-guide"><div class="guide-icon">${icon("rooms")}</div><h2>建立第一個討論群組</h2><p>群組只沿用自己的討論，不讀取 Bot 的私人記憶或一對一對話。</p></div>`);
  }
  function transcript(r){
    return `<div class="ops-head"><div><h2>${esc(r.name)}</h2><small>${esc(r.project||"未加入專案")} · ${names(r.team)}</small></div></div>
      ${r.rounds.map(t=>`<article class="round">
        <div class="speech mine"><small>你 · ${date(t.created_at)}</small><p>${esc(t.goal)}</p></div>
        ${t.replies.map(s=>`<div class="speech"><b>${esc(s.name)}${s.kind==="summary"?" · 彙整":""}</b>${s.model?` <small>${esc(s.model)}</small>`:""}
          <p>${esc(s.result||status[s.status])}</p></div>`).join("")}
        <div class="ops-footer"><button data-task-action="view" data-id="${t.id}">${status[t.status]} · 查看任務</button>
        ${t.status==="running"?`<button data-task-action="cancel" class="danger" data-id="${t.id}">取消本輪</button>`:""}
        ${t.error?`<small>${esc(t.error)}</small>`:""}</div></article>`).join("")||'<p class="muted">還沒有訊息。每次由你發起一輪討論。</p>'}
      <div class="room-send"><button class="solid" data-ops-action="message" ${state.running||state.stopped?"disabled":""}>
      ${state.stopped?"已全域停止":state.running?"工作執行中":state.enabled?"發送群組訊息":"連接 ChatGPT"}</button></div>`;
  }
  function scheduleOptions(){
    const start=new Date(Date.now()+3600000);
    const local=new Date(start-start.getTimezoneOffset()*60000).toISOString().slice(0,16);
    return `<label>首次執行時間（本機）<input type="datetime-local" required name="due" value="${local}"></label>
      <label>頻率<select name="repeat">${Object.entries(cadence).map(([k,v])=>`<option value="${k}">${v}</option>`).join("")}</select></label>
      <small>到點建立待辦。服務關閉期間錯過的時段只合併為一筆，不自動補送。</small>
      ${state.enabled?`<label class="check"><input type="checkbox" name="automatic">本次登入期間自動執行並使用方案額度</label>${teamModelField()}`:"<small>連接 ChatGPT 或 Gemini 並確認用量後才能建立自動執行排程。</small>"}`;
  }
  function modelSummary(team,config){
    return Object.keys(config.bot_models||{}).length?team.map(b=>b.name+" · "+config.bot_models[b.id]).join("、"):config.model;
  }
  function confirmAuto(draft,repeat,summary){
    return confirm(`模型 · ${summary}\n${cadence[repeat]}，每次最多 ${draft.members.length+2} 步。任務、所選資源、角色、全域及專案記憶將傳給所選服務（OpenAI 或 Google），成果可能跨服務傳送。確認授權本次登入期間在背景使用所選方案額度？`);
  }
  async function saveSchedule(draft,data,selection){
    const due=Math.floor(new Date(data.due).getTime()/1000);
    if(!Number.isFinite(due)||due<=Date.now()/1000)throw Error("請選擇未來的時間。");
    const config=data.automatic?selection():{model:""};
    const team=state.bots.filter(b=>b.id===draft.primary||draft.members.includes(b.id));
    if(data.automatic&&!confirmAuto(draft,data.repeat,modelSummary(team,config)))throw Error("未授權，尚未建立排程。");
    await api("routines",{draft,due,repeat:data.repeat,automatic:!!data.automatic,...config});
    await taskUI.act("routines");
  }
  function scheduleList(items){
    return `<div class="ops-head"><p>按瀏覽器的本機時間顯示。關閉網頁後，服務仍須持續執行。</p>
      <button class="solid" data-task-action="schedule" ${state.stopped?"disabled":""}>${icon("plus")}新增排程</button></div>`+
      (items.map(r=>`<article class="ops-row">
      <div><small>${cadence[r.repeat]} · ${!r.due?"已結束":r.enabled?"下次 "+when(r.due):"已暫停"}</small>
      <h2>${esc(r.draft.goal)}</h2><p>${esc(r.draft.project||"未加入專案")} · ${names(r.team)}</p>
      ${r.due&&r.enabled?`<p class="ops-mode">${r.automatic?"本次登入已授權自動執行 · "+esc(modelSummary(r.team,r)):"到點只建立待辦"}</p>`:""}
      ${r.runs.length?`<details data-schedule="${r.id}"><summary>最近執行 · ${esc(r.runs[0].note)}</summary>
      ${r.runs.map(x=>`<div>${when(x.due)} · ${esc(x.note)}
        ${x.task_id?`<button data-task-action="view" data-id="${x.task_id}">查看任務 · ${status[x.status]}</button>`:""}</div>`).join("")}</details>`:""}</div>
      <div class="ops-controls">${r.due?button(r.enabled?"pause":"resume",r.enabled?"暫停":"恢復待辦",r.id):""}
      ${r.due&&r.model&&state.enabled&&!r.automatic?button("grant","授權自動執行",r.id):""}</div></article>`).join("")||
      `<div class="board-guide"><div class="guide-icon">${icon("calendar")}</div><h2>尚無排程</h2><p>可以安排單次、每天或每週的協作任務。預設只新增待辦。</p></div>`);
  }
  async function render(container,seq,route,changed){
    const data=await api(route);
    if(seq!==version)return;
    const opened=[...container.querySelectorAll("details[open]")].map(el=>el.dataset.schedule);
    const bottom=container.scrollHeight-container.scrollTop-container.clientHeight<60;
    const top=container.scrollTop;
    let body;
    if(route==="routines"){routines=data.routines;body=scheduleList(routines);}
    else if(route==="rooms")body=roomList(data.rooms);
    else{room=data;body=transcript(room);}
    container.innerHTML=`<div class="ops">${body}</div>`;
    for(const el of container.querySelectorAll("details"))el.open=opened.includes(el.dataset.schedule);
    container.scrollTop=route.startsWith("rooms/")&&(bottom||changed)?container.scrollHeight:changed?0:top;
  }
  async function act(key,id){
    if(key==="new")return newRoom();
    if(key==="message")return message();
    const item=routines.find(r=>r.id===id);
    if(!item)return;
    if(key==="grant"&&!confirmAuto(item.draft,item.repeat,modelSummary(item.team,item)))return;
    await api("routines/"+id,{enabled:key!=="pause",automatic:key==="grant"});
    await load();
  }
  return {render,act,scheduleOptions,saveSchedule};
})();
