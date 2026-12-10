# Veloce 交付報告

Veloce 已在 Cloud Linux 跑通 C17/C++20 kernel 的分析、語義復原、硬體感知候選生成、隔離編譯、獨立驗證、原生計時、選擇與匯出。瀏覽器內可完成同一流程。研究批次 20 案有 2 案採用替代實作，18 案保留最佳化 compiler baseline。**完整驗收仍因授權 Live AI 推論缺失而 BLOCKED。**

## 實際環境與推論

Cloud 使用 Debian 13、AMD EPYC 7763、x86_64、Clang 19.1.7。Affinity 可用 3 個 logical cores，CPU 配額為 2 cores，記憶體上限 8 GiB。可見 AVX2 與 FMA。GPU 可用性為 unknown。環境細節見 [環境報告](docs/environment_report.md)。

研究與 Demo 使用 **Recorded AI Artifact**。產物是 Codex 以匿名低階 IR、函式 ABI 和數值契約離線審閱並合成，產品呼叫的即時模型為無。OpenAI-compatible client 已接入結構化輸出、timeout、重試、請求 fingerprint、使用量紀錄與最多三輪 refinement。HTTP 測試 fixture 驗證 client 行為。Cloud 無授權 endpoint/model 設定，未執行成功的 Live inference。可透過 [使用者待辦](USER_ACTIONS.md) 提供設定。

## 研究結果

| 指標 | 實際值 |
| --- | --- |
| 六類已知 + UNKNOWN | 18 + 2 案 |
| 離線語義分類 | 20/20，deterministic heuristic 14/20 |
| 離線候選編譯 / 執行 / 正確性 | 18/18、18/18、18/18 |
| 最大有限絕對 / 相對誤差 | 0 / 0，Strict f32 holdout |
| Negative control | 20/20 因差分測試失敗而拒絕 |
| 選擇 | 2 案採用替代方案，18 案保留 conventional baseline |
| 效能不足與不確定 | 離線候選 5 個穩定但未達門檻、11 個 INCONCLUSIVE |
| 最大採用觀察值 | matrix_multiplication-3，n=48，4.19× vs 同尺寸最快最佳化 baseline |
| 最佳化流程時間中位數 | 6.96 秒，不含離線作者生成時間 |

兩種 deterministic tile 的補充對照列於同一報告。測量資料與限制見 [實驗報告](results/experiment_report.md)。分類實驗採匿名 IR，案例設計與離線判讀出自同一工作階段。正確性證據僅涵蓋實際 holdout。雲端效能會隨工作負載及排程變動。

## 測試與執行安全

依 lockfile 安裝並執行自動化測試，22 通過、0 失敗、0 跳過。涵蓋 schema、UNKNOWN、格式錯誤、Provider protocol、native 編譯、Strict/Relaxed、錯誤候選、隔離、timeout、API 與 export source 重編。Chromium 實際驗證範例選取、Analyze、Optimize、拒絕結果、原生 Benchmark、下載 ZIP、錯誤狀態和 390 px 手機版。

原生程式在 bubblewrap 的 user、mount、network 與 PID 隔離內執行；候選 runtime 載入 seccomp allowlist、清空憑證和主機環境變數，掛載唯讀 system libraries 與該次 binary。編譯使用不同掛載，工作區為專用暫存目錄。timeout、CPU、虛擬記憶體、檔案與暫存空間上限均生效；seccomp 阻止候選建立 thread/process，無法初始化時 fail closed。隔離設計的有效性仍依賴 Linux kernel、bubblewrap 與 libseccomp。有限測試和同程序 harness 不足以防止刻意竄改觀測的候選。服務適合本機或個人受保護預覽。

## 功能狀態

| 功能 | 狀態 |
| --- | --- |
| Source ABI / LLVM IR / Assembly / compiler remarks | VERIFIED |
| Semantic IR / Recorded / deterministic fallback | VERIFIED |
| Native baselines、候選、獨立驗證、UBSan、計時、保留 baseline | VERIFIED |
| Hardware profile 與 ISA/cache 影響候選 | VERIFIED |
| UI、手機版、ZIP 匯出與 source 重編 | VERIFIED |
| OpenAI-compatible client / structured response / bounded refinement | IMPLEMENTED BUT UNVERIFIED 對真實服務 |
| 真實 Live 語義復原與 synthesis 成功執行 | BLOCKED |
| 通用記憶體安全與形式等價 | NOT IMPLEMENTED |
| Parallel、GPU、跨 ISA、直接 LLVM/Assembly/ELF 輸入 | NOT IMPLEMENTED |
| ASan、四組 AI ablation、模型信心校準 | NOT IMPLEMENTED |

## 交付

新版 Demo 保留實際操作畫面，改用台灣華語神經語音與同步繁體字幕。影片及手機瀏覽器模擬的測試證據見 [影片驗收](docs/submission/02_Demo_QA.md)。自然度與目標手機的實機體驗待人工確認。

- 產品入口、安裝與驗證：[README.md](README.md)
- 程式：[core/](core/)、[runtime/](runtime/)、[api/](api/)、[frontend/](frontend/)
- 七頁簡報：[01_Project_Presentation.pdf](docs/submission/01_Project_Presentation.pdf)
- 旁白與操作稿：[02_Demo_Script.md](docs/submission/02_Demo_Script.md)
- 實錄影片：[02_Demo_Video.mp4](docs/submission/02_Demo_Video.mp4)
- 產品存取：[03_Product_Access.md](docs/submission/03_Product_Access.md)
- 一頁系統邊界：[04_System_Boundary.pdf](docs/submission/04_System_Boundary.pdf)
- 五張實際產品截圖：[screenshots/](docs/submission/screenshots/)
- 完整提交清單：[submission_manifest.md](docs/submission/submission_manifest.md)
- 投遞與資料填寫：[USER_ACTIONS.md](USER_ACTIONS.md)
