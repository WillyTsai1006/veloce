# 使用者待辦

1. **送件前填寫隊伍資料。** 姓名、組別、實際人員貢獻保留待填欄位。可用最終投稿表明示，或在製作簡報時更新相關文字。
2. **審查 GitHub PR。** 檢查程式與提交材料，按需要合併。若評審端需要存取，使用公開工作分支的來源 ZIP。
3. **如需 Live 驗收，設定授權 API。** 在 Cloud Environment Variables 設定 `LLM_BASE_URL`、`LLM_MODEL`，在 Secrets 設定 `LLM_API_KEY`。給 Codex 確認設定已就緒即可。金鑰只放入 Secret 管理介面。
4. **確認新版旁白。** 請用手機播放新版影片，聆聽台灣華語的自然度與術語發音。檔案與手機版 Chromium 驗證記載於 [影片驗收](docs/submission/02_Demo_QA.md)。
5. **完成 Demo Day 投遞。** 使用 [提交清單](docs/submission/submission_manifest.md) 內的簡報、系統邊界、成品影片和可攜版本。截止時間為 2026-12-10 23:59 UTC+8。

## v0.2 補充

- 送件可以沿用固定提交的 [v0.1 ZIP](https://github.com/WillyTsai1006/veloce/archive/172757df1c9a917bc32e9103abd313b289b182e7.zip)，或在材料允許時附上 [v0.2 研究補充](docs/v0.2_media/README.md)。
- 泛化審查如需真正獨立，請只交付 [匿名 IR 封包](results/v0.2/holdout_anonymized_ir.json) 給未見過題例的評閱者。完成判讀後再揭露分開的 ground truth。
