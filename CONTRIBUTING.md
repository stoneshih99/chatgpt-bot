# Doremi 開發協作指南

**只有儲存庫擁有者 `@stoneshih99` 可以直接推送到 `main`。** 其他貢獻者請從最新的 `main` 開分支，一個 PR 解決一個問題，經 `@stoneshih99` 核准後再用 **Squash and merge** 合併。

本指南適用於公開的 `stoneshih99/chatgpt-bot` 原始碼庫。工作台的 [GitHub 私人同步](docs/SYNC.md)使用獨立儲存庫，自動同步的提交不走這套流程。

## 第一次送 PR

1. 先看有沒有同題的 Issue 或 PR。牽涉多人或資料格式的變更，先在 Issue 留下做法與影響。小修正可直接送 PR。
2. 從 `main` 開一個描述工作的短分支，例如 `fix/sync-conflict`、`docs/sync-guide`。Codex 建立的分支使用 `codex/` 前綴。
3. 修改、驗證後，只提交這次要改的檔案。推送到自己的分支。
4. 到 GitHub 開 PR，目標選 `stoneshih99/chatgpt-bot` 的 `main`，比較分支選自己的工作分支。需要提早討論可先開 Draft，完成後再請人審查。

**[用 GitHub Desktop](https://docs.github.com/en/desktop/working-with-your-remote-repository-on-github-or-github-enterprise/creating-an-issue-or-pull-request-from-github-desktop)** 時，切到 `main`，取得最新變更後選「New Branch」。勾選本次檔案，把下方格式的標題填在「Summary」。提交後選「Publish branch」→「Preview Pull Request」，核對目標分支和差異，再選「Create Pull Request」。

**用命令列** 時，以下示範只改同步教學。先確認工作區沒有混入其他工作，再依實際內容替換分支、檔名和標題。

```sh
git status --short
git fetch origin
git switch -c docs/sync-guide origin/main

# 編輯 docs/SYNC.md，確認步驟和連結後再繼續
git add -- docs/SYNC.md
git diff --cached --check
git diff --cached
git commit -m "[DOC] 補充第二台工作台加入同步的步驟"
git push -u origin docs/sync-guide
```

沒有原始碼庫的寫入權限時，先 [Fork 到自己的帳號](https://docs.github.com/en/pull-requests/how-tos/create-pull-requests/creating-a-pull-request-from-a-fork)。從已同步最新 `main` 的 Fork 開分支，推送到自己的 Fork，再向原始碼庫送 PR。

## Commit 和 PR 標題

使用 `[類型] 動詞＋具體變更`，以繁體中文寫清楚改了什麼，技術名稱保留原文。每個 Commit 聚焦一個目的，PR 標題概括合併後的結果。功能連同測試、文件一起交付時，選主要變更的類型。

| 類型 | 什麼時候用 | 標題範例 |
|---|---|---|
| `[ADD]` | 新增功能 | `[ADD] 新增 GitHub 同步版本紀錄` |
| `[FIX]` | 修正錯誤 | `[FIX] 修正同步時覆蓋未儲存草稿的問題` |
| `[MOD]` | 調整既有行為或設定 | `[MOD] 調整自動同步的檢查間隔` |
| `[REF]` | 重構且維持原有行為 | `[REF] 抽出三層記憶的驗證邏輯` |
| `[DOC]` | 只改文件 | `[DOC] 補充第二台工作台加入同步的步驟` |
| `[TEST]` | 只改測試 | `[TEST] 補上兩台工作台同時改名的案例` |

## PR 說明與驗證

依 [PR 範本](.github/pull_request_template.md)寫出問題、改動、驗證方式與結果。如果有相關 Issue，附上編號。範例如下。

> **[FIX] 修正兩台工作台同時修改指示時未顯示衝突的問題**
>
> 兩台工作台分別修改同一個 Bot 的指示後，第二台會直接覆蓋第一台。現在會先顯示兩版，等使用者選擇。
>
> **驗證**　在兩套隔離工作台修改同一份指示，依序同步。已確認出現選版畫面，選定後兩邊內容一致。使用模擬 GitHub，未測真實帳號。
>
> **風險與回復**　只改衝突判定，資料格式不變。若判定異常，先暫停自動同步，再回復此 PR。

依改動範圍選擇驗證方式，列出實際執行的指令或操作、結果和未測部分。

| 變更 | 最少要確認的內容 |
|---|---|
| 只改文件 | 預覽排版、檢查連結與範例。無須跑整套程式測試。 |
| 功能或修正 | 跑受影響的測試。修正錯誤時，盡量先用失敗測試重現，再確認修正後通過。 |
| 介面 | 在桌面及窄螢幕操作，附去識別化截圖或錄影。 |
| 資料庫、同步、授權或安裝更新 | 說明資料與相容性影響、失敗情境、回復方式。分清模擬測試和實機驗證。 |

在專案根目錄執行相關測試，例如 `uv run --locked --python 3.13 python -m pytest -q tests/test_workspace.py`。更多指令見 [開發與驗證](AGENTS.md#開發與驗證)。

**送出前檢查所有提交、PR 文字、截圖與紀錄。** 不要放入 `runtime/`、`dist/`、`doremi-v1.bin`、資料庫、備份、真實對話或記憶、OAuth 設定檔、回呼網址、密碼或權杖。範例請用測試資料。

## 審查與合併

- **作者** 送出可供審查的 PR 後，GitHub 會依 [CODEOWNERS](.github/CODEOWNERS) 邀請 `@stoneshih99` 審查。Draft 請先轉為 Ready for review。收到意見後，將修正推到原分支並回覆處理結果。有合併衝突時，先將最新 `main` 合入自己的分支，解決衝突並重跑受影響的驗證。勿強制推送他人的分支。
- **審查者** 核對需求、資料安全和測試證據。請標明哪些問題需要修正、哪些只是建議。其他成員也可參與審查，但仍須由 `@stoneshih99` 核准。核准後若推送改變 PR 差異的新提交，需重新取得核准。
- **合併者** 確認 `@stoneshih99` 已核准最新變更、阻擋問題已處理、相關檢查通過，再用 **Squash and merge**，以 PR 標題作為合併提交標題。合併後可刪除已完成的工作分支。
