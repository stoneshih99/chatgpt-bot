# 在自己的電腦安裝 Doremi

適合一人使用一台受信任的電腦。第一次安裝要上網下載 Python 和相依套件。看到工作台前不用登入 ChatGPT，也不需要 API Key。若想在電腦關機後保留服務，請改看[自管雲端 VM](INSTALL_VM.md)。

本版已在 macOS 測試圖形介面，在 Ubuntu 測試工作台與桌面捷徑解析。Windows 和 Linux 桌面的實機點選仍待驗證。

## 1. 解壓安裝包

[下載最新版 chatgpt-bot.zip](https://github.com/stoneshih99/chatgpt-bot/releases/latest/download/chatgpt-bot.zip)，把裡面的 `chatgpt-bot` 資料夾解壓至自己的家目錄。Windows 請先「解壓縮全部」，避免出現兩層同名資料夾。使用原始碼的話，直接開啟含有 `pyproject.toml`、`uv.lock` 和 `app/` 的目錄即可。

首次啟動會從 SQLite 建立 `runtime/agents/`，內含各 Bot 的工作指示、私人記憶及 Skills 明文。請在「資源庫」的[「Agent 與 Skills」](LIBRARY.md#管理-agent-檔案)編輯。從舊版升級前先備份資料庫，還原後重新啟動即可重建這些檔案。

[自主任務](AGENT_TASKS.md)的交付副本放在安裝目錄的 `runtime/workspaces/`。「本機維護」只備份資料庫。「同步中心」的 Google Drive 加密備份會一併保存主機上的交付副本。

請勿使用共用資料夾。全新安裝包不應含有 `runtime/` 或 `.venv/`。若你已安裝過，請先看[更新與備份](../README.md#資料與備份)，不要直接覆蓋。透過[本機維護](MAINTENANCE.md)還原後，請核對合併的請求次數與上限。

## 圖形化安裝

兩台電腦各自安裝時，可在[同步中心](SYNC.md#github-私人儲存庫)連接同一個 GitHub 私人儲存庫以同步 Bot 資料。無須另外安裝 Git。

已有常駐主機時，另一台電腦選「連接既有工作台」即可。換機要用備份建立本機工作台，請點安裝程式上方「從雲端還原」。詳見[多裝置連線和換機還原](SYNC.md)。

1. Mac 雙擊 `Install.command`，Windows 雙擊 `Install.cmd`，Linux 桌面雙擊 `Install.desktop`。首次會下載缺少的元件，請保留啟動視窗。
2. 點選「本機電腦」。確認下方顯示的安裝資料夾，點「安裝並啟動」。想換位置時，請在首次安裝前移動整個解壓資料夾，再重新打開安裝程式。
3. 等到「工作台已就緒」，瀏覽器會開啟工作台。接著直接到[驗收與日常使用](#4-驗收與日常使用)，不用執行手動安裝指令。
4. 要結束時先登出工作台，再點「停止服務」。下次雙擊同一個檔案，點「本機電腦」與「啟動工作台」。請保留整個安裝資料夾。

若安裝程式未開啟，先檢查啟動視窗的錯誤。圖形元件使用 Qt 6.10.2，Linux 桌面需具備相容的顯示環境與系統函式庫。安裝程式尚未簽章。若公司政策或系統不允許開啟，請洽管理員或使用下方手動流程，不必關閉安全防護。

## 2. 手動安裝 uv

開啟終端機或 Windows PowerShell，先輸入 `uv --version`。若看到版本號，直接到下一步。若找不到指令，依系統選一種方式安裝。

| 系統 | 安裝指令 |
|---|---|
| macOS，已有 Homebrew | `brew install uv` |
| Windows，已有 WinGet | `winget install --id=astral-sh.uv -e` |

**Linux 或未安裝 Homebrew 的 macOS**

```sh
curl -LsSf https://astral.sh/uv/install.sh | sh
```

安裝後重新開啟終端機，再執行 `uv --version`。其他方式請見 [uv 官方安裝指南](https://docs.astral.sh/uv/getting-started/installation/)。

## 3. 手動安裝並啟動

先進入解壓後的目錄。以下假設資料夾放在家目錄，放在別處時請改成自己的路徑。

**macOS 或 Linux**

```sh
cd "$HOME/chatgpt-bot"
```

**Windows PowerShell**

```powershell
Set-Location "$HOME\chatgpt-bot"
```

接著所有系統依序執行下列指令。專案要求 Python 3.12 以上，這裡統一使用 3.13，缺少時由 uv 下載。

```sh
uv sync --locked --no-dev --python 3.13
uv run --locked --no-dev python -m app.main
```

終端機沒有出現新提示符號是正常的，請保持視窗開啟。程式預設只輸出警告和錯誤。

## 4. 驗收與日常使用

**選用 Gemini** 時，在這台電腦以同一位使用者另裝 [Antigravity CLI](https://antigravity.google/docs/getting-started/)，執行 `agy login`。請讓工作台可從 `~/.local/bin` 或 `PATH` 找到 `agy`（Windows 為 `agy.exe`）。安裝包不含 Google 程式或登入資料。依[連接 Gemini](BOT_MODELS.md#連接-gemini)確認用量並讀取模型，無須先登入 ChatGPT。

1. 在同一台電腦開啟 [http://127.0.0.1:8751/](http://127.0.0.1:8751/)。請保留這個網址的 IP 與埠號。
2. 首次應看到 Primary、Research、Engineer 和 QA。選一個 Bot，開啟「Bot 詳情」，確認有「私人」、「專案」、「全域」三個記憶分頁。可依[三層記憶範例](../README.md#讓兩個-bot-共用專案記憶)檢查共用範圍，重新整理後確認資料仍在。也可從[任務看板](../README.md#任務看板與委派)建立一項待辦，在「活動紀錄」確認出現建立事件。只儲存待辦無須登入，也不會呼叫模型。
3. 要使用模型時，依[首次登入與用量確認](../README.md#使用工作台)操作。每人使用自己的帳號。若登入頁顯示別人的資料，先停止服務並確認安裝來源。
4. 停止時等回覆完成，從左下角登出，再點「停止服務」。手動啟動時可在終端機按 Ctrl+C。只關閉瀏覽器分頁會讓服務繼續運作。
5. 使用圖形介面時請點「啟動工作台」。手動啟動則回到同一目錄，執行 `uv run --locked --no-dev python -m app.main` 即可。重啟後，Bot、所屬專案、三層記憶、對話、任務及活動紀錄應保留，使用模型前須重新登入。

可先從側欄的[用量管理](../README.md#用量管理)設定每日及單一任務上限，預設不限。關閉服務前若要保留協作進度，點「暫停任務」。重啟後可從任務看板[手動繼續](COLLABORATION.md#暫停與中斷復原)。

登入後在左側選擇工作台預設模型，也可在「Bot 詳情」[為個別 Bot 指定模型](../README.md#選擇目前模型)。設定儲存在這套工作台，重啟後保留，使用模型前仍須登入及確認用量。

如需搬移現有的個人 Grok Bot，可先在「資源庫」選[「Grok 匯入」](LIBRARY.md#從-grok-bot-匯入)，複製提示詞並核對回覆，再確認匯入。這一步不需登入 ChatGPT。

## 無法啟動時

| 現象 | 處理 |
|---|---|
| 找不到 `pyproject.toml` 或 `app.main` | 確認已解壓，在包含 `app/` 和 `uv.lock` 的那一層執行。 |
| `--locked` 提示鎖定檔不一致 | 重新取得同一版本的完整安裝包，勿刪掉鎖定檔強制更新。 |
| `Address already in use` 或 Windows 錯誤 10048 | 先確認是否已啟動另一份程式或 VM 通道。請先在原視窗正常停止它。 |
| 瀏覽器拒絕連線或回傳 403 | 檢查終端機錯誤並使用上方精確網址，勿改用 `localhost`。重啟後重新整理頁面。 |
| 更新後只看到舊版私人記憶介面 | 確認已停止舊服務，從新版安裝目錄啟動，再重新整理頁面。原有記憶仍屬私人，若要共用，請看[記憶管理](../README.md#新增修改與匯出)。 |
| 可以開工作台，但無法使用模型 | 查看[授權與用量排錯](../README.md#驗證與排錯)。 |

## 排程與安裝維護

側欄的[通知中心](NOTIFICATIONS.md)顯示工作結果和異常。若要停止所有工作、排程及待審申請，請使用[全域停止](../README.md#停止與恢復工作)。關閉瀏覽器不會停止服務。

[Codex 程式審查](CODEX_REVIEW.md)是選用功能，需要在工作台主機上另有相容的 macOS 或 Linux 原生 Codex CLI。安裝程式不會代裝。Windows 可使用手動交接單。

啟動後可在「定時排程」建立單次待辦，關閉分頁後保持服務執行，到點再開啟看板核對。重啟服務不會恢復自動執行授權。詳見[排程與協作](COLLABORATION.md)。

安裝程式右上角的「本機維護」可建立或還原 SQLite 備份、檢查與安裝更新。自動安裝新版預設關閉。操作前請先停止工作台及 SSH 通道，詳見[維護指南](MAINTENANCE.md)。

移除前先登出並停止服務，將要保留的資料[備份到其他位置](../README.md#資料與備份)。移除整個安裝目錄也會移除其中的對話和記憶，無須卸載其他專案共用的 uv 或 Python。
