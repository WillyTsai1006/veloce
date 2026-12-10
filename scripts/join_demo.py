"""Join the re-paced stable walkthrough and the actual v0.2 UI addendum."""
import argparse
import json
from pathlib import Path
import re

from render_demo import clock, run, seconds

def joins(first, second, target, first_edits, extra_edits):
    a = json.loads(first_edits.read_text())
    b = json.loads(extra_edits.read_text())
    offset = a[-1]["end"]
    assert abs(seconds(first/"02_Demo_Video.mp4") - offset) < .05
    assert abs(seconds(second/"02_Demo_Video.mp4") - b[-1]["end"]) < .05
    target.mkdir(parents=True, exist_ok=True)
    total = offset + b[-1]["end"]
    assert 180 <= total <= 300
    cuts = [{**item, "recording": "stable walkthrough"} for item in a] + [
        {**item, "end": item["end"] + offset, "recording": "v0.2 browser capture"} for item in b]
    ledger = json.loads((first/"demo_timing.json").read_text()) + [
        {**item, "start":round(item["start"]+offset,3), "end":round(item["end"]+offset,3), "shot":item["shot"]+len(a)}
        for item in json.loads((second/"demo_timing.json").read_text())]
    transcript = []
    for part in (first, second):
        content = (part/"02_Demo_Subtitles.srt").read_text().strip()
        transcript.extend("\n".join(block.splitlines()[2:]) for block in re.split(r"\n\n",content))
    lines = [f"{i}\n{clock(cue['start'])} --> {clock(cue['end'])}\n{caption}"
             for i,(cue,caption) in enumerate(zip(ledger,transcript,strict=True),1)]
    parts = []
    for i, length in enumerate((offset, b[-1]["end"])):
        parts += [f"[{i}:v]setpts=PTS-STARTPTS,trim=duration={length}[v{i}]",
                  f"[{i}:a]aresample=48000:async=1:first_pts=0,asetpts=PTS-STARTPTS,"
                  f"apad,atrim=duration={length}[a{i}]"]
    parts.append("[v0][a0][v1][a1]concat=n=2:v=1:a=1[v][joined]")
    parts.append("[joined]loudnorm=I=-16:TP=-1.5:LRA=11,aresample=48000[a]")
    run("ffmpeg","-y","-nostdin","-v","error","-i",first/"02_Demo_Video.mp4",
        "-i",second/"02_Demo_Video.mp4","-filter_complex",";".join(parts),"-map","[v]","-map","[a]",
        "-t",str(total),"-c:v","libx264","-preset","veryfast","-profile:v","high","-level","4.0","-crf","21",
        "-threads","2","-pix_fmt","yuv420p","-c:a","aac","-b:a","128k","-movflags","+faststart",
        target/"02_Demo_Video.mp4")
    (target/"02_Demo_Subtitles.srt").write_text("\n\n".join(lines)+"\n")
    (target/"demo_timing.json").write_text(json.dumps(ledger,indent=2,ensure_ascii=False)+"\n")
    (target/"combined_edit.json").write_text(json.dumps(cuts,indent=2,ensure_ascii=False)+"\n")

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    for name in ("walkthrough","addendum","destination","walkthrough_edits","addendum_edits"):
        parser.add_argument(name,type=Path)
    arguments = parser.parse_args()
    joins(arguments.walkthrough,arguments.addendum,arguments.destination,
          arguments.walkthrough_edits,arguments.addendum_edits)
