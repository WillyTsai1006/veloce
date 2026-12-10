"""Render the Traditional Chinese submission PDFs using actual product captures."""
import base64
from html import escape
import json
import os
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
SUBMISSION = ROOT / "docs/submission"
SUMMARY = json.loads((ROOT / "results/experiment_summary.json").read_text())
COMPARISONS = json.loads((ROOT / "results/baseline_comparisons.json").read_text())

CSS = """
@page { size: 13.3333in 7.5in; margin: 0; }
* { box-sizing: border-box; }
body { margin: 0; color: #edf0f4; font-family: 'Noto Sans CJK TC', sans-serif; font-size: 19px; line-height: 1.52; }
section { width: 13.3333in; height: 7.5in; padding: 41px 56px 42px; position: relative; overflow: hidden; background: #13171a; page-break-after: always; }
section:last-child { page-break-after: auto; }
footer { position: absolute; bottom: 17px; left: 56px; right: 56px; border-top: 1px solid #424c53; display: flex; justify-content: space-between; padding-top: 8px; color: #aeb9bb; font-size: 12px; }
h1, h2, h3, p { margin: 0; } h1 { font-size: 94px; line-height: 1.02; letter-spacing: -6px; font-weight: 900; }
h2 { font-size: 42px; margin: 0 0 25px; letter-spacing: -1.5px; line-height: 1.16; }
h3 { font-size: 20px; line-height: 1.3; margin-bottom: 10px; color: #c6f69f; }
p + p { margin-top: 13px; } strong { color: #c6f69f; }
.eyebrow { font-family: monospace; font-size: 14px; margin-bottom: 14px; color: #c6f69f; letter-spacing: 1.8px; }
.two { display: grid; grid-template-columns: 1fr 1fr; gap: 22px; }
.cover { display: grid; grid-template-columns: .82fr 1.18fr; align-items: center; min-height: 535px; gap: 31px; }
.tagline { font-size: 28px; line-height: 1.25; color: #c6f69f; margin: 16px 0 27px; font-weight: 650; }
.shot { width: 100%; display: block; border: 1px solid #465258; border-radius: 9px; }
.label { color: #aeb9bb; font-size: 11px; margin-top: 7px; }
.block { border-top: 2px solid #547550; background: #1d2528; padding: 17px 19px; border-radius: 0 0 8px 8px; }
pre { white-space: pre-wrap; font: 19px/1.6 monospace; color: #dbe9fd; background: #111517; padding: 17px; margin: 0 0 14px; border-radius: 6px; }
.lead { font-size: 24px; color: #c4ced2; margin-bottom: 24px; }
.pipeline { display: grid; grid-template-columns: repeat(7,1fr); gap: 9px; margin: 28px 0 23px; }
.stage { padding: 14px 7px; background: #25302b; color: #e9f2e8; border: 1px solid #49614b; border-radius: 6px; font-size: 15px; text-align: center; font-weight: 700; min-height: 73px; display: grid; place-items: center; }
.stage:nth-child(2), .stage:nth-child(4) { color: #c6f69f; }
.quad { display: grid; grid-template-columns: 1fr 1fr; gap: 16px; } .quad .block { min-height: 170px; }
.gallery { display: grid; grid-template-columns: 1.16fr 1fr; gap: 13px; }
.gallery .right { display: flex; flex-direction: column; gap: 8px; }
.crop-window { position: relative; overflow: hidden; border: 1px solid #465258; border-radius: 7px; }
.crop-window .shot { position: absolute; top: 0; max-width: none; border: 0; border-radius: 0; }
.gallery .label { margin-top: 4px; margin-bottom: 6px; }
.stats { display: grid; grid-template-columns: repeat(4,1fr); gap: 12px; margin-bottom: 22px; }
.stat { padding: 11px 13px; border: 1px solid #415047; border-radius: 6px; background: #202925; font-size: 15px; }
.stat strong { display: block; font-size: 30px; line-height: 1.2; margin-bottom: 4px; }
table { width: 100%; border-collapse: collapse; font-size: 17px; }
td, th { padding: 7px 9px; border-bottom: 1px solid #3a494b; text-align: left; }
th { color: #bac7c6; font-weight: 500; }
.mini { font-size: 15px; color: #c6cdce; }
.boundary { background: #f4f6f1; color: #182323; }
.boundary h2 { margin-bottom: 17px; } .boundary h3 { color: #295929; font-size: 19px; }
.boundary .eyebrow { color: #295929; } .boundary .block { background: #e8eee3; }
.boundary .quad .block { min-height: 195px; font-size: 16px; }
.boundary footer { border-color: #a9b3aa; color: #4b5853; }
"""
def image(name, css=""):
    path = SUBMISSION / "screenshots" / name
    uri = base64.b64encode(path.read_bytes()).decode()
    return f'<img class="shot {css}" src="data:image/png;base64,{uri}" alt="{escape(name)}">'

