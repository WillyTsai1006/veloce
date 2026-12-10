"""Render the unified 8-page deck and 1-page boundary from checked-in evidence."""
import base64
import json
from pathlib import Path
import re

from playwright.sync_api import sync_playwright

from build_submission_pdfs import CSS, block, ROOT

OUT = ROOT / "docs/final_submission"
EXPERIMENT = ROOT / "results/v1.0"
STYLE = CSS + """
section { padding-top: 38px; }
.duo { display:grid; grid-template-columns: .95fr 1.05fr; gap: 25px; }
.duo .block + .block { margin-top: 11px; }
.shot { max-height: 408px; object-fit: contain; background: #101315; }
.cover { min-height: 565px; }
.cover .shot { max-height: 460px; }
.callout { margin-top: 21px; color: #c6f69f; border-left: 3px solid #8bbf75; padding-left: 15px; font-size: 19px; }
.boundary .quad .block { min-height: 220px; }
"""


def image(name, label):
    data = base64.b64encode((OUT / "screenshots" / f"{name}.png").read_bytes()).decode()
    return f'<img class="shot" src="data:image/png;base64,{data}"><p class="label">{label}</p>'


def slide(i, title, content):
    return (f'<section><p class="eyebrow">VELOCE / DEMO DAY · FINAL SUBMISSION</p>{f"<h2>{title}</h2>" if title else ""}'
            f'<main>{content}</main><footer><span>Veloce · AI-Assisted Semantic Compiler</span><span>{i:02} / 08</span></footer></section>')


def duo(left, right):
    return f'<div class="duo"><div>{left}</div><div>{right}</div></div>'


