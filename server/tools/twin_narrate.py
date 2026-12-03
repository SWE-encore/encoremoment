#!/usr/bin/env python3
"""Add the guided tour's narration to a recorded twin video, and write subtitles.

    python3 server/tools/twin_narrate.py encore-twin.mp4                    # macOS voice (say), Samantha
    python3 server/tools/twin_narrate.py encore-twin.mp4 --voice Daniel --rate 170
    python3 server/tools/twin_narrate.py encore-twin.mp4 --recorded voice/  # your own takes: 01.m4a, 02.m4a, ...
    python3 server/tools/twin_narrate.py encore-twin.mp4 --subtitles-only   # just encore-twin.srt

Reads NAME.narration.json, which twin_video.py writes next to the video: when each chapter starts, how long it
lasts and what to say. Each line is placed at its chapter's start. A line longer than its chapter is reported, so it
can be shortened in docs/twin/viewer.html (STORY) before recording again.

Recording your own voice: read the lines in NAME.narration.txt, one file per line, numbered from 01 in order
(any format ffmpeg reads). Silence at the start of a take is kept, so trim it.
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import tempfile
from pathlib import Path


def seconds(path: Path) -> float:
    return float(subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                                          "-of", "csv=p=0", str(path)], text=True).strip())


def srt_time(ms: int) -> str:
    h, ms = divmod(ms, 3_600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def subtitles(lines: list[dict]) -> str:
    out = []
    for n, line in enumerate(lines, 1):
        start = line["start_ms"] + 300
        out.append(f"{n}\n{srt_time(start)} --> {srt_time(line['start_ms'] + line['dur_ms'] - 200)}\n{line['text']}\n")
    return "\n".join(out)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("video", type=Path)
    ap.add_argument("--out", type=Path, help="default: NAME-voice.mp4")
    ap.add_argument("--voice", default="Samantha", help="a macOS voice (say -v '?' lists them)")
    ap.add_argument("--rate", type=int, default=175, help="words per minute")
    ap.add_argument("--recorded", type=Path, help="folder of your own takes: 01.*, 02.*, ...")
    ap.add_argument("--subtitles-only", action="store_true")
    args = ap.parse_args()

    lines = json.loads(args.video.with_suffix(".narration.json").read_text())
    args.video.with_suffix(".srt").write_text(subtitles(lines))
    args.video.with_suffix(".narration.txt").write_text(
        "\n".join(f"{n:02d}  [{line['start_ms'] / 1000:6.1f} s, {line['dur_ms'] / 1000:4.1f} s]  {line['text']}"
                  for n, line in enumerate(lines, 1)) + "\n")
    print(f"wrote {args.video.with_suffix('.srt')} and {args.video.with_suffix('.narration.txt')}")
    if args.subtitles_only:
        return 0

    with tempfile.TemporaryDirectory() as tmp:
        takes = []
        for n, line in enumerate(lines, 1):
            if args.recorded:
                found = sorted(args.recorded.glob(f"{n:02d}.*"))
                if not found:
                    print(f"{n:02d}: no take in {args.recorded}, left silent")
                    continue
                take = found[0]
            else:
                if not shutil.which("say"):
                    ap.error("say is macOS only: run this on a Mac, or use --recorded with your own takes")
                take = Path(tmp) / f"{n:02d}.aiff"
                subprocess.check_call(["say", "-v", args.voice, "-r", str(args.rate), "-o", str(take), line["text"]])
            length = seconds(take)
            room = (line["dur_ms"] - 300) / 1000
            if length > room:
                print(f"{n:02d}: {length:.1f} s of speech for a {room:.1f} s chapter: shorten it or slow the tour")
            takes.append((take, line["start_ms"] + 250))
        if not takes:
            ap.error("no narration to add")
        inputs, filters = ["-i", str(args.video)], []
        for i, (take, at) in enumerate(takes, 1):
            inputs += ["-i", str(take)]
            filters.append(f"[{i}:a]aresample=48000,adelay={at}|{at}[a{i}]")
        mix = "".join(f"[a{i}]" for i in range(1, len(takes) + 1))
        filters.append(f"{mix}amix=inputs={len(takes)}:normalize=0,apad[voice]")
        out = args.out or args.video.with_name(args.video.stem + "-voice.mp4")
        subprocess.check_call(["ffmpeg", "-v", "error", "-y", *inputs, "-filter_complex", ";".join(filters),
                               "-map", "0:v", "-map", "[voice]", "-c:v", "copy", "-c:a", "aac", "-b:a", "160k",
                               "-shortest", str(out)])
        print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
