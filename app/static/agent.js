"use strict";
const agentUI=(()=>{
  const esc=value=>escapeHTML(value);
  async function compose(open,discussion=null){
    const id=crypto.randomUUID(), bots=state.bots.filter(b=>b.status==="active"&&
      (!discussion||b.project===discussion.project&&discussion.team.some(m=>m.id===b.id)));
    if(!bots.length)throw Error("這次討論已無可用的執行者。");
    const selected=bots.find(b=>b.id===(discussion?.team[1]?.id||active))||bots[0];
    closeDrawers();
    dialog(discussion?"討論轉為自主任務":"新增自主任務",`
      ${discussion?`<details class="shared-preview" open><summary>帶入主持人彙整 · 最多 12,000 字</summary><p>${esc(discussion.summary)}</p></details>
      <small>請修改下方目標，指定要執行的決議。其餘發言與對話紀錄不會附上。</small>`:""}
      <label>執行 Bot<select name="bot_id">${bots.map(b=>`<option value="${esc(b.id)}" ${b===selected?"selected":""}>${esc(b.name)} · ${esc(b.project||"未加入專案")}</option>`).join("")}</select></label>
      <label>工作目標<textarea name="goal" rows="3" required maxlength="4000" placeholder="將附件整理成庫存報告，檢查數量後交付 inventory.json。">${esc(discussion?.goal||"")}</textarea></label>
      <label>附加本機檔案（選填）<input type="file" name="inputs" accept=".txt,.md,.json,.csv" multiple></label>
      <small>只使用勾選或上傳的副本，原檔不會被改寫。支援 UTF-8 文字、Markdown、JSON、CSV，最多 3 份，單份 8,000 字，合計 12,000 字。</small>
      <div id="agent-resources"></div>
      <label>指定交付檔名（選填）<input name="required" maxlength="120" placeholder="inventory.json"></label>
      <label>檔案必須包含（選填）<input name="contains" maxlength="200" placeholder="例如 total，逐字比對"></label>
      <label>其他驗收條件（由 Bot 判斷）<textarea name="criteria" rows="2" maxlength="1200" placeholder="例如列出無法判讀的紀錄"></textarea></label>
      <small>加入待辦會將附件保存到這套工作台。開始執行前才會要求你授權工具及確認 ChatGPT 用量。</small>`,
      "加入待辦",async data=>{
        const form=$("#editor"), project=bots.find(b=>b.id===data.bot_id).project;
        const file_ids=new FormData(form).getAll("file_ids"), inputs=[];
        const desk_files=[...form.querySelectorAll("[name=desk_file]:checked")].map(el=>({id:el.value,version:Number(el.dataset.version)}));
        if(data.contains.trim()&&!data.required.trim())throw Error("請填入指定交付檔名。");
        if(file_ids.length+desk_files.length+form.elements.inputs.files.length>3)throw Error("附件合計最多 3 份。");
        for(const f of form.elements.inputs.files){
          if(f.size>32000)throw Error("單一檔案過大。");
          let text;
          try{text=new TextDecoder("utf-8",{fatal:true}).decode(await f.arrayBuffer());}
          catch{throw Error("請選用 UTF-8 文字檔。");}
          inputs.push({name:f.name,text});
        }
        await api("agent-tasks",{id,discussion_id:discussion?.id,bot_id:data.bot_id,project,goal:data.goal,criteria:data.criteria,
          required:data.required,contains:data.contains,inputs,skill_id:data.skill_id||"",file_ids,desk_files});
        await open(id);
      });
    const form=$("#editor"), picker=form.elements.bot_id, section=$("#agent-resources");
    async function resources(){
      const bot=bots.find(b=>b.id===picker.value);
      section.replaceChildren();
      const [html,desk]=await Promise.all([libraryUI.options(bot.project,bot.id),
        api("desks/"+encodeURIComponent(bot.id)+"?project="+encodeURIComponent(bot.project))]);
      if(picker.value!==bot.id)return;
      section.innerHTML=html+(desk.files.length?`<fieldset class="members"><legend>這個 Bot 的私人工作檔</legend>
        ${desk.files.map(f=>`<label class="check"><input type="checkbox" name="desk_file" value="${esc(f.id)}" data-version="${f.version}">${esc(f.name)} · v${f.version} · ${f.size} 字</label>`).join("")}
        <small>勾選的副本會留在任務並送給這個 Bot。刪除原檔不會移除副本。</small></fieldset>`:"");
    }
    picker.onchange=()=>resources().catch(e=>notify(e.message));
    await resources();
  }

  function fields(item,team){
    if(item.room_id)return "";
    const single=item.team.length===1;
    const needed=team.some(b=>item.agent_bots.includes(b.id));
    const file=item.resources.deliverable?.name;
    return `<section class="agent-grant">
      ${single?"<h3>本次工具權限</h3>":`<label class="check"><input type="checkbox" id="use-agent" ${needed?"checked disabled":""}>啟用自主執行</label>`}
      <div id="agent-permissions" ${needed?"":"hidden"}>
      ${single?`<input type="hidden" name="executor" value="${esc(team[0].id)}">`:
        `<fieldset class="members"><legend>指定自主執行的 Bot</legend>${team.map(b=>`<label class="check"><input type="checkbox" name="executor" value="${esc(b.id)}" ${item.agent_bots.includes(b.id)?"checked":""}>${esc(b.name)}${b.id===item.team[0].id?"（彙整時）":""}</label>`).join("")}</fieldset>`}
      <small>執行者限 ChatGPT。每位 Bot 使用獨立目錄，可列出、讀取及檢查本次檔案。其他 Bot 不會取得這些工具權限。</small>
      ${item.resources.skill?"":`<label class="check"><input type="checkbox" name="auto_skills" checked>讓每位 Agent 自主選用 Skill</label>
      <small>先傳送私人、專案與全域流程的名稱和用途，選中後才傳送步驟。選用占一輪，輪數低於 3 時略過。</small>`}
      ${single?'<label class="check"><input type="checkbox" name="private_memory">本次帶入此 Bot 的私人記憶（MEMORY.md）</label>':""}
      <label class="check"><input type="checkbox" name="capability" value="write_file" ${file?"checked":""}>允許寫入並交付檔案（每位 1 至 4 份）</label>
      <label class="check"><input type="checkbox" name="capability" value="text_stats">文字統計</label>
      <label class="check"><input type="checkbox" name="capability" value="json_format">JSON 整理</label>
      <label>每位執行者的輪數上限<input name="rounds" type="number" min="2" max="10" step="1" value="6" required></label>
      <small>一輪一次模型請求。工具結果會送回模型，驗收失敗可在剩餘輪數內修正。只有通過檢查的檔案會保留在主機及任務紀錄。不能執行任意命令。</small>
      <label class="check"><input name="agent_confirm" type="checkbox">只授權本次執行，允許所選 Bot 自行呼叫以上工具。</label>
      </div></section>`;
  }

  function bind(item,max){
    const form=$("#editor"), section=$("#agent-permissions"), toggle=$("#use-agent");
    if(!section)return ()=>null;
    const confirm=form.elements.agent_confirm;
    function update(){
      const active=!toggle||toggle.checked;
      section.hidden=!active;
      confirm.required=active;
      form.elements.rounds.disabled=!active;
      const count=active?new FormData(form).getAll("executor").length:0;
      const rounds=form.elements.rounds.valueAsNumber;
      $("#max-calls").textContent=count&&!(rounds>=2&&rounds<=10&&Number.isInteger(rounds))?"請填 2 至 10 輪":
        (max+(count?count*(rounds-1):0))+" 次";
    }
    form.addEventListener("input",e=>{
      if(e.target!==confirm)confirm.checked=false;
      update();
    });
    update();
    return selection=>{
      if(section.hidden)return null;
      const data=new FormData(form), bots=data.getAll("executor"), tools=data.getAll("capability");
      if(!bots.length)throw Error("請指定至少一位自主執行的 Bot。");
      if(bots.some(id=>isGemini(selection.bot_models?.[id]||selection.model)))throw Error("請為自主執行者選擇 ChatGPT 模型。");
      if(item.resources.deliverable?.name&&!tools.includes("write_file"))throw Error("指定交付檔名時須允許寫入副本。");
      return {bots,tools,auto_skills:data.has("auto_skills"),private_memory:data.has("private_memory"),rounds:form.elements.rounds.valueAsNumber,confirmed:confirm.checked};
    };
  }

  function artifacts(item){
    if(!item.artifacts?.length)return "";
    return `<section class="agent-output"><h3>交付檔案</h3>
      ${item.artifacts.map((f,i)=>`<details data-step="file-${i}"><summary>${esc(f.name)} · ${esc(item.steps[f.position].name)}</summary>
        <pre>${esc(f.text)}</pre><small>主機副本 · runtime/${esc(f.path)}</small>
        <button type="button" data-task-action="artifact" data-id="${i}">${icon("download")}下載檔案</button></details>`).join("")}
      <small>已檢查檔案格式與指定文字，內容正確性仍需核對。</small></section>`;
  }
  return {compose,fields,bind,artifacts};
})();
