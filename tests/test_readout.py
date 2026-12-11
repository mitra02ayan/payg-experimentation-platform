"""Decision rules, unit-tested on hand-made inputs and end-to-end on the simulated experiments."""
import json
import sys

import pytest
from conftest import ROOT

sys.path.insert(0, str(ROOT / "experiments"))
from readout import REGISTRY, decide  # noqa: E402

EXP = {"primary": {"metric": "m", "direction": "increase"}, "guardrails": [{"metric": "g", "max_increase": 0.01}]}


def fake(primary_ci, guard_ci, srm=False):
    est = lambda lo, hi: {"ci_low": lo, "ci_high": hi}  # noqa: E731
    return {"srm": {"srm_detected": srm},
            "metrics": {"m": {"cuped": est(*primary_ci)}, "g": {"cuped": est(*guard_ci)}}}


@pytest.mark.parametrize("primary, guard, srm, expected", [
    ((0.01, 0.03), (-0.002, 0.004), False, "SHIP"),
    ((0.01, 0.03), (0.012, 0.02), False, "ITERATE"),       # guardrail clearly breached
    ((0.01, 0.03), (0.002, 0.015), False, "HOLD"),         # guardrail risk not ruled out
    ((-0.01, 0.03), (-0.002, 0.004), False, "DON'T SHIP"),
    ((0.01, 0.03), (-0.002, 0.004), True, "INVALID"),      # SRM overrides a great result
])
def test_decision_rules(primary, guard, srm, expected):
    assert decide(fake(primary, guard, srm), EXP)["decision"] == expected


def test_decreasing_primary_metric():
    exp = {**EXP, "primary": {"metric": "m", "direction": "decrease"}}
    assert decide(fake((-0.3, -0.1), (-0.002, 0.004)), exp)["decision"] == "SHIP"


@pytest.mark.parametrize("exp_id, expected", [("EXP-01", "SHIP"), ("EXP-02", "ITERATE"), ("EXP-03", "INVALID")])
def test_simulated_experiments_get_the_right_call(exp_id, expected):
    path = ROOT / "reports" / "analysis" / f"{exp_id}.json"
    if not path.exists():
        pytest.skip("run `make analyze` first")
    assert decide(json.loads(path.read_text()), REGISTRY[exp_id])["decision"] == expected