def crop(name, x, y, width, height):
    path = SUBMISSION / "screenshots" / name
    uri = base64.b64encode(path.read_bytes()).decode()
    return (f'<div class="crop-window" style="aspect-ratio:{width}/{height}">'
            f'<img class="shot" style="width:{152000/width:.2f}%;left:{-100*x/width:.2f}%;'
            f'transform:translateY({-100*y/1060:.2f}%)" src="data:image/png;base64,{uri}" alt="{escape(name)}"></div>')


def block(title, text):
    return f'<div class="block"><h3>{title}</h3><p>{text}</p></div>'

def slide(number, title, content):
    main = f'<h2>{title}</h2>' if number > 1 else ""
    return f'<section><p class="eyebrow">VELOCE / DEMO DAY</p>{main}{content}<footer><span>Veloce · AI-Assisted Semantic Compiler</span><span>{number:02} / 07</span></footer></section>'

def presentation():
    matrix = "".join(
        "<tr><td>" + escape(row["case"].replace("matrix_multiplication-", "Matrix ")) + "</td>" +
        "".join(f'<td>{cell["speedup"]:.2f}×</td>' for cell in row["points"]) + "</tr>"
        for row in COMPARISONS if row["status"] == "ACCEPTED" and row["case"].startswith("matrix")
    )
    return "".join([
        slide(1, "", f'''
        <div class="cover"><div>
          <h1>Veloce</h1><p class="tagline">Recover Lost Semantics.<br>Unlock Hardware Performance.</p>
          <p>數值運算降階後，高階結構可能難以從指標與迴圈直接辨識。</p>
          <p>從低階 IR 復原運算語義，依硬體合成候選，以獨立差分測試和真實量測決定採用版本。</p>
        </div><div>{image("05_benchmark_export.png")}<p class="label">實際產品 · 研究樣本的原生 benchmark 與匯出</p></div></div>'''),
        slide(2, "編譯後還看得見矩陣嗎？", '''
        <p class="lead">迴圈降階後，高階資料形狀、存取步長與運算意圖往往只剩算術與控制流。</p>
        <div class="two"><div><pre>for (int p = 0; p &lt; n*n; ++p) {
    int row = p/n*n, col = p%n;
    // indexed loads and ordered sum
}</pre>
        <p>矩陣工作負載的第三案以線性索引回推列與欄。跨輸出同時計算可增加資料重用，同時保留每個輸出的累加順序。</p></div>
        <div>''' + block("誰會使用？", "系統工程師、compiler 開發者、HPC 研發與數值軟體工程師。") +
        '<br>' + block("需要比較的工程問題", "Clang 的向量化受相依、別名與浮點數規則限制。不同 CPU 的 SIMD 與快取特性也會改變最佳策略。") + '</div></div>'),
        slide(3, "從 lowered IR 到可執行成果", '''
        <p class="lead">AI proposes. Deterministic tools validate.</p>
        <div class="pipeline">''' + "".join(f'<div class="stage">{text}</div>' for text in [
            "Program<br>Analyzer", "Semantic<br>Recovery", "Semantic<br>IR", "Hardware-Aware<br>Synthesis",
            "Independent<br>Validation", "Native<br>Benchmark", "Select &amp;<br>Export"]) + '''
        </div><div class="two">''' +
        block("AI / Recorded artifact", "匿名 IR 加 ABI 契約恢復運算假說。Semantic IR 含輸入形狀、證據、限制、相依和未知假設，提供候選生成的正式輸入。") +
        block("Deterministic toolchain", "Clang 編譯，namespace + seccomp 執行；差分驗證通過後才量測，與 conventional baseline 比較。Live provider 支援 bounded feedback。") + '</div>'),
        slide(4, "四個可檢查的技術機制", '<div class="quad">' +
        block("01　匿名 LLVM 與 Semantic IR", "分析器使用 Clang AST 驗證 ABI，抽取 LLVM IR、assembly、remarks 與指令線索。Pydantic 驗證復原結果。") +
        block("02　ISA 與快取影響候選", "AVX2 決定 SIMD 模板能否使用，L1D 選擇矩陣 tile。離線實驗也評估保持累加次序的四欄 register microtile。") +
        block("03　獨立 reference 與數值契約", "Strict 比較 f32 bits，Relaxed 使用顯式 tolerances。獨立 process、canary 與 UBSan 處理 holdout。") +
        block("04　有限預算與 fail-safe selection", "Live 實作可把編譯、正確性與量測記錄送回最多三輪。Recorded 研究量測現有候選。所有尺寸通過穩定性門檻才替換 baseline。") + '</div>'),
        slide(5, "實際產品操作", f'''
        <div class="gallery"><div>
        {crop("01_compiler_workspace.png", 57, 226, 1405, 605)}<p class="label">可編輯來源與 Clang LLVM IR，可切換組合語言與 remarks</p>
        {crop("05_benchmark_export.png", 684, 410, 774, 185)}<p class="label">真實 latency 曲線與 baseline 選擇結果</p>
        </div><div class="right"><div>{crop("02_semantic_recovery.png", 686, 324, 773, 222)}<p class="label">Semantic IR · Recorded provenance</p></div>
        <div>{crop("03_hardware_profile.png", 686, 325, 773, 180)}<p class="label">實際 CPU、ISA 與快取偵測</p></div>
        <div>{crop("04_candidate_validation.png", 686, 634, 773, 178)}<p class="label">Negative control · CORRECTNESS_FAILED</p></div>
        <p class="mini">Export evidence 取得可用來源、驗證紀錄與原始 timing。</p>
        </div></div>'''),
        slide(6, "測量結果與拒絕證據", f'''
        <div class="stats">
           <div class="stat"><strong>{SUMMARY["recovered_correct"]}/{SUMMARY["kernels"]}</strong>離線分類，啟發式 14/20</div>
           <div class="stat"><strong>{SUMMARY["ai_validated"]}/{SUMMARY["ai_candidates"]}</strong>離線候選通過差分</div>
           <div class="stat"><strong>{SUMMARY["negative_controls_rejected"]}/{SUMMARY["negative_controls"]}</strong>錯誤對照被拒</div>
           <div class="stat"><strong>{SUMMARY["baseline_retained"]}/{SUMMARY["kernels"]}</strong>保留 compiler baseline</div>
        </div>
        <div class="two"><div><h3>採用候選相對於每尺寸最快 baseline</h3>
        <table><tr><th>案例</th><th>n=15</th><th>n=48</th><th>n=95</th></tr>{matrix}</table>
        <p class="label">AMD EPYC 7763 / Clang 19.1.7 / native release</p></div>
        <div>{block("實驗有效範圍", f"Strict holdout 的最大有限絕對／相對誤差為 0。離線候選中 {SUMMARY['ai_status'].get('INCONCLUSIVE', 0)} 個時序不確定，{SUMMARY['ai_status'].get('REJECTED', 0)} 個穩定但未改善。22 項自動化測試通過，另驗證 Chromium 產品流程。")}</div></div>
        <p class="mini" style="margin-top:18px">分類案例及離線審閱由同一工作階段製作。資料是小型 Cloud 實驗，Live API 尚未驗證。</p>'''),
        slide(7, "限制、下一步與團隊資訊", '<div class="quad">' +
        block("支援範圍", "單一 C17/C++20 f32 ABI 與 disjoint buffers，CPU 向量或方形矩陣。Recorded 與 deterministic 已執行；Live inference 缺授權設定。") +
        block("安全與數值限制", "候選在 Linux namespace、seccomp 與資源上限內單執行緒運行。有限差分與 UBSan 證據適用於測過的輸入。共享 Cloud 時序可能漂移。") +
        block("未來研究", "以獨立資料組重測，做硬體與 feedback ablation、強化 translation validation，再擴展 GPU 和跨 ISA。") +
        block("人員與貢獻", "隊員姓名：[待填]　組別：[待填]<br>已知人類角色為專案方向、取捨與驗收。實際個別貢獻：[待填]") + '</div>'),
    ])

