"use strict";
const taskUI=(()=>{
  let route="", task, previousRoute="", projectFilter=null, returnPage="tasks";
  const labels={queued:"待辦",running:"執行中",blocked:"已阻塞",failed:"失敗",interrupted:"已中斷",
    completed:"已完成",cancelled:"已取消",BLOCKED_LOCAL_LIMIT:"本機上限",BLOCKED_AUTH:"授權失效",BLOCKED_QUOTA:"額度受限",BLOCKED_ENVIRONMENT:"連線異常"};
  const kind={agent:"自主執行",agent_plan:"執行計畫",agent_turn:"模型",tool:"工具",reply:"群組發言",plan:"調度",work:"委派",summary:"彙整",chat:"對話",task:"任務"};
  const priority={high:"高優先",normal:"一般",low:"低優先"};
  const lanes=[["queued","待辦"],["running","執行中"],["attention","需處理"],["completed","已結束"]];
  const esc=value=>escapeHTML(value);
  const lead=()=>state.bots.find(b=>b.is_primary);
  const project=name=>name||"未加入專案";
  const badge=status=>`<span class="task-state ${status}">${esc(labels[status]||status)}</span>`;
  const action=(key,name,style="",id="")=>`<button class="${style}" data-task-action="${key}" data-id="${esc(id)}">${name}</button>`;
  function restore(hash){
    route=/^((tasks|rooms)(\/[a-f0-9-]{36})?|activity|tools|library(\/grok)?|routines|sync|notifications)$/.test(hash)?hash:"";
  }
  function leave(){
    route="";previousRoute="";task=null;
  }
  async function open(next,id=active){
    closeDrawers();
    if(!next)leave();
    else route=next;
    await load(id);
  }
  async function compose(initial="",scheduled=false){
    const primary=lead(), id=crypto.randomUUID();
    const candidates=state.bots.filter(b=>!b.is_primary&&b.status==="active"&&b.project===primary.project);
    if(!candidates.length){
      dialog("尚無可委派的 Bot",`<p>請先新增或啟用一位與 ${esc(primary.name)} 同專案的 Bot。未加入專案的主助理可以委派給其他未加入專案的 Bot。</p>`,"查看主助理",()=>open("",primary.id));
      return;
    }
    const options=await libraryUI.options(primary.project,"",scheduled);
    dialog(scheduled?"新增排程":"新增協作任務",`
      <div class="lead-row">${avatar(primary)}<div><b>${esc(primary.name)} 調度</b><small>${esc(project(primary.project))}</small></div></div>
      <label>任務目標<textarea name="goal" rows="3" required maxlength="4000" placeholder="例如：整理改版需求，提出實作方案並檢查風險。">${esc(initial)}</textarea></label>
      <label>驗收條件（選填）<textarea name="criteria" rows="2" maxlength="1200" placeholder="例如：列出三項風險和對應的驗證步驟。"></textarea></label>
      <fieldset class="members"><legend>可委派的 Bot · 選 1 至 3 位</legend>
      ${candidates.map((b,i)=>`<label class="check"><input type="checkbox" name="member" value="${esc(b.id)}" ${i<3?"checked":""}>
        <b>${esc(b.name)}</b><small>${esc(b.role)}</small></label>`).join("")}</fieldset>
      <label>優先順序<select name="priority"><option value="normal">一般</option><option value="high">高優先</option><option value="low">低優先</option></select></label>
      <label class="check"><input type="checkbox" name="parallel">允許獨立步驟平行執行（最多 2 位）</label>
      ${options}
      ${scheduled?operationsUI.scheduleOptions():"<small>主助理會從勾選名單中分派工作。加入待辦不會送出模型請求。</small>"}`,
      scheduled?"建立排程":"加入待辦",async data=>{
        const members=new FormData($("#editor")).getAll("member");
        if(!members.length||members.length>3)throw new Error("請勾選 1 至 3 位協作 Bot。");
        const draft={id,primary:primary.id,project:primary.project,members,parallel:!!data.parallel,
          goal:data.goal,criteria:data.criteria,priority:data.priority,skill_id:data.skill_id||"",
          file_ids:new FormData($("#editor")).getAll("file_ids")};
        if(scheduled)return operationsUI.saveSchedule(draft,data,selection);
        const result=await api("tasks",draft);
        projectFilter=null;returnPage="tasks";
        await open("tasks/"+result.id);
      });
    const selection=scheduled&&state.enabled?bindTeamModels([primary.id]):null;
  }
  function resources(item){
    const r=item.resources, attached=[r.skill,...(r.files||[])].filter(Boolean);
    const target=r.deliverable;
    const output=target?.name?`<p>指定交付 · ${esc(target.name)}${target.contains?" · 必須包含「"+esc(target.contains)+"」":""}</p>`:"";
    const mode=target?"自主執行 · 獨立工作目錄":item.room_id?"群組討論 · 依序發言，沿用本群組最近的討論":item.parallel?"獨立步驟可平行執行，最多 2 位":"依序執行";
    const origin=r.discussion?`<details class="shared-preview"><summary>討論彙整 · 隨任務送出</summary><p>${esc(r.discussion.summary)}</p></details>`:"";
    return `<p class="muted">${mode}</p>`+origin+output+(attached.length?`<p>隨任務送出 · ${attached.map(f=>esc(f.name)+" v"+f.version+(f.private_copy?"（私人副本）":"")).join("、")}</p>`:"");
  }
  function start(){
    const item=task;
    if(state.stopped)return notify("請先解除全域停止。");
    if(!state.enabled){account();return;}
    const single=!item.room_id&&item.team.length===1;
    if(single&&!state.chatgpt_enabled){account();return;}
    const pending=item.steps.filter(s=>s.status!=="completed"), remaining=new Set(pending.map(s=>s.bot_id));
    const participants=pending[0]?.kind==="plan"?item.team:item.team.filter(b=>remaining.has(b.id));
    const remainingCalls=(item.resources.request_limit||Infinity)-item.requests;
    const max=Math.min(remainingCalls,pending[0]?.kind==="plan"?item.team.length+1:pending.length);
    if(max<=0)throw Error("本次討論已達請求上限。");
    const selected=modelFor(state.bots.find(b=>b.id===item.team[0].id));
    dialog(single?"確認自主執行":item.attempt?"繼續協作":"開始調度",`
      <p class="task-goal">${esc(item.goal)}</p>${resources(item)}
      ${single?`<label>${esc(item.team[0].name)} · ChatGPT 模型<select name="model" required>${modelOptions(selected,null,true)}</select></label>`:teamModelField()}
      ${agentUI.fields(item,participants)}
      <p class="call-limit">這次最多使用 <b id="max-calls">${max} 次</b>本機請求，依所選方案扣抵。</p>
      ${item.attempt?"<p>保留已完成的成果。未完成的步驟會從頭執行，請重新核對工具權限。</p>":""}
      <small>目標、驗收條件、附件、角色設定、全域及專案記憶會傳給所選服務。${item.room_id?"會沿用送出時已分享的對話與已完成的發言。":single?"僅在勾選後傳送私人記憶，不帶入私聊。":"只將指定的前置成果交給後續成員，不讀取私人記憶或對話。"}請勿填入機密。</small>`,
      "確認執行",async data=>{
        const models=single?{model:data.model}:selection();
        const agent=permission(models);
        await api("tasks/"+item.id+"/start",{attempt:item.attempt,...models,agent});
        await load();
      });
    const selection=single?null:bindTeamModels(participants.map(b=>b.id));
    const permission=agentUI.bind(item,max);
  }
  function card(t){
    const lane=t.status==="running";
    return `<button class="task-card" data-task-action="view" data-id="${t.id}">
      <span class="task-meta"><span class="task-priority ${t.priority}">${priority[t.priority]}</span>${badge(t.status)}</span>
      <strong>${esc(t.goal)}</strong><small>${esc(project(t.project))}${t.room_id?" · 群組討論":t.team.length===1?" · 自主任務":""}</small>
      <span class="team-row">${t.team.map(b=>avatar(b)).join("")}
      <small>${lane?esc(t.worker||"準備中"):date(t.updated_at)}</small></span>
      ${t.total>1?`<span class="task-progress"><progress max="${t.total}" value="${t.done}"></progress>${t.done} / ${t.total}</span>`:""}
      ${t.error?`<small class="task-error">${esc(t.error)}</small>`:""}</button>`;
  }
  function board(rows){
    const primary=lead();
    const filtered=rows.filter(t=>projectFilter===null||t.project===projectFilter);
    const projects=[...new Set(rows.map(t=>t.project))];
    const toolbar=`<div class="board-tools"><div class="lead-row">${avatar(primary)}<div><b>${esc(primary.name)} 調度</b>
      <small>${esc(project(primary.project))} · 依優先順序排列</small></div></div>
      ${action("agent-new",icon("plus")+"新增自主任務","agent-new")}
      ${rows.length?`<select aria-label="篩選專案" id="project-filter"><option value="">全部專案</option>${projects.map((name,i)=>
        `<option value="${i}" ${name===projectFilter?"selected":""}>${esc(project(name))}</option>`).join("")}</select>`:""}</div>`;
    const cols=lanes.map(([key,label])=>{
      const items=filtered.filter(t=>({failed:"attention",blocked:"attention",interrupted:"attention",cancelled:"completed"}[t.status]||t.status)===key);
      return `<section class="lane ${key}"><h3><i></i>${label}<span>${items.length}</span></h3>
        ${items.map(card).join("")||`<div class="lane-empty">${key==="queued"?action("new",icon("plus")+"新增待辦"):"暫無任務"}</div>`}</section>`;
    }).join("");
    return toolbar+`<div class="lanes">${cols}</div>`+(!rows.length?`<div class="board-guide">
      <div class="guide-icon">${icon("delegate")}</div><h2>把第一個目標交給主助理</h2>
      <p>選擇協作 Bot，填寫目標和驗收條件。確認執行後，就能在這裡追蹤分工與成果。</p>
      ${action("new","建立第一項任務","solid")}</div>`:"");
  }
  function timeline(events,all=false){
    if(!events.length)return `<div class="board-guide"><div class="guide-icon">${icon("clock")}</div>
      <h2>還沒有活動紀錄</h2><p>建立任務或送出對話後，這裡會顯示進度、交接與回覆用量。</p></div>`;
    return `<ol class="events">${events.map(e=>{
      const content=`<span class="event-line"><b>${esc(e.name||"工作台")} · ${kind[e.kind]}</b>
        ${badge(e.status)}<time>${date(e.created_at)}</time></span>
        ${all&&e.goal?`<span class="event-goal">${esc(e.goal)}</span>`:""}
        <span class="event-message">${esc(e.message)}</span>
        <small>${[all?project(e.project):"",e.attempt?"第 "+e.attempt+" 次執行":"",e.model,e.tokens!=null?e.tokens+" tokens":""].filter(Boolean).map(esc).join(" · ")}</small>`;
      return `<li>${all?action(e.task_id?"view":"chat",content,"event-link",e.task_id||e.bot_id):content}</li>`;
    }).join("")}</ol>`;
  }
  function detail(t){
    const done=t.steps.filter(s=>s.status==="completed").length, last=t.steps.at(-1);
    const finished=t.status==="completed", ended=finished||t.status==="cancelled";
    const canStart=!ended&&t.status!=="running"&&(!t.resources.request_limit||t.requests<t.resources.request_limit);
    const single=!t.room_id&&t.team.length===1;
    const runLabel=state.stopped?"已全域停止":single&&state.chatgpt_enabled?(t.attempt?"繼續執行":"開始自主執行"):
      single?(state.chatgpt_signed_in?"確認用量設定":"連接 ChatGPT"):state.enabled?(t.attempt?"繼續執行":"開始調度"):(state.signed_in?"確認用量設定":"連接 ChatGPT");
    const usage=t.events.filter(e=>e.tokens!=null);
    return `<div class="task-layout"><article>
      <div class="task-head"><div class="task-meta">${badge(t.status)}<small>${priority[t.priority]} · ${esc(project(t.project))}</small></div>
      <h2>${esc(t.goal)}</h2>
      ${t.criteria?`<p><b>驗收條件</b>　${esc(t.criteria)}</p>`:""}
      <p><b>${t.room_id?"主持人":single?"執行 Bot":"主助理"}</b>　${esc(t.team[0].name)}</p>
      ${t.team.length===1?"":`<p><b>${t.room_id?"發言成員":"可委派"}</b>　${t.team.slice(1).map(b=>esc(b.name)).join("、")}</p>`}
      ${resources(t)}
      <p class="muted">本機累計 ${t.requests} 次請求 · <button data-action="usage">用量管理</button></p>
      ${t.room_id?action("rooms","返回群組聊天","",t.room_id):""}
      ${t.resources.discussion?action("rooms","查看來源討論","",t.resources.discussion.room_id):""}
      ${t.error?`<p class="error">${esc(t.error)}</p>`:""}
      ${canStart&&!state.enabled&&!state.stopped?`<p class="muted">${esc(state.reason||"啟用訂閱對話後即可手動執行，登入不會自動送出。")}</p>`:""}
      ${!ended?`<div class="task-actions">
        ${canStart?`<button data-task-action="start" class="solid" ${state.running||state.stopped?"disabled":""}>${icon("play")}${state.running?"其他工作執行中":runLabel}</button>`:""}
        ${t.status==="running"?action("pause",icon("pause")+"暫停任務","",t.id):""}
        ${action("cancel",icon("stop")+"取消任務","danger",t.id)}</div>`:""}
      </div>
      ${finished?`<section class="task-report"><h3>${icon("check")}${single?"自主執行成果":t.room_id?"主持人彙整":"主助理彙整"}</h3><p>${esc(last.result)}</p>${single?"":action("handoff","送交工具","solid")}</section>`:""}
      ${agentUI.artifacts(t)}
      <h3 class="step-title">分工與成果 <small>${done} / ${t.steps.length} 步驟${usage.length?" · 已回報 "+usage.reduce((n,e)=>n+e.tokens,0)+" tokens":""}</small></h3>
      ${t.steps.map(s=>{
        const deps=s.depends_on.map(n=>t.steps[n].name).join("、");
        const output=s.result&&!(s.kind==="plan"&&s.status==="completed")&&!(finished&&s.kind==="summary");
        const fragments=t.fragments.filter(f=>f.position===s.position);
        return `<div class="step"><div class="step-label"><b>${s.position+1}　${esc(s.name)} · ${kind[s.kind]}</b>${badge(s.status)}</div>
          <p>${esc(s.goal)}</p>
          ${deps?`<small>接收成果 · ${esc(deps)}</small>`:""}
          ${s.model?`<small>模型 · ${esc(s.model)}</small>`:""}
          ${s.tokens!=null?`<small>${s.tokens} tokens</small>`:""}
          ${output?`<details data-step="${s.position}"><summary>${s.status==="completed"?"查看交付內容":s.status==="running"?"查看目前進度":"查看未完成內容"}</summary><p>${esc(s.result)}</p></details>`:""}
          ${fragments.map(f=>`<details data-step="${s.position}-${f.attempt}"><summary>第 ${f.attempt} 次未完成內容 · 僅供查閱</summary><p>${esc(f.result)}</p></details>`).join("")}</div>`;
      }).join("")}
      </article><aside class="task-history"><h3>活動紀錄</h3>${timeline(t.events)}</aside></div>`;
  }
  async function render(seq){
    const count=$("#pending-count");
    count.hidden=!state.pending_tasks;count.textContent=state.pending_tasks||"";
    document.body.classList.toggle("task-mode",!!route);
    $("#work").hidden=!route;
    document.querySelectorAll(".work-nav button").forEach(el=>el.classList.toggle("selected",
      el.dataset.taskAction==="board"?route.startsWith("tasks"):route.split("/")[0]===el.dataset.taskAction));
    if(!route)return;
    const container=$("#work-content");
    const changed=route!==previousRoute;
    if(changed)container.replaceChildren();
    const page=route.split("/")[0];
    const title=({sync:"同步中心",notifications:"通知中心",activity:"活動紀錄",rooms:"群組聊天",routines:"定時排程",library:"資源庫",tools:"審批中心"})[page]||
      (route==="tasks"?"任務看板":"任務詳情");
    $("#work header [data-task-action=new]").hidden=!["tasks","activity"].includes(page);
    $("#work-title").textContent=title;document.title=title+" ｜ Doremi";
    if(!["tasks","activity"].includes(page)){
      const ui=({sync:syncUI,notifications:notificationsUI,library:libraryUI,tools:actionsUI})[page]||operationsUI;
      await ui.render(container,seq,route,changed);
      if(seq===version)previousRoute=route;
      return;
    }
    const data=await api(route);
    if(seq!==version)return;
    const opened=changed?[]:[...container.querySelectorAll("details[open]")].map(d=>d.dataset.step);
    const top=changed?0:container.scrollTop;
    if(route==="tasks"){
      container.innerHTML=board(data.tasks);
      const filter=$("#project-filter");
      if(filter)filter.onchange=()=>{
        projectFilter=filter.value===""?null:[...new Set(data.tasks.map(t=>t.project))][Number(filter.value)];
        load().catch(e=>notify(e.message));
      };
    }else if(route==="activity"){
      container.innerHTML=`<div class="activity-list"><p class="muted">最近 200 筆協作與直接對話紀錄，點選可查看來源。</p>${timeline(data.events,true)}</div>`;
    }else{
      task=data;container.innerHTML=detail(task);
      for(const d of container.querySelectorAll("details"))d.open=opened.includes(d.dataset.step);
    }
    container.scrollTop=top;previousRoute=route;
  }
  async function act(key,id){
    switch(key){
      case "board":case "activity":return open(key==="board"?"tasks":"activity");
      case "sync":case "notifications":case "tools":case "routines":return open(key);
      case "library":return open(id==="grok"?"library/grok":"library");
      case "rooms":return open(id?"rooms/"+id:"rooms");
      case "schedule":return compose("",true);
      case "handoff":return actionsUI.fromTask(task);
      case "back":return open(route.startsWith("tasks/")?returnPage:route.startsWith("rooms/")?"rooms":"");
      case "chat":return open("",id);
      case "view":returnPage=route;return open("tasks/"+id);
      case "agent-new":return agentUI.compose(id=>{projectFilter=null;returnPage="tasks";return open("tasks/"+id);});
      case "artifact":{
        const file=task.artifacts[Number(id)];
        return libraryUI.download(file.name,file.text);
      }
      case "new":return compose();
      case "compose":return compose(text.value.trim());
      case "start":return start();
      case "pause":
        if(!confirm("暫停後會保留已完成的成果。再次執行時，未完成的步驟會重新請求，可能再計入用量。"))return;
        await api("tasks/"+id+"/pause",{attempt:task.attempt});
        return load();
      case "cancel":
        if(!confirm("確定取消這項任務？將保留已交付的成果，已發出的請求可能計入用量。"))return;
        await api("tasks/"+id+"/cancel",{});
        return load();
    }
  }
  return {get route(){return route;},render,act,leave,restore};
})();
