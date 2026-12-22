"use strict";
const libraryUI=(()=>{
  const labels={skills:"Agent 與 Skills",desks:"Bot 工作區",files:"專案檔案",templates:"Bot 範本",grok:"Grok 匯入"};
  const esc=value=>escapeHTML(value);
  const action=(key,label,id="",style="")=>
    `<button type="button" class="${style}" data-lib-action="${key}" data-id="${esc(id)}">${label}</button>`;
  const query=name=>"?project="+encodeURIComponent(name);
  const catalog=(name,bid="")=>api("library"+query(name)+"&bot_id="+encodeURIComponent(bid));
  const scopes={private:"私人",project:"專案",global:"全域"};
  const target=s=>({bot_id:s.bot_id||"",project:s.project||""});
  const skillPath=s=>"library/skills/"+s.id+"?"+new URLSearchParams(target(s));
  let page="skills", project="", items, owner, exported;
  const deskPath=bot=>"desks/"+encodeURIComponent(bot.id);
  const deskName=bot=>esc(bot.name)+" · "+esc(bot.project||"未加入專案");

  async function options(name,bid="",scheduled=false){
    const {skills,files}=await catalog(name,bid);
    const activeSkills=skills.filter(s=>s.enabled);
    const select=activeSkills.length?`<label>指定 Skill（選填）<select name="skill_id"><option value="">不指定</option>
      ${activeSkills.map(s=>`<option value="${esc(s.id)}">${scopes[s.scope]} · ${esc(s.name)} · v${s.version}</option>`).join("")}</select></label>`:"";
    const attachments=files.length?`<fieldset class="members"><legend>專案檔案 · 最多 3 份，合計 12,000 字</legend>
      ${files.map(f=>`<label class="check"><input type="checkbox" name="file_ids" value="${esc(f.id)}">
        <b>${esc(f.name)}</b><small>v${f.version} · ${f.size} 字</small></label>`).join("")}</fieldset>`:"";
    return select||attachments?select+attachments+
      (bid?"<small>指定後會固定使用這個版本。留空即可在執行前開啟自主選用。</small>":
        scheduled?"<small>排程會保留指定的版本，主助理和獲指派的 Bot 都會收到副本。</small>":
          "<small>主助理和獲指派的 Bot 都會收到指定的版本。若要讓自主執行者各自選用，請留空。</small>"):"";
  }
  function rows(list,empty){
    return list.length?`<ul class="lib-list">${list.join("")}</ul>`:`<div class="lib-empty">${icon("book")}<p>${empty}</p></div>`;
  }
  function skillList(bots){
    const docs=[["agent","AGENT.md","工作指示","edit"],["memory","MEMORY.md","私人記憶","lock"]];
    const files=docs.map(([key,name,label,symbol])=>`<article>
      <div>${icon(symbol)}<strong>${name}</strong></div><small>${label} · ${[...items.profile[key]].length} 字</small>
      <div class="lib-actions">${action("edit-profile","檢視與編輯",key)}${action("download-profile","下載",key)}</div></article>`).join("");
    const list=items.skills.map(s=>`<li><div><strong>${esc(s.name)}</strong>
      <small>${scopes[s.scope]} · v${s.version}${s.description?" · "+esc(s.description):""}</small></div>
      <span class="badge ${s.enabled?"":"gray"}">${s.enabled?"啟用中":"已停用"}</span>
      <div class="lib-actions">${action("skill","編輯與版本",s.id)}${action("export-skill","下載",s.id)}
        ${action("toggle",s.enabled?"停用":"啟用",s.id)}${action("remove-skill","刪除",s.id,"danger")}</div></li>`);
    return `<div class="lib-tools"><h2>Agent 檔案</h2>
      <select id="lib-owner" aria-label="選擇 Agent">
      ${bots.map(b=>`<option value="${esc(b.id)}" ${b.id===owner.id?"selected":""}>${deskName(b)}</option>`).join("")}</select></div>
      <div class="bot-docs">${files}</div>
      <div class="lib-tools"><h2>Skills</h2><div class="lib-actions">
      ${action("import-skill","匯入 SKILL.md")}${action("skill",icon("plus")+"新增 Skill","","solid")}</div></div>
      <p class="lib-note">自主執行時會依工作目標選用已啟用的流程。同名時優先使用私人、其次專案、最後全域。</p>`+
      rows(list,"這個 Bot 還沒有可用的流程。新增 Skill，寫下適用時機和執行步驟。");
  }
  async function readMarkdown(file,max){
    if(!/\.md$/i.test(file.name)||file.size>max*4)throw Error("請選擇符合長度限制的 Markdown 檔。");
    let text;
    try{text=new TextDecoder("utf-8",{fatal:true}).decode(await file.arrayBuffer()).replace(/\r\n?/g,"\n");}
    catch{throw Error("請使用 UTF-8 編碼。");}
    if(text.includes("\0")||[...text].length>max)throw Error("檔案包含無效字元或超過長度限制。");
    return text;
  }
  function editProfile(key){
    const doc=items.profile, bot=owner, memory=key==="memory";
    const name=memory?"MEMORY.md":"AGENT.md", max=memory?100000:4000;
    const tip=memory?"一則一行，格式為「- [備註] 內容」。支援偏好、事實、規則、備註，續行縮排兩格。純文字會存為一則備註。每則上限 1,000 字，合計 8,000 字。":
      "這是 Bot 的工作指示，最多 4,000 字。會用於對話和任務，請勿包含密碼或憑證。";
    dialog("編輯 "+name,`<p>${deskName(bot)}</p>
      <label>${name}<textarea rows="10" name="markdown" maxlength="${max}" spellcheck="false"></textarea></label>
      <small>${tip}</small>
      <label>從 Markdown 載入草稿<input type="file" id="profile-upload" accept=".md"></label>
      <small>載入只會替換上方草稿。儲存將同步更新此 Bot 的${memory?"全部私人記憶，不影響共用記憶":"工作指示"}。</small>`,
      "儲存檔案",async data=>{
        await api("bots/"+bot.id+"/profile",{...doc,[key]:data.markdown});
        await load();
      });
    const area=$("#editor [name=markdown]");
    area.value=doc[key];
    $("#profile-upload").onchange=async e=>{
      const file=e.target.files[0];
      if(!file)return;
      try{area.value=await readMarkdown(file,max);}
      catch(error){notify(error.message);}
    };
  }
  function importSkill(){
    const input=document.createElement("input");
    input.type="file";input.accept=".md";
    input.onchange=async()=>{
      const file=input.files[0];
      if(!file)return;
      try{
        const text=await readMarkdown(file,4400);
        const parts=text.match(/^# (.+?) · v\d+\n(?:> ([^\n]+)\n)?\n([\s\S]*)$/);
        const initial=parts?{name:parts[1],description:parts[2],instructions:parts[3].trimEnd()}:
          {name:file.name.slice(0,-3),instructions:text};
        if(initial.instructions.length>4000)throw Error("流程指示最多 4,000 字。");
        await skill("",initial);
      }catch(e){notify(e.message);}
    };
    input.click();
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
      page==="skills"?await Promise.all([catalog(bot.project,bot.id),api("bots/"+bot.id+"/profile")]):
      page==="files"?await catalog(project):null;
    if(seq!==version)return;
    items=page==="skills"?{...next[0],profile:next[1]}:next;
    if(page==="desks"||page==="skills")owner=bot;
    container.innerHTML=`<div class="lib"><div class="scopes" role="group" aria-label="選擇資源類別">
      ${Object.entries(labels).map(([key,label])=>`<button data-lib-action="tab" data-id="${key}" aria-pressed="${page===key}">${label}</button>`).join("")}
      </div>${page==="grok"?'<div id="grok-host"></div>':page==="skills"?skillList(bots):page==="files"?fileList(projects):page==="desks"?deskList(bots):templateList()}</div>`;
    if(page==="grok")return grokUI.mount($("#grok-host"),download);
    const picker=$("#lib-owner");
    if(picker)picker.onchange=async()=>{
      const previous=owner;
      owner=bots.find(b=>b.id===picker.value);
      const panel=picker.closest(".lib");
      panel.inert=true;
      try{await load();}
      catch(e){owner=previous;picker.value=owner.id;notify(e.message);}
      finally{panel.inert=false;}
    };
    const chooser=$("#lib-project");
    if(chooser)chooser.onchange=()=>{
      project=chooser.value;
      load().catch(e=>notify(e.message));
    };
  }
  async function skill(id,initial={}){
    const bot=owner, entry=items.skills.find(s=>s.id===id);
    const versions=id?await api(skillPath(entry)):[];
    const latest=versions[0]||initial;
    dialog(id?"編輯 Skill":"新增 Skill",`
      ${id?`<p>${scopes[entry.scope]} · ${esc(entry.bot_id?bot.name:entry.project||"所有 Bot")}</p>`:
        `<label>適用範圍<select name="scope"><option value="private">私人 · ${esc(bot.name)}</option>
        ${bot.project?`<option value="project">專案 · ${esc(bot.project)}</option>`:""}
        <option value="global">全域 · 所有 Bot</option></select></label>
        ${bot.project?"":"<small>將 Bot 加入專案後，即可建立專案 Skill。</small>"}`}
      ${id?`<label>載入版本<select id="lib-version">${versions.map((v,i)=>
        `<option value="${i}">v${v.version} · ${esc(v.name)} · ${date(v.created_at)}</option>`).join("")}</select></label>`:""}
      <label>名稱<input name="name" required maxlength="80" value="${esc(latest.name)}"></label>
      <label>適用時機<input name="description" maxlength="200" value="${esc(latest.description)}" placeholder="例如，需要逐條核對規格與測試證據時"></label>
      <label>流程指示<textarea name="instructions" required maxlength="4000" rows="9"
        placeholder="列出用途、前置條件、輸入、步驟、輸出、驗收方式、失敗處理與限制。">${esc(latest.instructions)}</textarea></label>
      <small>Agent 會依名稱和適用時機選用。請確認內容可信，避免填入機密。已指定版本的任務會保留原副本。</small>`,
      id?"儲存新版本":"建立 Skill",async data=>{
        if(id){data.version=latest.version;data.scope=entry.scope;}
        if(data.scope==="private")data.bot_id=bot.id;
        if(data.scope==="project")data.project=bot.project;
        await api("library/skills"+(id?"/"+id:""),data);
        await load();
      });
    if(id)$("#lib-version").onchange=e=>{
      const v=versions[Number(e.target.value)];
      $("#editor [name=name]").value=v.name;
      $("#editor [name=description]").value=v.description;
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
      case "profile":
        owner=state.bots.find(b=>b.id===id);
        page="skills";
        return taskUI.act("library");
      case "edit-profile":return editProfile(id);
      case "download-profile":return download(id.toUpperCase()+".md",items.profile[id]);
      case "import-skill":return importSkill();
      case "skill":return skill(id);
      case "remove-skill":{
        const s=items.skills.find(s=>s.id===id);
        dialog("刪除 Skill",`<p>確定刪除${scopes[s.scope]}流程「${esc(s.name)}」的所有版本？已指定版本的任務與排程仍保留副本。</p>`,
          "永久刪除",async()=>{
            await api("library/skills/"+id+"/delete",{...target(s),version:s.version});
            await load();
          });
        return;
      }
      case "toggle":{
        const s=items.skills.find(s=>s.id===id);
        await api("library/skills/"+id+"/status",{...target(s),version:s.version,enabled:!s.enabled});
        return load();
      }
      case "export-skill":{
        const [s]=await api(skillPath(items.skills.find(s=>s.id===id)));
        return download("SKILL.md",s.markdown);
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
