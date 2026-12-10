"""Verify adaptive UI and optionally capture a real v0.2 walkthrough."""
import argparse
import json
from pathlib import Path
import re
import time
from zipfile import ZipFile

from playwright.sync_api import expect, sync_playwright

def check(url, captures=None):
    with sync_playwright() as binding:
        browser = binding.chromium.launch(executable_path="/usr/bin/chromium")
        options = {"viewport": {"width": 1520, "height": 1060}, "accept_downloads": True}
        if captures:
            captures.mkdir(parents=True, exist_ok=True)
            options.update(record_video_dir=captures/"raw", record_video_size=options["viewport"])
        context = browser.new_context(**options)
        page = context.new_page()
        started = time.monotonic()
        errors, marks = [], {}
        page.on("pageerror", lambda error: errors.append(str(error)))
        def mark(name):
            marks[name] = round(time.monotonic()-started, 2)
            if captures:
                page.screenshot(path=captures/f"{name}.png")
                page.wait_for_timeout(6000)
        def view(name):
            page.get_by_role("button",name=name,exact=True).click()
        page.goto(url)
        panel = page.locator("#output")
        expect(page.locator("#source")).to_have_value(re.compile("kernel"))
        page.get_by_label("Example kernel").select_option("matrix_multiplication-1")
        view("Analyze")
        expect(page.locator("#run-time")).to_contain_text("elapsed",timeout=30000)
        view("Structural analysis")
        expect(panel).to_contain_text("Dominance back-edge candidates")
        expect(panel).to_contain_text("loop_carried")
        mark("01_structure")
        view("Semantic IR")
        expect(panel).to_contain_text("RECORDED AI ARTIFACT")
        page.get_by_text("Typed expression and legality",exact=True).click()
        expect(panel).to_contain_text('"reduction_order"')
        mark("02_typed_semantics")
        page.get_by_text("Optimization controls",exact=True).click()
        page.get_by_label("Selection policy").select_option("adaptive")
        view("Optimize")
        expect(page.locator("#run-time")).to_contain_text("elapsed",timeout=120000)
        expect(panel).to_contain_text("Active exact-size routes")
        expect(panel).to_contain_text("Fallback")
        page.get_by_text("Bounded search space and decisions",exact=True).click()
        expect(panel).to_contain_text("deterministic autotuning")
        page.get_by_text("Bounded search space and decisions",exact=True).click()
        mark("03_adaptive_policy")
        view("Benchmark")
        page.get_by_text("Interleaved rounds and paired uncertainty",exact=True).click()
        expect(panel).to_contain_text("5 independent rounds")
        expect(panel).to_contain_text("round_speedups")
        mark("04_paired_uncertainty")
        with page.expect_download() as event:
            page.get_by_role("link",name="Export evidence").click()
        with ZipFile(event.value.path()) as archive:
            manifest = json.loads(archive.read("reproducibility.json"))
            assert manifest["selection_mode"] == "adaptive"
            assert "accepted.cpp" in archive.namelist()
            assert manifest["dispatch"]["fallback"] in {"o3","native"}
            if captures:
                (captures/"browser_export.zip").write_bytes(event.value.path().read_bytes())
        assert not errors, errors
        if captures:
            video = page.video
            context.close()
            video.save_as(captures/"v02_interaction.webm")
            (captures/"marks.json").write_text(json.dumps(marks,indent=2)+"\n")
        browser.close()
    print("Browser v0.2 PASS: structural evidence, typed computation, adaptive fallback, bounded search, paired uncertainty and validated source export.")

if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("--url", default="http://127.0.0.1:3102")
    cli.add_argument("--capture", type=Path)
    options = cli.parse_args()
    check(options.url,options.capture)
