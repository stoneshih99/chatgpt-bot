"use strict";
const notificationsUI=(()=>{
  const labels={
    completed:["任務已完成","check","查看任務"],failed:["任務失敗","x","查看任務"],
    blocked:["任務受阻","lock","查看任務"],interrupted:["任務已中斷","pause","查看任務"],
    BLOCKED_AUTH:["對話授權失效","lock","返回對話"],BLOCKED_QUOTA:["對話額度受限","lock","返回對話"],
    BLOCKED_LOCAL_LIMIT:["已達本機用量上限","lock","返回對話"],
    BLOCKED_ENVIRONMENT:["對話連線異常","link","返回對話"],
    approval:["工具等待審批","clock","前往審批中心"],tool_failed:["工具未完成","x","前往審批中心"],
    routine:["排程需要處理","clock","查看排程"]
  };
  const tools={mcp_stats:"MCP 文字統計",json_format:"JSON 整理",codex_handoff:"Codex 交接單",codex_review:"Codex 審查"};
  let entries=[],through=0;
  function entry(row){
    const [title,symbol,link]=labels[row.kind];
    const info=[row.goal,row.name,tools[row.tool],row.message];
    if(row.kind==="approval")info.push("期限 "+new Date(row.expires_at*1000).toLocaleString("zh-TW",{hour12:false}));
    return `<li class="notice-row ${row.read_at?"":"unread"}">
      <button class="notice-main" data-notice-action="open" data-id="${row.id}">
        <span class="notice-icon">${icon(symbol)}</span>
        <span class="notice-info"><b>${row.read_at?"":'<span class="notice-dot" aria-label="未讀"></span>'}${title}</b>
        <span>${escapeHTML(info.filter(Boolean).join(" · "))}</span>
        <small>${date(row.created_at)} · ${link}</small></span>
      </button>
      ${row.read_at?"":`<button data-notice-action="read" data-id="${row.id}">${icon("check")}標為已讀</button>`}
    </li>`;
  }
  async function render(container,seq){
    const data=await api("notifications");
    if(seq!==version)return;
    entries=data.notifications;
    through=data.through;
    const top=container.scrollTop;
    container.innerHTML=`<section class="notice-list">
      <div class="notice-controls"><h2>未讀 · ${data.unread}</h2>
        <button data-notice-action="refresh">重新整理</button>
        <button data-notice-action="all" class="solid" ${data.unread?"":"disabled"}>全部標為已讀</button>
      </div>
      ${entries.length?`<p class="muted">未讀優先，最多顯示 100 則。點選通知可查看來源。</p>
        <ul>${entries.map(entry).join("")}</ul>`:
        `<div class="board-guide"><div class="guide-icon">${icon("check")}</div><h2>目前沒有通知</h2>
          <p>任務結果、待審批申請、對話阻塞或排程異常會顯示在這裡。</p></div>`}
    </section>`;
    container.scrollTop=top;
  }
  async function act(key,id){
    if(key==="refresh")return load();
    if(key==="all"){
      await api("notifications/read",{through});
      return load();
    }
    const row=entries.find(item=>String(item.id)===id);
    if(!row||!["open","read"].includes(key))return;
    if(!row.read_at){
      try{await api("notifications/"+row.id+"/read",{});}
      catch(error){await load();throw error;}
    }
    if(key==="open"){
      if(row.task_id)return taskUI.act("view",row.task_id);
      if(row.bot_id)return taskUI.act("chat",row.bot_id);
      if(row.request_id||row.routine_id){
        await taskUI.act(row.request_id?"tools":"routines");
        const target=[...document.querySelectorAll(
          "#work-content [data-tool-action=review],#work-content [data-request],#work-content [data-schedule]"
        )].find(el=>(el.dataset.id||el.dataset.request||el.dataset.schedule)===(row.request_id||row.routine_id));
        if(target){
          if(target.tagName==="DETAILS")target.open=true;
          target.scrollIntoView({block:"center"});
        }
        return;
      }
    }
    return load();
  }
  return {render,act};
})();
