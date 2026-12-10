"""Generate the research report from retained observations only."""
import json
from pathlib import Path
import statistics

RESULTS = Path("results/v0.2")
BASELINES = {"o0", "o3", "native", None}

def read(path):
    return json.loads(Path(path).read_text())

def metrics(suite):
    rows = list(suite.values())
    candidates = [c for row in rows for c in row["optimized_candidates"]
                  if c["generation"] not in {"negative control", "adaptive dispatch"}]
    selected = []
    for row in rows:
        if row["winner"] is None:
            continue
        if row["winner"] in BASELINES:
            selected.append(1)
        else:
            winner = next(c for c in row["optimized_candidates"] if c["id"] == row["winner"])
            selected.append(statistics.geometric_mean(q["median_speedup"] for q in winner["paired"].values()))
    return {
        "kernels": len(rows),
        "adopted": sum(row["winner"] not in BASELINES for row in rows),
        "sizes": sum(len({n for c in row["optimized_candidates"] for n, point in (c["paired"] or {}).items()
                          if point["eligible"] and c["generation"] != "adaptive dispatch"}) for row in rows),
        "candidates": len(candidates),
        "inconclusive": sum(c["status"] == "INCONCLUSIVE" for c in candidates),
        "failed": sum(c["status"] == "CORRECTNESS_FAILED" for c in candidates),
        "negative": sum(c["status"] == "CORRECTNESS_FAILED" for row in rows for c in row["optimized_candidates"]
                        if c["generation"] == "negative control"),
        "seconds": statistics.median(row["seconds"] for row in rows),
        "candidate_compilation_seconds": sum(c.get("compilation_seconds") or 0 for c in candidates),
        "median_speedup": statistics.median(selected)
    }

def table_row(name, summary):
    return (f"| {name} | {summary['kernels']} | {summary['adopted']} | {summary['sizes']} | {summary['candidates']} | "
            f"{summary['inconclusive']} | {summary['failed']} | {summary['seconds']:.2f} s | {summary['median_speedup']:.2f}× |")

