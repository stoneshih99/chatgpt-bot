"use strict";
const actionsUI=(()=>{
  const tools={
    mcp_stats:["MCP 文字統計","內建的本機 MCP 服務只計算字元、行數及 UTF-8 位元組。"],
    json_format:["JSON 整理","本機 Python json.tool 會重新編碼為單行 JSON。重複欄位只保留最後一個值。"],
    codex_review:["Codex 程式審查","只將核准的文字和固定審查指示送給 OpenAI，使用 ChatGPT 方案額度。審查不讀取其他檔案、不改檔，也不執行命令。"],
    codex_handoff:["Codex 交接單","產生可下載的 Markdown 文件。請自行檢查後交給 Codex，這裡不會啟動 Codex 或送出模型請求。"]
  };
  const statuses={pending:"待審批",running:"執行中",completed:"已完成",failed:"失敗",expired:"已逾期",
    rejected:"已拒絕",blocked:"已阻擋",revoked:"已撤銷",interrupted:"已中斷"};
  const esc=value=>escapeHTML(value);
  const dateTime=value=>new Date(value*1000).toLocaleString("zh-TW",{hour12:false});
  const button=(key,label,id="",style="")=>`<button type="button" data-tool-action="${key}" data-id="${esc(id)}" class="${style}">${label}</button>`;
  const origin=row=>`${esc(row.name)} · ${esc(row.project||"未加入專案")}`;
  let grants=[], requests=[], codexAvailable=false;
  const enabled=(bot,tool)=>grants.some(item=>item.bot_id===bot&&item.tool===tool);

  function entry(row){
    const pending=row.status==="pending";
    return `<article class="tool-card">
      <div class="tool-line"><strong>${esc(tools[row.tool]?.[0]||row.tool)}</strong>
      <span class="task-state ${row.status}">${esc(statuses[row.status])}</span></div>
      <small>${origin(row)} · ${row.model?esc(row.model)+" · ":""}${pending?"期限 "+dateTime(row.expires_at):dateTime(row.finished_at||row.created_at)}</small>
      ${pending?`<p class="tool-preview">${esc(row.text)}</p>`:`<details data-request="${esc(row.id)}"><summary>查看申請與結果</summary>
        <small>送審時間　${dateTime(row.created_at)}</small>
        <pre class="tool-text">${esc(row.text)}</pre>
        ${row.result?`<b>輸出</b><pre class="tool-text">${esc(row.result)}</pre>`:""}
        ${row.report?`<b>Codex 手動回報 · ${dateTime(row.reported_at)}</b><pre class="tool-text">${esc(row.report)}</pre>`:""}
        ${row.error?`<p class="error">${esc(row.error)}</p>`:""}
        </details>`}
      <div class="tool-line">
        ${row.status==="running"?button("cancel","停止執行",row.id,"danger"):""}
        ${pending?button("review","審閱並核准",row.id,"solid")+button("reject","拒絕",row.id,"danger"):""}
        ${row.tool==="codex_handoff"&&row.status==="completed"?button("download",icon("download")+"下載交接單",row.id,"solid"):""}
        ${row.tool==="codex_handoff"&&row.status==="completed"&&!row.report?button("report","貼回成果",row.id):""}
        ${row.task_id?`<button data-task-action="view" data-id="${esc(row.task_id)}">來源任務</button>`:""}
      </div></article>`;
  }
  async function render(container,seq){
    const data=await api("actions");
    if(seq!==version)return;
    ({grants,requests}=data);
    codexAvailable=data.codex_available;
    const pending=requests.filter(row=>row.status==="pending");
    const history=requests.filter(row=>row.status!=="pending");
    const opened=[...container.querySelectorAll("details[open]")].map(el=>el.dataset.request);
    const top=container.scrollTop;
    container.innerHTML=`<div class="tools-page">
      <div class="tool-line tool-intro"><div><h2>待審批 · ${pending.length}</h2>
      <p>申請 10 分鐘內有效。核准只執行一次，模型無法自行使用工具。</p></div>
      ${button("new",icon("plus")+"新增申請","","solid")}</div>
      <div class="tools-layout"><section>
        ${pending.map(entry).join("")||`<p class="tools-empty">目前沒有待審批的申請。</p>`}
        <h3>執行與審批紀錄</h3><small>顯示執行中及最近 100 筆已結束的申請。</small>
        ${history.map(entry).join("")||`<p class="tools-empty">送審後，可在這裡查看處理結果。</p>`}
      </section><aside><div class="tool-line"><h3>Bot 工具權限</h3>${button("grant",icon("plus")+"授權")}</div>
        <p>各 Bot 預設關閉。撤銷會一併取消該工具的待審申請。</p>
        ${grants.map((grant,index)=>{
          const bot=state.bots.find(b=>b.id===grant.bot_id);
          return bot?`<div class="tool-line tool-grant"><div><b>${esc(bot.name)}</b><br><small>${esc(tools[grant.tool]?.[0])}</small></div>
            ${button("revoke","撤銷",index,"danger")}</div>`:"";
        }).join("")}
        <h3>工具說明</h3>
        ${Object.values(tools).map(([name,description])=>`<b>${name}</b><p>${description}</p>`).join("")}
      </aside></div></div>`;
    for(const item of container.querySelectorAll("[data-request]"))item.open=opened.includes(item.dataset.request);
    container.scrollTop=top;
  }
  function compose(task=null,grantOnly=false,source=null){
    if(state.stopped&&!grantOnly)return notify("請先解除全域停止。");
    const bots=state.bots.filter(b=>b.status==="active"&&(!source||(b.id===source.bot.id&&b.project===source.bot.project))&&(!task||
      (task.project===b.project&&task.team.some(m=>m.id===b.id))));
    if(!bots.length)return notify("找不到仍在原專案中且已啟用的 Bot。");
    const initial=source?source.bot.id:task?task.team[0].id:active;
    const result=task?.steps?.find(s=>s.kind==="summary"&&s.status==="completed")?.result;
    const draft=source?source.file.text:task?[task.goal,task.criteria&&"驗收條件\n"+task.criteria,result&&"主助理彙整\n"+result].filter(Boolean).join("\n\n"):"";
    const requestId=crypto.randomUUID();
    dialog(grantOnly?"開啟工具權限":"新增工具申請",`
      <label>Bot<select name="bot_id">${bots.map(b=>`<option value="${esc(b.id)}" ${b.id===initial?"selected":""}>${origin(b)}</option>`).join("")}</select></label>
      <label>工具<select name="tool">${Object.entries(tools).map(([key,[label]])=>`<option value="${key}" ${(task&&key==="codex_handoff")||(source&&key==="codex_review")?"selected":""}>${label}</option>`).join("")}</select></label>
      <p id="tool-description"></p>
      ${!grantOnly?`<label id="tool-model" hidden>審查模型<select name="model">${modelOptions(state.current_model,null,true)}</select></label>`:""}
      ${source?`<small>來源 · ${esc(source.file.name)} v${source.file.version}。僅送出下方文字，請移除機密。</small>`:""}
      ${grantOnly?"":`<label>送審內容<textarea name="text" required rows="6" maxlength="12000" placeholder="只貼上此工具所需的文字，請勿包含密碼或憑證。"></textarea></label>
        <small>最多 12,000 字。申請與結果會保存在工作台內。${draft.length>12000?"預填內容超過上限，請先縮短。":""}</small>`}
      <label class="check" id="tool-opt-in"><input type="checkbox" name="consent">開啟此 Bot 的工具權限，之後每次執行仍須審批。</label>`,
      grantOnly?"開啟權限":"送交審批",async data=>{
        const {bot_id,tool,text}=data;
        const project=bots.find(b=>b.id===bot_id).project;
        if(!grantOnly&&(!text.trim()||text.length>12000))throw new Error("請輸入 1 至 12,000 字的內容。");
        if(!grantOnly&&tool==="codex_review"&&(!codexAvailable||!state.chatgpt_enabled||!data.model))
          throw new Error("請確認已安裝 Codex、完成登入與用量確認，並選擇審查模型。");
        if(data.consent)await api("actions/grant",{bot_id,tool,project,enabled:true});
        if(!grantOnly)await api("actions",{id:requestId,bot_id,tool,text,project,model:tool==="codex_review"?data.model:"",task_id:task?.id||null});
        await load();
      });
    const form=$("#editor");
    if(!grantOnly)form.elements.text.value=draft;
    function update(){
      const tool=form.elements.tool.value;
      const on=enabled(form.elements.bot_id.value,tool);
      $("#tool-description").textContent=tools[tool][1]+(on?" 此 Bot 已取得權限。":"");
      const checkbox=form.elements.consent;
      checkbox.checked=false;
      checkbox.required=!on;
      checkbox.disabled=on;
      $("#tool-opt-in").hidden=on;
      const review=tool==="codex_review"&&!grantOnly;
      if(!grantOnly)$("#tool-model").hidden=!review||!state.chatgpt_enabled;
      if(review&&!codexAvailable)$("#tool-description").textContent+=" 主機上找不到可用的 Codex，仍可選擇交接單。";
      else if(review&&!state.chatgpt_enabled)$("#tool-description").textContent+=" 請先連接 ChatGPT 並確認用量。";
      form.querySelector("button[type=submit]").disabled=(on&&grantOnly)||(review&&(!codexAvailable||!state.chatgpt_enabled));
    }
    form.elements.tool.onchange=update;
    form.elements.bot_id.onchange=()=>{
      if(!grantOnly)form.elements.model.innerHTML=modelOptions(modelFor(bots.find(b=>b.id===form.elements.bot_id.value)),null,true);
      update();
    };
    form.elements.bot_id.onchange();
  }
  async function act(key,id){
    if(key==="new")return compose();
    if(key==="grant")return compose(null,true);
    if(key==="revoke"){
      const grant=grants[Number(id)], bot=state.bots.find(b=>b.id===grant.bot_id);
      if(!confirm(`撤銷 ${bot.name} 的「${tools[grant.tool][0]}」權限並取消相關待審申請？`))return;
      await api("actions/grant",{...grant,project:bot.project,enabled:false});
      return load();
    }
    const row=requests.find(r=>r.id===id);
    if(!row)return load();
    if(key==="cancel"){
      if(confirm("停止執行這項工具？已送出的請求可能計入用量。")){
        await api("turns/tool:"+id+"/stop",{});
        await load();
      }
      return;
    }
    if(key==="report"){
      return dialog("貼回 Codex 成果",`<p>${origin(row)} · 交接單 ${esc(id.slice(0,8))}</p>
        <p>只可回報一次。${row.task_id?"內容也會出現在原任務活動紀錄。":""}工作台不會自行驗證內容或繼續執行。</p>
        <label>人工回報<textarea name="text" required maxlength="12000" rows="7"></textarea></label>`,
        "儲存回報",async data=>{
          await api("actions/"+id+"/report",data);
          await load();
        });
    }
    if(key==="download"){
      const link=document.createElement("a");
      link.href=URL.createObjectURL(new Blob([row.result],{type:"text/markdown;charset=utf-8"}));
      link.download=`codex-${id}.md`;link.click();
      setTimeout(()=>URL.revokeObjectURL(link.href),1000);
      return;
    }
    if(!["review","reject"].includes(key))return;
    const approve=key==="review";
    dialog(approve?"核對工具與完整內容":"拒絕申請",`<p><b>${esc(tools[row.tool][0])}</b><br>${origin(row)}</p>
      <p>${tools[row.tool][1]}</p><pre class="tool-text">${esc(row.text)}</pre>
      ${approve&&row.tool==="codex_review"?`<label class="check"><input type="checkbox" name="plan_confirmed" required>確認以 ${esc(row.model)} 使用 ChatGPT 方案額度，僅審查以上文字一次。</label>`:""}
      <small>有效至 ${dateTime(row.expires_at)} · 審批識別碼 ${esc(row.digest.slice(0,12))}</small>`,
      approve?"核准並執行一次":"確認拒絕",async data=>{
        try{await api("actions/"+id+"/decision",{approve,digest:row.digest,plan_confirmed:!!data.plan_confirmed});}
        finally{await load();}
      });
  }
  async function fromTask(task){
    await taskUI.act("tools");
    compose(task);
  }
  async function fromDesk(bot,file){
    await taskUI.act("tools");
    compose(null,false,{bot,file});
  }
  return {render,act,fromTask,fromDesk};
})();
