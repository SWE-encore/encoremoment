#!/usr/bin/env python3
"""Put a real audience recording into the twin: real faces and sound, real models, the production server rules.

    python3 server/tools/twin_footage.py --video recording.mp4 \\
        --models models-device --face-python .venv-face/bin/python \\
        [--labels labels.csv] [--content movie.mp4] [--start 0] [--duration 90]
    python3 server/tools/twin_run.py trace          # picks up docs/twin/footage.json

The recording is cut into what the PC sends (0.5 s of 16 kHz mono PCM and one 320x180 frame 480 ms into each
chunk), fed to ServerSession with the chosen profile's models (``--profile device`` by default: YAMNet head and
MediaPipe head, as V2 runs them), and written as one more system in the viewer, with the video playing in the room.
Inference times are measured on this computer and used for the timing.

``--labels`` (optional) is a CSV with a header: ``onset_s,end_s,kind`` and optionally ``stimulus_s``, one row per
reaction you saw in the recording, on the recording's own clock. With it the viewer scores moments caught and
whether each clip shows its cause; without it, only the events are shown.

``--stand-in loudness`` replaces the models with the loudness stand-in (no TensorFlow or MediaPipe), to check the
plumbing on any computer. Its scores mean nothing.

The videos are copied to docs/twin/footage/ as H.264 for the browser. That folder is not committed (.gitignore):
recordings of people stay out of the repository unless everyone in them agrees.
"""

from __future__ import annotations

import argparse
import csv
import json
import shutil
import statistics
import subprocess
import sys
import time
from dataclasses import replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from twin.metrics import score  # noqa: E402
from twin.replay import CHUNK_SAMPLES, FRAME_MS, PROFILES, Run, _packet, _take, clip_windows  # noqa: E402
from twin.scenario import Reaction, Scenario, Stimulus, TwinConfig, Viewer  # noqa: E402
from twin.system import CHUNK_MS, PRESETS, schedule  # noqa: E402

from encore_server.session import ServerSession  # noqa: E402
from encore_server.vision import RGB_BYTES  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
OUT_DIR = ROOT / "docs" / "twin"


def probe_seconds(path: Path) -> float:
    out = subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0",
                                   str(path)], text=True)
    return float(out.strip())


def audio_pcm(path: Path, start: float, duration: float) -> bytes:
    return subprocess.check_output(["ffmpeg", "-v", "error", "-ss", f"{start}", "-t", f"{duration}", "-i", str(path),
                                    "-vn", "-ac", "1", "-ar", "16000", "-f", "s16le", "-"])


def frames_rgb(path: Path, start: float, duration: float) -> list[bytes]:
    """One 320x180 RGB frame per chunk, taken 480 ms into it (the PC sends its newest frame)."""
    raw = subprocess.check_output([
        "ffmpeg", "-v", "error", "-ss", f"{start + FRAME_MS / 1000}", "-t", f"{duration}", "-i", str(path), "-an",
        "-vf", "fps=2,scale=320:180:force_original_aspect_ratio=decrease,pad=320:180:(ow-iw)/2:(oh-ih)/2,format=rgb24",
        "-f", "rawvideo", "-"])
    return [raw[i:i + RGB_BYTES] for i in range(0, len(raw) - RGB_BYTES + 1, RGB_BYTES)]


def browser_copy(src: Path, name: str) -> str:
    target = OUT_DIR / "footage" / name
    target.parent.mkdir(parents=True, exist_ok=True)
    subprocess.check_call(["ffmpeg", "-v", "error", "-y", "-i", str(src), "-c:v", "libx264", "-preset", "veryfast",
                           "-crf", "23", "-vf", "scale=-2:'min(720,ih)'", "-pix_fmt", "yuv420p", "-c:a", "aac",
                           "-movflags", "+faststart", str(target)])
    return f"footage/{name}"


class Timed:
    def __init__(self, model):
        self.model, self.name, self.ms = model, getattr(model, "name", "model"), []

    def __call__(self, data):
        started = time.perf_counter()
        try:
            return self.model(data)
        finally:
            self.ms.append((time.perf_counter() - started) * 1000)


