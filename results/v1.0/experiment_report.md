# Veloce v1.0 定點實驗

## 恢復與失敗分析

同一組 v0.2 合成 holdout 以原順序重新分數。比對操作及 oracle 並保留兩輪各自的 scalar LLVM fingerprint，避免將模型訓練或讀取 oracle 誤當成恢復。結果分別為 v0.1 規則 8/18、v0.2 確定性 13/18、v1.0 確定性 15/18，算式由 10/13 變為 11/13。三個 OOD 仍全部 UNKNOWN。矩陣兩案無算式 oracle，因此矩陣分類修復不增加算式分數。新加的三個同作者回歸分別通過加權 exclusive prefix、向量差值縮放與 gather 棄權，獨立泛化及 Live 評估尚未完成。

| 歷史封包 SHA 前綴 | 原失敗與 LLVM 證據 | v1.0 結果 |
|---|---|---|
| `86ea01095` | 反向 stencil 的 PHI 由後向前遞減，窗口邊界需重建 | UNKNOWN，Unsupported induction step |
| `a9daceec2` | 反向減總由 n 遞減，浮點 PHI 必須維持反向累加 | UNKNOWN，Unsupported induction step |
| `6c580f053` | 輸出寫入承載 PHI，更新式另有 fadd | 復原 exclusive prefix，相位寫在更新前 |
| `48712010a` | B 的 GEP 等式為 `j*n+k`，A 和輸出保持 row-major | 復原轉置矩陣存取，microtile 使用原位址解析 |
| `9921444b3` | 矩陣 reduction 軸由 n 反向遞減 | UNKNOWN，Unsupported induction step |

[比較資料、IR 行與追蹤](comparison.json)包含已修復矩陣與剩餘棄權的 CFG、PHI、指標及逐案 typed IR。這些結論不將分類當成數值等價，也不將原資料重評當成盲測。

## 原生量測與數值契約

Linux x86-64、AMD EPYC 7763、Debian Clang 19.1.7。每尺寸五輪獨立程序，固定 input seed 71357、打散 seed 21851，每程序 13 個樣本。候選逐輪比較最快的 `-O3`／`-O3 -march=native` 基線，配對最小值門檻 1.07×、程序間最大中位比值上限 1.12×，並檢查所有輪次分離。這些統計屬保守門檻與重測依據；雲端同機工作可能帶來相關變異。本輪 raw data 成為獨立批次。

| 本輪 | 尺寸 | 觀察配對中位 | 最小配對 | 該尺寸門檻 | 部署決策 |
|---|---:|---:|---:|---|---|
| Recorded 矩陣第三案 | 15 | 2.65× | 2.58× | 未通過穩定性 | `-O3` |
| Recorded 矩陣第三案 | 48 | 4.20× | 4.18× | 通過 | `-O3` |
| Recorded 矩陣第三案 | 95 | 3.71× | 3.53× | 未通過穩定性 | `-O3` |
| Strict 內積，最佳觀察候選 | 16381 | 1.01× | 0.81× | 未通過 | `-O3` |
| Relaxed 內積，四累加器 | 63 | 1.37× | 1.33× | 通過 | `-O3 -march=native` |
| Relaxed 內積，四累加器 | 16381 | 2.95× | 2.94× | 未通過穩定性 | `-O3 -march=native` |

矩陣第三案 n=48 的 v0.1 4.19×、v0.2 4.20× 與本輪 4.20× 是三個獨立批次的單點結果。本輪 Global 維持 baseline，無法由其他兩點的不穩定樣本推論全域改善。七個替代候選全部通過差分與 UBSan、全部 INCONCLUSIVE；三個故意錯誤對照全數拒絕。每輪有 28 組差分測試。三次 pipeline 分別約 30.80、41.66、47.84 秒。沒有部署替代候選，因此三案都無有限 break-even 值。

Strict 內積的保序候選最大誤差 0。Relaxed 內積明確設定 atol=rtol=1e-4，四累加器候選通過 28/28，最大絕對誤差 5.4375、最大相對誤差 6.62×10⁻⁶，兩者極值可出現在不同輸入。獨立的 v0.2 同程式控制實驗中，Strict 對同一四累加器內積拒絕 17/28、允許容差後 0/28。未通過 Strict 的變體不進 Strict benchmark。完整逐尺寸量測見 [raw timings](raw_timings.json)，原始同候選對照見 [v0.2 數值實驗](../v0.2/numerical_ablation.json)。

## 證據層級

此次可確認的是配對穩定性不足、部分尺寸效能不達門檻、Strict 保序規則以及拒絕原因。Compiler remarks 可支持既有向量化可能壓縮改善空間。Memory bandwidth、cache miss、register pressure 未由硬體計數器隔離，維持 UNKNOWN。這輪沒有完整重跑原 20 案或 18 案原生實驗，歷史比率仍以各自原始報告為準。

## 修復算式的隔離複驗

另開原生批次驗證轉置矩陣與 exclusive prefix。兩個 deterministic 替代候選各通過 28/28 差分與 UBSan，兩個錯誤對照各被拒絕。兩個候選在本批效能皆 INCONCLUSIVE，最終保留 `-O3 -march=native`。這組資料在 [修復候選驗證](restored_candidate_validation.json)，與前三次定點執行分開統計。可用 `python -m experiments.run_final --validate-restored` 重跑。
