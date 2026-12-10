# v0.2 實驗報告

量測環境為 fresh rootless Docker identity on the selected Cloud host, original inner bubblewrap/seccomp，CPU AMD EPYC 7763 64-Core Processor，編譯器 Debian clang version 19.1.7 (3+b1)。
每尺寸五輪獨立程序，固定輸入 seed，依可重現的擬隨機順序交錯執行。每輪以最快通過驗證的最佳化 compiler baseline 為比較基礎。
保留每程序 13 個暖機後樣本、process median、每輪比值、median、最小／最大比值和 MAD。採用時同時維持 1.07 比值與 1.12 process spread 限制，並保留跨輪最慢候選與最快 baseline 檢查。這些界線是本次觀察的保守描述，雲端各輪仍可能受到共同負載影響。

## 套件計數

| 資料組 | 案例 | Global 採用替代 | 通過單尺寸門檻 | 替代候選 | INCONCLUSIVE | 正確性失敗 | 流程中位數 | 採用策略相對 baseline 中位數 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| v0.2 原 20 案，Recorded 加結構搜尋 | 20 | 2 | 12 | 36 | 30 | 0 | 28.00 s | 1.00× |
| v0.2 新 holdout，deterministic | 18 | 0 | 0 | 30 | 25 | 0 | 34.45 s | 1.00× |

v0.1 歷史 20 案採用 2 案，保留 compiler baseline 18 案。v0.2 表內的通過單尺寸門檻代表同一 kernel 和尺寸至少一候選通過，整體採用仍依 Global 或 dispatcher 複驗決定。保留 baseline 的策略比值以 1.00 表示。
主量測階段記錄 3165 次程序呼叫順序，另保存 dispatcher 複驗批次。原 20 案替代候選的編譯 wall time 加總為 10.42 秒，新 holdout 為 8.13 秒。總流程時間另包含分析、隔離、驗證和量測。

v0.2 原案例錯誤對照拒絕 20/20，新 holdout 18/18。兩項 relaxed run 使用獨立的顯式 tolerance（atol=rtol=1e-4），其結論不併入 strict 計數。

## 矩陣重新量測

| 案例 | v0.1 歷史點 | v0.1 新順序量測 n=48 | v0.2 Recorded 配對 n=48 | v0.2 n=48 門檻 | Adaptive 結果 |
| --- | ---: | ---: | ---: | --- | --- |
| matrix_multiplication-1 | 3.91× | 3.91× | 3.88× | 未通過 | o3 |
| matrix_multiplication-3 | 4.19× | 4.19× | 4.20× | 通過 | o3 |

v0.1 新順序量測是在原 Cloud executor 重跑穩定提交。v0.2 的主資料在同一 Cloud 主機的乾淨 rootless 容器身份內執行。編譯器和 CPU 來源列於 environment.json。量測方法與環境存在差異，表格是重現性對照。
Adaptive 只對已量測的精確 n 建立候選路由，對其他所有尺寸使用 compiler baseline。每個試作 dispatcher 重新編譯、差分、UBSan 並進行另一次交錯量測，另在未用來決定路由的 n+1 量測 fallback。配對的中位數差為端到端差值，包含 inlining 與 code layout，不能分解為純分支成本。

### 端到端派送複驗

| 案例 | 擬派送 | 採用路由 | 路由點的基線比值 | 未擬合點的中位數差 |
| --- | --- | --- | --- | --- |
| matrix_multiplication-1 | 15, 48, 95 | 無 | n=15 2.08×, n=48 4.50×, n=95 3.85× | n=16 +50.2 ns, n=49 +937.0 ns, n=96 -6837.5 ns |
| matrix_multiplication-3 | 48 | 無 | n=48 3.75× | n=16 +2.5 ns, n=49 +671.0 ns, n=96 -726.5 ns |

## Generalization

