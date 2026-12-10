# 交付紀錄

| 階段 | 狀態 |
| --- | --- |
| 環境 | Clang 19.1.7 使用者空間安裝並產生 IR 和 assembly。bubblewrap + seccomp 已執行。 |
| 垂直切片 | C/C++ ABI → LLVM → Semantic IR → 候選 → 差分／UBSan → 原生 benchmark → 選擇與匯出已串接。 |
| 研究組 | 六類 18 案，加兩個 UNKNOWN。測量證據、失敗原因、逐尺寸資料在 `results/`。 |
| 產品 | FastAPI + 瀏覽器 workspace。Chromium 驗證分析、最佳化、錯誤候選、歷史結果、ZIP 與手機版寬度。 |
| 即時推論 | OpenAI-compatible payload、schema 與 bounded retry 有測試。Cloud 曾測到端點 HTTP 401，授權推論仍待驗證。 |
| 發布 | GitHub 工作分支與 Demo Day 材料見提交 manifest。 |