def system_boundary():
    return '''<section class="boundary"><p class="eyebrow">VELOCE / SYSTEM BOUNDARY</p>
        <h2>系統邊界與使用條件</h2><div class="quad">''' + block(
            "支援範圍", "Linux CPU，單一 C17/C++20 f32 ABI，互不重疊的向量或方形 row-major 矩陣；支援六類數值運算及 UNKNOWN。Strict 與 explicit relaxed tolerance。Recorded 與 deterministic 可運行，Live client 等待授權驗證。") + block(
            "安全邊界", "來源與候選視為不可信。bubblewrap 提供 user／mount／PID／network namespace，候選只掛載執行檔和唯讀系統庫，seccomp 禁止建立程序、thread 及 socket。設定資源上限及 timeout。初始化失敗則停止執行。憑證留在 server 程序。") + block(
            "可驗證性與效能", "用途限定於支援 ABI 和測過的輸入，不提供通用編譯、反編譯或任意等價證明。FP 轉換可能改變結果，原始程式與候選皆可能含缺陷。共享 Cloud CPU 有噪音，虛擬環境可能回報不完整硬體。") + block(
            "部署和後續", "產品以本機或個人受保護預覽執行，候選不支援 thread/GPU、direct IR、Assembly 或 ELF。下一步是更強等價檢查、隔離與計時可信度、GPU backend、跨架構和更大真實負載。") + '''
        </div><footer><span>Veloce · Restricted Execution Mode</span><span>01 / 01</span></footer></section>'''

def main():
    with sync_playwright() as player:
        browser = player.chromium.launch(executable_path=os.getenv("CHROMIUM_BIN", "/usr/bin/chromium"))
        page = browser.new_page()
        for name, body in [("01_Project_Presentation.pdf", presentation()), ("04_System_Boundary.pdf", system_boundary())]:
            page.set_content(f"<!doctype html><html lang='zh-Hant'><meta charset='utf-8'><style>{CSS}</style><body>{body}</body></html>")
            page.evaluate("document.fonts.ready")
            page.pdf(path=SUBMISSION / name, print_background=True, prefer_css_page_size=True)
        browser.close()

if __name__ == "__main__":
    main()
