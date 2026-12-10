"""Re-cut the recorded browser workflow with Taiwanese narration and aligned captions."""
import argparse
import asyncio
import json
import os
from pathlib import Path
import ssl
import subprocess
from tempfile import TemporaryDirectory
from unicodedata import east_asian_width

ROOT = Path(__file__).resolve().parents[1]
SUBMISSION = ROOT / "docs/submission"
VOICE = "zh-TW-HsiaoChenNeural"
CAPTION_TERMS = {
    "把原始程式交給編譯器，產生中間表示": "把 C／C++ 原始程式編譯成 LLVM IR",
    "由開發代理離線生成": "由 Codex 離線生成",
    "最大的加速是四點一九倍": "最大的加速是 4.19 倍",
    "矩陣邊長四十八": "矩陣邊長 n＝48",
}
RATE = "-8%"
WIDTH, HEIGHT, VIDEO_HEIGHT = 1280, 960, 800
VIEWS = {
    "full": None,
    "analysis": (684, 231, 782, 602),
    "semantic": (684, 231, 782, 576),
    "detail": (684, 420, 782, 518),
    "failure": (684, 639, 782, 399),
    "benchmark": (684, 300, 782, 564),
    "history": (684, 306, 782, 530),
}

def run(*args):
    subprocess.run(args, check=True)

def seconds(path):
    return float(subprocess.check_output(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path], text=True))

def clock(value, ass=False):
    units = round(value * (100 if ass else 1000))
    scale = 100 if ass else 1000
    minutes, remaining = divmod(units, 60 * scale)
    sec, fraction = divmod(remaining, scale)
    return f"0:{minutes:02d}:{sec:02d}.{fraction:02d}" if ass else f"00:{minutes:02d}:{sec:02d},{fraction:03d}"

async def synthesize(lines, work, rate):
    import edge_tts
    import edge_tts.communicate
    # Use the environment CA store, including its configured proxy CA.
    edge_tts.communicate.SSL_CTX = ssl.create_default_context()
    limit = asyncio.Semaphore(3)

    async def one(index, line):
        audio = work / f"voice-{index:02d}.mp3"
        async with limit:
            for attempt in range(3):
                try:
                    request = edge_tts.Communicate(line, voice=VOICE, rate=rate, proxy=os.getenv("HTTPS_PROXY"))
                    await asyncio.wait_for(request.save(str(audio)), timeout=30)
                    return audio
                except (OSError, TimeoutError, edge_tts.exceptions.EdgeTTSException):
                    if attempt == 2:
                        raise
                    await asyncio.sleep(1 + attempt)
    return await asyncio.gather(*(one(index, text) for index, text in enumerate(lines)))

def wrap_caption(text):
    def units(value):
        return sum(2 if east_asian_width(char) in {"F", "W"} else 1 for char in value)
    if units(text) <= 46:
        return text
    options = []
    for index in range(1, len(text)):
        left, right = text[:index].rstrip(), text[index:].lstrip()
        if not left or not right or right[0] in "，。？！、：；）" or left[-1] in "（":
            continue
        if text[index-1].isascii() and text[index-1].isalnum() and text[index].isascii() and text[index].isalnum():
            continue
        a, b = units(left), units(right)
        if max(a, b) <= 52:
            score = abs(a-b) - (5 if left[-1] in "，。？！、：" else 0)
            options.append((score, left, right))
    if not options:
        raise ValueError(f"Caption is too long to fit two lines: {text}")
    _, left, right = min(options)
    return left + chr(10) + right

def subtitles(segments, ass, srt):
    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {WIDTH}
