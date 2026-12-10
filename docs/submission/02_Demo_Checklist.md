# Demo Day 操作清單

- [ ] 開啟 [產品入口](03_Product_Access.md)，確認服務載入。
- [ ] 選 **matrix multiplication · 3**，使用 **Recorded AI Artifact**、**Strict**，保留 negative control。若同版來源因 LLVM 版本變動沒有對應產物，使用 Clang 19.1.7 或改選 **Deterministic Baseline** 並口頭揭露。
- [ ] 依序按 **Analyze**、**Assembly**、**Static features**、**Semantic IR**、**Hardware**。
- [ ] 按 **Optimize**，檢查四欄 register microtile，然後點 **negative** 展示被拒絕與錯誤案例。
- [ ] 開 **Benchmark**，照畫面解釋當次結果。若最後保留 baseline，仍可用 **Research results** 展示歷史研究。
- [ ] 點 **Export evidence** 並確認 ZIP 含 `accepted.cpp`、`benchmark.csv`、`evidence.json` 與 reproducibility manifest。
- [ ] 播放提交影片，檢查語音、字幕、時間與程式畫面。投遞前填妥姓名、組別與貢獻。
