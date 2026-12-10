# Veloce 實驗報告

## 方法

案例共 20 個。Elementwise、reduction、dot product、matrix multiplication、stencil、prefix sum 各含三種來源寫法，外加兩個 data-dependent gather / permutation 作為 UNKNOWN。案例為合成數值程式，由同一 Codex 工作階段設計。匿名流程移除來源識別和 LLVM metadata，正規化可讀符號；離線審閱接收 hash、normalized IR、基本特徵及允許的 ABI 契約。評分器在事後以 manifest 的 ground truth 比對。部分改寫在 lowering 後結構近似。這個小型同源資料組的結果可能高估對陌生程式的判讀能力。

原始程式以 `-O0` 獨立執行作 reference，另測 `-O3` 和 `-O3 -march=native`。所有釋出組態禁止 FP contraction 與 fast-math。每候選分別執行 16 組向量或矩陣 holdout，含零長度、tail、跨尺寸、正負數、signed zero、極端幅度、NaN/Inf、輸入是否被改動與輸出 canaries。額外跑獨立 UBSan trap build。通過差分的離線候選最大有限絕對與相對誤差均為 0，具體不一致狀態與非有限值檢查由各候選結果列出。

效能以專用 C++ harness 的 native release build 執行，先暖機 5 batches，每個獨立 process 收 13 個 per-call timing 樣本，每尺寸至少 2 次。Run median 跨距超過 12% 時加測第 3 次，仍過門檻則證據標示不穩定。樣本包含函式呼叫和防 DCE 的 volatile 觀測開銷。驗證與 benchmark 使用不同固定種子。以同一尺寸下兩個最佳化 baseline 的最快 median 比較，候選只有在所有測試尺寸都通過驗證與跨 run 門檻時才被採用。

## H1 · 離線語義判讀

| 類別 | 例數 | Recorded AI Artifact | Deterministic heuristic |
| --- | ---: | ---: | ---: |
| Elementwise | 3 | 3 | 3 |
| Reduction | 3 | 3 | 3 |
| Dot product | 3 | 3 | 3 |
| Matrix multiplication | 3 | 3 | 3 |
| Stencil | 3 | 3 | 0 |
| Prefix sum | 3 | 3 | 0 |
| UNKNOWN | 2 | 2 | 2 |
| 合計 | 20 | 20 | 14 |

啟發式對 stencil 和 prefix sum 都回傳 UNKNOWN。人工可追溯的 SSA 證據隨 [semantic_recovery.json](semantic_recovery.json) 保存，尚無獨立審查者的證據評分。Recorded 組的模型分數是生成者自行填寫的判讀信心，沒有校準。Live H1 未量測。

## H2 · 合成候選正確性

18/18 個離線合成候選成功編譯、執行、通過差分與額外 UBSan 測試。候選按類別採用 register tiling、ordered unrolling 或 sliding window，兩個 UNKNOWN 只測 compiler baseline。20/20 個刻意錯誤對照編譯後因差分資料不一致被拒絕，從未參與 final selection。比較包含有限誤差與非有限不相符計數。Live H2 與迭代改善率未量測。

## H3 · 硬體與效能

| 採用案例 | n=15 | n=48 | n=95 |
| --- | ---: | ---: | ---: |
| matrix_multiplication-1 | 2.03× | 3.91× | 3.90× |
| matrix_multiplication-3 | 2.54× | 4.19× | 3.79× |

表格以每尺寸最快 conventional baseline 正規化。最大可靠觀察為矩陣第三案 n=48 的 4.19×，同一點對 `-O3` 為 4.19×，對 `-O3 -march=native` 為 4.31×。四欄 register microtile 提高資料重用，保留每元素累加順序。第三案的來源使用線性索引攤平，另外包含回推 row/column 的算術成本。結果僅適用於所測實作、尺寸與硬體。

20 案中 18 案保留 conventional baseline。18 個離線候選有 2 個採用、5 個穩定但未達門檻、11 個有不確定性。包含未採用的 deterministic templates 在內，17 個 kernel 至少有一個對照候選在某尺寸較慢。完整 pipeline wall time 中位數 6.96 秒，包含分析、驗證、編譯與量測；離線作者的生成成本未量測。編譯時間、全部獨立 run 和逐尺寸 P95 均有保存。

數據來自同一台 Cloud AMD EPYC 7763、CPU 配額兩核心。虛擬化、共享硬體、排程和時脈都可能改變排序。這份 H3 支持在指定案例使用候選篩選機制，推廣到其他 CPU 或未見 workload 仍需試驗。即時推論和四組 AI ablation 未完成。

## 原始證據

- 研究分類與操作標籤：[semantic_recovery.json](semantic_recovery.json)
- 所有候選與失敗原因：[candidate_validation.json](candidate_validation.json)
- 逐 baseline 比較：[baseline_comparisons.json](baseline_comparisons.json)
- ns 原始樣本：[raw_timings.json](raw_timings.json) 與 [benchmark_results.csv](benchmark_results.csv)
- 匯總與硬體：[experiment_summary.json](experiment_summary.json)、[environment.json](environment.json)
- 重現入口：[scripts/run_experiments.sh](../scripts/run_experiments.sh)

## 補充 · 硬體資訊遮蔽對照

[hardware_ablation.json](hardware_ablation.json) 固定三個矩陣來源、同一個 Semantic IR、相同 `-O3 -march=native`、數值契約與 runner，僅在 deterministic synthesis 隱藏 ISA 與 cache 欄位，順序逐案交替。實際 profile 使模板由 32 欄 tile 變 128 欄。前兩案在 n=48 與 n=95 的穩定組合中，128 欄模板相對 32 欄模板為 1.30–1.39×，n=15 的差異很小且有一次反向。第三案在 n=48 與 n=95 仍有明顯跨執行波動。兩種模板都未通過相對 compiler baselines 的全尺寸採用門檻。這組對照範圍僅限 deterministic tile policy。
