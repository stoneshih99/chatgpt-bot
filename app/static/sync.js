"use strict";
const syncUI=(()=>{
  const device=crypto.randomUUID().replaceAll("-","");
  const esc=value=>escapeHTML(value);
  const date=value=>new Date(value).toLocaleString("zh-TW",{dateStyle:"medium",timeStyle:"short"});
  let info, change, pending="", polling=false;
  const button=(key,label,style="",id="")=>`<button data-sync-action="${key}" class="${style}" data-id="${esc(id)}"
    ${pending||info.busy?"disabled":""}>${label}</button>`;
  function history(){
    if(!info.unlocked)return `<p class="sync-empty">連接 Google Drive 並解鎖後，即可查看版本，或將備份還原到這台主機。</p>`;
    return info.history.map(row=>`<div class="sync-version">
      <div><strong>${esc(date(row.time))}</strong><small>${row.host===info.host?"本機":"主機 "+esc(row.host.slice(0,8))} · ${esc(row.id.slice(0,8))}</small></div>
      <span>${(row.size/1048576).toFixed(2)} MB</span>${button("restore","還原","",row.id)}</div>`).join("")||
      `<p class="sync-empty">還沒有備份。點選「立即備份」保存目前的工作台。</p>`;
  }
  function draw(){
    const s=info, ready=s.unlocked, hours=s.schedule.hours;
    const busy=pending||s.busy;
    return `<div class="sync">
      <section class="sync-host">
        <div class="sync-line"><h2>${icon("link")}中央工作台</h2><code>${esc(s.host.slice(0,8))}</code>
        <span id="sync-online">${s.online} 個活躍分頁</span></div>
        <p>其他電腦在安裝程式選「連接既有工作台」，透過 SSH 連到這台主機。確認主機編號相同，就能接續對話與任務。</p>
      </section>
      ${s.recovery?`<p class="sync-note">上次還原前的資料保留在 <code>runtime/${esc(s.recovery)}</code>。${state.stopped?"工作台已停止，請先檢查資料，再解除停止、重新授權並逐一啟用排程。":""}</p>`:""}
      ${githubUI.draw(info,button,busy,date)}
      <section class="sync-backup">
        <div class="sync-line"><h2>${icon("cloud")}Google Drive</h2>
        <span class="sync-tag${ready?" ready":""}">${ready?"已解鎖":s.email?"已連接 · 待解鎖":"尚未連接"}</span>
        ${s.email?button("disconnect","中斷連接","sync-right"):""}</div>
        ${s.email?`<p>${esc(s.email)}</p>`:""}
        <p>備份包含 Bot、記憶、Skills、對話、任務、設定及工作區檔案。在主機加密後上傳，登入授權不隨備份移轉。</p>
        ${busy&&!busy.startsWith("GitHub")?`<p class="sync-note" role="status">${esc(busy)}，請稍候…</p>`:""}
        ${s.error&&!busy?`<p class="sync-warning" role="alert">${esc(s.error)}</p>`:""}
        <div class="sync-line sync-actions">${!s.email?button("connect","連接 Google Drive","solid"):
          ready?button("backup","立即備份","solid")+button("schedule","自動備份"):
          button("unlock","解鎖備份庫","solid")+button("create","首次建立備份庫")}</div>
        <div class="sync-status"><div><small>本機最近備份</small>${s.last?date(s.last*1000):"尚無紀錄"}</div>
        <div><small>自動備份</small>${hours?"每 "+hours+" 小時":"未啟用"}${s.due?`<small>下次 · ${date(s.due*1000)}</small>`:""}</div>
        <div><small>舊版本管理</small>${s.schedule.prune?"保留 24 個小時版本、"+s.schedule.daily+" 個日版、"+s.schedule.monthly+" 個月版":"保留全部"}</div></div>
      </section>
      <section><div class="sync-line"><h2>歷史版本</h2>${ready?button("history","重新整理","sync-right"):""}</div>
        ${history()}</section>
    </div>`;
  }
  async function render(container,seq,route,changed){
    const data=await api("sync");
    if(seq!==version)return;
    info=data;
    const top=changed?0:container.scrollTop;
    container.innerHTML=draw();
    container.scrollTop=top;
  }
  async function request(action,data,label){
    if(pending)throw Error("請等候上一項操作完成。");
    pending=label;
    const submit=modal.open&&$("#editor button[type=submit]");
    const original=submit?.textContent;
    const dismiss=modal.open?[...modal.querySelectorAll('[data-action=dismiss]')]:[];
    const preventCancel=event=>event.preventDefault();
    if(submit){
      modal.addEventListener("cancel",preventCancel);
      dismiss.forEach(btn=>btn.disabled=true);
      submit.textContent=action==="restore"?"正在驗證及還原…":action==="connect"?"正在準備備份工具…":"處理中…";
    }
    if(taskUI.route==="sync")$("#work-content").innerHTML=draw();
    try{
      const result=await api("sync/"+action,data);
      if(action==="connect")return location.assign(result.url);
      if(action==="restore")return location.reload();
      info=result;
      if(action.startsWith("github/"))await load();
    }catch(e){
      if(action.startsWith("github/"))info=await api("sync").catch(()=>info);
      throw e;
    }finally{
      pending="";
      if(submit){
        modal.removeEventListener("cancel",preventCancel);
        dismiss.forEach(btn=>btn.disabled=false);
        submit.textContent=original;
      }
      if(taskUI.route==="sync")$("#work-content").innerHTML=draw();
    }
  }
  const password=(name="password",create=false)=>`<label>${name==="repeat"?"再次輸入":"備份密碼"}<input type="password" name="${name}"
    required minlength="12" maxlength="256" autocomplete="${create?"new":"current"}-password"></label>`;
  function act(key,id){
    if(key.startsWith("github/"))return githubUI.act(key.slice(7),id,info.github,request);
    if(key==="connect"){
      dialog("連接 Google Drive",`<p>在同一個 Google Cloud 專案<a target="_blank" rel="noreferrer" href="https://console.cloud.google.com/apis/library/drive.googleapis.com">啟用 Drive API</a>，並<a target="_blank" rel="noreferrer" href="https://console.cloud.google.com/auth/clients">建立桌面應用程式用戶端</a>，下載 JSON。換機請選原來的檔案並登入同一帳號。</p>
        <label>桌面 OAuth 設定檔<input id="sync-client" type="file" accept=".json,application/json" required></label>
        <p>初次連接會在主機下載並驗證 Restic 和 rclone，再前往 Google 授權。請先保存草稿。僅在本次工作台服務執行期間保留連線。</p>`,"前往 Google",async()=>{
        const file=$("#sync-client").files[0];
        let client;
        try{if(file?.size<=16384)client=JSON.parse(await file.text()).installed;}catch{}
        if(!client?.client_id||!client.client_secret)throw Error("請選擇 Google 桌面應用程式的 JSON。");
        await request("connect",{client_id:client.client_id,client_secret:client.client_secret},"前往 Google");
      });
    }else if(key==="unlock"||key==="create"){
      const create=key==="create", title=create?"建立備份庫":"解鎖備份庫";
      dialog(title,`<p>${create?"請設定至少 12 字的獨立密碼並另行保存。遺失密碼將無法還原。":"請輸入建立備份庫時設定的密碼。"}同一主機上的分頁會共用已解鎖的備份庫。</p>
        ${password("password",create)}${create?password("repeat",true):""}`,title,data=>request("open",{...data,create},title));
    }else if(key==="schedule"){
      const policy=info.schedule;
      dialog("自動備份",`<label>備份頻率<select name="hours">${[0,1,6,12,24].map(h=>`<option value="${h}" ${policy.hours===h?"selected":""}>${h?"每 "+h+" 小時":"停用"}</option>`).join("")}</select></label>
        <p>主機需持續運作並保持解鎖。服務重啟、中斷連接或自動備份失敗後，需重新啟用。</p>
        <label class="check"><input type="checkbox" name="prune" ${policy.prune?"checked":""}>每次備份後自動刪除本主機的過期版本</label>
        <p>啟用後會保留最新版本、最近 24 個有備份的小時版本及以下日版和月版。手動備份也會清理，刪除後無法復原。</p>
        <label>日版數量<input type="number" name="daily" required min="1" max="365" value="${policy.daily}"></label>
        <label>月版數量<input type="number" name="monthly" required min="1" max="60" value="${policy.monthly}"></label>`,
        "儲存",d=>request(key,{hours:+d.hours,prune:!!d.prune,daily:+d.daily,monthly:+d.monthly},"儲存"));
    }else if(key==="restore"){
      const row=info.history.find(r=>r.id===id);
      dialog("還原整個工作台",`<p>將以 ${esc(date(row.time))} 的備份取代這台主機的資料，影響所有連接中的裝置。原資料會留在本機。還原後全域停止、清除工作階段授權並停用排程。</p>
        <label>輸入版本編號 <code>${esc(id.slice(0,8))}</code> 確認<input name="confirm" required autocomplete="off" maxlength="8"></label>${password()}`,
        "確認還原",data=>request(key,{snapshot:id,...data},"確認還原"));
    }else if(key==="disconnect"){
      dialog("中斷 Google Drive",`<p>所有分頁都會鎖定備份庫，並停止自動備份。雲端版本會保留。</p>`,"中斷連接",()=>request(key,{},"中斷連接"));
    }else if(key==="backup"||key==="history"){
      return request(key,{},key==="backup"?"正在建立加密備份":"正在讀取歷史版本");
    }
    if(modal.open){
      const editor=$("#editor");
      modal.addEventListener("close",()=>editor.reset(),{once:true});
    }
  }
  async function pulse(){
    if(document.hidden||polling||pending)return;
    polling=true;
    try{
      const result=await api("sync/pulse",{device});
      if($("#sync-online"))$("#sync-online").textContent=result.online+" 個活躍分頁";
      if(!modal.open&&!streaming&&!savingModel&&!state.running&&!$("#work-content").contains(document.activeElement)){
        if(change&&change!==result.change&&taskUI.route!=="library/grok"){
          const top=chat.scrollTop, reading=chat.scrollHeight-chat.clientHeight-top>50;
          await load();
          if(reading)chat.scrollTop=top;
        }else if(taskUI.route==="sync")await render($("#work-content"),version,"sync",false);
        change=result.change;
      }
    }catch(e){
      if(e.message.includes("重新整理"))notify(e.message);
    }finally{polling=false;}
  }
  function watch(){
    pulse();
    setInterval(pulse,8000);
    document.addEventListener("visibilitychange",pulse);
  }
  return {render,act,watch};
})();
