# Doremi 系統架構與資料流

[使用指南](../README.md) · [設定個別模型](BOT_MODELS.md) · [協作與排程](COLLABORATION.md) · [備份與還原](MAINTENANCE.md)

Doremi 是單人自架的多 Bot 工作台。每套安裝由一個 Python 服務管理 Bot、對話、協作和排程，以 SQLite 保存工作資料。每個 Bot 有自己的識別碼、角色、指示、私人記憶與模型偏好。服務在每次請求時組合這些資料，同一套工作台共用登入授權、用量紀錄及執行狀態。

[部署與連線](#部署與連線) · [程式分工](#程式如何分工) · [模型設定](#模型設定與執行紀錄) · [請求流程](#一次請求如何執行) · [記憶與資料範圍](#哪些資料會送給模型) · [中斷處理](#持久資料與中斷處理) · [開發驗證](#開發驗證)

## 部署與連線

```mermaid
flowchart TB
    browser["個人電腦上的瀏覽器"]
    browser -->|本機連線| appL["本機電腦<br/>Doremi 服務"]
    browser -->|SSH 通道| appV["個人 Linux VM<br/>Doremi 服務"]
    appL --> dbL[("本機 SQLite")]
    appL -->|HTTPS| ai["OpenAI 登入與模型服務"]
    appV -->|HTTPS| ai
    appL -->|本機 agy| google["Google Antigravity 代理服務"]
    appV -->|VM 上的 agy| google
    appV --> dbV[("VM 上的 SQLite")]
```

圖中是兩種擇一使用的部署方式。瀏覽器都開啟 `http://127.0.0.1:8751/`。切換前先停止本機服務或中斷既有通道，避免占用同一個連接埠。

| 項目 | [本機電腦](INSTALL_LOCAL.md) | [個人 Linux VM](INSTALL_VM.md) |
|---|---|---|
| 誰執行工作 | 安裝程式在個人電腦啟動 `app.main` | VM 上的 [systemd 使用者服務](../deploy/doremi.service)執行 `app.main` |
| 資料庫 | 安裝目錄下的 `runtime/state.sqlite3` | `~/chatgpt-bot/runtime/state.sqlite3` |
| 連線中斷 | 關閉分頁後服務仍可工作，主機休眠或服務停止時排程不會觸發 | SSH 通道關閉後，仍在運作的 VM 服務可繼續工作 |
| 重新啟動服務 | 保留資料，重新登入並確認用量 | 同左，另需建立 SSH 通道才能操作網頁 |

各安裝使用獨立的 SQLite，可選擇性同步 Bot 資料。服務只監聽回環位址，請勿公開 8751。**能連到工作台的人即使沒有登入 ChatGPT，也能讀寫工作資料。** ChatGPT 登入負責模型授權，個人電腦與 VM 的存取權限須由使用者管理。

### 多裝置與雲端備份

「連接既有工作台」只做 SSH 本機轉送。各瀏覽器共用主機的訂閱工作階段、執行鎖與資料庫，分頁透過 `/api/sync/pulse` 檢查資料庫異動。工作台編號獨立於訂閱的主機註冊資料。共用同一台主機不需要 GitHub。

各自安裝時，GitHub 同步使用 GitHub REST API 操作專用私人儲存庫的預設分支。主機從 SQLite 讀取指定欄位，依 Bot、記憶層和 Skill 組合版本資料。主機以 Scrypt 從密碼與隨機鹽值導出金鑰，每次提交用新的隨機 nonce，以 AES-GCM 加密且綁定儲存庫 ID 與分支。只有 `doremi-v1.bin` 進入 Git。`runtime/github-sync.json` 保存最近一次的儲存庫 ID、分支、提交 SHA 和本機識別碼對照。工作台不持久保存同步密碼、衍生金鑰或 GitHub 權杖。

連接後先檢查擁有者、私有性及儲存庫身分。已配對的主機讀取上次提交作為共同版本，確認新提交延續其歷史。比較本機、共同版與遠端，將不同項目的變更合併。遇衝突則以版本和內容摘要綁定使用者的選擇。合併前檢查範圍、格式和 SQLite 約束，提交時提供舊檔案的 blob SHA。網路操作期間不持有資料庫交易。套用前重讀本機，透過 `profiles.edit` 寫入並重建 Markdown。如果遠端提交已成功而本機寫入中止，保留舊基準，下一次重新比對。版本回復會提交新版本。

GitHub 與 Google Drive 共用同步操作鎖。兩者分別持有連線和排程。完整還原會清除 GitHub 比對基準，本機維護還原 SQLite 也會清除。

[同步中心](SYNC.md)使用 Google 桌面 OAuth、PKCE、一次性 state 及瀏覽器 Cookie。主機以 `drive.file` 存取應用程式檔案。首次連接下載指定版本的 Restic 和 rclone，核對封裝檔 SHA-256，呼叫前再檢查執行檔。權杖與密碼只留在服務及其備份子程序，重啟後須重新授權。

備份時暫停一般寫入及定時任務觸發，建立一致的 SQLite 快照，複製工作區並建立 SHA-256 清單。完成快照後解除寫入限制，以 Restic 加密、經 rclone 上傳，從版本清單確認新編號。清理舊版需另外開啟，限定本主機和工作台標記。

還原時暫停其他工作，在暫存目錄檢查 Restic 內容、必要檔案、清單、資料表欄位、觸發器、SQLite 完整性與外鍵。合併用量、停用排程、撤銷工具權限、全域停止，重建 Agent 檔案後才替換。`runtime/.restore-pending` 記錄操作，替換失敗時回復舊檔，程序中斷時於下次開啟資料庫前回復。還原完成後清除服務授權、輪替 CSRF，其他分頁須重新整理。

## 程式如何分工

| 責任 | 程式入口 | 關鍵行為 |
|---|---|---|
| GitHub 同步 | [gitsync.py](../app/gitsync.py)、[gitdata.py](../app/gitdata.py)、[github.py](../app/github.py)、[github.js](../app/static/github.js) | 工作階段、三方合併、衝突選版、加密儲存與歷史版本 |
| 同步中心 | [sync.py](../app/sync.py)、[drive.py](../app/drive.py)、[snapshots.py](../app/snapshots.py) | Google Drive 登入、排程、加密備份及還原 |
| 安裝及維護 | [gui.py](../tools/gui.py)、[install.py](../tools/install.py)、[maintenance.py](../tools/maintenance.py) | 選擇執行位置、啟動本機服務或建立 SSH 通道，管理本機備份、還原與更新 |
| 工作台介面 | [workspace.html](../app/workspace.html)、[workspace.js](../app/static/workspace.js) | 顯示 Bot 及目前模型，收集使用者確認，接收聊天串流並更新任務狀態 |
| 網頁與 API | [main.py](../app/main.py)、[api.py](../app/api.py) | 啟動 FastAPI、掛載靜態檔案與 `/api` 路由，檢查請求來源及 CSRF，管理排程和工作生命週期 |
| Bot 與直接對話 | [workspace.py](../app/workspace.py) | 管理角色、專案、記憶、模型偏好，組合直接對話內容及保存回合 |
| 調度、群聊與排程 | [tasks.py](../app/tasks.py)、[operations.py](../app/operations.py)、[discussion.py](../app/discussion.py) | 檢查團隊與模型，拆解和執行步驟，記錄依賴、交付、群組發言及排程觸發 |
| 訂閱與用量 | [subscription.py](../app/subscription.py)、[limits.py](../app/limits.py)、[control.py](../app/control.py) | 取得本次授權與可選模型，檢查請求上限，處理模型串流與全域停止 |
| Gemini 代理 | [gemini.py](../app/gemini.py) | 探測官方 CLI、檢查登入與方案用量、列出 Gemini 模型、派送完整工作並檢查結果 |
| Agent 檔案 | [profiles.py](../app/profiles.py) | 將 Bot 工作指示、私人記憶和各層 Skill 同步為 Markdown，提供編輯與版本衝突檢查 |
| 資源與匯入 | [library.py](../app/library.py)、[desks.py](../app/desks.py)、[grok.py](../app/grok.py) | 管理 Skill 版本、專案檔案、私人工作檔、Bot 範本及 Grok 匯入 |
| 工具與通知 | [actions.py](../app/actions.py)、[codex_review.py](../app/codex_review.py)、[notifications.py](../app/notifications.py) | 核對工具授權及逐筆審批，執行獲准的操作，記錄可回到原工作項目的站內通知 |

## 模型設定與執行紀錄

`SubscriptionCheck.catalog()` 合併兩邊已連接的模型，`ready=True` 只回傳已完成個別費用確認的模型。ChatGPT 的訂閱驗證和 Codex 審查仍只使用 ChatGPT 授權。Gemini 識別碼為 `agy:` 加上 `agy models` 列出的 Gemini 代號。`GET /api/bots` 回傳這次可使用的 `models`、工作台的 `current_model`，以及每個 Bot 的 `preferred_model`。畫面顯示名稱，後端以識別碼核對。

| 決定時機 | 設定與資料來源 | 實際行為 |
|---|---|---|
| 設定工作台預設 | `POST /api/model` 寫入 `model_preference.model` | 尚未選過時取清單第一個。已儲存的模型若失效，等使用者重選 |
| 設定個別 Bot | `POST /api/bots/{bot_id}/model` 寫入 `bots.preferred_model` | 空字串表示沿用預設。指定值失效時不會自動退回預設 |
| 開始或繼續協作、發送群聊 | `model` 與 `bot_models` | 依各 Bot 設定時，前端送出參與者 ID 到模型 ID 的對照表，`model` 為主助理的模型。統一選用時，對照表為空或省略，全部使用 `model` |
| 建立自動排程 | `routines.model` 與 `routines.bot_models` | 保存當時確認的模型，觸發時核對可用性。只有建立待辦的排程不預先指定模型 |
| 提交程式審查 | `tool_requests.model` | 以申請中指定的模型送審，核准時再次核對，不跟著後續偏好變更 |

`workspace.prepare_turn` 在直接對話送出前重新計算這個 Bot 應使用的模型。協作使用 `tasks.verify_models` 比對確認畫面上的對照表，初次規劃要核對整個候選團隊，規劃完成後手動繼續只核對未完成步驟的成員。設定與確認內容不一致時，須重新核對，不會悄悄換用別的模型。

**追查實際執行時，請看回合或步驟。** `turns.model` 記錄直接對話的模型。`tasks.model` 保存該次啟動的主助理模型或統一選擇。各步驟開始時寫入 `task_steps.model`，不同執行次數可在 `task_events` 依 `attempt`、`position` 和 `status` 追查。舊版未記錄模型的步驟可能留空，不宜用目前的偏好推算。

## 一次請求如何執行

### Gemini 代理

`POST /api/gemini/connect` 需要使用者確認個人方案及費用保護。服務檢查 `agy login --status`、`agy usage --json` 和 `agy models`。用量查詢只能排除不提供此功能的模式，無法證明帳號等級。工作台只在記憶體保留登入狀態輸出的雜湊及模型清單。若 CLI 未回報身分，雜湊無法辨識換帳號，切換前必須先中斷。`POST /api/gemini/disconnect` 會撤銷所有用到 Gemini 的排程授權，CLI 登入由 Google 管理。

每次工作重新檢查登入狀態，在空白暫存目錄啟動一次[官方 headless CLI](https://antigravity.google/docs/cli/headless/)，透過標準輸入交付完整 Bot 工作，不續用先前 CLI 會話。子程序只繼承必要環境變數，固定指定模型，透過[單次設定](https://antigravity.google/schemas/v1/settings.json)關閉 AI Credits、禁止檔案、命令、網頁和 MCP 操作。這些是代理權限設定，沒有作業系統層級的隔離，仍需信任主機與 CLI 的全域設定。

只有模型相符、無工具步驟且收到成功結果才回傳完整文字，並記錄可取得的 tokens。每次代理工作預留一次本機計數，代理內部推論次數由 Google 控制。取消時終止子程序，失敗時不轉送至另一服務。CLI 可能獨立保存紀錄，Doremi 的備份及刪除不涵蓋這些檔案。

### 直接對話

1. 使用者送出訊息。`POST /api/bots/{bot_id}/chat` 檢查工作台狀態、授權、模型和目前工作，再核對 Bot、專案及模型設定。
2. `workspace.prepare_turn` 組合角色指示、適用記憶、近期成功對話與新訊息，在 `turns` 建立執行中紀錄。
3. `limits.reserve` 檢查並預留一次請求。通過後，服務使用本次授權呼叫模型，將回覆片段透過 `application/x-ndjson` 傳回瀏覽器。
4. 後端定期保存回覆片段，結束時記錄狀態、回覆、可取得的請求識別碼及用量。關閉分頁無法取消後端工作，請使用停止按鈕。

### 主助理委派

以下沿用[模型配置範例](BOT_MODELS.md#四個-bot-的配置範例)，工作台預設為 A，Engineer 固定使用 B。假設主助理選了三位成員，前兩步互不依賴，QA 需要兩份成果，並已勾選平行執行。

```mermaid
flowchart TB
    start["使用者確認團隊與模型"] --> plan["Primary · A<br/>規劃分工"]
    plan --> valid{"成員與依賴有效？"}
    valid -->|否| halt["停止並記錄原因"]
    valid -->|是| batch["整批檢查與預留兩次請求"]
    batch -->|上限不足| halt
    batch -->|通過| research["Research · A<br/>整理需求"]
    batch -->|通過| engineer["Engineer · B<br/>提出方案"]
    research --> qa["QA · A<br/>核對兩份成果"]
    engineer --> qa
    qa --> summary["Primary · A<br/>彙整所有成果"]
    summary --> done["保存報告與活動紀錄"]
```

- **規劃**由主助理提出 JSON 分工。`tasks.assign` 只接受候選名單中的 1 至 3 位成員，每位最多一次。依賴只能指向更早的步驟。後端負責核對與排程，成員無法再委派。
- **執行**由 `tasks.execute` 挑選前置成果都已完成的步驟。工作台同時只執行一項工作。開啟平行執行後，單一任務內每批最多兩個步驟。圖中只放大第二批的檢查，規劃、QA 與彙整送出前也都要檢查用量。
- **交付**時，各成員只拿到指定的前置成果。主助理拿到所有成員的成果後彙整。上例合計五個工作步驟，A 四次、B 一次。若主助理只挑一位成員，則為三次。
- **群組聊天**沿用同一套任務執行機制，省略規劃。依 `@` 點名或勾選順序建立最多 5 輪 `reply` 及一次 `summary`，單獨點名主持人只建立 `summary`。每步可參考先前發言，前置成果平分 12,000 字預算。請求上限先限制完整輪數，執行中再於 `limits.reserve` 原子檢查累計次數。
  - `rooms.team` 相容舊版名單陣列。新版同時保存名單版本、來源 Bot 及授權紀錄副本。儲存成員時遞增版本，後續請求僅取授權副本與本版已完成討論，拒絕過期分頁及舊版續跑。
  - 轉成自主任務時，伺服器核對討論完成狀態、版本、專案和參與者，從彙整步驟複製最多 12,000 字到 `resources.discussion`，保留群組及討論 ID。模型輸出不能授予工具權限。

### 自主任務與工具迴圈

1. `POST /api/agent-tasks` 建立單一 Bot 步驟，保存指定輸入快照。一般協作也可在開始時指定執行者。後端驗證當前 Bot、專案、模型、待完成步驟和單次同意。SQLite 記錄執行者與授權事件，實際權限只供這次執行使用。
2. [tasks.py](../app/tasks.py) 對每個授權步驟建立獨立暫存目錄。[agent.py](../app/agent.py) 限制每輪一個 JSON 動作，首輪要附計畫。第一輪沿用步驟預留額度，之後逐輪預留，收到完整回覆才執行。超限、授權失效及非法動作會停止。
3. 檔名映射至服務產生的檔案，禁止任意路徑和指令。統計與 JSON 整理僅能呼叫固定本機子程序。工具結果送回同一執行者，驗收失敗可在剩餘輪數內修正。詳見[驗收規則](AGENT_TASKS.md)。
4. 驗收時重新讀取檔案。通過後保存主機副本與 `agent_artifacts` 內容。下游只收到文字交接及交付檔名，不能讀取另一位執行者的目錄。停止後保留已完成的成果，未完成步驟要重新授權。

### Agent 檔案與 Skills

`GET /api/bots/{bot_id}/profile` 回傳兩份 Markdown 與內容版本，儲存時以 `POST` 核對版本和 Bot 工作狀態。`AGENT.md` 對應 `bots.instructions`，`MEMORY.md` 對應 `memories.bot_id`。一般記憶編輯、範本和 Grok 匯入共用相同資料。SQLite 為準，服務不會執行或採用手動放入目錄的指令。

```text
runtime/agents/
  <Bot UUID>/
    AGENT.md
    MEMORY.md
    skills/<Skill UUID>/SKILL.md
    workspace/<本次步驟暫存目錄>/
  projects/<專案名稱雜湊>/skills/<Skill UUID>/SKILL.md
  global/skills/<Skill UUID>/SKILL.md
```

服務啟動時依資料庫重建 Markdown。`.managed` 記錄相對路徑與內容摘要，日常編輯只寫入有變更的檔案。刪除 Bot 會連動刪除其私人 Skills 與受管理檔案。工作工具只能存取本次步驟內對應到的檔案，不會讀取上層設定檔。

`skills` 在各範圍內限制重名，`skill_versions` 保留名稱、適用時機與指示。舊版流程以原識別碼轉入全域層。手動指定時 `library.snapshot` 保存內容副本。自主選用時 `library.candidates` 只傳送執行者可見的啟用流程摘要，同名依私人、專案、全域排序。模型第一輪可回傳 `load_skill`。伺服器驗證識別碼、版本及可見性後，將指示附加到該步驟後續請求。活動紀錄保留範圍、名稱與版本。私人流程正文不放進團隊共用資源，交接成果仍可能反映流程內容。

### 定時排程

`operations.monitor` 在服務內約每兩秒檢查一次到期排程。系統在同一筆 SQLite 交易內更新下一次時間、建立符合條件的待辦並寫入 `routine_runs`。以排程 ID 和原定時間識別每次觸發，錯過多個週期只補一筆。

自動執行還需要本次登入的個別授權、可用模型、空閒工作台，且延遲須小於 60 秒。任一條件不符時只保留待辦。成員已不符合條件時會記錄原因並停用排程。全域停止期間不觸發排程。詳見[排程操作與恢復](COLLABORATION.md#定時排程)。

## 哪些資料會送給模型

| 路徑 | 帶入的資料 | 排除或限制 |
|---|---|---|
| 直接對話 | 角色與工作指示、全域、同專案及私人記憶、新訊息、同一 Bot 同專案的近期成功對話 | 歷史最多 10 輪、合計 24,000 字。切換模型不會隔開同一 Bot 的歷史 |
| 協作與排程任務 | 目標、驗收條件、執行者角色與指示、全域與專案記憶、選定的資源副本、該步驟需要的交接內容 | 不讀取私聊與私人記憶。規劃時另附候選成員名稱與角色 |
| 自主執行 | 協作輸入、檔案清單、計畫、工具結果及授權選用的流程 | ChatGPT 執行。只有單 Bot 任務可另勾選自身私人工作檔副本及私人記憶 |
| 群組聊天 | 共用記憶、角色與指示、本輪訊息及之前的發言、同一群組近期討論 | 送出時固定最近 6 筆已完成紀錄，合計最多 12,000 字。私聊只帶入邀請時選取的副本 |
| Codex 程式審查 | 核准的程式文字及審查指示 | 逐筆核准，只審查文字。詳見[審查流程與限制](CODEX_REVIEW.md) |

`bots.group_name` 只用來整理清單。私人記憶由 `memories.bot_id` 隔開，專案記憶以 `shared_memories.project` 的非空名稱精確比對，空名稱代表全域。兩位未加入專案的 Bot 可以協作，能共用的記憶只有全域層。Bot 私人工作檔不會自動送出，若需團隊使用，先[複製到專案](LIBRARY.md#使用-bot-工作區)再選入任務。

[從 Grok 匯入](LIBRARY.md#從-grok-bot-匯入)由使用者提供 JSON。`grok.py` 先核對筆數和格式、預覽接收者，再於確認時重新驗證並整批寫入。`grok_sources` 保存來源名稱與 Bot 的對應，匯入記憶寫入私人層。這個流程不連接 Grok 帳號，也不會取得來源模型或登入授權。

## 持久資料與中斷處理

| 保存位置 | 保存內容 | 服務重啟後 |
|---|---|---|
| 程序記憶體 | 登入權杖、模型清單、用量確認、本次排程授權、工作鎖與執行中的工作 | 重新登入並確認用量，需要自動執行的排程要重新授權 |
| `runtime/state.sqlite3` | Bot、模型偏好、記憶、對話、任務、資源、排程、工具、通知、用量與全域停止狀態 | 保留資料。未完成的執行中對話及任務標為中斷，不自動重送 |
| `runtime/registration.json`、`runtime/checks.jsonl` | 這台主機的註冊資料與訂閱驗證紀錄 | 留在原主機，不含在圖形介面的資料庫備份中 |
| `runtime/agents/` | Bot 與 Skill 的明文 Markdown、各步驟暫存目錄 | 從資料庫同步受管理檔案，直接修改的內容可能被覆寫 |
| `runtime/workspaces/` | 手動匯出及自主執行交付的檔案副本 | 同步中心會一併還原，本機維護的資料庫備份不含這些檔案 |
| `runtime/sync.json`、`runtime/drive-tools/` | 主機編號、上次備份時間、復原路徑及備份工具 | 留在主機，不隨備份移轉 |

Google Drive 備份已加密。本機資料庫、暫存、原資料副本與本機維護備份均為明文。請限制所在目錄的存取，勿提交至版本庫或放入安裝包。程式啟動時會補齊缺少的資料表與欄位，請勿讓兩個服務實例共用同一份資料庫。升級或搬移前請先看[資料與備份](../README.md#資料與備份)。

### 用量和停止行為

- **本機上限**以請求次數計算。`limits.reserve` 在同一筆交易檢查工作台每日、各 Bot 每日及單一任務累計上限。平行批次中只要有一項超限，整批不送出。已預留的請求即使中途取消，仍會列入本機計數。
- **本機還原**由 [usage_store.py](../app/usage_store.py) 在暫存資料庫合併請求紀錄，以 `request_uid` 去重並保留較嚴格的上限。舊版紀錄依日期、原本的列號、Bot 與任務識別碼補上識別值。通過驗證後才替換本機資料庫。
- **方案額度或授權受限**時停止工作，沒有自動重送、購買 Credits 或切換 API Key 的路徑。用量確認記錄使用者的選擇，無法代替帳號端的費用設定。實際扣抵請依[登入與用量指南](../README.md#使用工作台)核對。
- **暫停任務**保留已完成成果。手動繼續會增加執行次數，舊的未完成內容保存在 `task_fragments` 供查閱。取消的任務無法繼續。
- **全域停止**會取消執行中的工作、暫停排程並作廢待審申請。解除停止只解除封鎖，後續操作需另行確認。已發出的請求仍可能計入用量。
- **審批中心的工具執行**需要 Bot 的工具權限與使用者的逐筆核准。記憶、模型輸出及排程不能直接核准工具。可離線產生的 Codex 交接單與使用模型的程式審查，詳見[審批中心](TOOLS.md)。

## 開發驗證

從專案根目錄執行。測試使用臨時資料庫與模擬模型，無需登入個人帳號。

```sh
uv run --locked --python 3.13 python -m pytest -q tests/test_bot_models.py tests/test_workspace.py tests/test_tasks.py tests/test_operations.py tests/test_limits.py
uv run --locked --python 3.13 --with PySide6-Essentials==6.10.2 --with playwright python -m pytest -q -ra
```

[Gemini 測試](../tests/test_gemini.py)以本機模擬 CLI 核對授權、選單、混合委派、排程與中斷。[個別模型測試](../tests/test_bot_models.py)核對設定保留、過期分頁、平行步驟、手動繼續、群組及排程。完整測試包含圖形安裝程式。[草稿測試](../tests/test_drafts.py)使用 Playwright 與本機 Chromium 或 Chrome，缺少瀏覽器或套件時會略過。這些測試不驗證個別帳號的實際模型資格、費用扣抵或遠端 VM 常駐能力。
