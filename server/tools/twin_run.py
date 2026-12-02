#!/usr/bin/env python3
"""Run the living-room twin (server/tools/twin/) and write its results.

    python3 server/tools/twin_run.py stats [--sessions 50] [--minutes 10] [--out docs/twin/stats.json]
    python3 server/tools/twin_run.py trace [--seed 4] [--minutes 3] [--out docs/twin/index.html]

``stats`` replays many seeded sessions per system preset and reports moments found, false clips per hour, delay
and whether the clip shows the cause, each with a 95% interval, plus the face ablation (the same sessions without
the camera, exact McNemar on moments) and how the pre-roll length changes cause coverage.

``trace`` replays one short session for every preset and writes the twin viewer (docs/twin/viewer.html) with that
data inlined, so the page opens offline in any browser.

Everything here is synthetic: scores come from twin/signals.py, calibrated to the measured models. Say so wherever
the numbers are shown.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import numpy as np  # noqa: E402

from twin import stats as st  # noqa: E402
from twin.metrics import pre_roll_coverage, score  # noqa: E402
from twin.replay import PROFILES, run  # noqa: E402
from twin.scenario import TwinConfig, generate  # noqa: E402
from twin.system import PRESETS  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
ROLLS = [0, 2_000, 5_000, 10_000, 15_000, 20_000]


def _summary(results: list[dict], rng) -> dict:
    found = sum(r["found"] for r in results)
    total = sum(r["total"] for r in results)
    false = sum(r["false"] for r in results)
    hours = sum(r["hours"] for r in results)
    rows = [m for r in results for m in r["moments"] if m["found"]]
    shown = sum(m["cause_shown"] for m in rows)
    delays = [m["open_delay_ms"] for m in rows]
    detect = [m["detect_delay_ms"] for m in rows]
    kinds = {}
    for r in results:
        for m in r["moments"]:
            k = kinds.setdefault(m["kind"], [0, 0])
            k[0] += m["found"]
            k[1] += 1
    return {
        "moments": total, "found": found, "recall": found / total if total else None,
        "recall_ci_wilson": st.wilson(found, total),
        "recall_ci_session_bootstrap": st.bootstrap_ratio([(r["found"], r["total"]) for r in results], rng),
        "false_clips": false, "hours": round(hours, 2), "false_per_hour": false / hours,
        "false_per_hour_ci": st.poisson_rate(false, hours),
        "cause_shown": shown, "cause_shown_rate": shown / len(rows) if rows else None,
        "cause_shown_ci": st.wilson(shown, len(rows)),
        "detect_delay_ms_median": statistics.median(detect) if detect else None,
        "open_delay_ms_median": statistics.median(delays) if delays else None,
        "open_delay_ms_p95": float(np.percentile(delays, 95)) if delays else None,
        "dropped_chunks": sum(r["dropped_chunks"] for r in results), "chunks": sum(r["chunks"] for r in results),
        "by_kind": {k: {"found": f, "total": n, "recall": f / n, "ci": st.wilson(f, n)} for k, (f, n) in kinds.items()},
    }


def cmd_stats(args) -> int:
    config = TwinConfig(minutes=args.minutes)
    rng = np.random.default_rng(0)
    out = {"synthetic": True, "config": config.to_dict(), "sessions": args.sessions, "presets": {}}
    started = time.time()
    for key, preset in PRESETS.items():
        with_face, without = [], []
        coverage = {p: [0, 0] for p in ROLLS}
        for seed in range(args.sessions):
            scenario = generate(config, seed)
            r = run(scenario, preset)
            with_face.append(score(r))
            for p, (ok, n) in pre_roll_coverage(r, ROLLS).items():
                coverage[p][0] += ok
                coverage[p][1] += n
            if args.ablation:
                without.append(score(run(scenario, preset, faces_on=False)))
        entry = {"title": preset.title, "note": preset.note, "system": preset.to_dict(),
                 "with_face": _summary(with_face, rng),
                 "pre_roll": {p: {"covered": ok, "found": n, "rate": ok / n if n else None, "ci": st.wilson(ok, n)}
                              for p, (ok, n) in coverage.items()}}
        if without:
            entry["sound_only"] = _summary(without, rng)
            b = c = 0  # moments found only with the face / only without
            for a, z in zip(with_face, without):
                for ma, mz in zip(a["moments"], z["moments"]):
                    b += ma["found"] and not mz["found"]
                    c += mz["found"] and not ma["found"]
            entry["face_ablation"] = {"only_with_face": b, "only_sound_only": c, "mcnemar_p": st.mcnemar_exact(b, c)}
        out["presets"][key] = entry
        s = entry["with_face"]
        print(f"{key:10s} recall {s['recall']:.3f} {tuple(round(x, 3) for x in s['recall_ci_wilson'])}  "
              f"false/h {s['false_per_hour']:.1f}  cause shown {s['cause_shown_rate']:.3f}  "
              f"OPEN delay median {s['open_delay_ms_median']} ms  dropped {s['dropped_chunks']}/{s['chunks']}",
              flush=True)
    out["seconds"] = round(time.time() - started, 1)
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(out, indent=1, default=float))
    print(f"wrote {args.out} in {out['seconds']} s")
    return 0


def trace(key: str, seed: int, minutes: float) -> dict:
    config = TwinConfig(minutes=minutes, stimuli_per_minute=2.5, min_gap_ms=12_000)
    scenario = generate(config, seed)
    preset = PRESETS[key]
    r = run(scenario, preset, keep_trace=True)
    s = score(r)
    found = {m["stimulus_ms"]: m for m in s["moments"]}
    return {
        "key": key, "title": preset.title, "note": preset.note, "profile": preset.profile,
        "system": preset.to_dict(), "seed": seed, "duration_ms": scenario.duration_ms,
        "viewers": [{"i": v.index, "d": round(v.distance_m, 2)} for v in scenario.viewers],
        "stimuli": [{"t": x.t_ms, "kind": x.kind} for x in scenario.stimuli],
        "reactions": [{"v": x.viewer, "kind": x.kind, "stim": x.stimulus_ms, "on": x.onset_ms, "dur": x.duration_ms,
                       "int": round(x.intensity, 2), "vis": x.face_visible} for x in scenario.reactions],
        "distractors": [{"kind": d.kind, "on": d.onset_ms, "dur": d.duration_ms} for d in scenario.distractors],
        "chunks": [{k: (round(v) if isinstance(v, float) and k not in ("busy",) else v) for k, v in c.items()
                    if k not in ("viewers",)}
                   | {"faces": [[round(p["scores"]["laugh"], 2), round(p["scores"]["startled"], 2), p["visible"]]
                                for p in c["viewers"]]}
                   for c in r.chunks],
        "hops": r.hops,
        "events": [{"id": e["id"], "kind": e["kind"], "triggers": e["triggers"], "open_received": round(e["open_received"]),
                    "final_ms": e.get("final_ms"), "windows": e["windows"], "pre_lost_ms": e["pre_lost_ms"],
                    "updates": [{"phase": u["phase"], "received": round(u["received"])} for u in e["updates"]]}
                   for e in r.events.values()],
        "moments": [found[m.stimulus_ms] for m in scenario.moments()],
        "false_events": s["false_events"],
        "levels": {k: list(v) for k, v in PROFILES[preset.profile].levels.items()},
        "face_levels": dict(PROFILES[preset.profile].face_levels),
    }


def cmd_trace(args) -> int:
    data = {"synthetic": True, "presets": [trace(k, args.seed, args.minutes) for k in PRESETS]}
    footage = Path(args.footage)
    if footage.exists():
        data["presets"].append(json.loads(footage.read_text()))
        print(f"added the real recording from {footage}")
    stats_path = Path(args.stats)
    if stats_path.exists():
        data["stats"] = json.loads(stats_path.read_text())
    template = (ROOT / "docs/twin/viewer.html").read_text()
    page = template.replace("/*__TWIN_DATA__*/null", json.dumps(data, separators=(",", ":")))
    Path(args.out).write_text(page)
    print(f"wrote {args.out} ({len(page) // 1024} KB)")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("stats")
    s.add_argument("--sessions", type=int, default=50)
    s.add_argument("--minutes", type=float, default=10)
    s.add_argument("--no-ablation", dest="ablation", action="store_false")
    s.add_argument("--out", default=str(ROOT / "docs/twin/stats.json"))
    t = sub.add_parser("trace")
    t.add_argument("--seed", type=int, default=4)
    t.add_argument("--minutes", type=float, default=3)
    t.add_argument("--stats", default=str(ROOT / "docs/twin/stats.json"))
    t.add_argument("--out", default=str(ROOT / "docs/twin/index.html"))
    t.add_argument("--footage", default=str(ROOT / "docs/twin/footage.json"),
                   help="a real recording from twin_footage.py, added as one more system when the file exists")
    args = ap.parse_args(argv)
    return cmd_stats(args) if args.cmd == "stats" else cmd_trace(args)


if __name__ == "__main__":
    sys.exit(main())