def read_labels(path: Path | None, start: float) -> tuple[list[Stimulus], list[Reaction]]:
    if path is None:
        return [], []
    stimuli, reactions = [], []
    with path.open(newline="") as f:
        for row in csv.DictReader(f):
            onset = round((float(row["onset_s"]) - start) * 1000)
            end = round((float(row["end_s"]) - start) * 1000)
            stim = round((float(row["stimulus_s"]) - start) * 1000) if row.get("stimulus_s") else onset
            kind = row["kind"].strip()
            if end <= 0:
                continue
            stimuli.append(Stimulus(stim, kind))
            reactions.append(Reaction(0, kind, stim, onset, max(200, end - onset), 1.0, True))
    return stimuli, reactions


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--video", type=Path, required=True, help="the audience recording (camera + microphone)")
    ap.add_argument("--content", type=Path, help="optional: what was on the TV, shown small in the room")
    ap.add_argument("--content-start", type=float, default=0.0, help="the content's time at the recording's --start")
    ap.add_argument("--start", type=float, default=0.0, help="seconds into the recording")
    ap.add_argument("--duration", type=float, help="seconds to use (default: to the end, at most 180)")
    ap.add_argument("--profile", choices=tuple(PROFILES_BY_NAME), default="device")
    ap.add_argument("--models", help="the profile's model folder (server/tools/model_folder.py)")
    ap.add_argument("--face-python", help="Python inside the face model's environment; without it, sound only")
    ap.add_argument("--ast-python", help="with --profile server")
    ap.add_argument("--stand-in", choices=("loudness",), help="no real models: check the plumbing only")
    ap.add_argument("--labels", type=Path, help="CSV: onset_s,end_s,kind[,stimulus_s]")
    ap.add_argument("--tour-from", type=float, help="recording second where the guided tour's real chapter starts")
    ap.add_argument("--out", type=Path, default=OUT_DIR / "footage.json")
    args = ap.parse_args()

    total = probe_seconds(args.video)
    duration = min(args.duration or total - args.start, total - args.start, 180.0)
    pcm = audio_pcm(args.video, args.start, duration)
    images = frames_rgb(args.video, args.start, duration)
    chunks = min(len(pcm) // (2 * CHUNK_SAMPLES), len(images))
    print(f"{args.video.name}: {duration:.1f} s → {chunks} chunks", flush=True)

    profile_key = "v2" if args.profile == "device" else "v1"
    profile = PROFILES[profile_key]
    if args.stand_in:
        from encore_server.models import LoudnessModel
        sound, face, config, rules, model_note = LoudnessModel(), None, None, None, "loudness stand-in (not a model)"
    else:
        if not args.models:
            ap.error("--models is required unless --stand-in is given")
        sound, face = profile.load(args.models, ast_python=args.ast_python, face_python=args.face_python)
        config, rules = profile.config, profile.rules()
        model_note = f"{args.profile} profile models" + ("" if face else ", sound only")
    sound_t, face_t = Timed(sound), (Timed(face) if face else None)
    frames = []
    session = ServerSession("footage01", sound_t, config, face_model=face_t, rules=rules, on_frame=frames.append)
    for sensor, seq in (("microphone", 0), ("camera", 1)):
        session.on_text(json.dumps(dict(schema="encore.v1", session_id=session.session_id, kind="control_update",
                                        sensor=sensor, generation=1, enabled=True, seq=seq, capture_ms=0,
                                        idempotency_key=f"{sensor}-1")))
    outputs = []
    try:
        for i in range(chunks):
            chunk = pcm[2 * i * CHUNK_SAMPLES:2 * (i + 1) * CHUNK_SAMPLES]
            msgs = session.on_audio(_packet(session.session_id, i, chunk, images[i]))
            session._collect_face(grace=CHUNK_MS / 1000)
            outputs.append((i, msgs, {k: round(f.total, 3) for k, f in session.detector.fusions.items()}))
        ends = session.end()
    finally:
        for m in (sound, face):
            if hasattr(m, "close"):
                m.close()

    sound_ms = statistics.median(sound_t.ms) if sound_t.ms else 0.0
    face_ms = statistics.median(face_t.ms) if face_t and face_t.ms else 0.0
    base = PRESETS["v2-laptop" if profile_key == "v2" else "v1-home"]
    preset = replace(base, key="footage", title="Real recording · " + ("V2 models" if profile_key == "v2" else "V1 models"),
                     sound_ms=round(sound_ms, 1), face_ms=round(face_ms, 1),
                     note=f"Real recording through {model_note}; production ServerSession. Inference times measured on "
                          f"this computer (median sound {sound_ms:.1f} ms, face {face_ms:.1f} ms per call).")
    stimuli, reactions = read_labels(args.labels, args.start)
    scenario = Scenario(0, chunks * CHUNK_MS, [Viewer(0, 2.0)], stimuli, reactions, [], TwinConfig())
    run = Run(scenario, preset, face is not None, schedule(preset, chunks))
    for i, msgs, evidence in outputs:
        row = run.chunks[i]
        row["evidence"] = evidence
        for msg in msgs:
            _take(run, msg, row.get("back", row["captured"]))
    for msg in ends:
        _take(run, msg, scenario.duration_ms)
    for ev in run.events.values():
        ev["windows"] = clip_windows(ev["triggers"])
    s = score(run)
    found = {m["stimulus_ms"]: m for m in s["moments"]}
    first = min((e["triggers"][0] for e in run.events.values()), default=0)
    tour_from = (args.tour_from - args.start) * 1000 if args.tour_from is not None else max(0, first - 4000)

    data = {
        "key": "footage", "title": preset.title, "note": preset.note, "profile": profile_key, "real": True,
        "system": preset.to_dict(), "seed": 0, "duration_ms": scenario.duration_ms, "viewers": [],
        "stimuli": [{"t": x.t_ms, "kind": x.kind} for x in stimuli],
        "reactions": [{"v": 0, "kind": x.kind, "stim": x.stimulus_ms, "on": x.onset_ms, "dur": x.duration_ms,
                       "int": 1.0, "vis": True} for x in reactions],
        "distractors": [],
        "chunks": [{k: (round(v) if isinstance(v, float) and k != "busy" else v) for k, v in c.items()} | {"faces": []}
                   for c in run.chunks],
        "hops": [{"t": (f.start_ms + f.end_ms) // 2, "scores": {k: round(v, 3) for k, v in f.scores.items()},
                  "faces": None if f.faces is None else {k: round(v, 3) for k, v in f.faces.items()}} for f in frames],
        "events": [{"id": e["id"], "kind": e["kind"], "triggers": e["triggers"], "open_received": round(e["open_received"]),
                    "final_ms": e.get("final_ms"), "windows": e["windows"], "pre_lost_ms": e["pre_lost_ms"],
                    "updates": [{"phase": u["phase"], "received": round(u["received"])} for u in e["updates"]]}
                   for e in run.events.values()],
        "moments": [found[m.stimulus_ms] for m in scenario.moments()],
        "false_events": s["false_events"] if reactions else [],
        "levels": {k: list(v) for k, v in profile.levels.items()},
        "face_levels": dict(profile.face_levels),
        "footage": {"audience": browser_copy(args.video, "audience.mp4"), "start_s": args.start,
                    "content": browser_copy(args.content, "content.mp4") if args.content else None,
                    "content_start_s": args.content_start, "tour_from_ms": round(tour_from)},
    }
    # Everything is keyed to sensor time 0 = --start; the copied video keeps its own clock, so start_s maps it.
    for scores in (h["scores"] for h in data["hops"]):
        for k in list(scores):
            scores.setdefault(k, 0.0)
    for k in ("laughter", "scream", "gasp", "cheering", "applause"):
        for h in data["hops"]:
            h["scores"].setdefault(k, 0.0)
    args.out.write_text(json.dumps(data, separators=(",", ":")))
    print(f"{len(run.events)} events · sound {sound_ms:.1f} ms · face {face_ms:.1f} ms · wrote {args.out}")
    if reactions:
        print(f"moments caught {s['found']}/{s['total']} · false {s['false']}")
    return 0


PROFILES_BY_NAME = {"device": "v2", "server": "v1"}

if __name__ == "__main__":
    raise SystemExit(main())
