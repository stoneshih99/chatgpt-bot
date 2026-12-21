# 審批中心與工具交接

MCP 文字統計、JSON 整理與 Codex 交接單可以離線使用。[Codex 程式審查](CODEX_REVIEW.md)需要登入、完成費用設定確認，並逐筆勾選同意使用 ChatGPT 方案額度。只有使用者能建立及核准申請。一般對話、記憶與排程不能自行核准申請。

[自主任務](AGENT_TASKS.md)使用獨立的單次授權。只有明確勾選的 Bot 能在該次執行使用檔案工具、文字統計或 JSON 整理。這項授權不包含 Codex 或其他外部工具。要停止已啟動的自主任務，請到任務詳情暫停或取消。

## 第一次送審

1. 打開「審批中心」，點「新增申請」。也可從已完成任務的「主助理彙整」點「送交工具」，帶入目標、驗收條件與彙整內容。這時只可選擇原任務內、仍在同一專案的啟用中 Bot。
2. 選擇 Bot 及工具。第一次使用時，勾選「開啟此 Bot 的工具權限」，或先到「Bot 工具權限」點「授權」。授權會保留，執行前仍須逐筆核准。
3. 核對送審內容，最多 12,000 字。只保留工具需要的文字，請勿貼入密碼、權杖或其他憑證。點「送交審批」後，文字及工具就不能再修改。要改內容請先拒絕，再建立新申請。
4. 10 分鐘內點「審閱並核准」，確認 Bot、專案、工具、完整文字及期限，再選「核准並執行一次」。也可以直接選「拒絕」。關閉審閱視窗會保留待審申請。
5. 在「執行與審批紀錄」展開「查看申請與結果」。頁面列出執行中及最近 100 筆已結束申請。逾期、拒絕、撤銷、失敗或中斷的申請都不能重用，服務也不會重試。

| 工具 | 送審內容 | 核准後會發生什麼 |
|---|---|---|
| MCP 文字統計 | 任意文字，包含換行 | 啟動隨附的本機 MCP 服務，呼叫唯讀的 `text_stats`，顯示字元數、行數及 UTF-8 位元組數 |
| JSON 整理 | 一段 JSON | 固定使用 Python `json.tool` 輸出單行 JSON。重複欄位只保留最後一個值，數字格式可能改變。格式不符時顯示失敗 |
| Codex 交接單 | 任務說明及驗收條件 | 產生 Markdown 交接單，供人工下載、檢查與轉交。此動作不會啟動 Codex 或扣用模型額度 |
| Codex 程式審查 | 核對過的程式文字及所選模型 | 使用原生 Codex app-server 與工作台的訂閱授權審查文字，只發出一次模型請求。無法改檔或執行命令 |

「撤銷」會作廢該 Bot 及工具所有待審申請。暫停、封存或切換專案會撤銷該 Bot 全部工具權限。已開始的工作不會因撤銷而回滾。永久刪除 Bot 會連帶移除它的工具申請及回報，已寫入原任務的活動紀錄仍會保留。

## 把工作交給 Codex

在已核准的交接單點「下載交接單」。用純文字開啟文件，確認內容與目標專案，尤其要檢查來自模型的文字，再自行交給 Codex。請獨立核對 Codex 的登入帳號、工作目錄、權限與用量設定。完成後，在同一張交接單點「貼回成果」，填寫最多 12,000 字的人工回報。只能填一次，原 Bot 必須仍有此工具權限，且在原專案啟用中。

從任務送出的交接單也會把回報寫入該任務的活動紀錄。工作台不會驗證回報、變更原任務狀態或自動啟動後續工作。「已完成」只表示交接單產生成功。

[Codex 的費用說明](https://learn.chatgpt.com/docs/pricing)列出方案額度、Credits 及獨立 API 計費等途徑。工作台無法從自身的用量確認推定另一個 CLI 的計費設定，因此不會呼叫 [`codex exec`](https://developers.openai.com/codex/noninteractive/)，也未把工作台授權轉交給 [Codex app-server](https://developers.openai.com/siwc/token-sharing-open-source/codex-app-server)。

## 讓外部 MCP 客戶端使用文字統計

這是選用功能。外部客戶端可在自己的電腦上直接啟動 `app/actions.py`，不必啟動 Doremi 網頁服務。它只接受傳入的文字，無法讀取工作台中的 Bot、任務、資料庫或授權。此獨立程序不走工作台的審批佇列，請在外部客戶端管理使用權限。設定此服務不會讓工作台取得執行 Codex 模型的權限。

以支援本機 stdio 的 Codex 為例，若要手動連接，可依 [Codex MCP 設定](https://developers.openai.com/codex/mcp/)新增下列表格。把兩個路徑換成客戶端所在電腦的 Python 3.12 以上直譯器與可信任的 `app/actions.py` 絕對路徑。即使工作台在 VM，這個設定仍會在客戶端本機執行，並不會透過 SSH 通道尋找 VM 的檔案。

```toml
[mcp_servers.doremi_text]
command = "/absolute/path/to/python3"
args = ["-I", "-S", "-B", "-X", "utf8", "/absolute/path/to/chatgpt-bot/app/actions.py"]
enabled_tools = ["text_stats"]
```

在客戶端重新載入設定，檢查工具清單是否只有 `text_stats`。以 `{"text":"測試"}` 呼叫時，預期得到「2 字元 · 1 行 · 6 UTF-8 位元組」。此工具使用 [MCP stdio](https://modelcontextprotocol.io/specification/2025-11-25/basic/transports)，依序進行[初始化](https://modelcontextprotocol.io/specification/2025-11-25/basic/lifecycle)、[列舉及呼叫工具](https://modelcontextprotocol.io/specification/2025-11-25/server/tools)。工作台沒有開放任意 MCP 伺服器、遠端 Apps、命令列或指定檔案路徑。

## 驗證與儲存

申請、結果及人工回報會保存在工作台 SQLite，也可能包含在備份中。審批時伺服器會重新核對權限、Bot、專案、期限與請求內容的 SHA-256 摘要。它會先在交易中標註申請已被取用，再啟動工具。即使兩個分頁同時核准，也只會取用一次。文字統計及 JSON 工具的執行上限為 5 秒，程式審查引擎上限為 120 秒。工作台同時只執行一項工作。需要中止時，使用該項目的「停止執行」或[全域停止](../README.md#停止與恢復工作)。

在專案根目錄執行下列指令可驗證審批流程、固定工具與獨立 stdio 服務。測試使用隔離資料與模擬供應商，未使用真實 Codex 帳號或模型，也未變更 Codex 設定。

```sh
uv run --locked --python 3.13 python -m pytest -q tests/test_actions.py tests/test_control.py tests/test_codex_review.py
node --check app/static/actions.js
```
