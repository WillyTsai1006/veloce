# Veloce v1.0 產品與執行方式

從本送件檔解壓進入專案根目錄。正式提交所附 GitHub SHA 是整包的版本識別。可回退的 v0.2 提交為 `09a25f091eb6d1faa9c12bc123bd88044fbbac47`。

- [GitHub 專案](https://github.com/WillyTsai1006/veloce)
- [v0.2 固定原始碼 ZIP](https://github.com/WillyTsai1006/veloce/archive/09a25f091eb6d1faa9c12bc123bd88044fbbac47.zip)

## Linux / WSL2

需要 Python 3.11 以上（含 venv）、Clang/Clang++、bubblewrap，以及允許非特權 user namespace 的 Linux 環境。重現本次量測優先使用 Clang 19.1.7、x86-64 與 CPU affinity。WSL2 的 kernel/發行版設定若阻擋 namespace，改在支援的 Linux 主機執行。目前送件不依賴永久部署。

```sh
sudo apt-get install python3 python3-venv clang bubblewrap
bash scripts/setup.sh
bash scripts/start.sh
```

在瀏覽器開啟 `http://127.0.0.1:3000`。選 Matrix Multiplication 1 或 Elementwise 1，先按 Analyze，再按 Optimize。在 Candidates 檢查故意錯誤的 `negative` 對照，在 Benchmark 檢查配對樣本及最終採用結果，在 Export evidence 下載可編譯來源與證據。自訂 C17／C++20 核心需遵循 `void kernel(const float* a, const float* b, float* out, int n)`，C++ 需加 `extern "C"`。f32 前置條件請見系統邊界文件。

若出現 `EXECUTION_BLOCKED`，先確認 `clang --version`、`bwrap --version` 與本機 namespace 政策，保留隔離設定。Recorded 比對依賴匿名 IR fingerprint，compiler 版本差異可能造成未命中，可切換 Deterministic 或 Hybrid。量測落在 INCONCLUSIVE 時，檢查配對分布、CPU 負載與 fallback。獨立的 CI／雲端重新量測屬新批次。

## 推論設定

在本機終端或部署環境的私密 secret manager 注入 `LLM_BASE_URL`、`LLM_MODEL`、`LLM_API_KEY`。金鑰不貼到瀏覽器、不加入 Git。開始前可檢查 `.env.example` 的 timeout、token 與 retry 設定。若啟用瀏覽器操作，額外設 `VELOCE_ENABLE_LIVE_HTTP=1`，服務維持 127.0.0.1 綁定並停用 proxy header forwarding。Live／Hybrid 的 HTTP 端點有 loopback 保護，帶金鑰的服務維持本機私用。送件快照的 Live 推論驗證為 BLOCKED。

## 重現

```sh
bash scripts/test.sh
.venv/bin/python -m experiments.run_final
```

實驗命令會重建 checkout 內的 `results/v1.0` 資料檔。請在新解壓的副本執行以保留送件證據。
