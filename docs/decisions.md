# 工程決策

| 決策 | 理由 |
| --- | --- |
| 單一 C ABI，支援 C17 與 C++20 | 先做好可獨立執行、驗證與匯出的垂直切片，避免猜測指標 ABI。 |
| FastAPI + 原生 JS、CSS、Canvas | 一個可攜程序啟動，UI 仍有實際編輯器、工作佇列、圖表、候選比較及匯出。 |
| Clang AST 型別檢查、IR 使用 SSA 符號正規化 | 分別解決 ABI 驗證和語義實驗的名稱洩漏。 |
| 三種固定編譯器比較 | 每個尺寸採用通過驗證的最快最佳化 median 計算 speedup。 |
| 跨獨立執行門檻 | 每尺寸須通過測試、兩個最佳化 baseline 都可用、執行 median 漂移 ≤12%，且最慢候選 run median 至少保有 7% 比值餘裕。 |
| Strict bitwise 與 explicit relaxed tolerance | 將數值決策留給使用者契約，避免為快速結果默默放寬。 |
| Namespace 與 runtime seccomp 搭配 | Cloud 已測過非特權隔離。編譯器和候選各自使用不同掛載。單執行緒限制也排除了自動平行候選。 |
| Recorded 依匿名 IR hash 對齊 | 相同範例之外的程式不能誤用預先產生的結果。 |
| .deb 解包 Clang 19 | 現有 Cloud 無 Clang，使用者空間安裝 Debian 套件。 |
| 獨立 C++ harness + Python unittest + Chromium Playwright | 保留原生測量與可重現的後端、瀏覽器驗證。 |