def deck():
    result = json.loads((EXPERIMENT / "comparison.json").read_text())
    h = result["holdout"]
    semantic = f'{sum(r["class_correct"] for r in h)}/{len(h)}'
    expressions = f'{sum(r["expression_correct"] is True for r in h)}/{sum(r["expression_correct"] is not None for r in h)}'
    native = result["native"]["matrix-3-recorded-global"]
    pair = next(c["paired"]["48"] for c in native["optimized_candidates"] if c["id"] == "alternative-1")
    note = (EXPERIMENT / "tests.txt").read_text()
    tests = re.search(r"Ran (\d+) tests", note)
    if not tests or not note.rstrip().endswith("OK"):
        raise RuntimeError("Wait for the final automated test verdict before publishing a deck.")
    return "".join([
        slide(1, "", '<div class="cover"><div><h1>Veloce</h1><p class="tagline">Recover Lost Semantics.<br>Unlock Hardware Performance.</p>'
              '<p>程式降階後，矩陣、歸約與資料存取意圖分散在迴圈及位址運算中。</p><p>還原可追溯語義、生成硬體感知候選，再用差分測試與配對量測決定採用。</p></div><div>'
              + image("01_compiler_workspace", "正式版本的編譯工作台 · Chromium 實拍") + '</div></div>'),
        slide(2, "編譯後，如何辨識矩陣乘法？",
              '<p class="lead">長迴圈中的乘加看起來相似，索引與資料依賴決定實際演算法。</p>' +
              duo('<pre>p = i*n + j\nrow = p / n\ncol = p % n\nterm = A[row,k] * B[k,col]</pre><p>同一個輸出依 k 原序累加。跨輸出批次處理可改善資料重用，但需要考慮尾端和 ISA。</p>',
                  block("服務對象", "系統工程師、編譯器開發者、HPC 研發與數值軟體工程師。") +
                  block("工程決策", "保序限制、編譯器已完成的向量化、硬體 cache 與工作負載大小都會影響結果。以相同契約下的原生實測判斷。"))),
        slide(3, "從 lowered IR 到可執行成果",
              '<p class="lead">AI 提出假說，確定性分析與原生測試決定哪些候選可採用。</p><div class="pipeline">' +
              "".join(f'<div class="stage">{x}</div>' for x in ("C／C++ → LLVM", "CFG／SSA 證據", "確定性 lifting", "選用 typed AI 假說", "硬體感知候選", "差分／配對量測", "採用與匯出")) +
              '</div><div class="quad">' +
              block("確定性路徑", "Clang 產生 scalar / optimized IR。利用基本區塊、PHI、迴圈及 GEP 檢索型別化算式。") +
              block("混合路徑", "無法建立完整 computation 時，Hybrid 可請求 typed AI 假說。Recorded 由匿名指紋取回既有資料。") +
              block("證據檢查", "對照實際指令行、induction、指標根與索引，鎖定 Strict／Relaxed 契約。Live 服務尚無授權設定。") +
              block("驗證與選擇", "執行隔離、UBSan、canary、差分和五輪配對量測。證據不足時匯出原編譯器版本。") + '</div>'),
        slide(4, "Typed Semantic IR 與有界棄權",
              duo(block("追蹤 LLVM 證據", "型別化表達式、迭代軸、輸出前後相位、讀寫索引均可追溯至標準化 scalar LLVM。") +
                  block("同 18 案的修復後重評", f"v0.1 規則 8/18，v0.2 lifting 13/18，v1.0 {semantic}。算式 oracle 由 10/13 到 {expressions}。三個 OOD 都維持 UNKNOWN。") +
                  block("能力範圍", "補強 exclusive scan 與轉置存取。逆向、非單位 induction 或資料相依索引仍可棄權。本輪重評使用已知資料集。"),
                  image("02_typed_recovery", "Hybrid 模式 · deterministic 已解出運算，因此跳過推論。"))),
        slide(5, "硬體感知搜尋與保守派送",
              duo(block("參數化候選", "以 ISA、L1、輸入尺寸與表達式決定 microtile 寬度、row tile、unroll、sliding window 和向量提示。有界搜尋記錄停止原因。") +
                  block("保序與容差", "Strict 保留浮點累加順序。Relaxed 需明確輸入容差，才會產生多累加器候選。") +
                  block("工作負載選擇", "Global 要求所有測試尺寸通過效能門檻。Adaptive 只採用完整 dispatcher 通過複驗的精確尺寸，其餘走 baseline。"),
                  image("03_candidate_validation", "工作台顯示故意錯誤候選及實際差分拒絕原因。"))),
        slide(6, "原始實驗、泛化與本輪複驗",
              f'''<div class="stats">
              <div class="stat"><strong>20</strong>原始研究 kernels</div>
              <div class="stat"><strong>18</strong>v0.2 synthetic holdout</div>
              <div class="stat"><strong>{tests[1]}/{tests[1]}</strong>v1.0 自動化測試</div>
              <div class="stat"><strong>20/20 + 18/18</strong>v0.2 錯誤對照拒絕</div></div>
              <table><tr><th>批次</th><th>確定性／離線辨識與正確性</th><th>效能決策</th></tr>
              <tr><td>v0.1 原始 20 案</td><td>Recorded 20/20（同階段）；規則 14/20、替代候選 18 通過</td><td>2 採用，18 保留；矩陣第三案 n=48 為 4.19×</td></tr>
              <tr><td>v0.2 原始 20 案</td><td>36 個替代候選通過差分與 UBSan</td><td>2 採用；30 候選 INCONCLUSIVE；同尺寸 4.20×</td></tr>
              <tr><td>v0.2 holdout 18 案</td><td>分類 13/18；算式 10/13；30 個替代候選通過</td><td>0 採用；25 候選 INCONCLUSIVE</td></tr>
              <tr><td>v1.0 定點複驗</td><td>同 holdout {semantic}、算式 {expressions}；另外三個工程回歸案例</td><td>矩陣 n=48 配對中位 {pair["median_speedup"]:.2f}×；全域保留 {native["winner"]}</td></tr></table>
              <p class="callout">單點加速與全域採用分開判定。五輪是保守重複量測，環境仍可能受共用 CPU 排程影響。</p>'''),
        slide(7, "從拒絕理由到部署成本",
              duo(block("數值取捨", "v0.2 對照使用同一多累加器候選。Strict 減總與內積各有 13/28、17/28 失敗，Relaxed 兩者皆 0/28。在驗證先固定數值契約。") +
                  block("診斷與變異", "列出 compiler remark、差分失敗、候選 budget 和 fallback；將可能原因及未知效能瓶頸獨立標記。") +
                  block("成本透明", "實測各 pipeline 階段時間。可部署結果才估 break-even；保留原版時不顯示有限的回收呼叫數。"),
                  image("04_diagnostics_benchmark", "工作台 · 當前診斷、配對量測與匯出"))),
        slide(8, "系統邊界、下一步與參與者",
              '<div class="quad">' +
              block("實際支援與 AI 狀態", "C17／C++20 f32 固定 ABI。Recorded 保留來源，Hybrid 可進行 typed hypothesis 檢查。Live 授權缺失，實際推論 BLOCKED。") +
              block("驗證與隔離", "差分驗證覆蓋有限案例。candidate 與 harness 共用 native process；現有 bubblewrap／seccomp，ASan 尚未驗證。") +
              block("可延伸研究", "更廣的 induction、獨立盲測、跨 CPU／ISA 與更強的 translation validation。雲端數據只對本批測量環境與尺寸有效。") +
              block("隊伍與分工", "姓名、隊伍編號及實際分工由送件人確認。Codex 作為開發工具，協助實作、實驗與文件。") + '</div>'),
    ])


