# 環境與驗證紀錄

盤點日期為 2026-12-10，時區 Asia/Taipei。目標是先確認單人本機環境能否僅使用既有 ChatGPT 訂閱。只讀取現有工具狀態，未建立雲端主機或排程。

## 本機與原生產品

| 項目 | 觀察結果與證據 | 尚未確認 |
|---|---|---|
| 工作目錄 | 初查為空目錄，沒有 Git 儲存庫。 | 尚未建立遠端或發布任何程式。 |
| Mac | `sw_vers`、`uname -sm` 回報 macOS 26.5.2、Darwin arm64。 | 休眠、斷電期間無法在本機執行。 |
| 執行環境 | Python 3.13.5、SQLite 3.49.1、uv 0.11.8、Node.js 26.6.0。 | 第一階段只使用 Python 與 uv。 |
| Codex | `codex --version` 為 0.169.0，`codex login status` 顯示以 ChatGPT 登入，`codex app-server --help` 可用。 | 新應用仍須單獨授權。未以 Codex 既有憑證發送請求。 |
| 訂閱 | 兩次實測前後的 Codex 唯讀用量查詢均顯示 Credits 餘額為 0。 | Codex 顯示的是帳號狀態，不能單靠餘額推算 Doremi 的帳單或用量。 |
| 原生 dot、Work | 已透過 ChatGPT 網頁版的私人 dot「Doremi」操作其雲端工作區，見下方常駐測試。 | 尚未驗證 Work 或自建平台與原生 dot 的橋接。 |
| Skills | 工作階段可讀 Codex 的 openai-docs 技能。 | 未確認 ChatGPT 原生 Skills 或跨應用同步。 |
| Scheduled Tasks | 原生排程工具的唯讀查詢成功。 | 未建立或觸發任何排程，未測定事件來源資格。 |
| 雲端 | Codex 可列出既有雲端環境設定。 | 設定清單無法證明存在可部署常駐服務的主機。 |

## 訂閱驗證

| 項目 | 狀態 | 依據 |
|---|---|---|
| 公開 OIDC 設定、簽章公鑰 | PASS | 本機以 HTTPS 讀取 OpenAI discovery 與 JWKS，均回傳 200。 |
| 本機啟動與畫面 | PASS | 首頁 HTTP 200，`lsof` 僅見 127.0.0.1:8751。隔離的 Chrome 測試檢查桌機及 375px 手機版，登入表單回傳 303，沒有在測試瀏覽器進行授權。 |
| OAuth 起始請求 | PASS | 首次申請因 UUID 缺少 URN 前綴遭拒。兩個回歸測試重現後修正，保留舊 UUID，正式授權端點以 HTTP 302 導向下一步。 |
| 官方登入與推論授權 | PASS | 已驗證 ID token、訂閱推論權限與帳號模型清單。已用同一次登入完成兩次 SIWC 推論。 |
| 費用設定人工核對 | PASS | 使用者於對話確認此應用不可使用 Credits，且自動購買未開啟。兩次紀錄皆為 `user_confirmed`。程式無法直接讀取官方計費開關或逐筆帳單。 |
| 真實模型回覆與兩個獨立輸入 | PASS | 本機頁面顯示 `CHECKED`，兩筆 `response.completed` 與頁面回覆一致。未使用 API Key。 |
| 官方請求 ID | BLOCKED | 本次兩筆紀錄的 `request_id` 都是 null。原始紀錄保持不變，不為補 ID 重送。 |
| 本機模擬測試 | PASS | 22 個測試，見 `tests/test_check.py` 與本機 `runtime/checks.xml`。包含範圍不足、錯誤身分、過期、未確認費用、串流中斷、重複送出、額度阻塞、主機格式與識別碼缺漏。 |

### 真實測試紀錄

2026-12-10（Asia/Taipei），本機 `runtime/checks.jsonl` 第 1、2 行。登入後先由本人送出 Research。之後本人回報已完成第二次測試，但檔案與重新載入的頁面均僅顯示第一筆。經本人確認費用保護後，助理於仍待送出的第 2 步提交一次 Engineer。再次核對共兩筆，兩組隨機碼各自符合預期。

