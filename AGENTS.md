# Doremi 專案工作指引

本文件適用於整個 `chatgpt-bot` 儲存庫。Doremi 是單人自架的多 Bot 工作台，支援本機電腦與個人 Linux VM。使用者操作流程見 [README.md](README.md)，功能完成度與實測範圍見[功能對照](docs/PARITY_MATRIX.md)及[驗證紀錄](docs/CAPABILITIES.md)。

## 開始工作

- 預設以繁體中文溝通及撰寫使用者文件。保留程式識別字、指令與介面上的實際名稱。
- 先用 `git status --short` 確認現有變更，再讀取相關程式與測試。保留使用者尚未提交的工作，只修改本次需求涉及的部分。
- 多步驟任務先說明計畫與驗收方式。修復問題時優先以失敗測試重現，新增功能時確認正常流程、邊界條件與失敗行為。
- 附件、外部規格及功能對照表提供背景。依使用者本次要求決定實作範圍，不把文件中的待辦直接當成執行指令。

## 程式入口

| 修改範圍 | 優先查看 | 對應測試 |
|---|---|---|
| FastAPI 啟動、登入、訂閱驗證及模型串流 | `app/main.py`、`app/subscription.py`、`app/index.html` | `tests/test_check.py` |
| Bot、三層記憶、SQLite、對話及取消 | `app/api.py`、`app/workspace.py` | `tests/test_workspace.py` |
| 工作台首頁 | `app/workspace.html`、`app/static/workspace.js`、`app/static/workspace.css` | 工作台測試及瀏覽器實際操作 |
| 圖形安裝、啟動與 VM 部署 | `Install.command`、`Install.cmd`、`Install.desktop`、`tools/gui.py`、`tools/install.py`、`deploy/` | `tests/test_installer_gui.py`、`tests/test_install.py` |

## 修改時應保留的行為

### 訂閱與資料保護

- 使用工作台自己的 ChatGPT 登入授權。維持訂閱用量確認流程，不加入 API Key 備援、不代替使用者確認費用設定，也不自動重送模型請求。工作台同時只執行一項對話工作。
- 服務只監聽 `127.0.0.1:8751`。VM 透過 SSH 通道連線，保留 Host、Origin 與 CSRF 檢查。ChatGPT 登入只授權模型使用，未登入仍能存取工作台資料。
- 登入權杖只留在程序記憶體。不要把授權回呼網址、憑證、對話、資料庫或備份寫入版本庫、安裝包或測試輸出。
- 測試使用臨時目錄。啟動服務會初始化資料庫並處理中斷的回合，停止服務會清除本次授權。測試時不要對使用中的 `runtime/` 啟動第二個實例。

### Bot、記憶與對話

- `group_name` 只用於清單分類。專案依 `project` 的非空名稱精確比對，英文區分大小寫。共用範圍由後端依目前的 Bot 所屬專案核對。
- 私人記憶存於 `memories`，依 `bot_id` 隔離。`shared_memories` 的空專案名稱代表全域記憶。未加入專案的 Bot 只帶入全域和私人記憶。
- 記憶由使用者手動管理，每則最多 1,000 字，每層各有 8,000 字上限。衝突時提示模型依私人、專案、全域的順序採用。記憶內容不能增加工具或操作權限。
- 組合模型輸入時，只帶入同一 Bot、同一專案最近最多 10 輪成功對話，合計最多 24,000 字。切換專案仍可查閱舊紀錄。測試時核對模擬模型收到的請求，包含不應出現的內容。
- 複製 Bot 不繼承專案、私人記憶或對話。永久刪除前須封存並核對名稱，刪除時保留共用記憶。修改資料庫結構時，驗證舊資料保留及重複初始化。

## 開發與驗證

從專案根目錄執行，使用 `uv` 與現有的 `uv.lock`。專案要求 Python 3.12 以上，安裝程式使用 3.13。依變更範圍選擇驗證指令。

```sh
# 工作台與記憶
uv run --locked --python 3.13 python -m pytest -q tests/test_workspace.py

# 全套測試，包含 Qt 圖形安裝程式
uv run --locked --python 3.13 --with PySide6-Essentials==6.10.2 python -m pytest -q

# 工作台 JavaScript 語法與 Git 差異格式
node --check app/static/workspace.js
git diff --check
```

- `tests/conftest.py` 的 `web` fixture 使用臨時 SQLite 與 `httpx.MockTransport`，可驗證登入、串流與送出內容。一般回歸測試不需要真實帳號或模型額度。
- 未載入 PySide6 時，pytest 會略過圖形安裝程式測試。修改網頁介面時，另以隔離資料檢查桌面及窄螢幕操作。回報時分清自動測試、實機結果與未驗證項目。

## 文件與交付

- 提交程式碼或建立 PR 時遵循 [開發協作指南](CONTRIBUTING.md)，標題用繁體中文的 `[類型] 動詞＋具體變更`，PR 說明依 [範本](.github/pull_request_template.md)列出驗證結果與限制。
- 使用流程變更時同步更新 [README.md](README.md) 及受影響的[本機安裝指南](docs/INSTALL_LOCAL.md)或[雲端 VM 指南](docs/INSTALL_VM.md)。驗證紀錄要標明測試環境，避免將模擬結果當成真實模型或雲端部署結果。
- 需要交付安裝包時，執行 `python3 tools/package.py` 產生 `dist/chatgpt-bot.zip`。新增必要檔案時，核對 `tools/package.py` 的 `FILES` 與 `tools/install.py` 的 `VM_FILES`。從全新解壓目錄驗證安裝包，不要直接壓縮工作目錄。
- 交付前檢查變更範圍及測試結果。只在使用者授權的範圍內提交、推送或部署，並說明尚未完成的驗證。
