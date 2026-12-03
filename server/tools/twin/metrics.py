"""Score a replayed twin session against its ground truth.

A moment (one stimulus and every reaction to it) is found when an event's first trigger falls between 0.5 s before
the first reaction and 2 s after the last one ends. Later events in the same span are duplicates; events outside every
span are false clips. A found moment's clip shows its cause when the clip's start is at or before the stimulus and its
footage still existed when OPEN reached the PC (the 35 s ring buffer).
"""

from __future__ import annotations

from .replay import Run, clip_windows
from .scenario import Moment

EARLY_MS, LATE_MS = 500, 2_000


def score(run: Run, pre_ms: int = 15_000) -> dict:
    moments = run.scenario.moments()
    events = sorted(run.events.values(), key=lambda e: e["triggers"][0])
    found: dict[int, dict] = {}
    false, duplicate = [], []
    for ev in events:
        t = ev["triggers"][0]
        m = next((m for m in moments if m.onset_ms - EARLY_MS <= t <= m.end_ms + LATE_MS), None)
        if m is None:
            false.append(ev)
        elif m.stimulus_ms in found:
            duplicate.append(ev)
        else:
            found[m.stimulus_ms] = ev
    rows = []
    for m in moments:
        ev = found.get(m.stimulus_ms)
        row = {"stimulus_ms": m.stimulus_ms, "kind": m.kind, "onset_ms": m.onset_ms, "end_ms": m.end_ms,
               "viewers": m.viewers, "intensity": round(m.intensity, 3), "found": ev is not None}
        if ev is not None:
            start = clip_windows(ev["triggers"], pre_ms)[0][0]
            lost = ev["pre_lost_ms"] > 0
            row.update(event=ev["id"], kind_ok=ev["kind"] == m.kind, trigger_ms=ev["triggers"][0],
                       detect_delay_ms=ev["triggers"][0] - m.onset_ms,
                       open_delay_ms=round(ev["open_received"] - ev["triggers"][0]),
                       cause_shown=start <= m.stimulus_ms and not lost, footage_lost=lost)
        rows.append(row)
    hours = run.scenario.duration_ms / 3_600_000
    dropped = sum(1 for c in run.chunks if c["dropped"])
    return {"moments": rows, "found": len(found), "total": len(moments), "false": len(false),
            "false_events": [{"id": e["id"], "kind": e["kind"], "trigger_ms": e["triggers"][0]} for e in false],
            "duplicates": len(duplicate), "hours": hours, "dropped_chunks": dropped, "chunks": len(run.chunks)}


def pre_roll_coverage(run: Run, rolls_ms: list[int]) -> dict[int, tuple[int, int]]:
    """For each pre-roll: found moments whose clip would start at or before the stimulus, of all found moments."""
    base = score(run)
    out = {}
    for p in rolls_ms:
        ok = n = 0
        for row in base["moments"]:
            if row["found"]:
                n += 1
                ok += row["trigger_ms"] - p <= row["stimulus_ms"]
        out[p] = (ok, n)
    return out