def main():
    data = read(RESULTS/"comparison.json")
    original = metrics(data["original_suite"])
    holdout = metrics(data["holdout"])
    baseline = read(RESULTS/"v0.1_remeasurement.json")
    archive = read("results/experiment_summary.json")
    counts = data["holdout_summary"]
    raw = read(RESULTS/"raw_timings.json")
    raw_invocations = sum(len(group) for run in raw.values() for session in run["sessions"]
                          for lists in session["execution_order"].values() for group in lists)
    data["summary"] = {"original_suite": original, "holdout": holdout,
                       "scheduled_primary_measurement_processes": raw_invocations}
    (RESULTS/"comparison.json").write_text(json.dumps(data,ensure_ascii=False,indent=2)+"\n")
    text = [
        "# v0.2 實驗報告", "",
        f"量測環境為 {data['environment']}，CPU {data['cpu_model']}，編譯器 {data['compiler']['version']}。",
        "每尺寸五輪獨立程序，固定輸入 seed，依可重現的擬隨機順序交錯執行。每輪以最快通過驗證的最佳化 compiler baseline 為比較基礎。",
        "保留每程序 13 個暖機後樣本、process median、每輪比值、median、最小／最大比值和 MAD。採用時同時維持 1.07 比值與 1.12 process spread 限制，並保留跨輪最慢候選與最快 baseline 檢查。這些界線是本次觀察的保守描述，雲端各輪仍可能受到共同負載影響。", "",
        "## 套件計數", "",
        "| 資料組 | 案例 | Global 採用替代 | 通過單尺寸門檻 | 替代候選 | INCONCLUSIVE | 正確性失敗 | 流程中位數 | 採用策略相對 baseline 中位數 |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
        table_row("v0.2 原 20 案，Recorded 加結構搜尋", original),
        table_row("v0.2 新 holdout，deterministic", holdout),
        "",
        f"v0.1 歷史 20 案採用 {archive['alternative_kernels_selected']} 案，保留 compiler baseline {archive['baseline_retained']} 案。v0.2 表內的通過單尺寸門檻代表同一 kernel 和尺寸至少一候選通過，整體採用仍依 Global 或 dispatcher 複驗決定。保留 baseline 的策略比值以 1.00 表示。",
        f"主量測階段記錄 {raw_invocations} 次程序呼叫順序，另保存 dispatcher 複驗批次。原 20 案替代候選的編譯 wall time 加總為 {original['candidate_compilation_seconds']:.2f} 秒，新 holdout 為 {holdout['candidate_compilation_seconds']:.2f} 秒。總流程時間另包含分析、隔離、驗證和量測。", "",
        f"v0.2 原案例錯誤對照拒絕 {original['negative']}/{original['kernels']}，新 holdout {holdout['negative']}/{holdout['kernels']}。兩項 relaxed run 使用獨立的顯式 tolerance（atol=rtol=1e-4），其結論不併入 strict 計數。", "",
        "## 矩陣重新量測", "",
        "| 案例 | v0.1 歷史點 | v0.1 新順序量測 n=48 | v0.2 Recorded 配對 n=48 | v0.2 n=48 門檻 | Adaptive 結果 |",
        "| --- | ---: | ---: | ---: | --- | --- |",
    ]
    history = read("results/baseline_comparisons.json")
    for case in ("matrix_multiplication-1", "matrix_multiplication-3"):
        historical = next(p["speedup"] for row in history if row["case"]==case and row["candidate"]=="alternative-1" for p in row["points"] if p["n"]==48)
        old = next(c for c in baseline[case]["candidates"] if c["id"]=="alternative-1")["speedup"]["48"]
        report = data["matrix_focus"][f"{case}/recorded/adaptive"]
        new = next(c for c in report["optimized_candidates"] if c["id"]=="alternative-1")["paired"]["48"]
        text.append(f"| {case} | {historical:.2f}× | {old:.2f}× | {new['median_speedup']:.2f}× | "
                    f"{'通過' if new['eligible'] else '未通過'} | {report['winner']} |")
    text += [
        "", "v0.1 新順序量測是在原 Cloud executor 重跑穩定提交。v0.2 的主資料在同一 Cloud 主機的乾淨 rootless 容器身份內執行。編譯器和 CPU 來源列於 environment.json。量測方法與環境存在差異，表格是重現性對照。",
        "Adaptive 只對已量測的精確 n 建立候選路由，對其他所有尺寸使用 compiler baseline。每個試作 dispatcher 重新編譯、差分、UBSan 並進行另一次交錯量測，另在未用來決定路由的 n+1 量測 fallback。配對的中位數差為端到端差值，包含 inlining 與 code layout，不能分解為純分支成本。", "",
        "### 端到端派送複驗", "",
        "| 案例 | 擬派送 | 採用路由 | 路由點的基線比值 | 未擬合點的中位數差 |",
        "| --- | --- | --- | --- | --- |",
    ]
    for case in ("matrix_multiplication-1", "matrix_multiplication-3"):
        disp = data["matrix_focus"][f"{case}/recorded/adaptive"]["dispatch"]
        planned = disp.get("proposed_routes", {})
        rows = disp.get("measurements", {})
        ratios = ", ".join(f"n={n} {rows[n]['median_speedup']:.2f}×" for n in planned if n in rows)
        delta = ", ".join(f"n={n} {rows[str(n)]['paired_delta_ns']:+.1f} ns" for n in disp.get("holdout_sizes",[]) if str(n) in rows)
        text.append(f"| {case} | {', '.join(planned) or '無'} | {', '.join(disp.get('routes',{})) or '無'} | {ratios or '未量測'} | {delta or '未量測'} |")
    text += [
        "", "## Generalization", "",
        f"新合成 holdout 有 {counts['total']} 案。Deterministic operation 分類 {counts['classification_correct']}/{counts['total']}，已知類別 abstention {counts['known_abstentions']} 案，超出子集的案例 false positives {counts['unknown_false_positives']}/{counts['out_of_scope_count']}。",
        f"同一封包上的 v0.1 規則為 {counts['legacy_classification_correct']}/{counts['total']}，超出子集的 false positives 為 {counts['legacy_unknown_false_positives']}/{counts['out_of_scope_count']}。",
        f"運算式在可評分的 {counts['expression_cases']} 案中符合 oracle {counts['expression_correct']} 案。評分只規範二元加法與乘法的左右順序，原運算分組與累加順序仍由 native strict 測試限制。原始 oracle 是語法比對用途，沒有作成 optimizer 的輸入。",
        "資料設計與評分在同一開發工作階段。匿名 IR packet 使用 hash 排序並和 ground truth 分檔保存。獨立評估尚未完成，Live inference BLOCKED。", "",
        "| Holdout 類別 | 案例 | v0.1 規則 | v0.2 正確 | v0.2 UNKNOWN |",
        "| --- | ---: | ---: | ---: | ---: |",
    ]
    for operation in sorted({entry["expected_operation"] for entry in data["holdout"].values()}):
        group = [entry for entry in data["holdout"].values() if entry["expected_operation"] == operation]
        text.append(f"| {operation} | {len(group)} | {sum(c['legacy_class_correct'] for c in group)} "
                    f"| {sum(c['class_correct'] for c in group)} | {sum(c['operation']=='unknown' for c in group)} |")
    text += [
        "", "### Relaxed contract 分組", "",
        "| 算式 | 候選 | 通過差分 | 選擇 |",
        "| --- | ---: | ---: | --- |",
    ]
    truth = read(RESULTS/"holdout_ground_truth.json")
    for digest,row in data["relaxed"].items():
        alternatives = [c for c in row["optimized_candidates"] if c["generation"] == "deterministic autotuning"]
        passed = sum(bool(c["validation"]) and not c["validation"]["failed_cases"] for c in alternatives)
        text.append(f"| `{truth[digest]['expected_expression']}` | {len(alternatives)} | {passed} | {row['winner']} |")
    text += [
        "",
        "## 因果範圍", "",
        "- **已確認** 有些新候選在較大尺寸清楚領先，較小尺寸表現不同。matrix focus trace 中的 register microtile、cache-oriented row tile 和 Recorded 候選共享同輪對照，能比較整個策略的效果。",
        "- **已確認** 量測 variability 影響採用決策。v0.1 有 11 個離線候選標為不確定。v0.2 raw_timings 保留每輪順序和樣本，comparison 保留不穩定與拒絕理由。dispatcher 複驗保留端到端差值。",
        "- **已確認** typed recovery 對部分等價改寫 abstain，包含 flattened 或非正向累加的 matrix 和非仿射 gather。沒有結構證據時，確定性搜尋會停止。",
        "- **待驗假說** v0.1 其餘 18 案可能受 compiler 已成功向量化、memory bandwidth、小尺寸設定成本、狹窄搜尋或數值重排限制影響。沒有硬體 counter 或完整軟體和硬體消融，無法將個別原因歸因於所有保留案例。",
        "", "## 保存資料", "",
        "[comparison.json](comparison.json) · [raw_timings.json](raw_timings.json) · [匿名 IR](holdout_anonymized_ir.json) · [ground truth](holdout_ground_truth.json) · [原 v0.1 證據](../experiment_report.md)",
    ]
    if (RESULTS/"numerical_ablation.json").is_file():
        text += ["", "## 數值契約控制對照", "",
                 "用相同四累加器 binary、相同 reference 及相同 holdout，僅改變差分比較規則。", "",
                 "| 運算 | Strict 失敗輸入 | Relaxed 失敗輸入 |",
                 "| --- | ---: | ---: |"]
        for operation, row in read(RESULTS/"numerical_ablation.json").items():
            strict, relaxed = row["strict"], row["relaxed"]
            text.append(f"| {operation} | {strict['failed_cases']}/{strict['tested']} | {relaxed['failed_cases']}/{relaxed['tested']} |")
        text += ["", "這兩例中，改變累加分組足以讓候選違反 bitwise 契約。顯式 tolerance 下兩個相同實作均通過。這組局部驗證支持契約對可用策略的影響。 [數值控制結果](numerical_ablation.json)"]
    if (RESULTS/"hardware_ablation.json").is_file():
        text += ["", "## ISA 資訊消融", "",
                 "只在 synthesis 隱藏 ISA，將 register microtile 寬度由 8 改為 4。同一嚴格契約、source、編譯旗標和配對輪次控制其餘條件。比值為 masked 的時間除以 observed。", "",
                 "| 矩陣案例 | 尺寸 | 配對中位數比值 | 兩者穩定 |",
                 "| --- | ---: | ---: | --- |"]
        for case in read(RESULTS/"hardware_ablation.json")["cases"]:
            for n,value in case["masked_over_observed"].items():
                text.append(f"| {case['case']} | {n} | {value['median']:.2f}× | {value['stable']} |")
        text += ["", "此控制實驗只比較兩個 microtile 寬度，可證明受控參數對這兩個案例的影響。未測試其他 cache、記憶體或 compiler pass 的單獨因果效果。 [配對控制原始量測](hardware_ablation.json)"]
    (RESULTS/"experiment_report.md").write_text("\n".join(text)+"\n")
    print(json.dumps({"original": original, "holdout": holdout},indent=2))

if __name__ == "__main__":
    main()
