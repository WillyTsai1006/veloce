# Veloce v1.0 技術交付報告

Veloce 把 C17／C++20 的固定 f32 ABI 降至 LLVM，提取 CFG、SSA、PHI 與位址證據，經由型別化語義生成候選。正確性門檻通過後，原生配對量測才有資格影響選擇。這是可執行的研究原型。正式分支 `veloce/v1.0-submission` 接自 v0.2，歷史材料沿用各自固定提交。[v0.1 穩定提交](https://github.com/WillyTsai1006/veloce/commit/172757df1c9a917bc32e9103abd313b289b182e7) · [v0.2 穩定提交](https://github.com/WillyTsai1006/veloce/commit/09a25f091eb6d1faa9c12bc123bd88044fbbac47)

| 項目 | 狀態 | 交付證據 |
|---|---|---|
| Semantic IR v2 | VERIFIED | 轉置 B 存取、exclusive prefix、SSA 指令及相位；其餘未支援 induction 棄權 |
| Hybrid | VERIFIED | 解析完整時跳過推論，mock 驗證 typed recovery、拒絕和安全 fallback；回復測試故意注入 deterministic 棄權 |
| Live AI | BLOCKED | `LLM_BASE_URL`、`LLM_MODEL`、`LLM_API_KEY` 未設；真實連線、推論、token usage 與 Live refinement 暫無實測 |
| Evidence checker | VERIFIED | 檢查契約、軸、guard、f32 讀寫、GEP、算式運算子及 SSA operands；來源標為假說，候選另走差分 |
| Numerical contract | VERIFIED | Strict 位元比較及保序；Relaxed 明確設定容差後可擴展候選；四累加器的實際精度與效能見定點實驗 |
| 診斷與成本 | VERIFIED | 指出未採用理由，標記量測不確定性與證據等級；實測主要階段，估算排除離線生成與部署成本 |
| Benchmark / Adaptive | VERIFIED | 既有五輪交錯、配對門檻及 exact-size fallback 保留，矩陣 4.20× 單點重現；本輪三案均維持基線 |
| 獨立泛化 | PARTIALLY IMPLEMENTED | 同 18 案修復後重評，另三個同作者回歸，缺獨立模型或審查者的全新盲測 |
| ASan | UNVERIFIED | 前次 shadow mapping 受執行位置空間上限限制；保留原隔離及 UBSan、canary |

## 研究結果

| 版本與母體 | 恢復 | 替代候選通過 | 錯誤對照拒絕 | 採用與效能 |
|---|---|---|---|---|
| v0.1 原 20 | 規則 14/20，Recorded 20/20，同作者階段 | 18 | 20/20 | 2 採用，18 baseline；矩陣第三案 n=48 4.19× |
| v0.2 原 20 | 原研究曾讀取相同低階表徵 | 36 | 20/20 | 2 採用；30/36 INCONCLUSIVE；該單點 4.20× |
| v0.2 合成 18 | 規則 8/18，確定性 13/18，算式 10/13，OOD 誤判 0/3 | 30 | 18/18 | 0 採用；25/30 INCONCLUSIVE |
| v1.0 同合成 18 | 確定性 15/18，算式 11/13，OOD 誤判 0/3 | 本輪未全跑 | 本輪未全跑 | 僅重新評分語義 |
| v1.0 定點 3 次執行 | Recorded 矩陣、確定性 Hybrid 內積 Strict／Relaxed | 7 | 3/3 | 0 採用；7/7 INCONCLUSIVE；矩陣 n=48 4.20× |

v0.1／v0.2 的 22／31 項測試是歷史結果，本輪 39/39 通過。另開兩次原生驗證，轉置及 exclusive prefix 的替代來源各通過 28/28 差分與 UBSan，兩案皆保留 compiler baseline。流程、輸出與完整測試日誌見 [定點研究報告](../../results/v1.0/experiment_report.md)、[目前測試](../../results/v1.0/tests.txt) 及 [實際 Chromium QA](../../results/v1.0/browser.txt) 和 [Adaptive 工作流回歸](../../results/v1.0/browser_adaptive.txt)。HTTP fixture 提供本機 fake service，方法測試與真實推論分開計數。Live 的實測呼叫次數為零。

## 一致性與限制

影片維持已人工觀看驗收的 v0.2 實況，zh-TW-HsiaoChenNeural、−2%、267 秒、無配樂。新版產品以五張 Chromium 截圖展示。重驗包括 H.264/AAC 全解碼、27 段字幕與旁白對齊，手機尺寸 Chromium 播放及七點跳轉。[媒體 QA](../../results/v1.0/demo_qa.txt)

執行依賴 bubblewrap、seccomp、有限 CLI 與空憑證環境。候選和 harness 在同一原生 process，驗證觀測仍有限。付費或帶金鑰的 HTTP 模式預設關閉，只允許本機 opt-in。量測於 AMD EPYC 7763 的雲端容器，Clang 19.1.7，有固定 CPU affinity，仍可能受共用主機波動。有限差分、schema 與結構證據檢查不構成形式化證明。本輪保留完整歷史資料，不以 v1.0 定點結果取代舊統計。

[正式送件清單](SUBMISSION_MANIFEST.md) · [產品安裝](03_Product_Access.md) · [本人確認](USER_ACTIONS.md)

從清空的新目錄解壓送件候選 ZIP，透過鎖定 wheel 安裝新 venv 並通過 dependency check，依 README 啟動後，實測 Recorded 和 Hybrid Analyze、自訂 kernel Optimize、錯誤候選拒絕、原生量測及 ZIP 匯出。[安裝日誌](../../results/v1.0/package_setup.txt)
