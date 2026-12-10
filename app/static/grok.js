"use strict";
const grokUI=(()=>{
  const esc=value=>escapeHTML(value);
  function summary(plan){
    const coverage={complete:"來源標示完整名單",partial:"僅部分名單",single:"單一 Bot"}[plan.coverage];
    const changed=plan.created||plan.added;
    return `<h3>匯入預覽 · ${coverage}</h3>
      <p>本份共 ${plan.agent_count} 位 Agent，將新增 <b>${plan.created} 位 Bot</b>、<b>${plan.added} 則私人記憶</b>。</p>
      ${plan.missing?`<p class="grok-warn">${plan.missing} 位未提供記憶，可稍後用「單一 Bot 補匯」詢問。</p>`:""}
      ${plan.agents.map(a=>`<details class="grok-row"><summary>
        ${esc(a.source)}${a.source!==a.target?" → "+esc(a.target):""}
        <small>${a.id?"已對應":"新建"} · ${a.missing?"記憶未知":"新增 "+a.notes.length+" 則"}${a.skipped?" · 略過重複 "+a.skipped+" 則":""}</small>
        </summary><p>${esc(a.role)} · ${a.id?"保留原角色、工作指示及狀態":"新 Bot 不加入專案"}</p>
        ${a.status!=="active"?'<p class="grok-warn">接收的 Bot 目前已暫停或封存。</p>':""}
        ${a.instructions?`<p><b>工作指示</b>　${esc(a.instructions)}</p>`:""}
        ${a.notes.map(n=>`<p><b>${esc(n.category)}</b>　${esc(n.text)}</p>`).join("")}</details>`).join("")}
      ${changed?`<form id="grok-confirm"><label><input type="checkbox" required> 我已核對每個接收者、工作指示及記憶，確認可匯入且不含機密。</label>
        <button class="solid" type="submit">確認匯入</button></form>`:"<p>目前沒有新資料可匯入。</p>"}`;
  }

  async function mount(container,download){
    container.innerHTML=`<section id="grok-import">
      <details class="grok-block" id="grok-inventory" hidden></details>
      <div class="grok-block"><h2>1　向 Grok Bot 取得資料</h2>
        <p>先在主 Bot 私聊貼上名單提示詞，再對照側欄和隱藏的 Bot。缺少記憶時，向該 Bot 個別補問。</p>
        <div class="lib-tools"><select aria-label="選擇提示詞" id="grok-mode">
          <option value="roster">Agent 名單與記憶</option><option value="agent">單一 Bot 補匯</option>
        </select><button class="solid" id="grok-copy" disabled>${icon("copy")}複製提示詞</button></div>
        <details id="grok-show"><summary>查看提示詞</summary><textarea aria-label="提示詞" rows="7" readonly></textarea></details>
      </div>
      <div class="grok-block"><h2>2　貼上回覆或選擇 JSON 檔</h2>
        <p>一次一份，最多 1 MiB。匯入只在這套工作台處理，不呼叫模型。請先移除機密與不希望保留的資料。</p>
        <textarea aria-label="Grok Bot 回覆" id="grok-text" rows="6" spellcheck="false" autocomplete="off" placeholder="在這裡貼上 Grok Bot 回傳的完整 JSON"></textarea>
        <input id="grok-file" type="file" accept=".json,application/json" hidden>
        <div class="lib-tools"><button id="grok-pick">選擇 JSON 檔</button>
          <div class="lib-actions"><button id="grok-save" disabled>${icon("download")}下載 JSON</button>
            <button id="grok-preview" class="solid">預覽匯入</button></div></div>
        <p class="error" id="grok-error" role="alert" hidden></p>
        <small>同名的本機 Bot 不會被覆蓋。補匯依原始名稱對應，僅新增不同文字的私人記憶。預覽後可下載含私人資料的 JSON，請妥善保管。</small>
      </div>
      <div class="grok-block" id="grok-result" aria-live="polite" hidden></div>
    </section>`;
    const find=s=>container.querySelector(s);
    const mode=find("#grok-mode"), prompt=find("#grok-show textarea"), copy=find("#grok-copy");
    const field=find("#grok-text"), file=find("#grok-file"), result=find("#grok-result");
    const save=find("#grok-save"), error=find("#grok-error"), preview=find("#grok-preview");
    async function inventory(){
      const rows=await api("library/grok"), box=find("#grok-inventory");
      box.hidden=!rows.length;
      box.innerHTML=`<summary>本機已匯入 ${rows.length} 位 Bot · 目前共 ${rows.reduce((n,r)=>n+r.count,0)} 則私人記憶</summary>
        <div class="lib-actions">${rows.map(r=>`<button data-bot="${esc(r.id)}">${esc(r.source)}${r.source===r.target?"":" → "+esc(r.target)} · ${r.count} 則</button>`).join("")}</div>`;
    }
    const showError=message=>{error.textContent=message;error.hidden=false;};
    function reset(){
      result.replaceChildren();result.hidden=true;error.hidden=true;save.disabled=true;save.onclick=null;
    }
    async function setPrompt(){
      const which=mode.value;
      copy.disabled=true;prompt.value="";
      try{
        const res=await fetch("/static/grok-"+which+".txt");
        if(!res.ok)throw new Error();
        const text=await res.text();
        if(mode.value===which){prompt.value=text;copy.disabled=false;}
      }catch{showError("提示詞無法載入，請重新整理。");}
    }
    mode.onchange=setPrompt;
    copy.onclick=async()=>{
      try{await navigator.clipboard.writeText(prompt.value);notify("已複製，請貼到 Grok Bot 私聊。");}
      catch{find("#grok-show").open=true;prompt.select();notify("請手動複製已選取的提示詞。");}
    };
    field.oninput=reset;
    find("#grok-pick").onclick=()=>file.click();
    file.onchange=async()=>{
      const selected=file.files[0];file.value="";
      if(!selected)return;
      reset();
      if(selected.size>1048576)return showError("檔案超過 1 MiB，請分批匯出。");
      try{field.value=new TextDecoder("utf-8",{fatal:true}).decode(await selected.arrayBuffer());reset();}
      catch{showError("請選擇 UTF-8 編碼的 JSON 檔。");}
    };
    preview.onclick=async()=>{
      reset();
      const text=field.value.trim();
      if(!text)return showError("請貼上回覆或選擇 JSON 檔。");
      if(new Blob([text]).size>1048576)return showError("內容超過 1 MiB，請分批匯出。");
      preview.disabled=true;
      try{
        const plan=await api("library/grok/preview",{text});
        if(text!==field.value.trim()||!container.isConnected)return;
        result.innerHTML=summary(plan);result.hidden=false;
        save.disabled=false;
        save.onclick=()=>download("grok-bots.json",text.replace(/^```(?:json)?\s*([\s\S]*?)\s*```$/i,"$1"));
        result.scrollIntoView({block:"nearest"});
        const form=find("#grok-confirm");
        if(!form)return;
        form.onsubmit=async e=>{
          e.preventDefault();
          if(text!==field.value.trim())return reset();
          const submit=form.querySelector("button");
          submit.disabled=field.disabled=preview.disabled=find("#grok-pick").disabled=true;
          try{
            const done=await api("library/grok/import",{text,digest:plan.digest,confirmed:true});
            field.value="";reset();
            result.innerHTML=`<h3>匯入完成</h3><p>新增 ${done.created} 位 Bot、${done.added} 則私人記憶。</p>
              <div class="lib-actions">${done.ids.map((id,i)=>`<button data-bot="${esc(id)}">查看 ${esc(plan.agents[i].target)}</button>`).join("")}</div>`;
            result.hidden=false;
            await load();
            await inventory();
          }catch(err){showError(err.message);error.scrollIntoView({block:"nearest"});}
          finally{submit.disabled=field.disabled=preview.disabled=find("#grok-pick").disabled=false;}
        };
      }catch(err){showError(err.message);}
      finally{preview.disabled=false;}
    };
    await Promise.all([setPrompt(),inventory()]);
  }
  return {mount};
})();
