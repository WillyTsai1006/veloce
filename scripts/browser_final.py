"""Chromium verification and actual v1.0 product captures."""
import argparse
import json
from pathlib import Path
from zipfile import ZipFile

from playwright.sync_api import expect, sync_playwright


def verify(url, captures):
    if captures:
        captures.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path="/usr/bin/chromium")
        page = browser.new_page(viewport={"width": 1520, "height": 1060}, accept_downloads=True)
        errors = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.goto(url)
        panel = page.locator("#output")
        source = page.get_by_role("textbox", name="Kernel source")

        def click(name):
            page.get_by_role("button", name=name, exact=True).click()

        def snapshot(name):
            if captures:
                page.screenshot(path=captures / f"{name}.png", animations="disabled")

        def run(name):
            click(name)
            expect(page.locator("#run-time")).to_contain_text("elapsed", timeout=160000)

        page.get_by_label("Example kernel").select_option("matrix_multiplication-1")
        run("Analyze")
        expect(panel).to_contain_text("define")
        snapshot("01_compiler_workspace")
        click("Structural analysis")
        expect(panel).to_contain_text("loop_carried")
        click("Semantic IR")
        expect(panel).to_contain_text("RECORDED AI ARTIFACT")
        page.get_by_label("Recovery mode").select_option("hybrid")
        run("Analyze")
        click("Semantic IR")
        expect(panel).to_contain_text("Hybrid", ignore_case=True)
        expect(panel).to_contain_text("deterministic computation resolved")
        page.get_by_text("Typed expression and legality", exact=True).click()
        snapshot("02_typed_recovery")
        page.get_by_label("Recovery mode").select_option("deterministic")
        page.get_by_label("Example kernel").select_option("elementwise-1")
        page.get_by_label("Recovery mode").select_option("deterministic")
        source.fill('extern "C" void kernel(const float* a,const float* b,float* out,int n){for(int i=0;i<n;i++)out[i]=(a[i]-b[i])*4.f;}')
        run("Optimize")
        click("negative")
        expect(panel).to_contain_text("CORRECTNESS_FAILED")
        expect(panel).to_contain_text("Differential test mismatch")
        snapshot("03_candidate_validation")
        click("Benchmark")
        expect(panel).to_contain_text("Observed ×")
        expect(panel).to_contain_text("Selected:")
        page.get_by_text("Optimization diagnostics", exact=True).click()
        expect(panel).to_contain_text("Differential test mismatch")
        snapshot("04_diagnostics_benchmark")
        page.get_by_text("Optimization diagnostics", exact=True).click()
        page.get_by_text("Optimization cost and break-even calls", exact=True).click()
        expect(panel).to_contain_text("semantic recovery")
        snapshot("05_cost_and_export")
        with page.expect_download() as event:
            page.get_by_role("link", name="Export evidence").click()
        with ZipFile(event.value.path()) as archive:
            assert archive.testzip() is None
            assert {"accepted.cpp","benchmark.csv","semantic_ir.json"} <= set(archive.namelist())
            manifest = json.loads(archive.read("reproducibility.json"))
            assert manifest["phase_seconds"]["validation"] > 0
            assert manifest["semantic_provenance"]["source"] == "deterministic"
        page.set_viewport_size({"width":390, "height":844})
        expect(panel).to_contain_text("semantic recovery")
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        page.get_by_label("Recovery mode").select_option("live")
        click("Analyze")
        expect(page.locator("body")).to_contain_text("LLM_BASE_URL", timeout=20000)
        assert not errors, errors
        browser.close()
    print("Chromium PASS: Recorded, Hybrid skip, Deterministic custom kernel, negative rejection, paired benchmark, diagnostics, cost, archive export, mobile layout, unconfigured Live error.")


if __name__ == "__main__":
    arguments = argparse.ArgumentParser()
    arguments.add_argument("--url", default="http://127.0.0.1:3000")
    arguments.add_argument("--capture", type=Path)
    config = arguments.parse_args()
    verify(config.url, config.capture)
