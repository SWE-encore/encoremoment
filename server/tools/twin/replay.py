"""Feed a twin session through the production ServerSession and collect what comes back.

The packets are what the PC sends: a 0.5 s PCM16 chunk at 16 kHz paired with its newest camera frame (EMV1).
The scripted models read their scores from the packet (five samples at each analysis window's centre for sound,
the first bytes of the image for the face), exactly like server/tools/em26_trigger_check.py. Chunks that the
system model drops never reach the server.
"""

from __future__ import annotations

import json
import struct
import sys
from array import array
from dataclasses import dataclass, field
from pathlib import Path

_SERVER = Path(__file__).resolve().parents[2]
if str(_SERVER) not in sys.path:
    sys.path.insert(0, str(_SERVER))

from encore_server.audio import HOP_MS, WINDOW_MS  # noqa: E402
from encore_server.profiles import DEVICE, SERVER  # noqa: E402
from encore_server.session import ServerSession  # noqa: E402
from encore_server.vision import MAGIC, RGB_BYTES  # noqa: E402

from .scenario import REACTIONS, Scenario  # noqa: E402
from .signals import Calibration, ScoreModel  # noqa: E402
from .system import CHUNK_MS, PRE_MS, RING_MS, SystemPreset, schedule  # noqa: E402

RATE = 16_000
CHUNK_SAMPLES = RATE * CHUNK_MS // 1000
HOP_SAMPLES = RATE * HOP_MS // 1000
CENTRE_SAMPLES = RATE * WINDOW_MS // 1000 // 2
FRAME_MS = 480  # the PC pairs a chunk with its newest frame, ~20 ms before the chunk ends
PROFILES = {"v1": SERVER, "v2": DEVICE}
# Clip rule (contracts/reference/encore_contract.py): P, Q, E, L.
POST_MS, EXTEND_MS, MAX_MS = 10_000, 5_000, 60_000


MARK = -32768
SEGMENT_MS = 40  # the scores are written in 40 ms segments, each a repeated [MARK, five scores] pattern


class ScriptedSound:
    """Reads the five scores at the window's centre: the first MARK at or after it, then five samples. The pattern
    repeats, so the server's windows may start anywhere (also after a dropped chunk)."""

    name = "twin-sound"

    def __call__(self, pcm: bytes) -> dict[str, float]:
        samples = array("h")
        samples.frombytes(pcm)
        c = CENTRE_SAMPLES
        while samples[c] != MARK:
            c += 1
        return {k: samples[c + 1 + i] / 32_000 for i, k in enumerate(REACTIONS)}


class ScriptedFace:
    name = "twin-face"

    def __call__(self, rgb: bytes):
        laugh, startled = struct.unpack_from("!HH", rgb)
        if laugh == 0:
            return None
        return {"laugh": (laugh - 1) / 10_000, "startled": (startled - 1) / 10_000}


def calibration(profile: str) -> Calibration:
    p = PROFILES[profile]
    return Calibration(profile, dict(p.levels), dict(p.face_levels))


def clip_windows(triggers: list[int], pre_ms: int = PRE_MS) -> list[tuple[int, int]]:
    """The R10 clip rule with a variable pre-roll (the contract's rule when ``pre_ms`` is 15 s)."""
    windows: list[list[int]] = []
    for t in triggers:
        if not windows or t > windows[-1][1]:
            windows.append([t - pre_ms, t + POST_MS])
        elif windows[-1][1] - windows[-1][0] >= MAX_MS:
            windows.append([t - pre_ms, t + POST_MS])
        else:
            windows[-1][1] = min(windows[-1][1] + EXTEND_MS, windows[-1][0] + MAX_MS)
    return [tuple(w) for w in windows]


@dataclass
class Run:
    scenario: Scenario
    preset: SystemPreset
    faces_on: bool
    chunks: list[dict]
    hops: list[dict] = field(default_factory=list)
    events: dict[str, dict] = field(default_factory=dict)


