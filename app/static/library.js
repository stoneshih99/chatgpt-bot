"use strict";
const libraryUI=(()=>{
  const labels={skills:"Skills",desks:"Bot 工作區",files:"專案檔案",templates:"Bot 範本",grok:"Grok 匯入"};
  const esc=value=>escapeHTML(value);
  const action=(key,label,id="",style="")=>
    `<button type="button" class="${style}" data-lib-action="${key}" data-id="${esc(id)}">${label}</button>`;
  const query=name=>"?project="+encodeURIComponent(name);
  const catalog=name=>api("library"+query(name));
  let page="skills", project="", items, owner, exported;
  const deskPath=bot=>"desks/"+encodeURIComponent(bot.id);
  const deskName=bot=>esc(bot.name)+" · "+esc(bot.project||"未加入專案");

  async function options(name){
    const {skills,files}=await catalog(name);
    const activeSkills=skills.filter(s=>s.enabled);
    const select=activeSkills.length?`<label>Skill（選填）<select name="skill_id"><option value="">不套用</option>
      ${activeSkills.map(s=>`<option value="${esc(s.id)}">${esc(s.name)} · v${s.version}</option>`).join("")}</select></label>`:"";
    const attachments=files.length?`<fieldset class="members"><legend>專案檔案 · 最多 3 份，合計 12,000 字</legend>
      ${files.map(f=>`<label class="check"><input type="checkbox" name="file_ids" value="${esc(f.id)}">
        <b>${esc(f.name)}</b><small>v${f.version} · ${f.size} 字</small></label>`).join("")}</fieldset>`:"";
    return select||attachments?select+attachments+
      "<small>建立任務或排程時會保存當下的版本。執行時，主助理和獲指派的 Bot 都會收到所選內容。</small>":"";
  }
  function rows(list,empty){
    return list.length?`<ul class="lib-list">${list.join("")}</ul>`:`<div class="lib-empty">${icon("book")}<p>${empty}</p></div>`;
  }
  function skillList(){
    return `<div class="lib-tools"><p>建立可重用的工作流程，在新增協作任務時選用。</p>
      ${action("skill",icon("plus")+"新增 Skill","","solid")}</div>`+
      rows(items.skills.map(s=>`<li><div><strong>${esc(s.name)}</strong><small>版本 ${s.version}</small></div>
        <span class="badge ${s.enabled?"":"gray"}">${s.enabled?"啟用中":"已停用"}</span>
        <div class="lib-actions">${action("skill","編輯與版本",s.id)}${action("export-skill","下載",s.id)}
          ${action("toggle",s.enabled?"停用":"啟用",s.id)}</div></li>`),"尚未建立 Skill。可以先把常用的步驟和驗收條件存下來。");
  }
  function fileList(projects){
    if(!projects.length)return `<div class="lib-empty">${icon("book")}<p>請在啟用中的 Bot 詳情設定專案，才能新增共用檔案。</p>
      ${action("primary","查看主助理")}</div>`;
    return `<div class="lib-tools"><select id="lib-project" aria-label="選擇專案">
      ${projects.map(p=>`<option ${p===project?"selected":""} value="${esc(p)}">${esc(p)}</option>`).join("")}</select>
      <div class="lib-actions">${action("upload","匯入文字檔")}${action("file",icon("plus")+"新增檔案","","solid")}</div></div>
      <p class="lib-note">只有建立同專案任務或排程時勾選的檔案，才會在執行時傳給模型。單份上限 8,000 字。</p>`+
      rows(items.files.map(f=>`<li><div><strong>${esc(f.name)}</strong>
        <small>版本 ${f.version} · ${f.size} 字 · ${date(f.updated_at)}</small></div>
        <div class="lib-actions">${action("file","檢視與編輯",f.id)}${action("download","下載",f.id)}
        ${action("delete","刪除",f.id,"danger")}</div></li>`),"這個專案還沒有檔案。可匯入 UTF-8 編碼的 .txt、.md、.csv 或 .json 文字檔。");
  }
  function deskList(bots){
    const shown=exported&&exported.bid===owner.id&&exported.project===owner.project;
    return `<div class="lib-tools"><select id="lib-owner" aria-label="選擇工作區 Bot">
      ${bots.map(b=>`<option value="${esc(b.id)}" ${b.id===owner.id?"selected":""}>${deskName(b)}</option>`).join("")}</select>
      <div class="lib-actions">${action("desk-upload","匯入文字檔")}${action("desk-file",icon("plus")+"新增檔案","","solid")}</div></div>
      <p class="lib-note">私人工作檔不會自動送給模型。${owner.project?"確認內容後，可複製一份到同專案分享。":"加入專案後會切換到該專案的獨立工作區。"}</p>
      ${shown?`<p class="lib-export" role="status">最近一次匯出至主機的副本<code>${esc(exported.path)}</code></p>`:""}`+
      rows(items.files.map(f=>`<li><div><strong>${esc(f.name)}</strong>
        <small>版本 ${f.version} · ${f.size} 字 · ${date(f.updated_at)}</small></div>
        <div class="lib-actions">${action("desk-file","檢視與編輯",f.id)}${action("desk-download","下載",f.id)}
        ${action("desk-review","送交審查",f.id)}${action("desk-export","匯出至主機",f.id)}${owner.project?action("desk-share","複製到專案",f.id):""}
        ${action("desk-delete","刪除",f.id,"danger")}</div></li>`),"這個 Bot 在目前專案還沒有私人工作檔。可新增或匯入 8,000 字以內的 UTF-8 文字檔。");
  }
  async function deskAction(key,id){
    const bot=owner, base=deskPath(bot), scope=bot.project;
    if(key==="desk-file")return file(id,{},scope,bot);
    if(key==="desk-upload")return pick(false,bot);
    const url=base+"/"+id;
    const f=await api(url+query(scope));
    if(key==="desk-review")return actionsUI.fromDesk(bot,f);
    if(key==="desk-download")return download(f.name,f.text);
    const data={project:scope,version:f.version};
    const target=`<p>${deskName(bot)}<br>${esc(f.name)} · v${f.version}</p>`;
    if(key==="desk-delete"){
      dialog("刪除私人工作檔",target+"<p>已分享、下載、匯出至主機及備份的副本都會保留。確定刪除此工作檔？</p>","永久刪除",async()=>{
        await api(url+"/delete",data);
        await load();
      });
    }else if(key==="desk-export"){
      dialog("匯出至主機",target+"<p>在工作台主機的 runtime/workspaces 內建立一份獨立副本。每次匯出都會新增檔案，更新或刪除原始檔不會移除主機上的副本。</p>","建立副本",async()=>{
        const result=await api(url+"/export",data);
        exported={bid:bot.id,project:scope,path:"runtime/"+result.path};
        await load();
      });
    }else if(key==="desk-share"){
      dialog("複製到專案",target+`<p>這份副本會出現在「${esc(scope)}」的專案檔案中，可加入任務或排程。之後的修改不會同步。</p>
        <label>請確認可分享的內容<textarea readonly rows="7">${esc(f.text)}</textarea></label>`,"確認分享",async()=>{
        await api(url+"/share",data);
        project=scope;page="files";
        await load();
      });
    }
  }
  function templateList(){
    return `<div class="lib-tools"><p>從 Bot 的名稱和角色建立範本。下載前可改寫分享用的工作指示。</p>
      ${action("import",icon("plus")+"匯入範本","","solid")}</div>`+
      rows(state.bots.map(b=>`<li>${avatar(b)}<div><strong>${esc(b.name)}</strong><small>${esc(b.role)}</small></div>
        <div class="lib-actions">${action("export",icon("download")+"匯出範本",b.id)}</div></li>`),"目前沒有 Bot。");
  }
  async function render(container,seq,route){
    if(route==="library/grok"){
      if(container.querySelector("#grok-import"))return;
      page="grok";
    }else if(page==="grok")page="skills";
    const bots=state.bots.filter(b=>b.status==="active");
    const projects=[...new Set(bots.map(b=>b.project).filter(Boolean))];
    const bot=bots.find(b=>b.id===owner?.id)||bots.find(b=>b.id===active)||bots[0];
    if(!projects.includes(project))project=projects.includes(current.bot.project)?current.bot.project:projects[0]||"";
    const next=page==="desks"?await api(deskPath(bot)+query(bot.project)):
      ["templates","grok"].includes(page)?null:await catalog(page==="files"?project:"");
    if(seq!==version)return;
    items=next;
    if(page==="desks")owner=bot;
    container.innerHTML=`<div class="lib"><div class="scopes" role="group" aria-label="選擇資源類別">
      ${Object.entries(labels).map(([key,label])=>`<button data-lib-action="tab" data-id="${key}" aria-pressed="${page===key}">${label}</button>`).join("")}
      </div>${page==="grok"?'<div id="grok-host"></div>':page==="skills"?skillList():page==="files"?fileList(projects):page==="desks"?deskList(bots):templateList()}</div>`;
    if(page==="grok")return grokUI.mount($("#grok-host"),download);
    const picker=$("#lib-owner");
    if(picker)picker.onchange=()=>{
      owner=bots.find(b=>b.id===picker.value);
      load().catch(e=>notify(e.message));
    };
    const chooser=$("#lib-project");
    if(chooser)chooser.onchange=()=>{
      project=chooser.value;
      load().catch(e=>notify(e.message));
    };
  }
  async function skill(id){
    const versions=id?await api("library/skills/"+id):[];
    const latest=versions[0]||{};
    dialog(id?"編輯 Skill":"新增 Skill",`
      ${id?`<label>載入版本<select id="lib-version">${versions.map((v,i)=>
        `<option value="${i}">v${v.version} · ${esc(v.name)} · ${date(v.created_at)}</option>`).join("")}</select></label>`:""}
      <label>名稱<input name="name" required maxlength="80" value="${esc(latest.name)}"></label>
      <label>流程指示<textarea name="instructions" required maxlength="4000" rows="9"
        placeholder="列出用途、前置條件、輸入、步驟、輸出、驗收方式、失敗處理與限制。">${esc(latest.instructions)}</textarea></label>
      <small>所有專案都可選用。請勿包含私人資料或憑證。儲存會建立新版本，不影響既有任務或排程。</small>`,
      id?"儲存新版本":"建立 Skill",async data=>{
        if(id)data.version=latest.version;
        await api("library/skills"+(id?"/"+id:""),data);
        await load();
      });
    if(id)$("#lib-version").onchange=e=>{
      const v=versions[Number(e.target.value)];
      $("#editor [name=name]").value=v.name;
      $("#editor [name=instructions]").value=v.instructions;
    };
  }
  async function file(id,initial={},scope=project,bot=null){
    const base=bot?deskPath(bot):"library/files";
    const f=id?await api(base+"/"+id+query(scope)):initial;
    dialog((id?"編輯":"新增")+(bot?"私人工作檔":"專案檔案"),`<p>${bot?deskName(bot):"共用專案 · "+esc(scope)}</p>
      <label>檔名<input name="name" required maxlength="120" placeholder="需求.md" value="${esc(f.name)}"></label>
      <small>副檔名限 .txt、.md、.csv、.json，檔名不可包含路徑。</small>
      <label>內容<textarea name="text" required maxlength="8000" rows="9"></textarea></label>
      <small>${bot?"僅存入這個 Bot 的目前工作區，已匯出的副本不會同步更新。":"請先確認內容可共用。更新不影響既有任務或排程的副本。"}</small>`,"儲存檔案",async data=>{
        if(id)data.version=f.version;
        await api(base+(id?"/"+id:""),{...data,project:scope});
        await load();
      });
    $("#editor [name=text]").value=f.text||"";
  }
  function download(name,text){
    const a=document.createElement("a");
    a.download=name;
    a.href=URL.createObjectURL(new Blob([text],{type:"text/plain;charset=utf-8"}));
    a.click();
    setTimeout(()=>URL.revokeObjectURL(a.href),1000);
  }
  function pick(isTemplate,bot=null){
    const input=document.createElement("input"), scope=bot?bot.project:project;
    input.type="file";
    input.accept=isTemplate?".json":".txt,.md,.csv,.json";
    input.onchange=async()=>{
      const f=input.files[0];
      if(!f)return;
      try{
        if(f.size>32768)throw new Error("檔案超過 32 KiB。");
        const text=new TextDecoder("utf-8",{fatal:true}).decode(await f.arrayBuffer());
        if(isTemplate){
          const raw=JSON.parse(text);
          if(!raw||raw.format!=="doremi.bot.v1"||Object.keys(raw).some(k=>!["format","name","role","instructions"].includes(k)))
            throw new Error("請選擇 Doremi Bot 範本，且只包含範本允許的欄位。");
          template(await api("library/templates/validate",raw),true);
        }else{
          if(!/\.(txt|md|csv|json)$/.test(f.name)||[...text].length>8000||text.includes("\0"))
            throw new Error("請選擇 8,000 字以內的 .txt、.md、.csv 或 .json 文字檔。");
          await file("",{name:f.name,text},scope,bot);
        }
      }catch(e){
        notify(e instanceof SyntaxError?"無法讀取 JSON 範本。":e instanceof TypeError?"請選擇 UTF-8 文字檔。":e.message);
      }
    };
    input.click();
  }
  function template(b,importing){
    dialog(importing?"匯入 Bot 範本":"匯出 Bot 範本",`
      <p>${importing?"請先檢查指示。匯入會建立一位未加入專案的新 Bot，不會執行任務。":"僅匯出以下欄位。原有工作指示、記憶、對話、專案與帳號資訊均不會自動帶入。"}</p>
      <label>名稱<input name="name" required maxlength="80" value="${esc(b.name)}"></label>
      <label>角色<input name="role" required maxlength="120" value="${esc(b.role)}"></label>
      <label>公開工作指示（選填）<textarea name="instructions" rows="5" maxlength="4000">${importing?esc(b.instructions):""}</textarea></label>
      <label class="check"><input type="checkbox" required>已檢查上述內容，不含私人資料或憑證。</label>`,
      importing?"建立 Bot":"下載範本",async data=>{
        const body={format:"doremi.bot.v1",...data};
        if(importing){
          const result=await api("library/templates/import",body);
          await taskUI.act("chat",result.id);
        }else{
          const result=await api("library/templates/validate",body);
          download("doremi-bot.json",JSON.stringify(result,null,2));
        }
      });
  }
  async function act(key,id){
    if(key.startsWith("desk-"))return deskAction(key,id);
    switch(key){
      case "tab":
        page=id;
        return taskUI.act("library",id);
      case "primary":return taskUI.act("chat",state.bots.find(b=>b.is_primary).id);
      case "skill":return skill(id);
      case "toggle":{
        const s=items.skills.find(s=>s.id===id);
        await api("library/skills/"+id+"/status",{version:s.version,enabled:!s.enabled});
        return load();
      }
      case "export-skill":{
        const [s]=await api("library/skills/"+id);
        return download("SKILL.md",`# ${s.name} · v${s.version}\n\n${s.instructions}\n`);
      }
      case "file":return file(id);
      case "upload":return pick(false);
      case "download":{
        const f=await api("library/files/"+id+query(project));
        return download(f.name,f.text);
      }
      case "delete":{
        const f=items.files.find(f=>f.id===id), scope=project;
        dialog("刪除專案檔案",`<p>確定刪除「${esc(scope)}」的「${esc(f.name)}」？既有任務或排程的副本會保留。</p>`,"永久刪除",async()=>{
          await api("library/files/"+id+"/delete",{project:scope,version:f.version});
          await load();
        });
        return;
      }
      case "export":return template(state.bots.find(b=>b.id===id),false);
      case "import":return pick(true);
    }
  }
  return {render,act,options,download};
})();
