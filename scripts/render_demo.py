"""Combine an actual Playwright recording with Traditional Chinese subtitles and TTS."""
import argparse
from pathlib import Path
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory
import os

ROOT = Path(__file__).resolve().parents[1]
LENGTH = 255

def seconds(clock):
    minute, second = map(int, clock.split(":"))
    return 60 * minute + second

def ass_time(value):
    minutes, second = divmod(value, 60)
    return f"0:{minutes:02d}:{second:02d}.00"

def duration(path):
    return float(subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                                          "-of", "csv=p=0", str(path)], text=True))

def run(*args):
    subprocess.run(args, check=True)

def render(recording, destination):
    rows = re.findall(r"^\| (\d:\d\d)–(\d:\d\d) \| [^|]+ \| ([^|]+) \|$", (
        ROOT / "docs/submission/02_Demo_Script.md").read_text(), re.M)
    assert len(rows) == 15 and seconds(rows[-1][1]) == LENGTH
    speaker = os.getenv("VELOCE_ESPEAK") or shutil.which("espeak-ng")
    if not speaker:
        raise RuntimeError("Install espeak-ng with Mandarin voice data or set VELOCE_ESPEAK.")
    voice_path = ["--path=" + os.environ["VELOCE_ESPEAK_DATA"]] if os.getenv("VELOCE_ESPEAK_DATA") else []
    header = """[Script Info]
ScriptType: v4.00+
PlayResX: 1520
PlayResY: 1160
WrapStyle: 0
[V4+ Styles]
Format: Name,Fontname,Fontsize,PrimaryColour,SecondaryColour,OutlineColour,BackColour,Bold,Italic,Underline,StrikeOut,ScaleX,ScaleY,Spacing,Angle,BorderStyle,Outline,Shadow,Alignment,MarginL,MarginR,MarginV,Encoding
Style: Narration,Noto Sans CJK TC,25,&H00EDF2F6,&H00FFFFFF,&H00161311,&H00161311,0,0,0,0,100,100,0,0,1,1,0,2,66,66,21,1
[Events]
Format: Layer,Start,End,Style,Name,MarginL,MarginR,MarginV,Effect,Text
"""
    with TemporaryDirectory(prefix="veloce-demo-") as temporary:
        work = Path(temporary)
        subtitles = []
        segments = []
        for index, (start, end, narration) in enumerate(rows):
            size = seconds(end) - seconds(start)
            raw, normalized = work / f"raw{index:02d}.wav", work / f"segment{index:02d}.wav"
            # Use Traditional Chinese in captions and the exact same prose in the voice track.
            run(speaker, *voice_path, "-v", "cmn", "-s", "173", "-w", str(raw), narration.strip())
            original = duration(raw)
            rate = max(1, original / (size - .48))
            chain = f"atempo={rate:.4f},adelay=180,apad,atrim=duration={size}"
            run("ffmpeg", "-nostdin", "-y", "-v", "error", "-i", str(raw), "-af", chain,
                "-ar", "48000", "-ac", "1", str(normalized))
            segments.append(f"file '{normalized}'")
            trimmed = narration.strip()
            # Split captions into timed phrases so the browser remains visible.
            parts = [part for part in re.findall(r"[^。？！]+[。？！]?", trimmed) if part]
            consumed = 0
            total = sum(len(part) for part in parts)
            for part in parts:
                a = seconds(start) + round(size * consumed / total)
                consumed += len(part)
                b = seconds(start) + round(size * consumed / total)
                subtitles.append(f"Dialogue: 0,{ass_time(a)},{ass_time(b)},Narration,,0,0,0,,{part}")
        manifest = work / "audio.txt"
        manifest.write_text("\n".join(segments) + "\n")
        captions = work / "captions.ass"
        captions.write_text(header + "\n".join(subtitles) + "\n")
        joined = work / "narration.wav"
        run("ffmpeg", "-nostdin", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(manifest),
            "-c", "copy", str(joined))
        filters = f"scale=1520:1060,pad=1520:1160:0:0:color=0x111316,tpad=stop_mode=clone:stop_duration=2,subtitles={captions}"
        run("ffmpeg", "-nostdin", "-y", "-v", "error", "-i", str(recording), "-i", str(joined),
            "-vf", filters, "-t", str(LENGTH), "-c:v", "libx264", "-preset", "veryfast", "-crf", "21",
            "-threads", "2", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "96k", "-movflags", "faststart",
            str(destination))
        assert 254 < duration(destination) < 256

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("recording", type=Path)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    render(args.recording, args.destination)