def _pcm(model: ScoreModel, chunk: int) -> bytes:
    period = len(REACTIONS) + 1
    seg = RATE * SEGMENT_MS // 1000
    first = chunk * CHUNK_SAMPLES
    samples = array("h")
    for s0 in range(0, CHUNK_SAMPLES, seg):
        t = (first + s0 + seg / 2) * 1000 / RATE
        scores = model.sound(t, int(t // HOP_MS))
        block = [MARK] + [round(scores[k] * 32_000) for k in REACTIONS]
        size = min(seg, CHUNK_SAMPLES - s0)
        samples.extend(block * (size // period) + [0] * (size % period))  # never a cut pattern
    return samples.tobytes()


def _image(scores: dict[str, float] | None) -> bytes:
    if scores is None:
        return bytes(RGB_BYTES)
    head = struct.pack("!HH", round(scores["laugh"] * 10_000) + 1, round(scores["startled"] * 10_000) + 1)
    return head + bytes(RGB_BYTES - 4)


def _packet(sid: str, chunk: int, pcm: bytes, image: bytes) -> bytes:
    header = json.dumps(dict(schema="encore.v1", session_id=sid, seq=chunk + 2, kind="audio_chunk",
                             capture_ms=chunk * CHUNK_MS, generation=1, chunk=chunk, samples=CHUNK_SAMPLES,
                             encoding="pcm_s16le", channels=1, sample_rate=RATE, aec="active")).encode()
    image_ms = chunk * CHUNK_MS + FRAME_MS
    return MAGIC + struct.pack("!IQ", 1, image_ms) + image + struct.pack("!I", len(header)) + header + pcm


def run(scenario: Scenario, preset: SystemPreset, *, faces_on: bool = True, keep_trace: bool = False) -> Run:
    model = ScoreModel(scenario, calibration(preset.profile))
    profile = PROFILES[preset.profile]
    session = ServerSession(f"twin{scenario.seed:06d}", ScriptedSound(), profile.config,
                            face_model=ScriptedFace(), rules=profile.rules())
    n = scenario.duration_ms // CHUNK_MS
    out = Run(scenario, preset, faces_on, schedule(preset, n))
    frames: list = []
    if keep_trace:
        session._on_frame = frames.append
    for sensor, seq in (("microphone", 0), ("camera", 1)):
        session.on_text(json.dumps(dict(schema="encore.v1", session_id=session.session_id, kind="control_update",
                                        sensor=sensor, generation=1, enabled=True, seq=seq, capture_ms=0,
                                        idempotency_key=f"{sensor}-1")))
    for row in out.chunks:
        i = row["i"]
        face, viewers = model.faces(i * CHUNK_MS + FRAME_MS, i, enabled=faces_on)
        if keep_trace:
            row["viewers"] = viewers
        if row["dropped"]:
            continue
        msgs = session.on_audio(_packet(session.session_id, i, _pcm(model, i), _image(face)))
        session._collect_face(grace=CHUNK_MS / 1000)
        if keep_trace:
            row["evidence"] = {k: round(f.total, 3) for k, f in session.detector.fusions.items()}
        for msg in msgs:
            _take(out, msg, row.get("back", row["captured"]))
    for msg in session.end():
        _take(out, msg, scenario.duration_ms)
    if keep_trace:
        out.hops = [{"t": (f.start_ms + f.end_ms) // 2, "scores": {k: round(v, 3) for k, v in f.scores.items()},
                     "faces": None if f.faces is None else {k: round(v, 3) for k, v in f.faces.items()}}
                    for f in frames]
    for ev in out.events.values():
        ev["windows"] = clip_windows(ev["triggers"])
    return out


def _take(out: Run, msg: dict, received: float) -> None:
    if msg.get("kind") != "event_update":
        return
    e = msg["event"]
    ev = out.events.setdefault(e["event_id"], {"id": e["event_id"], "kind": e["reaction"]["type"],
                                               "open_received": received, "updates": []})
    ev["triggers"] = list(e["capture"]["triggers_ms"])
    ev["phase"] = e["phase"]
    ev["updates"].append({"phase": e["phase"], "received": received, "trigger": e["capture"]["triggers_ms"][-1]})
    if e["phase"] == "FINAL":
        ev["final_ms"] = e["capture"]["end_ms"]
    ev["intensity"] = e["intensity"]["combined"]
    # Footage before the PC's 35 s ring buffer is gone by the time OPEN arrives.
    ev["pre_lost_ms"] = max(0, int(ev["open_received"] - ev["triggers"][0] - (RING_MS - PRE_MS)))
