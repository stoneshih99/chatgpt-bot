# 在自己的電腦安裝 Doremi

適合一人使用一台受信任的電腦。第一次安裝要上網下載 Python 和相依套件。看到工作台前不用登入 ChatGPT，也不需要 API Key。若想在電腦關機後保留服務，請改看[自管雲端 VM](INSTALL_VM.md)。

本版已在 macOS 測試圖形介面，在 Ubuntu 測試工作台與桌面捷徑解析。Windows 和 Linux 桌面的實機點選仍待驗證。

## 1. 解壓安裝包

取得 `chatgpt-bot.zip`，把裡面的 `chatgpt-bot` 資料夾解壓至自己的家目錄。Windows 請先「解壓縮全部」，避免出現兩層同名資料夾。使用原始碼的話，直接開啟含有 `pyproject.toml`、`uv.lock` 和 `app/` 的目錄即可。

請勿使用共用資料夾。全新安裝包不應含有 `runtime/` 或 `.venv/`。若你已安裝過，請先看[更新與備份](../README.md#資料與備份)，不要直接覆蓋。

## 圖形化安裝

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

1. 在同一台電腦開啟 [http://127.0.0.1:8751/](http://127.0.0.1:8751/)。請保留這個網址的 IP 與埠號。
2. 首次應看到 Primary、Research、Engineer 和 QA。可以先新增一個 Bot，重新整理後確認它仍在。這一步不會呼叫模型。
3. 要使用模型時，依[首次登入與用量確認](../README.md#使用工作台)操作。每人使用自己的帳號。若登入頁顯示別人的資料，先停止服務並確認安裝來源。
4. 停止時等回覆完成，從左下角登出，再點「停止服務」。手動啟動時可在終端機按 Ctrl+C。只關閉瀏覽器分頁會讓服務繼續運作。
5. 使用圖形介面時請點「啟動工作台」。手動啟動則回到同一目錄，執行 `uv run --locked --no-dev python -m app.main` 即可。重啟後，Bot 與對話應保留，使用模型前須重新登入。

## 無法啟動時

| 現象 | 處理 |
|---|---|
| 找不到 `pyproject.toml` 或 `app.main` | 確認已解壓，在包含 `app/` 和 `uv.lock` 的那一層執行。 |
| `--locked` 提示鎖定檔不一致 | 重新取得同一版本的完整安裝包，勿刪掉鎖定檔強制更新。 |
| `Address already in use` 或 Windows 錯誤 10048 | 先確認是否已啟動另一份程式或 VM 通道。請先在原視窗正常停止它。 |
| 瀏覽器拒絕連線或回傳 403 | 檢查終端機錯誤並使用上方精確網址，勿改用 `localhost`。重啟後重新整理頁面。 |
| 可以開工作台，但無法使用模型 | 查看[授權與用量排錯](../README.md#驗證與排錯)。 |

移除前先登出並停止服務，將要保留的資料[備份到其他位置](../README.md#資料與備份)。移除整個安裝目錄也會移除其中的對話和記憶，無須卸載其他專案共用的 uv 或 Python。
