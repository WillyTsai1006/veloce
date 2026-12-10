"""Run the actual product in Chromium and optionally capture submission evidence."""
import argparse
import io
import os
import re
import time
from pathlib import Path
from zipfile import ZipFile

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]

CUES = [0, 17, 35, 50, 63, 75, 94, 115, 134, 150, 165, 182, 195, 225, 238]

def check(url, capture, frames, record):
    shots = ROOT / "docs/submission/screenshots"
    if capture:
        shots.mkdir(parents=True, exist_ok=True)
    if frames:
        frames.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as browser:
        chromium = browser.chromium.launch(executable_path=os.getenv("CHROMIUM_BIN", "/usr/bin/chromium"))
        dimensions = {"width": 1520, "height": 1060}
        recording = {"record_video_dir": frames / "raw", "record_video_size": dimensions} if record else {}
        context = chromium.new_context(viewport=dimensions, accept_downloads=True, **recording)
        page = context.new_page()
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        base = url.rstrip("/")
        page.goto(base)
        started = time.monotonic()

        def until(seconds):
            if record:
                page.wait_for_timeout(max(0, (seconds - (time.monotonic() - started)) * 1000))

        def view(name):
            page.get_by_role("button", name=name, exact=True).click()

        def image(number, name=None):
            if frames:
                page.screenshot(path=frames / f"{number:02d}.png", animations="disabled")
            if name and capture:
                page.screenshot(path=shots / name, animations="disabled")
            until(CUES[number] if number < len(CUES) else 255)

        panel = page.locator("#output")
        source = page.get_by_role("textbox", name="Kernel source")
        expect(source).to_have_value(re.compile("kernel"))
        page.get_by_label("Example kernel").select_option("matrix_multiplication-3")
        expect(source).to_have_value(re.compile("p/n"))
        image(1)
        page.locator("#source").focus()
        image(2)
        view("Analyze")
        expect(page.locator("#run-time")).to_contain_text("elapsed", timeout=30000)
        expect(panel).to_contain_text("define")
        image(3, "01_compiler_workspace.png")
        view("Assembly")
        expect(panel).to_contain_text("kernel")
        image(4)
        view("Static features")
        expect(panel).to_contain_text("instruction_histogram")
        image(5)
        view("Semantic IR")
        expect(panel).to_contain_text("RECORDED AI ARTIFACT")
        expect(panel).to_contain_text("matrix multiplication")
        image(6, "02_semantic_recovery.png")
        page.get_by_text("Schema-validated JSON", exact=True).click()
        image(7)
        view("Hardware")
        expect(panel).to_contain_text("Compiler")
        expect(panel).to_contain_text("Clang")
        image(8, "03_hardware_profile.png")
        view("Optimize")
        expect(page.get_by_role("status").filter(has_text="Compiling, validating")).to_be_visible()
        image(9)
        expect(page.locator("#run-time")).to_contain_text("elapsed", timeout=90000)
        expect(panel).to_contain_text("agent-assisted offline synthesis")
        view("alternative-1")
        expect(panel).to_contain_text("Four-column register microtile")
        image(10)
        view("negative")
        expect(panel).to_contain_text("CORRECTNESS_FAILED")
        expect(panel).to_contain_text("Differential test mismatch")
        image(11, "04_candidate_validation.png")
        page.get_by_text("Failed holdout inputs", exact=True).click()
        image(12)
        view("Benchmark")
        expect(page.locator("canvas")).to_be_visible()
        expect(panel).to_contain_text("P95 ns")
        expect(panel).to_contain_text("native")
        image(13, "05_benchmark_export.png")
        with page.expect_download() as event:
            page.get_by_role("link", name="Export evidence").click()
        downloaded = event.value
        assert downloaded.suggested_filename == "veloce-evidence.zip"
        with ZipFile(io.BytesIO(downloaded.path().read_bytes())) as archive:
            assert "benchmark.csv" in archive.namelist()
            assert "accepted.cpp" in archive.namelist()
            if frames:
                (frames / "actual_export.zip").write_bytes(downloaded.path().read_bytes())
        image(14)
        view("Research results")
        expect(panel).to_contain_text("HISTORICAL EXPERIMENT")
        image(15)
        if record:
            video = page.video
            page.close()
            context.close()
            video.save_as(frames / "interaction.webm")
            context = chromium.new_context(viewport=dimensions)
            page = context.new_page()
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.goto(base)
            source = page.get_by_role("textbox", name="Kernel source")
            expect(source).to_have_value(re.compile("kernel"))
        old = source.input_value()
        source.fill("invalid!")
        view("Analyze")
        expect(page.locator("#feedback")).to_contain_text("COMPILE_FAILED", timeout=30000)
        source.fill(old)
        page.get_by_label("Recovery mode").select_option("live")
        view("Analyze")
        expect(page.locator("#feedback")).to_contain_text("requires LLM_BASE_URL", timeout=30000)
        assert not errors, errors

        mobile = chromium.new_page(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True)
        mobile.goto(base)
        expect(mobile.locator("#source")).to_have_value(re.compile("kernel"))
        assert mobile.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
        mobile.get_by_role("button", name="Hardware", exact=True).click()
        expect(mobile.locator("#output")).to_contain_text("Compiler")
        chromium.close()
    print("Browser PASS: examples, LLVM/assembly/features, recorded semantics, hardware, optimize, negative control, benchmark, ZIP, history, invalid source, missing live settings, and mobile layout.")

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="http://127.0.0.1:3000")
    parser.add_argument("--capture", action="store_true")
    parser.add_argument("--frames", type=Path)
    parser.add_argument("--record", action="store_true")
    configuration = parser.parse_args()
    if configuration.record and not configuration.frames:
        parser.error("--record requires --frames")
    check(configuration.url, configuration.capture, configuration.frames, configuration.record)