PlayResY: {HEIGHT}
WrapStyle: 0
[V4+ Styles]
Format: Name,Fontname,Fontsize,PrimaryColour,SecondaryColour,OutlineColour,BackColour,Bold,Italic,Underline,StrikeOut,ScaleX,ScaleY,Spacing,Angle,BorderStyle,Outline,Shadow,Alignment,MarginL,MarginR,MarginV,Encoding
Style: Caption,Noto Sans CJK TC,44,&H00FFFFFF,&H00FFFFFF,&H00161311,&H00161311,0,0,0,0,100,100,0,0,1,1,0,2,46,46,22,1
Style: Chapter,Noto Sans CJK TC,26,&H00A0EFC0,&H00FFFFFF,&H00161311,&H00161311,1,0,0,0,100,100,0,0,1,1,0,7,24,32,9,1
[Events]
Format: Layer,Start,End,Style,Name,MarginL,MarginR,MarginV,Effect,Text
"""
    captions = []
    events = []
    for style, start, end, line in segments:
        if style == "Caption":
            for spoken, written in CAPTION_TERMS.items():
                line = line.replace(spoken, written)
            line = wrap_caption(line)
            captions.append(f"{len(captions) + 1}\n{clock(start)} --> {clock(end)}\n{line}\n")
        line = line.replace(chr(10), chr(92) + "N")
        events.append(f"Dialogue: 0,{clock(start, True)},{clock(end, True)},{style},,0,0,0,,{line}")
    ass.write_text(header + "\n".join(events) + "\n")
    srt.write_text("\n".join(captions))

def align(edits, audio, work):
    start = index = 0
    events, chunks, ledger = [], [], []
    for shot, edit in enumerate(edits):
        end = edit["end"]
        events.append(("Chapter", start, end, edit["chapter"]))
        lines = edit["lines"]
        room = end - start - 0.6 - 0.25 * (len(lines) - 1)
        original = [seconds(source) for source in audio[index:index+len(lines)]] if audio else []
        lengths = original if audio else [room * len(text) / sum(map(len, lines)) for text in lines]
        # Retain the neural voice's own pauses. Only mildly accelerate unusually long cues.
        tempo = max(1, sum(lengths) / room)
        if tempo > 1.15:
            raise ValueError(f"Narration exceeds shot {shot + 1}'s time budget at {tempo:.2f}x. Shorten the text.")
        cursor = start + 0.25
        for line, length in zip(lines, lengths, strict=True):
            finish = cursor + length / tempo
            events.append(("Caption", cursor, finish, line))
            ledger.append({"start": round(cursor, 3), "end": round(finish, 3), "shot": shot+1, "tempo": round(tempo, 4), "text": line})
            cursor = finish + 0.25
        if audio:
            pieces = audio[index:index+len(lines)]
            filters = [f"[{i}:a]aresample=48000,atempo={tempo:.6f},adelay=250[a{i}]" for i in range(len(pieces))]
            joined = "".join(f"[a{i}]" for i in range(len(pieces)))
            filters.append(f"{joined}concat=n={len(pieces)}:v=0:a=1,apad,atrim=duration={end-start}[out]")
            chunk = work / f"segment-{shot:02d}.wav"
            arguments = [part for piece in pieces for part in ("-i", piece)]
            run("ffmpeg", "-y", "-nostdin", "-v", "error", *arguments, "-filter_complex", ";".join(filters),
                "-map", "[out]", "-c:a", "pcm_s16le", chunk)
            chunks.append(chunk)
        index += len(lines)
        start = end
    return events, chunks, ledger

def film(edits, recording, work):
    files = []
    start = 0
    for index, edit in enumerate(edits):
        a, b = edit["source"]
        duration = edit["end"] - start
        crop = VIEWS[edit["view"]]
        filters = [f"setpts=(PTS-STARTPTS)*{duration/(b-a):.9f}"]
        if crop:
            x, y, w, h = crop
            filters.append(f"crop={w}:{h}:{x}:{y}")
        filters += [f"scale={WIDTH}:{VIDEO_HEIGHT-48}:force_original_aspect_ratio=decrease:force_divisible_by=2",
                    f"pad={WIDTH}:{HEIGHT}:(ow-iw)/2:48+({VIDEO_HEIGHT}-48-ih)/2:color=0x111316",
                    "setsar=1", "fps=25", "tpad=stop_mode=clone:stop_duration=0.5", f"trim=duration={duration}"]
        path = work / f"video-{index:02d}.mp4"
        run("ffmpeg", "-y", "-nostdin", "-v", "error", "-threads", "2", "-ss", str(a), "-t", str(b-a),
            "-i", recording, "-an", "-vf", ",".join(filters), "-c:v", "libx264", "-preset", "ultrafast",
            "-threads", "2", "-pix_fmt", "yuv420p", path)
        files.append(path)
        start = edit["end"]
    return files

def manifest(work, name, files):
    path = work / name
    path.write_text("".join(f"file '{item}'\n" for item in files))
    return path

def render(recording, destination, silent, edit_path, rate):
    edits = json.loads(edit_path.read_text())
    with TemporaryDirectory(prefix="veloce-demo-") as temporary:
        work = Path(temporary)
        audio = [] if silent else asyncio.run(synthesize([text for edit in edits for text in edit["lines"]], work, rate))
        events, audio_parts, ledger = align(edits, audio, work)
        ass, srt = work / "captions.ass", destination.with_name("02_Demo_Subtitles.srt")
        subtitles(events, ass, srt)
        destination.with_name("demo_timing.json").write_text(json.dumps(ledger, indent=2, ensure_ascii=False) + "\n")
        video = manifest(work, "video.txt", film(edits, recording, work))
        soundtrack = ["-an"]
        if audio_parts:
            audio_list = manifest(work, "audio.txt", audio_parts)
            soundtrack = ["-f", "concat", "-safe", "0", "-i", audio_list,
                          "-af", "highpass=f=65,loudnorm=I=-16:TP=-1.5:LRA=11,aresample=48000",
                          "-c:a", "aac", "-b:a", "128k"]
        run("ffmpeg", "-y", "-nostdin", "-v", "error", "-threads", "2", "-f", "concat", "-safe", "0",
            "-i", video, *soundtrack, "-vf", f"subtitles={ass}", "-t", str(edits[-1]["end"]), "-c:v", "libx264",
            "-preset", "veryfast", "-crf", "21", "-profile:v", "high", "-level", "4.0", "-threads", "2",
            "-pix_fmt", "yuv420p", "-movflags", "+faststart", destination)
        if abs(seconds(destination) - edits[-1]["end"]) > 0.05:
            raise ValueError("Rendered duration differs from edit timeline.")

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("recording", type=Path)
    parser.add_argument("destination", type=Path)
    parser.add_argument("--silent", action="store_true")
    parser.add_argument("--edits", type=Path, default=SUBMISSION / "demo_edit.json")
    parser.add_argument("--rate", default=RATE)
    args = parser.parse_args()
    render(args.recording, args.destination, args.silent, args.edits, args.rate)