def boundary():
    return '<section class="boundary"><p class="eyebrow">VELOCE v1.0 / SYSTEM BOUNDARY</p><h2>支援範圍、數值契約與安全邊界</h2><main><div class="quad">' + "".join([
        block("輸入與處理範圍", "C17／C++20，ABI 為 void kernel(const float* a, const float* b, float* out, int n)。隔離且不重疊的 f32 buffers，支援向量與方陣 layout 及有限的 elementwise、stencil、prefix、reduction、dot product、矩陣模式。Linux、Clang、可用 user namespaces，依實際 ISA 決定候選。"),
        block("恢復與數值規則", "Deterministic 只處理 scalar LLVM 子集，無法定位時可輸出 UNKNOWN。Recorded 使用 IR 指紋，Hybrid 僅在未解析時請求受檢查的 typed hypothesis。Live 實測 BLOCKED。Strict 採 bitwise 差分，Relaxed 需明確容差。"),
        block("執行隔離與驗證", "bubblewrap 隔離網路及檔案、清空憑證，配合 seccomp allowlist、CPU／工作時間上限與程序回收。啟用 UBSan 和 canary。ASan shadow mapping 與上限衝突，UNVERIFIED。候選與 harness 同 process，有限差分及證據檢查無法構成形式化等價證明。"),
        block("效能與未支援範圍", "交錯五輪測量同尺寸與數據。Adaptive 僅使用完整 dispatcher 複驗過的精確尺寸，其他尺寸走 compiler baseline。雲端波動可能造成 INCONCLUSIVE。通用編譯、二進位反編譯、形式化驗證與 production 任意 native code 平台均在支援範圍外。"),
    ]) + '</div></main><footer><span>Veloce · Research prototype</span><span>01 / 01</span></footer></section>'


def render():
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path="/usr/bin/chromium")
        for filename, contents in [("01_Project_Presentation.pdf", deck()), ("04_System_Boundary.pdf", boundary())]:
            page = browser.new_page(viewport={"width":1280, "height":720})
            page.set_content(f'<!doctype html><html lang="zh-Hant"><meta charset="utf-8"><style>{STYLE}</style><body>{contents}</body></html>')
            page.evaluate("document.fonts.ready")
            spill = page.evaluate("Array.from(document.querySelectorAll('section')).map(s => s.querySelector('main').getBoundingClientRect().bottom > s.querySelector('footer').getBoundingClientRect().top)")
            if any(spill):
                raise ValueError(f"{filename}: sections overrun the footer: {spill}")
            page.pdf(path=OUT/filename, print_background=True, prefer_css_page_size=True)
            page.close()
        browser.close()


if __name__ == "__main__":
    render()
