"""The twin's timeline: stimuli in the content, an audience, and who reacts to what.

Every number here is an assumption, not a measurement. They are kept in ``TwinConfig`` so a run states them, and so
they can be swept (sensitivity) or replaced by values estimated from real recordings (calibration).
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field

import numpy as np

REACTIONS = ("laughter", "scream", "gasp", "cheering", "applause")
# The face score that goes with each reaction (server/encore_server/profiles.py FACES).
FACE_OF = {"laughter": "laugh", "cheering": "laugh", "applause": "laugh", "scream": "startled", "gasp": "startled"}
DISTRACTORS = ("speech", "cough", "clatter")


@dataclass
class TwinConfig:
    minutes: float = 10.0
    viewers: int = 3
    stimuli_per_minute: float = 1.0
    min_gap_ms: int = 12_000  # between two stimuli
    stimulus_mix: dict[str, float] = field(default_factory=lambda: {
        "laughter": .6, "scream": .1, "gasp": .1, "cheering": .1, "applause": .1})
    p_react: float = .7  # chance that one viewer reacts to one stimulus
    # Delay from the stimulus to a viewer's reaction: log-normal, median and log-sd.
    lag_median_ms: float = 700.0
    lag_sigma: float = .5
    # Reaction length by type: log-normal median (ms); the log-sd is shared.
    duration_median_ms: dict[str, float] = field(default_factory=lambda: {
        "laughter": 2_500.0, "scream": 900.0, "gasp": 600.0, "cheering": 3_000.0, "applause": 4_000.0})
    duration_sigma: float = .4
    intensity_range: tuple[float, float] = (.2, 1.0)  # uniform
    p_face_visible: float = .8  # a reacting viewer faces the camera
    distance_range_m: tuple[float, float] = (1.5, 3.5)  # viewer to microphone and camera
    distractors_per_minute: float = 2.0  # talking, coughs, clatter: sounds that must not open a clip
    distractor_duration_ms: tuple[int, int] = (500, 3_000)

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass(frozen=True)
class Viewer:
    index: int
    distance_m: float


@dataclass(frozen=True)
class Stimulus:
    t_ms: int
    kind: str


@dataclass(frozen=True)
class Reaction:
    viewer: int
    kind: str
    stimulus_ms: int
    onset_ms: int
    duration_ms: int
    intensity: float
    face_visible: bool

    @property
    def end_ms(self) -> int:
        return self.onset_ms + self.duration_ms


@dataclass(frozen=True)
class Distractor:
    kind: str
    onset_ms: int
    duration_ms: int
    level: float

    @property
    def end_ms(self) -> int:
        return self.onset_ms + self.duration_ms


@dataclass(frozen=True)
class Moment:
    """What a clip should capture: one stimulus and every reaction to it."""

    stimulus_ms: int
    kind: str
    onset_ms: int  # the first reaction
    end_ms: int  # the last reaction's end
    viewers: int
    intensity: float  # the strongest reaction


@dataclass
class Scenario:
    seed: int
    duration_ms: int
    viewers: list[Viewer]
    stimuli: list[Stimulus]
    reactions: list[Reaction]
    distractors: list[Distractor]
    config: TwinConfig

    def moments(self) -> list[Moment]:
        out = []
        for s in self.stimuli:
            rs = [r for r in self.reactions if r.stimulus_ms == s.t_ms]
            if rs:
                out.append(Moment(s.t_ms, s.kind, min(r.onset_ms for r in rs), max(r.end_ms for r in rs),
                                  len(rs), max(r.intensity for r in rs)))
        return out

    def active(self, t_ms: float) -> list[Reaction]:
        return [r for r in self.reactions if r.onset_ms <= t_ms < r.end_ms]


def generate(config: TwinConfig, seed: int) -> Scenario:
    rng = np.random.default_rng(seed)
    duration = int(config.minutes * 60_000)
    viewers = [Viewer(i, float(rng.uniform(*config.distance_range_m))) for i in range(config.viewers)]

    kinds = list(config.stimulus_mix)
    weights = np.array([config.stimulus_mix[k] for k in kinds], dtype=float)
    weights /= weights.sum()
    mean_gap = 60_000 / config.stimuli_per_minute
    stimuli, t = [], 5_000 + int(rng.exponential(mean_gap / 2))
    while t < duration - 15_000:  # leave room for the reaction and the clip's tail
        stimuli.append(Stimulus(t, kinds[rng.choice(len(kinds), p=weights)]))
        t += max(config.min_gap_ms, int(rng.exponential(mean_gap)))

    reactions = []
    for s in stimuli:
        for v in viewers:
            if rng.random() >= config.p_react:
                continue
            lag = config.lag_median_ms * float(np.exp(rng.normal(0, config.lag_sigma)))
            length = config.duration_median_ms[s.kind] * float(np.exp(rng.normal(0, config.duration_sigma)))
            reactions.append(Reaction(v.index, s.kind, s.t_ms, s.t_ms + int(lag), max(200, int(length)),
                                      float(rng.uniform(*config.intensity_range)),
                                      bool(rng.random() < config.p_face_visible)))

    distractors = []
    n = rng.poisson(config.distractors_per_minute * config.minutes)
    for _ in range(n):
        onset = int(rng.uniform(0, duration - config.distractor_duration_ms[1]))
        distractors.append(Distractor(DISTRACTORS[rng.integers(len(DISTRACTORS))], onset,
                                      int(rng.uniform(*config.distractor_duration_ms)), float(rng.uniform(.2, .8))))
    return Scenario(seed, duration, viewers, stimuli, reactions, sorted(distractors, key=lambda d: d.onset_ms),
                    config)
