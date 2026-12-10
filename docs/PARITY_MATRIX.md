# Grok Bot 功能對照

2026-12-10，依 Doremi v1.0 第 3、15 節整理。P0 共 14 項，P1 共 8 項，P2 共 3 項。狀態以完整功能的實際驗收為準。Phase 2 已提供單人工作台。標為 PASS 的範圍僅包括本列說明的本機功能。

| 編號 | 優先級 | 能力 | 狀態 | 尚需驗證 |
|---|---|---|---|---|
| F01 | P0 | 主代理 | NOT_RUN | 指派及切換 Primary 已驗證，跨 Bot 調度尚未實作 |
| F02 | P0 | 建立與管理專職 Bot | PASS | 穩定 ID、增修、複製、停用、封存、恢復與名稱確認刪除 |
| F03 | P0 | 個別歷史與記憶 | PASS | 本機持久化、輸入隔離、記憶增修刪除與重啟測試通過 |
| F04 | P0 | 直接對話 | NOT_RUN | 已實作串流與延續上下文，模擬通過，待新版真實多輪驗證 |
| F05 | P0 | 委派與交接 | NOT_RUN | 任務依賴、產出與驗收證據 |
| F06 | P0 | 平行執行 | NOT_RUN | 併發限制、取消與工作隔離 |
| F07 | P1 | 自主建立 Bot | NOT_RUN | 提議與授權範圍 |
| F08 | P1 | Skills | NOT_RUN | 版本、啟停及兩次重用 |
| F09 | P0 | 例行任務 | NOT_RUN | 實際觸發、停用及保存設定 |
| F10 | P1 | 應用事件 | NOT_RUN | 來源授權與事件去重 |
| F11 | P0 | 共享工作環境 | NOT_RUN | 共享目錄與私有讀寫邊界 |
| F12 | P1 | 瀏覽器及 GUI | NOT_RUN | 獨立工具、人工接管與停止 |
| F13 | P0 | 終端機與程式開發 | NOT_RUN | Codex 已安裝，未驗證受限執行 |
| F14 | P1 | Apps 與 MCP | NOT_RUN | 分 Bot 工具授權 |
| F15 | P0 | 人工審批 | NOT_RUN | 動作與參數綁定、核准僅執行一次 |
| F16 | P0 | Bot 管理介面 | PASS | 已實測清單、中文角色搜尋、釘選、分組與狀態 |
| F17 | P1 | 群組協作 | NOT_RUN | 主責、交接與停止條件 |
| F18 | P1 | Bot 範本 | NOT_RUN | 匯入匯出與隱私檢查 |
| F19 | P0 | 活動紀錄 | NOT_RUN | 已有個別回合與狀態紀錄，缺少跨任務時間軸 |
| F20 | P0 | 離開聊天後繼續工作 | NOT_RUN | [dot 最小常駐測試](CAPABILITIES.md#dot-雲端電腦常駐測試)未通過。完整工作台離線執行尚未驗收 |
| F21 | P2 | 網頁、手機與語音 | NOT_RUN | 手機與語音另評估 |
| F22 | P0 | 帳號與用量 | NOT_RUN | AT19 已通過。真實額度耗盡時的阻塞與恢復尚未實測 |
| F23 | P1 | 共享登入與人工接管 | NOT_RUN | 明確共享範圍與個別授權 |
| F24 | P2 | 分享及團隊 | NOT_RUN | 多人、跨帳號另行評估 |
| F25 | P2 | Bot 市集 | NOT_RUN | 本機目錄與公開服務分開評估 |

## 驗收狀態

- AT03、AT04 的本機操作及送出前上下文隔離為 PASS。AT05 已驗證角色、對話、記憶和單工作復原，未涵蓋排程。AT22 已測單次回覆停止，未涵蓋批次工作。
- AT01 的訂閱授權、兩次推論與人工費用核對通過。完整追蹤證據仍為 BLOCKED，兩次均未取得官方請求 ID，沒有獨立的逐筆帳單證明。詳見[實測紀錄](CAPABILITIES.md)。
- AT19 為 PASS。實際登入頁顯示授權帳號、官方用量入口與模型清單，沒有自行推估帳號餘額。
- AT02、AT10、AT24 的部分分支有模擬測試。未做真實拒絕、刻意耗盡額度或任何付費測試。AT24 尚未覆蓋未開發的排程與工作程序。
- AT20 的原生 dot 橋接在當前版本為 UNSUPPORTED。
- 其他實機驗收為 NOT_RUN。測試環境與已通過的前置檢查見[能力盤點](CAPABILITIES.md)。

公開流程依據為 [Grok Bot 管理](https://docs.grok.com/grok-bot/bots)、[工作方式](https://docs.grok.com/grok-bot/how-grok-bot-works)、[主動提醒](https://docs.grok.com/grok-bot/initiative)、[協作](https://docs.grok.com/grok-bot/chat-and-collaboration)與[例行任務](https://docs.grok.com/grok-bot/skills-routines-and-automations)。
