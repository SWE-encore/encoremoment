"""The living-room twin (server/tools/twin/): statistics, scenarios, the system model and replay through ServerSession."""

import importlib.util
import math
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

from twin import stats  # noqa: E402
from twin.metrics import score  # noqa: E402
from twin.replay import CHUNK_SAMPLES, MARK, ScriptedSound, _pcm, calibration, clip_windows, run  # noqa: E402
from twin.scenario import Reaction, Scenario, Stimulus, TwinConfig, Viewer, generate  # noqa: E402
from twin.signals import ScoreModel  # noqa: E402
from twin.system import PRESETS, schedule  # noqa: E402

_CONTRACT = Path(__file__).resolve().parents[2] / "contracts" / "reference" / "encore_contract.py"


def contract():
    spec = importlib.util.spec_from_file_location("encore_contract_twin", _CONTRACT)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_wilson_matches_the_readme_interval():
    lo, hi = stats.wilson(441, 577)
    assert (round(lo, 3), round(hi, 3)) == (0.728, 0.797)


def test_exact_poisson_interval():
    lo, hi = stats.poisson_rate(0, 1)
    assert lo == 0 and hi == pytest.approx(3.689, abs=1e-3)
    lo, hi = stats.poisson_rate(10, 2)
    assert lo == pytest.approx(4.795 / 2, abs=1e-3) and hi == pytest.approx(18.390 / 2, abs=1e-3)


def test_mcnemar_and_spearman():
    assert stats.mcnemar_exact(0, 0) == 1.0
    assert stats.mcnemar_exact(10, 0) == pytest.approx(2 / 1024)
    assert stats.spearman([1, 2, 3, 4], [10, 20, 30, 40]) == pytest.approx(1.0)
    assert math.isnan(stats.spearman([1, 2], [3, 4]))


def test_scenarios_are_reproducible():
    a, b = generate(TwinConfig(minutes=3), 5), generate(TwinConfig(minutes=3), 5)
    assert a.reactions == b.reactions and a.distractors == b.distractors
    assert generate(TwinConfig(minutes=3), 6).reactions != a.reactions


def test_clip_rule_is_the_contracts():
    triggers = [10_000, 12_000, 14_000, 40_000]
    ours = clip_windows(triggers)
    theirs = [(w.start_ms, w.end_ms) for w in contract().clip_windows(triggers)]
    assert ours == theirs


def test_scores_survive_any_window_alignment():
    scenario = generate(TwinConfig(minutes=1), 1)
    model = ScoreModel(scenario, calibration("v2"))
    pcm = _pcm(model, 3) + _pcm(model, 4)
    for offset in (0, 1, 7, 333, 4000, CHUNK_SAMPLES - 7):
        window = pcm[2 * offset:2 * (offset + 15_600)]
        scores = ScriptedSound()(window)
        assert set(scores) == {"laughter", "scream", "gasp", "cheering", "applause"}
        assert all(0 <= v <= 1.03 for v in scores.values())


def one_laugh(peak_kind="laughter"):
    config = TwinConfig(minutes=1, distractors_per_minute=0)
    viewers = [Viewer(0, 2.0)]
    reactions = [Reaction(0, peak_kind, 20_000, 20_600, 3_000, 1.0, True)]
    return Scenario(1, 60_000, viewers, [Stimulus(20_000, peak_kind)], reactions, [], config)


def test_a_loud_laugh_opens_a_clip_that_shows_its_cause(monkeypatch):
    scenario = one_laugh()
    monkeypatch.setattr(ScoreModel, "__init__", _loud)
    result = score(run(scenario, PRESETS["v2-laptop"]))
    assert result["found"] == 1 and result["false"] == 0
    moment = result["moments"][0]
    assert moment["kind_ok"] and moment["cause_shown"]
    assert 0 <= moment["detect_delay_ms"] < 1_500


def _loud(self, scenario, cal):
    self.s, self.cal, self._seed = scenario, cal, scenario.seed
    self.peaks = [0.99 for _ in scenario.reactions]
    self.distractor_peaks = []


def test_a_slow_uplink_backs_up_and_drops():
    rows = schedule(PRESETS["v1-weak"], 600)
    assert any(r["dropped"] == "sender buffer full" for r in rows)
    sent = [r for r in rows if not r["dropped"]]
    assert sent[-1]["back"] - sent[-1]["captured"] > 30_000


def test_v1_models_on_a_tv_cpu_cannot_keep_up():
    rows = schedule(PRESETS["v1-on-tv"], 600)
    kept = [r for r in rows if not r["dropped"]]
    assert kept[-1]["back"] - kept[-1]["captured"] > 20_000
    fast = schedule(PRESETS["v2-tv"], 600)
    assert max(r["back"] - r["captured"] for r in fast) < 200


def test_the_same_scenario_runs_on_every_preset():
    scenario = generate(TwinConfig(minutes=2), 3)
    for preset in PRESETS.values():
        result = score(run(scenario, preset))
        assert result["total"] == len(scenario.moments())
        assert result["found"] + result["false"] + result["duplicates"] == len(run(scenario, preset).events)
