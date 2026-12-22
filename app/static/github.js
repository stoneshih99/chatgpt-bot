"use strict";
const githubUI=(()=>{
  const esc=value=>escapeHTML(value);
  const scope=g=>[g.scope.bots?`指定 ${g.scope.bots.length} 個 Bot`:"全部 Bot，含新增的 Bot、主助理與預設模型",
    g.scope.shared?"含所有專案與全域記憶、Skills":"只含私人記憶與私人 Skills"].join(" · ");
  function draw(info,button,busy,date){
    const g=info.github, linked=!!g.repo;
    const btn=(key,label,style="",id="")=>button("github/"+key,label,style,id);
    const status=!linked?"尚未連接":g.review?(g.conflicts?`${g.conflicts} 項衝突`:"待確認"):g.error?"同步暫停":"已連接";
    const versions=g.history.map((item,i)=>`<div class="sync-version">
      <div><strong>${esc(date(item.time))}</strong><small>${esc(item.id.slice(0,8))}</small></div>
      ${i===0?"最新版本":btn("revert","回復此版","",item.id)}</div>`).join("");
    return `<section class="sync-backup github">
      <div class="sync-line"><h2>${icon("link")}GitHub</h2>
        <span class="sync-tag${linked&&!g.error&&!g.review?" ready":""}">${status}</span>
        ${linked?btn("disconnect","中斷連接","sync-right"):""}</div>
      ${linked?`<p><strong>${esc(g.repo)}</strong><small>${scope(g)}</small></p>`:
        `<p>在自己的私人儲存庫同步 Bot 設定、AGENT.md、記憶與 Skills。內容先在主機加密。對話、任務與工作區檔案由 Google Drive 備份。</p>`}
      ${busy&&busy.startsWith("GitHub")?`<p class="sync-note" role="status">${esc(busy)}，請稍候…</p>`:""}
      ${g.error?`<p class="sync-warning" role="alert">${esc(g.error)}${linked?" 自動同步暫停，請重新同步。":""}</p>`:
        g.note?`<p class="sync-note" role="status">${esc(g.note)}</p>`:""}
      <div class="sync-line sync-actions">${!linked?btn("connect","連接 GitHub","solid"):
        (g.review?btn("review",g.conflicts?"處理衝突":"確認範圍","solid"):"")+
        btn("run",g.review?"重新比對":"立即同步",g.review?"":"solid")+
        (!g.review?btn("auto",g.auto?"停用自動同步":"啟用自動同步")+btn("history","版本紀錄"):"")}</div>
      ${linked?`<div class="sync-status">
        <div><small>最近同步</small>${g.last?esc(date(g.last*1000)):"尚未同步"}</div>
        <div><small>自動同步</small>${!g.auto?"已停用":g.due?"每分鐘檢查":"暫停中"}</div>
        <div><small>本機同步版本</small><code>${esc(g.head.slice(0,8))||"尚無版本"}</code></div>
        </div>`:""}
      ${versions&&!g.review?`<h3>GitHub 版本紀錄</h3><small>最近 30 筆 · 回復會建立新提交，並同步到其他工作台。</small>${versions}`:""}
    </section>`;
  }
  function connect(send){
    dialog("連接 GitHub",`<p>僅使用你擁有的專用私人儲存庫。權杖與密碼只留在主機記憶體，服務重啟後需重新輸入。</p>
      <label>連接方式<select name="mode">
        <option value="join">加入已有 Doremi 同步檔的儲存庫</option>
        <option value="initialize">初始化現有空白私人儲存庫</option>
        <option value="create">建立新的私人儲存庫</option></select></label>
      <label>儲存庫名稱<input name="name" placeholder="doremi-sync" required maxlength="100" autocomplete="off"></label>
      <label>GitHub Fine-grained token<input type="password" name="token" required minlength="10" maxlength="512" autocomplete="off"></label>
      <p><a target="_blank" rel="noreferrer" href="https://github.com/settings/personal-access-tokens/new">建立權杖 ↗</a>　建議只授權這個儲存庫，Contents 設為讀寫。<span id="gh-create" hidden>由工作台建立儲存庫需額外的建立權限和新庫讀寫權限。</span></p>
      <label>同步密碼<input type="password" name="password" required minlength="12" maxlength="256" autocomplete="off"></label>
      <div id="gh-init" hidden>
        <label>再次輸入同步密碼<input type="password" name="repeat" minlength="12" maxlength="256" autocomplete="new-password"></label>
        <p>至少 12 字，請另外保存。密碼遺失無法解密。初始化後同步範圍固定。</p>
        <label>同步範圍<select name="scope"><option value="all">全部 Bot，含日後新增、主助理與預設模型</option><option value="selected">只同步指定 Bot</option></select></label>
        <div id="gh-bots" hidden>${state.bots.map(b=>`<label class="check"><input type="checkbox" name="bot" value="${esc(b.id)}">${esc(b.name)}</label>`).join("")}</div>
        <label class="check"><input type="checkbox" name="shared">同時同步所有專案與全域的記憶、Skills</label>
      </div>
      <label class="check"><input type="checkbox" name="auto" checked>連接期間自動提交、推送與拉取。遇到衝突或錯誤即暫停。</label>`,
      "連接",data=>{
        const args={name:data.name.trim(),token:data.token,password:data.password,mode:data.mode,auto:!!data.auto};
        if(data.mode!=="join"){
          const bots=data.scope==="all"?null:[...document.querySelectorAll("#gh-bots input:checked")].map(i=>i.value);
          if(bots&&!bots.length)throw Error("請至少選擇一個 Bot。");
          if(data.password!==data.repeat)throw Error("兩次同步密碼不相同。");
          args.repeat=data.repeat;
          args.scope={bots,shared:!!data.shared};
        }
        return send("connect",args,"GitHub 連接中");
      });
    const form=$("#editor");
    form.onchange=()=>{
      const mode=form.elements.mode.value, init=mode!=="join";
      $("#gh-init").hidden=!init;
      form.elements.repeat.required=init;
      form.elements.repeat.disabled=!init;
      $("#gh-bots").hidden=form.elements.scope.value!=="selected";
      $("#gh-create").hidden=mode!=="create";
      form.querySelector("button[type=submit]").textContent=mode==="create"?"建立私人儲存庫並推送":init?"初始化並推送":"連接並比對";
    };
    form.onchange();
  }
  function showValue(value){
    if(value==null)return "（不存在）";
    if(typeof value==="string")return value||"（空白）";
    return JSON.stringify(value,null,2);
  }
  async function review(g,send){
    const record=await api("sync/github/review");
    if(record.review!==g.review)throw Error("資料已變更，請重新比對。");
    const rows=record.conflicts.map((item,i)=>`<div class="gh-conflict"><strong>${esc(item.label)}</strong>
      <small>本機</small><pre>${esc(showValue(item.local))}</pre>
      <small>GitHub</small><pre>${esc(showValue(item.remote))}</pre>
      <details><summary>共同版本</summary><pre>${esc(showValue(item.base))}</pre></details>
      <label>保留哪一版<select name="${i}" required><option value="">請選擇</option><option value="local">本機</option><option value="remote">GitHub</option></select></label>
      </div>`).join("");
    dialog(record.conflicts.length?"處理同步衝突":"確認同步範圍",`<p>${esc(g.repo)}<br>${scope(g)}</p>
      ${g.joining?`<p>首次加入會配對同名 Bot，並雙向合併範圍內的資料。確認後，本機獨有的項目也可能上傳。</p>
        <p>本機 · ${esc(record.local.join("、")||"無")}<br>GitHub · ${esc(record.remote.join("、")||"無")}</p>`:""}
      ${rows?"<p>逐項選擇保留版本。其餘變更會一起合併並同步至其他裝置。</p>":""}${rows}`,
      "確認並同步",choices=>send("run",{review:record.review,choices},"GitHub 合併中"));
  }
  async function act(key,id,g,request){
    const send=(action,data,label)=>request("github/"+action,data,label);
    if(key==="connect")connect(send);
    if(key==="review")await review(g,send);
    if(key==="run")return send("run",{},"GitHub 雙向同步中");
    if(key==="auto")return send("auto",{enabled:!g.auto},"GitHub 設定中");
    if(key==="history")return send("history",{},"GitHub 讀取版本中");
    if(key==="revert"){
      dialog("回復 GitHub 版本",`<p>將以 ${esc(g.repo)} 的歷史內容建立新提交，取代同步範圍內的目前資料。其他裝置下次同步也會收到變更。舊版未包含的 Bot 會在本機封存，對話與工作檔會保留。</p>
        <label>輸入版本編號 <code>${esc(id.slice(0,8))}</code> 確認<input name="confirm" required maxlength="8" autocomplete="off"></label>`,
        "回復為新版本",data=>send("revert",{version:id,head:g.head,confirm:data.confirm},"GitHub 回復中"));
    }
    if(key==="disconnect")dialog("中斷 GitHub",`<p>清除主機上的 GitHub 授權與同步密碼，並停止自動同步。兩端資料及本機上次同步版本會保留。</p>`,
      "中斷連接",()=>send("disconnect",{},"GitHub 中斷連接中"));
    if(modal.open){
      const form=$("#editor");
      modal.addEventListener("close",()=>{form.reset();form.remove();},{once:true});
    }
  }
  return {draw,act};
})();
