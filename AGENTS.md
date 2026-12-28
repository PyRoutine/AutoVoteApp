# AutoVoteApp 專案開發與發布規則

> 建立日期：2026-12-28（原因：新功能／加速優化需先累積足夠實機樣本驗證穩定度，避免未經充分實測直接推送給正式版使用者）

## 1. 開發版模式（Beta 測試頻道）規則

所有新功能、效能優化、TDCC 流程改動，**一律先走開發版模式實測，確認穩定後才上線正式版**。

### 1.1 版本號規範
- **正式版（Stable）**：`X.Y`（例：`5.4`、`5.5`）
- **開發版（Beta）**：`X.Y-beta.N`（例：`5.5-beta.1`、`5.5-beta.2`）
- **版本排序規則**（實作於 `modules/updater.py`）：
  `5.4 < 5.5-beta.1 < 5.5-beta.2 < 5.5 < 5.6-beta.1`
  正式版 `5.5` 永遠高於同主版號的 `5.5-beta.*`，確保開發版測試者在正式版上線時自動無縫升級回正式版。

### 1.2 更新頻道與檔案分流
| 頻道 | 完整版設定檔 | 精簡版設定檔 | GitHub Release 類型 | 對象 |
| :--- | :--- | :--- | :--- | :--- |
| **正式版（`stable`，預設）** | `version.json` | `version_lite.json` | `prerelease: false`（Tag `v5.5`） | 全體一般使用者 |
| **開發版（`beta`）** | `version_beta.json` | `version_lite_beta.json` | `prerelease: true`（Tag `v5.5-beta.1`） | 開發者與自願測試者 |

- 一般使用者預設位於 `stable` 頻道，完全不會收到開發版通知。
- 開發者／測試者可在程式「系統資訊 → 更新頻道與開發版模式」勾選開啟，或直接執行開發版 EXE（檔名含 `-beta.N`，頂部與視窗標題皆會顯示 `開發版` 標示）。
- 開發版頻道檢查更新時會同時比對 `version*_beta.json` 與 `version*.json` 取較新者，避免正式版上線後卡在舊開發版。

### 1.3 分支與發布隔離（`main` + `dev` 雙分支流程）
- **`main` 分支（正式版主幹）**：只保留已通過實測、可隨時發正式版的穩定程式碼。
- **`dev` 分支（開發版主幹）**：整合所有開發中功能、效能優化與 Beta 修正，作為開發版（`X.Y-beta.N`）打包來源。
- **功能／修復分支**：新功能（`feat/*`）、效能優化（`perf/*`）、除錯（`fix/*`）一律從 `dev` 開出，完成後透過 PR 合併回 `dev`；小型修正可直接提交至 `dev`。
- **發布開發版時（於 `dev` 分支執行）**：
  - 僅打包並上傳 GitHub **Pre-release** 與更新 `version_beta.json`／`version_lite_beta.json`。
  - **嚴禁**在開發版階段覆蓋 `main` 上的 `.py` 原始碼、正式版 `version.json`／`version_lite.json` 或刪除本地正式版 EXE。
  - 若僅需本機實測，優先使用本地打包（不上傳 GitHub），待需要跨機測試或給測試者試跑時再發 Pre-release。

### 1.4 升級正式版（上線）門檻
必須符合以下條件，才可由 `dev` 開 PR 合併進 `main` 並發布正式版（`X.Y`）：
1. **樣本數驗證**：已於真實 TDCC 環境以開發版累積足夠樣本數（含多帳號、跨頁股東會、投票簽章、撤銷選憑證、單筆補圖、E-Gift 掃描）。
2. **穩定度確認**：執行報告（`Log/*_自動化任務報告.txt`）無卡死、無憑證簽章中斷、無漏圖或異常重試。
3. **防呆與雙版本檢查**：通過 `python tests/preflight_check.py --channel stable`（語法編譯、版本排序、更新頻道回退、敏感檔保護、`main` 分支檢查，以及完整版 `AutoVote`／精簡版 `AutoVoteLite` 獨立 GUI 啟動冒煙測試）。
4. **合併與發版**：由 `dev → main` 透過 PR 合併後，切回 `main` 以正式版頻道打包並發布同版號雙版本 EXE（`AutoVote_vX.Y.exe` + `AutoVoteLite_vX.Y.exe`）與更新 `version.json`／`version_lite.json`。

## 2. 安全與機密檔案保護

- 絕不將本地發布腳本（含 Token）、私有模組、產出 EXE、截圖、Log、版本暫存檔納入 Git（由 `.git/info/exclude` 排除）。
- 對話、Commit、PR、Issue、日誌截圖中絕不暴露任何真實身分證字號、股東姓名、憑證密碼或 API Token。