新合成 holdout 有 18 案。Deterministic operation 分類 13/18，已知類別 abstention 5 案，超出子集的案例 false positives 0/3。
同一封包上的 v0.1 規則為 8/18，超出子集的 false positives 為 0/3。
運算式在可評分的 13 案中符合 oracle 10 案。評分只規範二元加法與乘法的左右順序，原運算分組與累加順序仍由 native strict 測試限制。原始 oracle 是語法比對用途，沒有作成 optimizer 的輸入。
資料設計與評分在同一開發工作階段。匿名 IR packet 使用 hash 排序並和 ground truth 分檔保存。獨立評估尚未完成，Live inference BLOCKED。

| Holdout 類別 | 案例 | v0.1 規則 | v0.2 正確 | v0.2 UNKNOWN |
| --- | ---: | ---: | ---: | ---: |
| dot_product | 1 | 1 | 1 | 0 |
| elementwise | 4 | 0 | 4 | 0 |
| matrix_multiplication | 2 | 2 | 0 | 2 |
| prefix_sum | 2 | 0 | 1 | 1 |
| reduction | 3 | 2 | 2 | 1 |
| stencil | 3 | 0 | 2 | 1 |
| unknown | 3 | 3 | 3 | 3 |

### Relaxed contract 分組

| 算式 | 候選 | 通過差分 | 選擇 |
| --- | ---: | ---: | --- |
| `s+a*a` | 3 | 3 | alternative-1 |
| `s+a*b` | 3 | 3 | alternative-1 |

## 因果範圍

- **已確認** 有些新候選在較大尺寸清楚領先，較小尺寸表現不同。matrix focus trace 中的 register microtile、cache-oriented row tile 和 Recorded 候選共享同輪對照，能比較整個策略的效果。
- **已確認** 量測 variability 影響採用決策。v0.1 有 11 個離線候選標為不確定。v0.2 raw_timings 保留每輪順序和樣本，comparison 保留不穩定與拒絕理由。dispatcher 複驗保留端到端差值。
- **已確認** typed recovery 對部分等價改寫 abstain，包含 flattened 或非正向累加的 matrix 和非仿射 gather。沒有結構證據時，確定性搜尋會停止。
- **待驗假說** v0.1 其餘 18 案可能受 compiler 已成功向量化、memory bandwidth、小尺寸設定成本、狹窄搜尋或數值重排限制影響。沒有硬體 counter 或完整軟體和硬體消融，無法將個別原因歸因於所有保留案例。

## 保存資料

[comparison.json](comparison.json) · [raw_timings.json](raw_timings.json) · [匿名 IR](holdout_anonymized_ir.json) · [ground truth](holdout_ground_truth.json) · [原 v0.1 證據](../experiment_report.md)

## 數值契約控制對照

用相同四累加器 binary、相同 reference 及相同 holdout，僅改變差分比較規則。

| 運算 | Strict 失敗輸入 | Relaxed 失敗輸入 |
| --- | ---: | ---: |
| reduction | 13/28 | 0/28 |
| dot_product | 17/28 | 0/28 |

這兩例中，改變累加分組足以讓候選違反 bitwise 契約。顯式 tolerance 下兩個相同實作均通過。這組局部驗證支持契約對可用策略的影響。 [數值控制結果](numerical_ablation.json)

## ISA 資訊消融

只在 synthesis 隱藏 ISA，將 register microtile 寬度由 8 改為 4。同一嚴格契約、source、編譯旗標和配對輪次控制其餘條件。比值為 masked 的時間除以 observed。

| 矩陣案例 | 尺寸 | 配對中位數比值 | 兩者穩定 |
| --- | ---: | ---: | --- |
| matrix_multiplication-1 | 15 | 0.79× | True |
| matrix_multiplication-1 | 48 | 1.98× | True |
| matrix_multiplication-1 | 95 | 1.43× | True |
| matrix_multiplication-2 | 15 | 0.79× | True |
| matrix_multiplication-2 | 48 | 1.98× | True |
| matrix_multiplication-2 | 95 | 1.43× | False |

此控制實驗只比較兩個 microtile 寬度，可證明受控參數對這兩個案例的影響。未測試其他 cache、記憶體或 compiler pass 的單獨因果效果。 [配對控制原始量測](hardware_ablation.json)
