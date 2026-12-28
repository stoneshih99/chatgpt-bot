"use strict";
const operationsUI=(()=>{
  const esc=value=>escapeHTML(value);
  const button=(key,label,id="",style="")=>`<button type="button" data-ops-action="${key}" data-id="${esc(id)}" class="${style}">${label}</button>`;
  const when=timestamp=>new Date(timestamp*1000).toLocaleString("zh-TW",{hour12:false});
  const cadence={once:"單次",daily:"每 24 小時",weekly:"每 7 天"};
  const status={queued:"待辦",running:"執行中",completed:"已完成",blocked:"已阻塞",interrupted:"已中斷",cancelled:"已取消",failed:"失敗"};
  const names=team=>team.map(b=>esc(b.name)).join("、");
  const choices=(team,checked=team.slice(0,3).map(b=>b.id))=>`<fieldset class="members"><legend>參與成員 · 選 1 至 3 位</legend>${team.map(b=>
    `<label class="check"><input type="checkbox" name="member" value="${esc(b.id)}" ${checked.includes(b.id)?"checked":""}>
    <b>${esc(b.name)}</b><small>${esc(b.role)}</small></label>`).join("")}</fieldset>`;
  let room, routines=[];
  function preview(turns){
    return turns.flatMap(t=>t.messages).map(m=>`<p><b>${esc(m.name)}</b>　${esc(m.text)}</p>`).join("");
  }
  function membership(mode){
    const editing=mode==="members", inviting=mode==="invite", item=editing?room:null;
    const host=editing?item.team[0]:inviting?current.bot:state.bots.find(b=>b.is_primary);
    const project=editing?item.project:host.project;
    const team=state.bots.filter(b=>b.id!==host.id&&b.project===project&&b.status==="active");
    if(!team.length)throw Error("請先新增或啟用至少一位同專案的 Bot。");
    const source=inviting?current.turns.filter(t=>t.project===project&&t.status==="completed").slice(-6).map(t=>({
      id:t.id,messages:[{name:"使用者",text:t.prompt},{name:host.name,text:t.reply}]
    })):item?.history||[];
    const checked=editing?item.team.slice(1).map(b=>b.id):inviting?[]:undefined;
    const title=editing?"管理成員":inviting?"邀請 Bot 加入討論":"新增群組";
    const initial=inviting?(host.name+" 的討論").slice(0,80):"";
    dialog(title,`${editing?"":`<label>群組名稱<input name="name" maxlength="80" required value="${esc(initial)}" placeholder="例如：版本規劃"></label>`}
      <p>${esc(host.name)} 主持 · ${esc(project||"未加入專案")}</p>${choices(team,checked)}
      ${source.length?`<label>分享給全體成員的${inviting?"私聊":"舊紀錄"}<select name="share"><option value="0">不分享</option>
        ${source.map((_,i)=>`<option value="${i+1}">最近 ${i+1} 筆已完成的${inviting?"對話":"紀錄"}</option>`).join("")}</select></label>
        <div id="share-preview" class="shared-preview" hidden></div>`:""}
      ${editing?"<p>儲存後，所有成員只沿用這次選取的舊紀錄和往後的討論。舊討論仍可查閱，但無法續跑或再轉任務。</p>":""}
      <small>${inviting?"原私聊和草稿保留。分享的內容會另存於討論，最多 12,000 字。":""}不帶入私人記憶，儲存不消耗模型額度。</small>`,
      editing?"儲存成員":inviting?"開始討論":"建立群組",async data=>{
        const members=new FormData($("#editor")).getAll("member");
        if(!members.length||members.length>3)throw Error("請選 1 至 3 位成員。");
        const share_ids=data.share>0?source.slice(-Number(data.share)).map(t=>t.id):[];
        if(editing){
          await api("rooms/"+item.id+"/members",{members,revision:item.revision,share_ids});
          return load();
        }
        const result=await api("rooms",{name:data.name,primary:host.id,project,members,share_ids,
          source_bot_id:inviting?host.id:""});
        await taskUI.act("rooms",result.id);
      });
    const select=$("#editor [name=share]");
    if(select)select.onchange=()=>{
      const view=$("#share-preview");
      view.hidden=select.value==="0";
      if(view.hidden){view.replaceChildren();return;}
      // Keep the preview identical to the server's newest-first character budget.
      let left=12000;
      const messages=[];
      for(const m of source.slice(-Number(select.value)).flatMap(t=>t.messages).reverse()){
        if(!left)break;
        const chars=Array.from(m.text).slice(0,left);
        messages.unshift({...m,text:chars.join("")});
        left-=chars.length;
      }
      view.innerHTML=preview([{messages}]);
    };
  }
  function addressed(text,team){
    const sorted=[...team].sort((a,b)=>b.name.length-a.name.length);
    const ids=new Set();
    let offset=0;
    for(const match of text.matchAll(/(?<![a-zA-Z0-9._%+-])@/g)){
      if(match.index<offset)continue;
      const tail=text.slice(match.index+1);
      const bot=sorted.find(b=>tail.startsWith(b.name)&&!/^[\p{L}\p{N}_]/u.test(tail.slice(b.name.length)));
      if(!bot)return null;
      ids.add(bot.id);
      offset=match.index+1+bot.name.length;
    }
    return [...ids];
  }
  function message(){
    if(!state.enabled)return account();
    const item=room,id=crypto.randomUUID(),[host,...others]=item.team;
    dialog("發送群組訊息",`<label>訊息<textarea name="text" maxlength="4000" rows="3" required placeholder="輸入 @名稱 點名，或在下方勾選成員"></textarea></label>
      <div class="mentions">${item.team.map((b,i)=>`<button type="button" data-mention="${i}">@${esc(b.name)}</button>`).join("")}</div>
      <small>點名優先，依出現順序發言。${esc(host.name)} 最後彙整，單獨點名主持人只回覆一次。</small>
      ${choices(others)}
      <div class="discussion-budget">
        <label>討論方式<select name="rounds"><option value="1">單輪發言</option>
          ${[2,3,4,5].map(n=>`<option value="${n}">自主討論 · ${n} 輪</option>`).join("")}</select></label>
        <label>總請求上限<input name="request_limit" type="number" min="1" max="16" required></label>
      </div>
      <p class="call-limit" id="discussion-cost" aria-live="polite"></p>
      ${teamModelField()}
      ${item.history.length?`<details class="shared-preview"><summary>將帶入的紀錄 · ${item.history.length} 筆</summary>${preview(item.history)}</details>`:""}
      <small>使用所選方案額度。角色、全域與專案記憶、已分享紀錄及本次發言會傳給所選服務（OpenAI 或 Google）。達限即停，不自動重試。</small>`,
      "確認送出",async data=>{
        update();
        if(error)throw Error(error);
        const members=new FormData(form).getAll("member");
        await api("rooms/"+item.id+"/messages",{id,text:data.text,members,revision:item.revision,
          history_ids:item.history.map(t=>t.id),
          rounds:Number(data.rounds),request_limit:Number(data.request_limit),...selection()});
        await load();
      });
    const form=$("#editor"), input=form.elements.text, cap=form.elements.request_limit;
    const boxes=[...form.querySelectorAll("[name=member]")], field=form.querySelector(".members");
    const selection=bindTeamModels([host.id]);
    let manual=false,error="",saved=null;
    function update(){
      form.querySelector(".error").hidden=true;
      const ids=addressed(input.value,item.team);
      const tagged=ids===null||ids.length>0;
      if(tagged&&!saved)saved=boxes.map(b=>b.checked);
      if(saved){
        boxes.forEach((b,i)=>b.checked=tagged?!!ids?.includes(b.value):saved[i]);
        if(!tagged)saved=null;
        form.elements.model.dispatchEvent(new Event("change",{bubbles:true}));
      }
      field.hidden=tagged;
      const speakers=tagged?(ids||[]).filter(id=>id!==host.id):boxes.filter(b=>b.checked).map(b=>b.value);
      const n=speakers.length, rounds=Number(form.elements.rounds.value);
      if(!manual)cap.value=n*rounds+1;
      const count=n?Math.min(rounds,Math.floor((cap.valueAsNumber-1)/n)):0;
      error=!ids?"請輸入完整 @名稱，後面接空格或標點。":!tagged&&!n?"請選擇發言成員。":
        !cap.validity.valid?"請填寫 1 至 16 的整數。":n&&count<1?"請求上限不足以完成一輪和主持人彙整。":"";
      const order=speakers.map(id=>others.find(b=>b.id===id).name).join(" → ");
      $("#discussion-cost").textContent=error||(n?`${order} · ${count} 輪 ＋ 彙整 1 次，共 ${count*n+1} 次請求。`+
        (count<rounds?"依上限縮減輪數。":""):`只由 ${host.name} 回覆，共 1 次請求。`);
    }
    for(const button of form.querySelectorAll("[data-mention]"))button.onclick=()=>{
      const name=item.team[Number(button.dataset.mention)].name;
      const before=input.value.slice(0,input.selectionStart);
      const partial=before.match(/(?<![a-zA-Z0-9._%+-])@[^@\s]*$/)?.[0]||"";
      const start=input.selectionStart-(item.team.some(b=>"@"+b.name===partial)?0:partial.length);
      const prefix=start&&!/\s/.test(before[start-1])?" ":"";
      input.setRangeText(prefix+"@"+name+" ",start,input.selectionEnd,"end");
      input.focus();
      update();
    };
    form.addEventListener("input",e=>{
      if(e.target===cap)manual=true;
      update();
    });
    update();
  }
  function roomList(items){
    return `<div class="ops-head"><p>邀請同專案的 Bot 依序討論，由主持人彙整。</p>${button("new",icon("plus")+"新增群組","","solid")}</div>`+
      (items.length?items.map(r=>`<button class="ops-row room-link" data-task-action="rooms" data-id="${r.id}">
        <span>${icon("rooms")}</span><div><h2>${esc(r.name)}</h2><small>${esc(r.project||"未加入專案")} · ${names(r.team)}</small></div></button>`).join(""):
      `<div class="board-guide"><div class="guide-icon">${icon("rooms")}</div><h2>建立第一個討論群組</h2><p>也可以從任一對話按「邀請 Bot」，挑選要分享的紀錄。</p></div>`);
  }
  function transcript(r){
    const original=r.source_bot_id&&state.bots.some(b=>b.id===r.source_bot_id);
    const past=r.rounds.filter(t=>t.revision!==r.revision);
    const currentRounds=r.rounds.filter(t=>t.revision===r.revision);
    function renderRound(t){
      const count=t.team.length-1;
      return `<article class="round">
        <div class="speech mine"><small>你 · ${date(t.created_at)}</small><p>${esc(t.goal)}</p></div>
        ${t.replies.map((s,i)=>s.status==="queued"?"":`<div class="speech"><b>${esc(s.name)}${s.kind==="summary"?" · 彙整":" · 第 "+(Math.floor(i/count)+1)+" 輪"}</b>
          ${s.model?`<small>${esc(s.model)}</small>`:""}<p>${esc(s.result||status[s.status])}</p></div>`).join("")}
        <div class="ops-footer"><button data-task-action="view" data-id="${esc(t.id)}">${status[t.status]} · 查看任務</button>
        <small>請求 ${t.requests}${t.request_limit?" / "+t.request_limit:""} 次</small>
        ${t.status==="completed"&&t.revision===r.revision?button("convert","轉為自主任務",t.id,"solid"):""}
        ${t.status==="running"?`<button data-task-action="cancel" class="danger" data-id="${esc(t.id)}">取消本輪</button>`:""}
        ${t.executions.map((job,i)=>`<button data-task-action="view" data-id="${esc(job.id)}">自主任務 ${i+1} · ${status[job.status]}</button>`).join("")}
        ${t.error?`<small>${esc(t.error)}</small>`:""}</div></article>`;
    }
    return `<div class="ops-head"><div><h2>${esc(r.name)}</h2><small>${esc(r.project||"未加入專案")} · ${esc(r.team[0].name)} 主持 · ${names(r.team.slice(1))}</small></div>
      ${original?`<button data-task-action="chat" data-id="${esc(r.source_bot_id)}">${icon("back")}回到原對話</button>`:""}</div>
      ${past.length?`<details class="past-rounds" data-schedule="${esc(r.id)}"><summary>先前的討論 · ${past.length} 筆（僅沿用下方分享的內容）</summary>${past.map(renderRound).join("")}</details>`:""}
      ${r.shared.length?`<details class="shared-preview" data-schedule="shared-${esc(r.id)}"><summary>成員加入時分享的紀錄 · ${r.shared.length} 筆</summary>${preview(r.shared)}</details>`:""}
      ${currentRounds.map(renderRound).join("")||`<div class="board-guide"><div class="guide-icon">${icon("rooms")}</div>
      <h2>開始討論</h2><p>用 @ 點名或勾選發言成員，選擇單輪發言或自主討論。主持人彙整後，可將結論轉為自主任務。</p></div>`}
      <div class="room-send"><button data-ops-action="members" ${currentRounds.some(t=>t.status==="running")?"disabled":""}>${icon("plus")}管理成員</button>
      <button class="solid" data-ops-action="message" ${state.running||state.stopped?"disabled":""}>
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
    if(["new","invite","members"].includes(key))return membership(key);
    if(key==="convert"){
      const source=room.rounds.find(t=>t.id===id);
      if(!source||source.revision!==room.revision||source.status!=="completed")throw Error("請重新核對討論。");
      return agentUI.compose(tid=>taskUI.act("view",tid),{
        id,goal:"依照主持人彙整執行已達成共識的工作，交付成果並標明待確認事項。",project:room.project,team:source.team,
        summary:Array.from(source.replies.at(-1).result).slice(0,12000).join("")
      });
    }
    if(key==="message")return message();
    const item=routines.find(r=>r.id===id);
    if(!item)return;
    if(key==="grant"&&!confirmAuto(item.draft,item.repeat,modelSummary(item.team,item)))return;
    await api("routines/"+id,{enabled:key!=="pause",automatic:key==="grant"});
    await load();
  }
  return {render,act,scheduleOptions,saveSchedule};
})();
