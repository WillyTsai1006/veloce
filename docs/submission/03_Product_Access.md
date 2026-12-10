# 產品存取

## 評審可攜版

從 GitHub 工作分支下載完整來源 ZIP，解壓後依 [README](../../README.md) 安裝 Linux 依賴及啟動。應用會監聽本機 `127.0.0.1:3000`。驗證過的 Recorded Demo 使用 Debian Clang 19.1.7 與 Linux namespace。產品內的 **Research results** 和 [研究檔案](../../results/) 可直接查看歷史量測。

Cloud Codex owner-only 預覽僅在此任務的暫用環境運行期間可用。Demo Day 交付使用可攜來源 ZIP、已錄製 MP4 和截圖。沒有可供評審連線的公開原生執行服務。

## 審查者快速重播

1. 開啟 **Kernel workspace**，選 **matrix multiplication · 3**。
2. 切到 **Recorded AI Artifact**，按 **Analyze**，查看 LLVM IR、Assembly 和 Semantic IR。
3. 按 **Optimize**，查看候選與 negative control，再開啟 Benchmark。
4. 點 **Export evidence**，下載獨立證據 ZIP。

若 namespace 或 seccomp 在評審環境被禁止，runner 會回報 `EXECUTION_BLOCKED`。可先透過影片、截圖、瀏覽歷史證據或切換到支援的 Linux 主機檢查產品。