| 時間 | 測試角色 | 模型 | 回報的總 tokens | 完成後狀態 |
|---|---|---|---:|---|
| 12:37:03 | Research | gpt-6.2-sol | 35 | READY |
| 12:39:20 | Engineer | gpt-6.2-sol | 33 | CHECKED |

兩次共 68 tokens。每次請求只包含各自的測試碼，沒有傳入另一個角色的訊息。這項測試尚未涵蓋長期記憶隔離、重啟恢復或跨 Bot 委派。

後續版本會分開保留本機送出的 `X-Client-Request-Id`、服務回傳的 `x-request-id` 與串流完成事件的回覆 ID。該變更已通過模擬測試，並於 Phase 2 重啟時套用。詳見 [OpenAI 請求追蹤說明](https://developers.openai.com/api/reference/overview/)。

服務在同一帳號授權下分別發送兩個最小輸入，僅供手動驗證。訂閱測試頁不啟用排程。工作台不會長期保管或自動更新權杖。自動執行另需使用者逐筆授權。

## Phase 2 工作台

2026-12-10 於相同 Mac 測試。工作台使用原有 FastAPI、Jinja、原生 JavaScript 和 SQLite。首頁改為 Bot 清單與聊天，原測試頁移至 `/subscription`。本階段採單程序、單工作模式。

| 驗證 | 結果 | 範圍與證據 |
|---|---|---|
| 本機測試 | PASS | 共 34 項通過。執行 `uv run --locked python -m pytest -q --junitxml=runtime/workspace-tests.xml`，詳見 `tests/test_workspace.py`、`tests/test_check.py`。Starlette 對測試用 httpx 發出相容性棄用警告。 |
| 隔離瀏覽器操作 | PASS | 以臨時資料庫與模擬模型測試新增分組 Bot、修改記憶、串流、停止、重載、複製、釘選、暫停、封存復原。確認副本不含原對話與私人記憶，390px 也可操作兩側抽屜。 |
| 重新啟動 | PASS | 重建應用後核對穩定 ID、主助理、封存狀態、對話和記憶。模擬上次程序中斷時不重送。 |
| 正式本機資料庫 | PASS | 只監聽 127.0.0.1:8751。初始化四個 Bot，搜尋「工程」只顯示 Engineer，清除後恢復四個角色。SQLite 完整性檢查通過。在臨時目錄還原備份後四個 ID 相同，外鍵無異常。 |
| 新版多輪真實對話 | NOT_RUN | 先前 Phase 1 的真實單次回覆與本階段的模擬模型測試分開記錄。新版需重新登入才能進行真實多輪驗證。 |

### 三層記憶

2026-12-10 於本機執行 `QT_QPA_PLATFORM=offscreen uv run --locked --python 3.13 --with PySide6-Essentials==6.10.2 python -m pytest -q --junitxml=runtime/three-layer-memory-tests.xml`，全套 59 項通過。Starlette 仍會提示測試用 httpx 的相容性棄用警告。

- 以模擬模型核對實際請求內容，驗證全域、同專案、其他專案、未加入及私人記憶的範圍。切換專案後只帶入相符的對話，過期分頁送出時會被拒絕。
- 以臨時 SQLite 驗證舊版升級兩次、各層容量、跨範圍修改及刪除阻擋、複製與刪除 Bot 後的共用資料保留。
- 以隔離的 Chrome 桌面及 390px 視窗實測設定專案、分層新增、跨 Bot 編輯、匯出專案 JSON、重新整理及刪除。未呼叫真實模型，未驗證模型處理衝突偏好的實際回答。

## Primary 調度、委派、看板與活動紀錄

2026-12-10 在本機 macOS 使用臨時 SQLite 與模擬模型驗證。執行 `uv run --locked --python 3.13 --with PySide6-Essentials==6.10.2 python -m pytest -q --junitxml=runtime/dispatch-tests.xml`，全套 72 項通過，含 [13 項協作測試](../tests/test_tasks.py)。仍有一則既有的 Starlette 測試用 httpx 棄用警告。

| 範圍 | 已核對的結果 |
|---|---|
| 分派與依賴 | 模擬 Primary 規劃，Research 和 Engineer 各自交付，QA 取得兩份指定成果，最後由 Primary 彙整。也驗證只選部分成員、禁止循環或越界依賴、無效計畫停止。 |
| 資料隔離 | 檢查送往模擬模型的請求，排除私人記憶、直接對話、其他專案和未指定的前置成果。協作不寫入個別聊天。 |
| 用量與中斷 | 驗證未啟用時拒絕執行、跨步驟授權到期、模擬額度受限、重複啟動、單工作限制、使用者取消、服務中斷及手動繼續。 |
| 瀏覽器 | 隔離 Chrome 工作台以 1420px 與 390px 視窗操作，核對建立、看板篩選、重載後的進度、成果展開、已回報用量、取消與活動連結。未送出真實模型請求。 |

實際訂閱模型能否穩定產生合規分派計畫、跨 Bot 成果品質、真實 VM 的持續執行仍待驗證。該輪測試採依序執行，後續擴充見下節。先前訂閱頁的兩次實測不計入多 Bot 協作驗收。

## 協作、資源、工具與維護驗證

2026-12-10，macOS、Python 3.13.5、PySide6-Essentials 6.10.2。在工作目錄與全新解壓的安裝目錄各跑一次，兩次均為 **118 項通過**，各有一則既有的 Starlette 測試端 httpx 棄用警告。工作目錄的 JUnit 紀錄在 `runtime/operations-tests.xml`，未放入安裝包。

```sh
uv run --locked --python 3.13 --with PySide6-Essentials==6.10.2 python -m pytest -q --tb=short --junitxml=runtime/operations-tests.xml
```

| 範圍 | 驗證結果 |
|---|---|
| [平行調度與聊天室](COLLABORATION.md) | 使用模擬串流與同步事件確認兩位成員重疊執行，QA 等待兩者、追蹤記錄隔離、取消及額度阻塞時停止同批工作。群組測試涵蓋發言名單、歷史隔離及拒絕重複訊息。 |
| [定時排程](COLLABORATION.md#定時排程) | 臨時服務實際等待時間到達，沒有瀏覽器請求仍能建立待辦。模擬時間檢查週期、補建去重、停用、成員變更及忙碌狀態。自動執行與重新登入使用測試帳號替身。 |
| [資源庫](LIBRARY.md) | 重用 Skill，核對模型只收到選取的版本與同專案檔案。驗證檔案上限、版本衝突、範本欄位與新 Bot 隔離。 |
| [審批與工具](TOOLS.md) | 本機執行 MCP stdio 文字統計及 Python JSON 子程序，驗證授權、逾期、拒絕與並發核准只取用一次。測過 Codex Markdown 下載、人工回報及任務關聯，未啟動 Codex 模型或設定外部客戶端。 |
| 瀏覽器 | 使用臨時資料和模擬模型，在 Chrome 桌面與 375、390 像素寬度檢查群聊、排程、資源庫、審批、任務交接與看板。 |
| [本機維護](MAINTENANCE.md) | Qt 離屏測試備份、還原、清除工具權限、暫停排程、手動更新與自動更新選擇。以本機測試包與模擬 GitHub 回覆驗證雜湊、版本、回復及未同意時不安裝。未發布或下載真實新版。 |
| 安裝與舊資料 | ZIP 55 個檔案，VM 傳輸包 25 個檔案，與清單及原始內容一致，無執行資料。未登入且閒置時更新本機服務，原有 7 張資料表逐欄比對一致，4 個 Bot 保留，完整性及外鍵檢查通過。 |

本輪未使用真人帳號推論、實際 VM、Windows 或 Linux 桌面。自動執行不跨登入，不保證主機睡眠時能持續工作。原生 dot 測試結論不變。

## 從私聊邀請 Bot 到任務交付

[討論測試](../tests/test_discussion.py)使用臨時 SQLite、模擬訂閱串流及本機瀏覽器。在 1440 × 844 與 390 × 844 的視窗，從已有對話邀請企畫、追加美術製作、選擇分享紀錄、回到原草稿，再用 `@` 點名。將 3 輪討論的上限設為 5 次，確認實際為 2 輪加 1 次彙整，核對額外授權後的 JSON 檔案交付。另測舊版名單、跨專案拒絕、過期分頁、取消、中斷再啟動的累計上限，以及本機快照還原。

畫面與交付檔案由測試工作台實際產生。回覆來自測試資料，未驗證真實訂閱下的討論品質或扣抵。

## 自主任務驗證

[自主任務](AGENT_TASKS.md)在 macOS 以暫存 SQLite 和模擬訂閱回覆測試。實際執行了檔案寫入、讀回、JSON 檢查與修正、MCP 文字統計、平行同名檔案隔離及下載。瀏覽器以 1440 與 390 像素寬度完成單 Bot 流程，另驗證協作成員授權。測試涵蓋權限拒絕、用量限制、暫停、取消及全域停止。未使用真實模型測試自主決策，也未在 VM 實機執行。

## GitHub 私人儲存庫同步驗證

在 macOS arm64、Python 3.13.5 的原始碼和全新解壓預覽包各跑完整測試，兩邊各 318 項通過、0 項略過，皆有一則 Starlette 測試相依套件的棄用警告。核對 ZIP 的 141 個檔案及 VM 傳輸包的 50 個檔案。包含原有 Google Drive 模擬流程與 Restic、rclone 本機加密還原。

- [GitHub 測試](../tests/test_github.py)使用兩套隔離資料庫與模擬 GitHub REST API，涵蓋私人庫檢查、範圍、錯誤密碼、密文損毀、同名配對、離線衝突、改寫歷史、競爭寫入、版本回復及完整還原後重新配對。Playwright 在 1440、390 像素寬度完成操作。[操作手冊](USER_GUIDE.md#同步中心)截圖使用測試資料。
- 另以暫存的本機 Git 裸儲存庫處理模擬 API 的提交和讀取，完成四次提交與 `git fsck --strict`。在解壓版測試主機上只編輯一次，未手動觸發同步，本次約 15 秒後推送，另一台約 60 秒後套用。這是單次本地觀察，未測量雲端延遲。
- 尚未使用真實 GitHub 個人權杖建立或寫入私人儲存庫，未在遠端 VM、Windows 或 Linux 實機驗證這個功能。

## 同步中心與換機驗證

[同步中心](SYNC.md)在 macOS arm64、Python 3.13.5、PySide6-Essentials 6.10.2 及 Playwright 下驗收。原始碼及全新解壓預覽包各 303 項通過、0 項略過，各有一則既有的 Starlette 測試相依套件棄用警告。逐檔比對 ZIP 134 個檔案及 VM 傳輸包 46 個檔案。安裝程式和 1440、390 像素的工作台已實際操作，截圖使用隔離資料及模擬雲端清單。

- [自動測試](../tests/test_sync.py)驗證模擬 Google 登入、授權狀態與權限、密碼、排程失敗停止、快照期間拒絕寫入、受損備份、連結、替換失敗回復、啟動回復、換機重啟和用量保護。
- 實際下載並校驗 Restic 0.20.0、rclone 1.76.1。以 rclone 本機 alias 當儲存端，執行加密、錯誤密碼拒絕、保留策略、完整讀取檢查及還原驗證。另用解壓包經 API 建立兩版備份，分別還原到全新安裝，核對 Agent、私人記憶、Skills、空工作區和中文檔案路徑。重跑加密測試時，將環境變數 `DOREMI_TEST_BIN` 指向含兩份原版壓縮檔的目錄，檔名和 SHA-256 見 [drive.py](../app/drive.py)。未提供時會略過該項測試。
- 在本機隔離埠使用 OpenSSH 用戶端、臨時 SSH 測試主機和兩個獨立瀏覽器環境，核對中央主機編號、活躍分頁、跨分頁專案更新及切回原專案後的草稿。
- 未使用真實 Google Drive 帳號或遠端 VM，尚未驗證實際雲端上傳、權杖更新、異地網路、Windows 與 Linux 實機。

## Agent 檔案與三層 Skills 驗證

macOS、Python 3.13.5、PySide6-Essentials 6.10.2 與 Playwright。原始碼及全新解壓的預覽包各 289 項通過，無略過，各有一則既有的 Starlette 測試相依套件棄用警告。核對 ZIP 124 個檔案及 VM 傳輸包 41 個檔案與原始碼一致。

[檔案與 Skill 測試](../tests/test_profiles.py)涵蓋舊版資料升級、還原、編輯衝突、跨 Bot 及專案隔離、同名優先順序、選用與略過、拒絕越權和重複選用。瀏覽器以 1440 及 390 像素寬度操作 Markdown 匯入、下載與管理。另從瀏覽器驗證單次授權、選用私人 Skill 及驗收交付。模型回覆使用模擬訂閱，未驗證真實模型的選擇品質或在雲端 VM 實際部署。

## 全域停止、通知、私人工作區與程式審查

2026-12-10，macOS、Python 3.13.5、PySide6-Essentials 6.10.2。工作目錄與全新解壓目錄各 **159 項通過，0 項略過**，各有一則既有 Starlette 測試用 httpx 棄用警告。本機驗證指令如下。

```sh
uv run --locked --python 3.13 --with PySide6-Essentials==6.10.2 python -m pytest -q --tb=short --junitxml=runtime/essentials-tests.xml
```

- [全域停止](../README.md#停止與恢復工作)涵蓋私人對話、平行工作、工具和訂閱測試。確認所有排程暫停、待審申請作廢，重新啟動仍維持停止，解除後沒有重送。
- [通知中心](NOTIFICATIONS.md)已驗證未讀數、逐筆與批次已讀、過期申請、授權與額度錯誤及來源連結。通知僅存於工作台內。
- [Bot 工作區](LIBRARY.md#使用-bot-工作區)已驗證 Bot 與專案範圍、手動分享、版本衝突、匯出實體副本及拒絕目錄連結。實體檔案不會自動同步或執行。
- [Codex 程式審查](CODEX_REVIEW.md)在 Chrome 實際由私人檔案帶入內容、選定模型、核准並查看結果。使用原生 macOS CLI 0.169.0、受限本機連線、測試授權和模擬 Responses 串流。測試核對送出內容及單次限制，未送出真實推論、未確認正式額度扣抵，也未授權改檔或執行命令。
- Chrome 桌面與 375、390 像素寬度檢查通過。ZIP 67 個檔案，VM 傳輸包 31 個檔案，逐一核對來源並排除執行資料。更新本機服務前先備份，更新後原有 16 張資料表逐欄比對一致，4 個 Bot 保留，完整性及外鍵檢查通過。未操作遠端 VM、發布 GitHub Release 或測試 Windows、Linux 實機。

## 從 Grok Bot 匯入

2026-12-10，macOS、Python 3.13.5、PySide6-Essentials 6.10.2。工作目錄及全新解壓目錄各 200 項通過，無略過。兩次均有既有的 Starlette 測試用 httpx 棄用警告。

- [名單與私人記憶匯入](LIBRARY.md#從-grok-bot-匯入)使用合成資料及模擬模型。核對兩份提示詞的 JSON 範例、筆數、未知記憶、同名分流、改名後補匯、文字去重、容量、拒絕未知欄位、接收者變更、整批回滾與對話隔離。匯入流程沒有發送模型請求。
- 隔離 Chrome 桌面與 375 像素寬度實際操作複製、貼上、選檔、下載、預覽、確認、查看私人記憶與匯入清單。既有工作台先備份，更新後 23 張原表逐欄比對一致，完整性及外鍵正常。未登入工作台可直接開啟匯入頁及兩份提示詞。
- 核對安裝包 74 個檔案與 VM 傳輸包 36 個檔案。未連接真實 Grok 帳號，未驗證來源能列出的 Bot 與記憶完整性，未在遠端 VM 部署本次變更。

## 工作台目前模型

2026-12-10，macOS、Python 3.13.5、PySide6-Essentials 6.10.2，工作目錄與全新解壓目錄各 202 項通過，無略過。兩次均有既有的 Starlette 測試用 httpx 棄用警告。

- [模型選擇](../README.md#選擇目前模型)以兩個模擬模型在隔離 Chrome 桌面及 375 像素寬度操作。確認兩處選單同步、重新整理與切換 Bot 後保留、直接對話與群組使用所選模型、單次任務覆寫不更動偏好，以及排程和審查表單預選正確。
- 測試涵蓋登出、重啟、不可用模型、未授權變更及選擇模型不啟用推論。工作台更新前已備份，原有 24 張資料表逐欄比對一致，資料庫完整性及外鍵檢查通過。實際本機工作台確認未登入時有連接入口，未送出真實模型請求或部署遠端 VM。

## 個別 Bot 的模型設定

2026-12-10，macOS、Python 3.13.5、PySide6-Essentials 6.10.2，工作目錄與全新解壓目錄各 207 項通過，無略過，兩次均有既有的 Starlette 測試用 httpx 棄用警告。已核對安裝包 75 個檔案及 VM 傳輸包 36 個檔案。

- [個別模型測試](../tests/test_bot_models.py)使用模擬模型，核對重啟後保留設定、過期分頁拒絕送出、平行委派、手動繼續、逐步模型紀錄與群聊。變更偏好後排程仍使用授權時的模型，模型不可用時只建立待辦。
- 隔離 Chrome 在桌面及 375 像素寬度測試切換 Bot、指定與還原預設、直接聊天、協作確認、群組發言、排程和審查表單。模型失效時送出鍵與 Enter 都無法送出，草稿保留。
- 本機工作台升級前已備份，25 張原表的既有欄位與資料逐一比對一致，完整性及外鍵檢查通過。原有 4 個 Bot 均沿用工作台預設，未登入時可打開連接入口。本次沒有呼叫真實模型，也未部署到遠端 VM。

## dot 雲端電腦常駐測試

**未通過。** 工作區能保存檔案，前景程式在關閉分頁後也曾短暫執行，但兩種啟動方式都未能在重新連線時繼續提供服務。不建議將自建工作台或排程器部署於此作為唯一常駐主機。

2026-12-10，以下時間均為台灣時間。透過私人 dot「Doremi」在其 Debian 13 雲端工作區執行。雲端資料依據為 dot 回傳的原始 HTTP 回應、SQLite 查詢和終端紀錄，另由本機記錄測試分頁關閉及重開時間。未直接登入雲端終端機，未搬移本機工作台、資料庫或登入憑證。

三次測試使用同一支 Python 標準庫程式，分別使用獨立目錄。程式只在 `127.0.0.1` 隨機埠提供 `/health`，每 5 秒寫入一次 SQLite 並提交，不補寫，15 分鐘或看到 `STOP` 檔就退出。沒有對外開埠、呼叫模型的程式碼、排程或自動重啟。測試指令透過原生 dot 對話送出。

| 測試 | 首次查驗 | 後續查驗 |
|---|---|---|
| 一般背景程序，`doremi-probe-1210-6d92` | 13:13:40 啟動，埠 53393 回傳 HTTP 200，尚未到第一筆心跳。 | 分頁關閉約 6 分 25 秒。13:21:27 原端點拒絕連線，資料庫 0 筆。程式、SQLite、啟動資訊與 log 仍在。 |
| 同程式對照，`doremi-control-1210-6d92` | 啟動指令保留約 16 秒。13:23:00 埠 43413 回傳 HTTP 200，資料庫 3 筆，心跳間隔約 5.004 秒。 | 啟動指令正常退出約 12.27 秒後，另一指令查詢原端點遭拒，仍是相同 3 筆。兩次背景實驗都在複查後才建立 `STOP`。 |
| 前景終端工作階段，`doremi-session-1210-6d92` | 13:24:06 啟動。13:24:14 另一條指令可讀取 1 筆心跳，但連線至埠 37005 遭拒。 | 分頁自 13:24:23 至 13:31:06 關閉。13:32:09 查到 29 筆，末筆在 13:26:31，已中斷約 337 秒。原工作階段無法恢復。 |

前景測試的首末筆相距 140.111 秒，28 個間隔均約 5 秒。末筆距離關閉分頁約 129 秒，距離啟動約 145 秒，早於預定的 13:39:06 截止時間。即使另一條指令連線遭拒，心跳仍曾增加，故不能單憑 HTTP 失敗判斷程序已終止。

13:32:21 再查仍為 29 筆，才建立 `STOP`。6.30 秒後查驗，筆數與末筆時間均未變。終端回報 `exec-server transport disconnected`，未取得退出碼。無法判定是程序被終止、環境暫停或其他原因，也無法由單次結果推定固定時限。三個測試目錄保留在原雲端工作區。未測試 Mac 關機或完整工作台部署。

前景測試的 29 筆時間以第一筆 13:24:11.854035 為基準，以下為 dot 回傳的毫秒偏移量，便於複核。

```json
[0, 5003, 10007, 15011, 20015, 25018, 30022, 35026, 40029, 45034, 50038, 55041, 60045, 65050, 70054, 75057, 80062, 85066, 90070, 95074, 100078, 105082, 110086, 115091, 120095, 125099, 130103, 135107, 140111]
```

## 安裝包與部署驗證

在專案根目錄執行 `python3 tools/package.py`，取得 `dist/chatgpt-bot.zip`。打包工具按檔案清單收錄程式、測試、鎖定檔、使用者文件及服務範本。若新增必要檔案，請更新清單，並從全新解壓目錄重跑測試。請勿直接壓縮正在使用的專案目錄。

2026-12-10 驗證，安裝步驟見[本機指南](INSTALL_LOCAL.md)與[自管 VM 指南](INSTALL_VM.md)。

| 環境 | 驗證結果 |
|---|---|
| 手動安裝包 | 第一版 ZIP 含 19 個檔案，內部連結及錨點可解析。未含 `runtime/`、虛擬環境、開發者實驗紀錄或快取。 |
| macOS arm64 | 全新目錄以 Python 3.13.5 和 uv 0.11.8 安裝。TestClient 驗證首頁、靜態檔、四個預設 Bot 及未登入狀態。34 項測試通過。原本的 8751 服務維持執行。 |
| Ubuntu 22.04 arm64 容器 | 一般帳號以 Python 3.13.18 和 uv 0.13.13 安裝，34 項測試通過。兩平台各有一則 Starlette 測試用 httpx 棄用警告。以服務範本的指令啟動，再以本機指南的指令重啟，Bot ID 保留。 |
| SSH 通道 | 另一個 Ubuntu 容器以 OpenSSH 本機轉送到 8751，首頁與 JavaScript 回傳 200，四個 Bot 皆可見。關閉後重連成功。未授權的空回呼如預期回傳 400。 |
| systemd | `systemd-analyze --user verify` 通過，離線啟用後 `is-enabled` 顯示 `enabled`。容器內未以 systemd 啟動作業系統，未驗證使用者服務自動啟動、登出常駐或 VM 重開機。 |
| 尚未驗證 | Windows 實機、實際雲端 VM、經 SSH 通道的正式 OAuth 與模型推論。 |

本版只涵蓋使用者各自在自己的主機安裝。專案尚未指定對外授權條款。若計畫公開發行、收費或代管，應另外確認授權與 [OpenAI 的適用範圍](https://developers.openai.com/siwc/token-sharing-open-source)。

### 一鍵安裝包

2026-12-10 文字選單版 ZIP 共 26 個檔案。啟動入口為 `Install.command` 與 `Install.cmd`。兩者共用 `tools/install.py`。自動下載的 uv 版本固定為 0.13.13，更新時需一併核對 [Astral 官方下載](https://docs.astral.sh/uv/getting-started/installation/)的安裝腳本與兩個 Windows ZIP 的 SHA-256。

| 驗證項目 | 實測範圍 |
|---|---|
| 安裝包回歸 | macOS 和 Ubuntu 從 ZIP 解壓後各通過 50 項測試。包括目的地格式、取消流程、上傳清單、連接埠衝突、拒絕變更 linger 及服務失敗時停止。各有一則既有的 Starlette 棄用警告。 |
| 本機入口 | macOS 已驗證執行權限、選單及 8751 衝突保護，未中斷既有服務。Ubuntu 以一般帳號從未安裝 uv、Python 3.13 的環境啟動，成功下載、安裝、顯示四個 Bot，Ctrl+C 後連接埠關閉。 |
| VM 入口 | 兩個隔離的 Ubuntu 容器，實測 SSH、傳送程式、建立獨立環境、HTTP 查驗、通道及重連。主機不支援使用者服務時會在建立安裝目錄前停止。後續成功路徑以測試替身模擬使用者服務管理員及 linger 狀態，實際執行範本檢查、離線啟用及工作台程序。關閉再重連後 VM 程序 ID 與 Bot ID 不變。 |
| 未實測 | Windows 雙擊啟動、實際 VM 的 sudo 與 linger、systemd 啟動和重開機、雲端登入與推論。已核對 Windows x64、ARM64 官方套件的雜湊與 uv.exe 路徑。 |

### 圖形化安裝包

2026-12-10，ZIP 共 33 個檔案，已核對內容、啟動權限及說明文件連結。桌面入口共用 `tools/gui.py` 和 `tools/install.py`。VM 上傳清單仍為 13 個執行所需檔案，不包括圖形介面、本機資料或登入狀態。

- 從 ZIP 解壓後執行 `QT_QPA_PLATFORM=offscreen uv run --locked --python 3.13 --with PySide6-Essentials==6.10.2 python -m pytest -q`，在 macOS 通過 55 項，仍有一則既有 Starlette 棄用警告。未額外載入 PySide6 時，圖形介面測試模組會略過。
- macOS 原生視窗已驗證本機與 VM 的卡片切換、未填主機提示、埠占用保護及結束。Linux 桌面捷徑通過 desktop-file-validate，另以 gio 驗證含空格的目錄路徑。
- 透過 Qt 介面測試本機服務、SSH 部署至隔離 Ubuntu 容器、中斷及重連。為避開本機現有服務，測試使用其他本機埠並保留遠端預期的 Host。兩種部署的四個初始 Bot 各自獨立，重連後遠端 ID 相同。瀏覽器自動開啟以測試替身記錄呼叫，直接以 HTTP 查驗工作台。
- 容器內的 systemd 使用者管理員與 linger 採模擬，未測真實 VM 的開機常駐及 OAuth。Windows 與 Linux 桌面尚未做完整 GUI 實機驗證。

## 查證來源

- [OpenAI 對 dot 雲端電腦與狀態保存的說明](https://learn.chatgpt.com/docs/dots/computers-and-apps)
- [OpenAI 授權與 Host ID 格式](https://developers.openai.com/siwc/token-sharing-open-source)、[註冊與登入](https://developers.openai.com/siwc/token-sharing-open-source/sign-in)、[官方範例](https://learn.chatgpt.com/cookbook/articles/sign-in-with-chatgpt)
- [模型清單與串流推論](https://developers.openai.com/siwc/token-sharing-open-source/models-and-inference)、[能力限制](https://developers.openai.com/siwc/token-sharing-open-source/preview-limitations)、[錯誤處理](https://developers.openai.com/siwc/token-sharing-open-source/errors-and-recovery)
- [個人方案的應用用量及 Credits 控制](https://help.openai.com/en/articles/20001542-using-your-chatgpt-plan-in-other-apps-and-sites)、[工作階段管理](https://developers.openai.com/siwc/token-sharing-open-source/profiles-and-sessions)、[使用條款](https://openai.com/policies/terms-of-use/)
