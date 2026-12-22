# 在自管雲端 VM 安裝 Doremi

適用於自己管理、只有本人使用的 Linux 虛擬機。範例使用 Ubuntu 或 Debian、一般使用者帳號、systemd 使用者服務與 OpenSSH。先準備好可登入的 VM 和持久磁碟，確認代管費用、SSH 主機身分與網路權限。沒有 VM 可先選[本機安裝](INSTALL_LOCAL.md)。

**請勿共用這台 VM。** 工作台沒有獨立的網頁登入保護，任何能連到服務的人都能讀寫資料。雲端防火牆只需允許你既有的 SSH 存取，請勿開放 TCP 8751 或設定公開網址。安裝及模型請求需要對外 HTTPS。原生 dot 的雲端電腦不適用此部署方式。

```text
個人電腦上的瀏覽器       SSH 加密通道          個人 Linux VM
127.0.0.1:8751    ────────────────────►   127.0.0.1:8751
                                          Doremi → runtime/
```

服務可以在 SSH 中斷後持續執行。ChatGPT 授權僅存於程序記憶體，重開機、服務重啟或授權逾期後需重新登入。已手動啟動的[協作任務](../README.md#任務看板與委派)可在服務和授權仍有效時繼續。中斷 SSH 通道不等於取消任務。服務重啟後不會自動重送。已啟用的[定時排程](COLLABORATION.md#定時排程)仍會建立待辦，但自動執行須重新授權。

**本機與 VM 的工作台使用相同網址，但資料分開保存。** 透過 SSH 通道連線時，Bot、專案、三層記憶、對話、協作任務、群聊、排程、資源庫、工具申請和活動紀錄儲存在 VM 的 `~/chatgpt-bot/runtime/state.sqlite3`。即使使用同一個 ChatGPT 帳號，全域記憶也只適用於目前連線的工作台。

**目前驗證範圍**　已在隔離的 Ubuntu 環境測試安裝、SSH 轉送、斷線重連與程式重啟，並檢查服務範本。實際雲端 VM 的開機自啟、登出後常駐與 ChatGPT 授權請依第 4 步驗收。

[用量管理](../README.md#用量管理)的計數及上限儲存在 VM，與其他安裝分開。每日依台灣時間 00:00 重算，即使 VM 使用 UTC 也一樣。主機重啟後，從「任務看板」的「需處理」核對[中斷的工作](COLLABORATION.md#暫停與中斷復原)。

## 圖形化部署及重連

請先確認個人電腦能用 OpenSSH 登入自己的 VM。VM 需要一般使用者帳號、systemd 使用者服務、`loginctl`、`tar`、`curl`、CA 憑證及常用 Linux 指令。使用自訂 SSH 埠或金鑰時，請先在自己的 OpenSSH 設定檔設好主機別名，確定平時能用 `ssh 別名` 登入。

1. 在**個人電腦**[下載最新版 chatgpt-bot.zip](https://github.com/stoneshih99/chatgpt-bot/releases/latest/download/chatgpt-bot.zip) 並完整解壓。macOS 雙擊 `Install.command`，Windows 雙擊 `Install.cmd`，Linux 桌面雙擊 `Install.desktop`。請保留啟動視窗。
2. 點「雲端 VM」，在「SSH 目的地」填入 `alice@vm.example.com` 形式的實際位置或 SSH 別名。點「部署或連線」，核對目標後確認。不要在此欄輸入密碼、私鑰、SSH 指令或額外參數。第一次連線應依主機供應商提供的資料核對 SSH 指紋。
3. 安裝程式透過 SSH 傳送執行所需的程式、相依套件清單、鎖定檔與服務範本。VM 若未啟用 linger，畫面會另行詢問，選擇同意才會透過 `sudo` 為目前帳號啟用。此設定影響該帳號的所有使用者服務。若不同意，安裝會停止。可請管理員依第 3 步處理後重試。
4. 安裝程式在 VM 建立 `~/chatgpt-bot`，安裝 Python 環境並啟用 `doremi.service`，查驗首頁後建立 SSH 通道。連線及安裝可能分別要求 SSH 驗證。看到「工作台已就緒」後，直接照[驗收步驟](#先驗證常駐再嘗試模型登入)檢查，無須手動上傳或再次安裝服務。
5. 點「中斷連線」只會關閉通道。日後或換電腦請選「連接既有工作台」，填相同目的地，按「連接工作台」。此選項只開 SSH 通道。安裝程式保留遠端版本和資料，不會自動升級。更新時請保留 VM 目錄中的 `.doremi-install-v1` 安裝標記及原本的 `runtime/`。

若遠端已有手動安裝的 `~/chatgpt-bot` 或不同的同名服務，安裝程式會停止。已有工作台可直接使用第 4 步的手動 SSH 通道，不必刪除或覆寫原目錄。以下第 1 至 4 步供手動安裝或排錯。

## 1. 從個人電腦手動上傳

在存放 `chatgpt-bot.zip` 的目錄開啟終端機。以下所有 `user@vm.example.com` 都要換成你的 SSH 帳號和主機。僅上傳乾淨的安裝包，請勿上傳已用過的安裝目錄、`runtime/` 或 `.venv/`。

```sh
scp chatgpt-bot.zip user@vm.example.com:~/
ssh user@vm.example.com
```

接下來第 2、3 步在 **VM 的 SSH 終端機**執行。使用同一個一般帳號，不要以 root 執行工作台。

## 2. 在 VM 安裝

先確認 `systemctl --user status` 能連上使用者服務管理員。若顯示無法連接 bus，請使用支援 systemd 使用者服務的 VM，直接以部署帳號登入 SSH。缺少 `curl`、`unzip` 或 CA 憑證時，可請管理員執行 `sudo apt-get update` 及 `sudo apt-get install -y curl unzip ca-certificates`。

已有 uv 可跳過以下安裝指令。安裝來源為 [Astral 官方網站](https://docs.astral.sh/uv/getting-started/installation/)。

```sh
curl -LsSf https://astral.sh/uv/install.sh | sh
export PATH="$HOME/.local/bin:$PATH"
uv --version
```

以下為首次安裝。若 `~/chatgpt-bot` 已存在，請先停下來閱讀[更新與備份](../README.md#資料與備份)。服務範本使用固定的家目錄相對路徑，請保留資料夾名稱。

```sh
cd "$HOME"
umask 077
test ! -e chatgpt-bot && unzip -q chatgpt-bot.zip
cd "$HOME/chatgpt-bot"
uv sync --locked --no-dev --python 3.13
.venv/bin/python --version
```

最後一行應顯示 Python 3.13.x。安裝出錯時先排除錯誤，不要繼續啟動。

## 3. 在 VM 啟動使用者服務

下列指令把[服務範本](../deploy/doremi.service)安裝到目前帳號。若已有同名服務，先確認是自己的 Doremi。要在登出後及開機時自動執行，請由有權限的管理員為部署帳號啟用 linger。此選項會影響整個帳號的使用者服務，若原本已啟用，請略過變更指令。

```sh
loginctl show-user "$(id -un)" -p Linger
```

僅在顯示 `Linger=no` 且確認需要常駐時，於部署帳號的 SSH 終端機執行 `sudo loginctl enable-linger "$(id -un)"`，再查一次確認為 `Linger=yes`。

```sh
cd "$HOME/chatgpt-bot"
mkdir -p "$HOME/.config/systemd/user"
install -m 0644 deploy/doremi.service "$HOME/.config/systemd/user/doremi.service"
systemctl --user daemon-reload
systemctl --user enable --now doremi.service
systemctl --user is-enabled doremi.service
systemctl --user is-active doremi.service
```

確認分別顯示 `enabled` 和 `active`。等幾秒讓應用完成初始化，再於 VM 執行以下檢查，預期為 `200`。

```sh
curl -fsS -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8751/
```

若未回傳 200，先排查下方的服務紀錄。成功後輸入 `exit` 離開 SSH。

## 4. 在個人電腦連線

若本機版正在執行，先正常停止它，否則同一個埠無法同時使用。把以下指令中的主機換成自己的主機，在**個人電腦**執行。

```sh
ssh -NT -o ExitOnForwardFailure=yes -L 127.0.0.1:8751:127.0.0.1:8751 user@vm.example.com
```

連線成功通常沒有輸出。保持這個終端機開啟，從同一台電腦開啟 [http://127.0.0.1:8751/](http://127.0.0.1:8751/)。畫面應顯示四個初始 Bot。不要改用 VM 的 IP、`localhost`、其他埠或公開反向代理。

### 先驗證常駐，再嘗試模型登入

1. 新增一個測試 Bot，點「記憶」，確認範圍為「私人記憶」，儲存一則不含機密的測試文字。若要檢查跨 Bot 共用，可依[三層記憶範例](../README.md#讓兩個-bot-共用專案記憶)操作。關閉網頁，點「中斷連線」（手動啟動時按 Ctrl+C），確認已登出其他 VM 終端機。
2. 稍後重新建立通道，重新開啟工作台，確認測試 Bot 和私人記憶仍在，其他 Bot 的「私人」分頁看不到該則文字。可在 VM 比對斷線前後的 `systemctl --user show doremi.service -p MainPID -p ActiveEnterTimestamp`，確認是否重啟。單靠資料存在無法判斷服務是否一直執行。
3. 若你能安排維護時段，重開 VM 後再驗證服務能自動啟動、Bot 保留且模型呈登出狀態。不要為測試中斷現有工作。
4. 選用 ChatGPT 時，依[工作台使用說明](../README.md#使用工作台)登入。保持通道暢通，讓瀏覽器回到 `http://127.0.0.1:8751/auth/callback`。勿複製回呼網址或登入資料給他人。只有回到工作台、看到自己的帳號及可選模型，才表示這次登入成功。送出訊息前仍要核對用量設定。

**ChatGPT 授權驗證範圍**　這裡使用 SSH 轉送本機瀏覽器的回呼，由 VM 上的程式開始並完成授權。此方式仍需在目標 VM 實測。OpenAI 的[自管 VM 文件](https://developers.openai.com/siwc/token-sharing-open-source/self-hosted-vms)另述憑證移轉與自動更新流程，本版尚未實作。若官方授權未通過，請保留停用或改用本機版，勿搬移其他安裝的登入檔。每個安裝主機會建立自己的[主機識別碼](https://developers.openai.com/siwc/token-sharing-open-source)。

**選用 Gemini** 時，以執行 `doremi.service` 的一般使用者在 VM 另裝 [Google Antigravity CLI](https://antigravity.google/docs/getting-started/)，讓服務可從 `~/.local/bin/agy` 或服務的 `PATH` 找到程式。在 SSH 終端機執行 `agy login --no-browser`，依官方指示登入。請勿複製本機憑證到 VM。依[連接 Gemini](BOT_MODELS.md#連接-gemini)確認費用設定及用量，再透過 SSH 通道操作工作台。Google 登入及代理紀錄由 VM 上的 CLI 管理。實際帳號與 VM 需自行驗收。

連線至 VM 工作台並登入後，在左側選擇工作台預設模型，也可在「Bot 詳情」[為個別 Bot 指定模型](../README.md#選擇目前模型)。兩種設定都儲存在 VM，與個人電腦上的本機安裝分開。

各 Bot 的 [Agent 檔案與 Skills](LIBRARY.md#管理-agent-檔案)會在 VM 的 `~/chatgpt-bot/runtime/agents/` 建立明文檔案。請由工作台編輯，按「下載」才會在瀏覽器所在電腦保存副本。還原 VM 上的資料庫後，啟動服務會重新建立檔案。

連線至 VM 工作台後，也能使用[「Grok 匯入」](LIBRARY.md#從-grok-bot-匯入)。檔案由個人電腦的瀏覽器選取，預覽內容會經 SSH 通道交給 VM 處理。確認後資料保存在 VM 的工作台，與本機安裝分開。

## 維護與排錯

以下指令在 VM 執行，依需求選用。

| 操作 | 指令 |
|---|---|
| 查詢狀態 | `systemctl --user status doremi.service --no-pager` |
| 查看最近錯誤 | `journalctl --user -u doremi.service -n 50 --no-pager` |
| 備份前停止 | `systemctl --user stop doremi.service` |
| 啟動 | `systemctl --user start doremi.service` |
| 重啟 | `systemctl --user restart doremi.service` |
| 取消開機啟動並停止 | `systemctl --user disable --now doremi.service` |

- **通道無法建立**　檢查本機 8751 是否被占用，以及 SSH 是否允許本機轉送。若主機政策禁止轉送，請聯絡管理員或使用本機版。
- **通道已開，網頁仍無法連線**　回到 VM 重做第 3 步的 HTTP 檢查。若服務啟動失敗，檢查安裝路徑、虛擬環境及日誌。請勿同時手動啟動第二份服務。
- **本機已更新，VM 仍只有私人記憶**　「部署或連線」會保留已安裝的遠端版本。請先備份 VM 上的資料，再更新 VM 程式。不要用本機的 `runtime/` 覆蓋 VM 資料。

## 維護遠端資料

要在獨立安裝的 VM 和本機同步 Bot，請在兩邊的[同步中心](SYNC.md#github-私人儲存庫)加入同一個 GitHub 私人儲存庫。VM 需能以 HTTPS 存取 `api.github.com`。權杖和同步密碼會經 SSH 通道交給 VM，停止服務後需重新連接。手動替換 VM 的資料庫時，請在停機期間一併移開 `runtime/github-sync.json`，以免下次連接沿用舊的比對基準。

使用中的 VM 可從[同步中心](SYNC.md)加密備份至 Google Drive，含工作台資料庫及 `runtime/workspaces/`。OAuth 用戶端資料和密碼會經 SSH 通道送到 VM。請信任並保護這台主機。工具下載和雲端存取需要 VM 能透過 HTTPS 連到 GitHub、rclone 和 Google。主機服務重新啟動後，需重新連接 Google Drive 並設定自動備份。還原到 VM 時請先連上目標主機，在側欄進入「同步中心」。下列手動維護步驟另適用於離線資料庫備份。

[通知中心](NOTIFICATIONS.md)及[全域停止](../README.md#停止與恢復工作)作用於連線中的 VM。批次停止後可以關閉 SSH 通道，重連時仍會保留停止狀態。[自主任務](AGENT_TASKS.md)的交付檔案與工作區「匯出至主機」都會在 VM 的 `~/chatgpt-bot/runtime/workspaces/` 建立副本，請另行管理。選用的[Codex 程式審查](CODEX_REVIEW.md)需要 VM 服務的 `PATH` 能找到相容的原生 Linux CLI，與本機是否已安裝無關。

- **備份**　先暫停排程、登出並執行 `systemctl --user stop doremi.service`。將 VM 上的 `~/chatgpt-bot/runtime/state.sqlite3` 備份到只有本人可讀的安全位置。若有 SQLite 日誌殘留，請先正常啟停服務再備份。裝置身分檔與登入紀錄留在 VM 原機。
- **還原**　停止服務並另存目前資料後，將可信的資料庫備份放回原路徑。手動還原保留備份當時的排程與工具權限，啟動後請核對並撤銷不需要的項目。自動執行授權不會恢復。
- **更新**　先備份並停機。保留舊版程式與 `runtime/`，用新版的 `app/`、`deploy/`、`pyproject.toml` 及 `uv.lock` 更新原安裝。依前文重新同步相依套件。更新後若服務範本有變更，重新安裝範本並執行 `systemctl --user daemon-reload`，再啟動及驗證。
- **解除安裝**　先登出、停用服務並備份，再移除自己安裝的 `~/.config/systemd/user/doremi.service`，執行 `systemctl --user daemon-reload`。只在本次為 Doremi 啟用 linger 且其他服務不再需要時，才請管理員停用。刪除 VM 前確認已在 VM 以外安全保存所需資料。

參考 [OpenSSH 本機轉送](https://man.openbsd.org/ssh.1#L)、[systemd 使用者服務](https://www.freedesktop.org/software/systemd/man/latest/systemd.unit.html)及 [loginctl 使用者常駐設定](https://www.freedesktop.org/software/systemd/man/latest/loginctl.html)。
