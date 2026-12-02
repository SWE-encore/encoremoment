"""Synthetic model scores, calibrated to what the real models were measured to do.

The twin does not render audio for these scores. Each reaction gets a latent peak score drawn so that, on its own,
it reaches the profile's sound-alone level with exactly the recall the real model showed on held-out clips
(README, "Sound: reactions found on evaluation clips"). Faces are drawn the same way from the face study: a reacting
face passes the face level as often as the real model found laughing faces, a neutral face as often as it opened
wrongly. Louder reactions get higher peaks (rank correlation ``rho``).

So the twin tests what the server does with scores like these (fusion, refires, clip windows, timing), not the models
themselves. ``room.py`` renders real audio for the real models.
"""

from __future__ import annotations

from dataclasses import dataclass
from statistics import NormalDist

import numpy as np

from .scenario import FACE_OF, REACTIONS, Scenario

N = NormalDist()

# Held-out recall of sound alone at the profile's level, per reaction (README tables, EM-11).
SOUND_RECALL = {
    "v1": {"laughter": 170 / 236, "scream": 84 / 113, "gasp": 32 / 43, "cheering": 74 / 85, "applause": 81 / 100},
    "v2": {"laughter": 135 / 236, "scream": 74 / 113, "gasp": 27 / 43, "cheering": 54 / 85, "applause": 69 / 100},
}
# Face study: laughing faces found (of 256) and neutral faces that passed the level (of 2,304).
FACE_FOUND = {"v1": 231 / 256, "v2": 139 / 256}
FACE_FALSE = {"v1": 426 / 2304, "v2": 239 / 2304}
# Everyday sounds opened 7.6 events of any reaction per hour at today's levels (EM-11). This share of distractors
# reaching a sound-alone level gives about that rate in twin runs with sound alone (two distractors a minute, seeds
# 0-19 of the default config).
DISTRACTOR_PASS = .052
CONFUSED_WITH = {"speech": "laughter", "cough": "gasp", "clatter": "applause"}


@dataclass(frozen=True)
class Calibration:
    profile: str  # "v1" or "v2"
    levels: dict[str, tuple[float, float]]  # reaction -> (sound alone, with a face), from profiles.py
    face_levels: dict[str, float]
    score_sd: float = .12
    face_sd: float = .12
    rho: float = .6  # rank correlation between a reaction's loudness and its peak score
    distractor_sd: float = .25
    floor: float = .02
    floor_sd: float = .015


class ScoreModel:
    """Per-hop sound scores and per-frame face scores for one scenario."""

    def __init__(self, scenario: Scenario, cal: Calibration):
        self.s, self.cal = scenario, cal
        rng = np.random.default_rng([scenario.seed, 7])
        lo, hi = scenario.config.intensity_range
        self.peaks = []
        for r in scenario.reactions:
            u = min(.99, max(.01, (r.intensity - lo) / (hi - lo)))
            z = cal.rho * N.inv_cdf(u) + (1 - cal.rho ** 2) ** .5 * rng.normal()
            strong = cal.levels[r.kind][0]
            cut = N.inv_cdf(1 - SOUND_RECALL[cal.profile][r.kind])
            self.peaks.append(float(np.clip(strong + cal.score_sd * (z - cut), 0, 1)))
        self.distractor_peaks = []
        for d in scenario.distractors:
            strong = cal.levels[CONFUSED_WITH[d.kind]][0]
            cut = N.inv_cdf(1 - DISTRACTOR_PASS)
            self.distractor_peaks.append(float(np.clip(strong + cal.distractor_sd * (rng.normal() - cut), 0, 1)))
        self._seed = scenario.seed

    def sound(self, t_ms: float, hop: int) -> dict[str, float]:
        rng = np.random.default_rng([self._seed, 11, hop])
        out = {k: float(max(0.0, self.cal.floor + self.cal.floor_sd * rng.normal())) for k in REACTIONS}
        for r, peak in zip(self.s.reactions, self.peaks):
            if r.onset_ms <= t_ms < r.end_ms:
                ramp = .75 if t_ms - r.onset_ms < 480 else 1.0  # the first hop holds only part of the reaction
                out[r.kind] = max(out[r.kind], float(np.clip(peak * ramp + .03 * rng.normal(), 0, 1)))
        for d, peak in zip(self.s.distractors, self.distractor_peaks):
            if d.onset_ms <= t_ms < d.end_ms:
                kind = CONFUSED_WITH[d.kind]
                out[kind] = max(out[kind], float(np.clip(peak + .03 * rng.normal(), 0, 1)))
        return out

    def faces(self, t_ms: float, frame: int, enabled: bool = True) -> tuple[dict[str, float] | None, list[dict]]:
        """The scores the server gets (the largest face, so the nearest viewer who faces the camera) and every
        viewer's face for the viewer."""
        rng = np.random.default_rng([self._seed, 13, frame])
        cal = self.cal
        mu1 = {f: cal.face_levels[f] - cal.face_sd * N.inv_cdf(1 - FACE_FOUND[cal.profile]) for f in cal.face_levels}
        mu0 = {f: cal.face_levels[f] - cal.face_sd * N.inv_cdf(1 - FACE_FALSE[cal.profile]) for f in cal.face_levels}
        per_viewer = []
        for v in self.s.viewers:
            now = [r for r in self.s.reactions if r.viewer == v.index and r.onset_ms <= t_ms < r.end_ms]
            visible = all(r.face_visible for r in now)
            scores = {}
            for f in cal.face_levels:
                reacting = any(FACE_OF[r.kind] == f for r in now)
                mu = mu1[f] if reacting else mu0[f]
                scores[f] = float(np.clip(mu + cal.face_sd * rng.normal(), 0, 1))
            per_viewer.append({"viewer": v.index, "visible": visible, "distance_m": v.distance_m, "scores": scores,
                               "reacting": [r.kind for r in now]})
        if not enabled:
            return None, per_viewer
        seen = [p for p in per_viewer if p["visible"]]
        if not seen:
            return None, per_viewer
        nearest = min(seen, key=lambda p: p["distance_m"])
        return nearest["scores"], per_viewer
