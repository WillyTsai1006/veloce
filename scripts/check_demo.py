"""Validate submission video streams, timed captions and mobile-browser playback."""
import argparse
from array import array
from functools import partial
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import subprocess
from threading import Thread

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]

def command(*args):
    return subprocess.check_output(args)

def probe(video, timed, edits):
    data = json.loads(command("ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", video))
    assert 180 <= float(data["format"]["duration"]) <= 300
    assert [x["codec_name"] for x in data["streams"]] == ["h264", "aac"]
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-xerror", "-i", video, "-f", "null", "-"], check=True)
    pcm = array("h", command("ffmpeg", "-v", "error", "-i", video, "-vn", "-ac", "1", "-ar", "8000", "-f", "s16le", "-"))
    duration = float(data["format"]["duration"])
    assert abs(float(data["streams"][1]["duration"]) - duration) < 0.03
    assert abs(len(pcm) / 8000 - duration) < 0.15
    cuts = [0] + [item["end"] for item in edits]
    for cue in timed:
        start, end = cue["start"], cue["end"]
        assert cuts[cue["shot"]-1] <= start < end <= cuts[cue["shot"]]
        samples = pcm[round(start*8000):round(end*8000)]
        assert sum(abs(value) > 150 for value in samples) > len(samples) * 0.1, cue
    assert max(abs(x) for x in pcm) < 32767
    caption_file = video.with_name("02_Demo_Subtitles.srt")
    contents = caption_file.read_text()
    blocks = contents.strip().split("\n\n")
    assert len(blocks) == len(timed) and all(3 <= len(block.splitlines()) <= 4 for block in blocks)
    assert len(re.findall(r" --> ", contents)) == len(timed)
    for term in ("Codex 離線生成", "LLVM IR", "4.19 倍", "n＝48", "形式化驗證"):
        assert term in contents
    print(f"Media PASS: {data['format']['duration']} seconds, H.264 + AAC, full decode, {len(timed)} cues contain speech and align with their shots.")

class MediaServer(BaseHTTPRequestHandler):
    def __init__(self, video, *args):
        self.video = video
        super().__init__(*args)

    def do_GET(self):
        if self.path == "/":
            body = b'''<!doctype html><meta name="viewport" content="width=device-width,initial-scale=1">
                <style>body{margin:0;background:#111316}video{display:block;width:100%;height:auto}</style>
                <video src="/demo.mp4" controls playsinline preload="metadata"></video>'''
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if self.path != "/demo.mp4":
            self.send_error(404)
            return
        total = self.video.stat().st_size
        range_value = self.headers.get("Range")
        start, end = 0, total - 1
        if range_value:
            match = re.fullmatch(r"bytes=(\d+)-(\d*)", range_value)
            if not match or int(match[1]) >= total:
                self.send_error(416)
                return
            start = int(match[1])
            end = min(int(match[2]), end) if match[2] else end
        self.send_response(206 if range_value else 200)
        self.send_header("Content-Type", "video/mp4")
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(end-start+1))
        if range_value:
            self.send_header("Content-Range", f"bytes {start}-{end}/{total}")
        self.end_headers()
        try:
            with self.video.open("rb") as data:
                data.seek(start)
                remaining = end-start+1
                while remaining:
                    block = data.read(min(128*1024, remaining))
                    self.wfile.write(block)
                    remaining -= len(block)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def log_message(self, *args):
        pass

def mobile(video, screenshot):
    with ThreadingHTTPServer(("127.0.0.1", 0), partial(MediaServer, video)) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with sync_playwright() as binding:
                browser = binding.chromium.launch(executable_path=os.getenv("CHROMIUM_BIN", "/usr/bin/chromium"))
                page = browser.new_page(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True)
                responses = []
                page.on("response", lambda r: responses.append(r.status) if r.url.endswith("demo.mp4") else None)
                page.goto(f"http://127.0.0.1:{server.server_port}/")
                page.wait_for_function("document.querySelector('video').readyState >= 1")
                page.evaluate("""async () => {
                    const video = document.querySelector('video');
                    video.muted = true;
                    await video.play();
                }""")
                page.wait_for_function("document.querySelector('video').currentTime > 0.5")
                page.evaluate("document.querySelector('video').pause()")
                duration = page.evaluate("document.querySelector('video').duration")
                checkpoints = (42, 74, 139, 185, 211, 245, 254)
                for index, fraction in enumerate(x/255 for x in checkpoints):
                    instant = round(fraction*duration, 2)
                    page.evaluate("(t) => { document.querySelector('video').currentTime=t; }", instant)
                    page.wait_for_function("""t => {
                        const v = document.querySelector('video');
                        return !v.seeking && !v.error && v.readyState >= 2 &&
                               Math.abs(v.currentTime-t) < 0.05 && v.getBoundingClientRect().width <= innerWidth;
                    }""", arg=instant)
                    if screenshot and index == 4:
                        page.locator("video").screenshot(path=screenshot)
                assert 206 in responses
                browser.close()
        finally:
            server.shutdown()
            thread.join()
    print("Mobile browser PASS: 390×844 Chromium playback, seven seeks through the ending, HTTP range requests.")

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("video", type=Path)
    parser.add_argument("--screenshot", type=Path)
    parser.add_argument("--edits", type=Path, default=ROOT / "docs/submission/demo_edit.json")
    args = parser.parse_args()
    ledger = json.loads(args.video.with_name("demo_timing.json").read_text())
    probe(args.video, ledger, json.loads(args.edits.read_text()))
    mobile(args.video, args.screenshot)
