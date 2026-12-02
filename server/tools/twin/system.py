"""Where each 0.5 s chunk spends its time: the PC's upload, the network, the server's queue and its models.

Measured numbers are marked ``measured`` with their source; the rest are assumptions to state and sweep. The model is
deliberately simple: one uplink, one server that handles one chunk at a time (sound and face workers in parallel),
a sender buffer and a server queue that drop work when they are full.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass

CHUNK_MS = 500
RING_MS = 35_000  # the PC keeps the last 35 s of camera recording (README)
PRE_MS = 15_000


@dataclass(frozen=True)
class SystemPreset:
    key: str
    title: str
    profile: str  # "v1" or "v2"
    network: bool
    uplink_kbps: float = 0.0
    rtt_ms: float = 0.0
    chunk_bytes: int = 0  # per 0.5 s chunk on the wire
    sender_buffer_bytes: int = 524_288  # the browser client's limit before it skips a chunk (tab.js)
    sound_ms: float = 0.0
    face_ms: float = 0.0
    queue_limit: int = 96  # jobs waiting per modality (score_queue.py LIMIT)
    note: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


# measured: 96,984 B per 12 s at WebP Q87 + Opus 24 kbps over 24 chunks (README, Traffic) -> 4,041 B per chunk.
V1_BYTES = 96_984 // 24
PRESETS = {
    "v1-home": SystemPreset(
        "v1-home", "V1 · AWS GPU · home Wi-Fi", "v1", True, uplink_kbps=10_000, rtt_ms=30, chunk_bytes=V1_BYTES,
        sound_ms=13.5, face_ms=46.2,
        note="measured: median server inference 13.5 ms sound, 46.2 ms face at Q87 (README, Verification). "
             "assumed: 10 Mbps uplink, 30 ms round trip to Seoul."),
    "v1-weak": SystemPreset(
        "v1-weak", "V1 · AWS GPU · weak uplink (48 kbps)", "v1", True, uplink_kbps=48, rtt_ms=120,
        chunk_bytes=V1_BYTES, sound_ms=13.5, face_ms=46.2,
        note="assumed: 48 kbps uplink, below the 64.7 kbps the stream needs (measured), 120 ms round trip."),
    "v2-laptop": SystemPreset(
        "v2-laptop", "V2 · on-device · laptop CPU", "v2", False, sound_ms=6.1, face_ms=25.0,
        note="measured: YAMNet 6.1 ms per window on 2 CPU threads (README). assumed: 25 ms for MediaPipe + head."),
    "v2-tv": SystemPreset(
        "v2-tv", "V2 · on-device · TV-class Arm CPU", "v2", False, sound_ms=6.1 * 4, face_ms=25.0 * 4,
        note="assumed: 4x slower than the laptop (four mobile-class Arm cores shared with webOS)."),
    "v1-on-tv": SystemPreset(
        "v1-on-tv", "What if V1's models ran on the TV CPU?", "v1", False, sound_ms=141 * 4, face_ms=71 * 4,
        note="measured: AST 141 ms, YuNet + ConvNeXt up to 71 ms on 2 laptop CPU threads (README). "
             "assumed: 4x slower on a TV-class CPU. This is why V2 exists."),
}


def schedule(preset: SystemPreset, chunks: int) -> list[dict]:
    """For each chunk captured at the end of [i*500, (i+1)*500): when it is sent, when the server has it, when its
    scores are ready and back on the PC, or why it was dropped. Times are on the PC capture clock (ms)."""
    out = []
    link_free = 0.0
    server_free = 0.0
    waiting: list[float] = []  # finish times of chunks queued or in service
    process = max(preset.sound_ms, preset.face_ms)
    for i in range(chunks):
        captured = (i + 1) * CHUNK_MS
        row = {"i": i, "captured": captured, "bytes": preset.chunk_bytes, "dropped": None}
        if preset.network:
            tx = preset.chunk_bytes * 8 / preset.uplink_kbps  # ms
            start = max(captured, link_free)
            backlog = (start - captured) / tx * preset.chunk_bytes if tx else 0
            if backlog + preset.chunk_bytes > preset.sender_buffer_bytes:
                row.update(dropped="sender buffer full", backlog_bytes=int(backlog))
                out.append(row)
                continue
            link_free = start + tx
            arrived = link_free + preset.rtt_ms / 2
            row.update(sent=start, backlog_bytes=int(backlog))
        else:
            arrived = captured
        waiting = [t for t in waiting if t > arrived]
        if len(waiting) >= preset.queue_limit:
            row.update(dropped="server queue full", arrived=arrived, queue=len(waiting))
            out.append(row)
            continue
        begin = max(arrived, server_free)
        server_free = begin + process
        waiting.append(server_free)
        back = server_free + (preset.rtt_ms / 2 if preset.network else 0)
        row.update(arrived=arrived, queue=len(waiting) - 1, started=begin, done=server_free, back=back,
                   busy=min(1.0, process / CHUNK_MS))
        out.append(row)
    return out
