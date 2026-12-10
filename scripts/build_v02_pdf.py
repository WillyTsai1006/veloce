"""Render the v0.2 research supplement without replacing the v0.1 deck."""
import base64
import json
from pathlib import Path

from playwright.sync_api import sync_playwright

from build_submission_pdfs import CSS, block

ROOT = Path(__file__).resolve().parents[1]
MEDIA = ROOT / "docs/v0.2_media"

def image(name):
    uri = base64.b64encode((MEDIA/"screenshots"/name).read_bytes()).decode()
    return f'<img class="shot" src="data:image/png;base64,{uri}" alt="{name}">'

def slide(n, title, content):
    return (f'<section><p class="eyebrow">VELOCE / v0.2 RESEARCH</p><h2>{title}</h2>{content}'
            f'<footer><span>Veloce · 實驗補充</span><span>{n:02d} / 03</span></footer></section>')

def render():
    report = json.loads((ROOT/"results/v0.2/comparison.json").read_text())
    holdout = report["holdout_summary"]
    source = report["matrix_focus"]
    options = "".join(
        f'<tr><td>矩陣 {case[-1]}</td><td>{point["median_speedup"]:.2f}×</td><td>{point["minimum_speedup"]:.2f}×</td>'
        f'<td>{len(run["dispatch"]["routes"])}</td></tr>'
        for case in ("matrix_multiplication-1","matrix_multiplication-3")
        for run in [source[f"{case}/recorded/adaptive"]]
        for point in [next(c for c in run["optimized_candidates"] if c["id"]=="alternative-1")["paired"]["48"]])
    original = report["original_suite"]
    global_yes = sum(row["winner"] not in {None,"o0","o3","native"} for row in original.values())
    content = "".join([
        slide(1,"從 LLVM 證據到可搜尋的算式",'<div class="two"><div>' +
              block("實際結構","基本區塊、控制流、PHI、SSA 與指標索引都有行號。只在認得的 scalar LLVM 子集上建立型別化運算。") +
              '<br>'+block("確定性搜尋","以算式、迴圈和數值規則建立保序 microtile、快取 row tile、sliding window、unroll 和 SIMD hints。Recorded 產物仍保留原始來源標記。")
              +f'</div><div>{image("01_structure.png")}<p class="label">工作台實際畫面 · 按行追蹤結構與證據</p></div></div>'),
        slide(2,"交錯量測與保守派送",'<div class="two"><div><p class="lead">每尺寸五輪獨立原生程序，固定 seed，交錯比較兩種最佳化 compiler baseline。</p>'
              '<table><tr><th>n=48 · Recorded</th><th>配對 median</th><th>最小比值</th><th>驗收路由</th></tr>'
              +options+'</table><p class="label">表列獨立候選的觀察值，路由另驗證完整 dispatcher。</p>'
              +f'<p>原 20 案在 Global 採用 {global_yes} 案。Adaptive 僅在完整派送複驗通過後才使用精確尺寸。</p></div>'
              f'<div>{image("03_adaptive_policy.png")}<p class="label">工作台實測 · 完整派送未達門檻時保留 baseline</p></div></div>'),
        slide(3,"泛化結果與證據範圍",f'''
        <div class="stats">
          <div class="stat"><strong>{holdout['classification_correct']}/{holdout['total']}</strong>v0.2 分類</div>
          <div class="stat"><strong>{holdout['legacy_classification_correct']}/{holdout['total']}</strong>原 heuristic</div>
          <div class="stat"><strong>{holdout['expression_correct']}/{holdout['expression_cases']}</strong>可評分算式</div>
          <div class="stat"><strong>{holdout['unknown_false_positives']}/{holdout['out_of_scope_count']}</strong>OOD 誤判</div>
        </div><div class="two">'''
              +block("資料來源與待辦","新合成案例含不同數值算式、stencil 權重、轉置矩陣及 gather。匿名 IR 與 oracle 分檔。獨立判讀和已授權的 Live inference 尚待完成。")
              +block("隔離與驗證","31 項測試和兩個 Chromium 工作流已驗證。保留 native 隔離、strict 差分、canary 和 UBSan。ASan shadow mapping 在資源上限下失敗。")+'</div>'),
    ])
    with sync_playwright() as tools:
        browser = tools.chromium.launch(executable_path="/usr/bin/chromium")
        page = browser.new_page()
        page.set_content(f"<!doctype html><html lang='zh-Hant'><meta charset='utf-8'><style>{CSS}</style><body>{content}</body></html>")
        page.evaluate("document.fonts.ready")
        page.pdf(path=MEDIA/"Adaptive_Optimization.pdf", print_background=True, prefer_css_page_size=True)
        browser.close()

if __name__ == "__main__":
    render()
