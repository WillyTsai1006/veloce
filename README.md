# Veloce

**v1.0 Demo Day 送件版** · [正式提交材料](docs/final_submission/SUBMISSION_MANIFEST.md) · [Linux 安裝與操作](docs/final_submission/03_Product_Access.md) · [本輪證據](results/v1.0/)

**Recover Lost Semantics. Unlock Hardware Performance.**

Veloce 是 AI-assisted semantic compiler 研究原型。它從 Clang 產生的 LLVM IR 復原數值運算的意圖，用結構化 Semantic IR 和實際硬體選擇候選策略，再由獨立差分測試與原生效能量測決定是否採用。若候選未通過，系統保留最合適的編譯器 baseline。

[4:27 正式 Demo 影片](docs/final_submission/02_Demo_Video.mp4) · [v1.0 技術交付](docs/final_submission/FINAL_TECHNICAL_REPORT.md) · [定點實驗](results/v1.0/experiment_report.md) · [系統邊界](docs/final_submission/04_System_Boundary.pdf)

## v0.2 研究分支

v0.2 加入證據可追溯的 scalar LLVM 分析、型別化 Semantic IR、deterministic autotuning、交錯配對 benchmark 與精確尺寸 adaptive dispatch。v0.1 的提交材料與實驗留在穩定提交 `172757d`。 [技術報告](docs/v0.2_technical_report.md) · [審查回覆](docs/v0.2_review_response.md) · [新版研究結果](results/v0.2/experiment_report.md)

用工作台的 **Structural analysis** 查看 CFG 和 PHI，透過 **Scalar IR evidence** 找到所列行號。展開 **Optimization controls** 可選 Global 或 Adaptive。Adaptive 只會採用經完整派送器複驗的精確尺寸，其餘尺寸回退至 compiler baseline。

重跑 v0.2 研究時，將新資料寫入獨立目錄。

```bash
source scripts/cloud-env.sh
.venv/bin/python -m experiments.run_v02 --output /tmp/veloce-v02-study
```

## 啟動

在 Linux 使用 Python 3.11+、Clang / Clang++、系統 linker 與 C/C++ 開發標頭、bubblewrap、prlimit、libseccomp2。需支援非特權使用者、mount、PID 與 network namespaces，並允許載入 seccomp。Cloud 驗證組合為 Debian 13、Python 3.12、Clang 19.1.7、bubblewrap 0.12.0。以下安裝命令供評審或維護者使用。

```bash
# Debian / Ubuntu
sudo apt-get update
sudo apt-get install clang clang-19 build-essential bubblewrap util-linux libseccomp2 python3-venv
export VELOCE_CLANG=/usr/bin/clang++-19
./scripts/setup.sh
./scripts/start.sh
```

開啟 `http://127.0.0.1:3000/`。選 **matrix multiplication · 3**，保留 **Recorded AI Artifact** 與 **Strict**，按 **Analyze** 或 **Optimize**。**Research results** 顯示隨版本保存的歷史資料，與現在的執行分開。**Export evidence** 下載來源、旗標、候選紀錄、原始計時和重現清單。

發行版若使用其他 clang 套件名稱，可以透過 `VELOCE_CLANG` 指定完整執行檔。Recorded key 是匿名 IR 的 SHA-256，預設產物屬於 Debian Clang 19.1.7。LLVM 版本或編譯器 build 會影響 IR，未命中時改用 **Deterministic Baseline**，或設定 **Live Inference**。Recorded 與 Live 都維持精確的契約檢查。

## 輸入與數值契約

```cpp
extern "C" void kernel(const float *a, const float *b, float *out, int n) {
    for (int i = 0; i < n; ++i) out[i] = a[i] * b[i] + b[i];
}
```

C17 使用相同函式簽章並省略 `extern "C"`。Veloce 使用 Clang AST 檢查函式型別。輸入與輸出各自有獨立 f32 buffer，向量大小為 `max(1,n)`，方形 row-major 矩陣為 `max(1,n*n)`。純量可寫入 `out[0]`，stencil 可保留未覆寫邊界。kernel 僅讀輸入與寫輸出，輸出不得依賴上次呼叫。支援驗證尺寸上限為向量 16384、矩陣 256，匯出的候選必須由整合者在目標工作負載重新驗證。

Strict 逐位元比較 f32（包含 signed zero 和 NaN 位元），並使用 `-ffp-contract=off -fno-fast-math`。Relaxed 使用 `abs(candidate-ref) <= atol + rtol * abs(ref)`，並比較非有限值類型和無窮大符號。相對誤差報告以 `max(abs(ref), 1e-38)` 為分母。

## 即時推論

把 `LLM_BASE_URL`、`LLM_MODEL` 與所需的 `LLM_API_KEY` 設為私密程序環境變數。若由本機瀏覽器使用，設定 `VELOCE_ENABLE_LIVE_HTTP=1` 後在 loopback 重啟，再選 Live inference，或讓 Hybrid 只在解析未完成時發出請求。可設定 `LLM_TIMEOUT`、`LLM_MAX_RETRIES` 與 `LLM_MAX_TOKENS`。範例請見 [.env.example](.env.example)。腳本使用程序環境變數，管理者可透過服務或 Cloud Secrets 注入。執行 Live 時，匿名 IR 與數值契約會送到指定 provider，候選生成則會另外傳送原始碼與量測回饋。歷史結果來自 Codex 離線審閱與合成。見 [最終報告](FINAL_REPORT.md)。

## 驗證與重現

```bash
./scripts/test.sh
./scripts/run_experiments.sh --output /tmp/veloce-results
# 不同版本的 Clang 可跑 deterministic 組
./scripts/run_experiments.sh --mode deterministic --output /tmp/veloce-deterministic
# 產品瀏覽器檢查，服務啟動時執行
.venv/bin/python scripts/browser_check.py
```

瀏覽器測試使用系統 Chromium，可用 `CHROMIUM_BIN` 更換路徑。若出現 `EXECUTION_BLOCKED`，檢查 bubblewrap、libseccomp 和使用者 namespace 是否可用。Veloce 的原生 runner 會拒絕在隔離初始化失敗時執行。請在本機 loopback 或個人受保護預覽使用，公用服務需要獨立隔離與身分驗證設計。Cloud 數值會隨負載與 CPU 而變動。

## 專案結構

- `core/` 定義 ABI、Semantic IR、硬體探測、候選模板、native harness、驗證和排序。
- `runtime/` 管理方案生成、provider、隔離編譯與執行、pipeline 和匯出。
- `api/` 與 `frontend/` 提供 FastAPI 工作佇列與響應式工作台。
- `examples/` 與 `experiments/` 保存 C/C++ 研究案例、匿名 IR 準備器、離線審閱及實驗 runner。
- `results/` 與 `docs/submission/` 保存研究和交付成果。
