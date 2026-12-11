"""End-to-end: the analysis of the simulated experiments, graded against the hidden truth."""
import json
import sys

import pytest
import yaml
from conftest import ROOT

sys.path.insert(0, str(ROOT / "experiments"))
from analyze import analyse  # noqa: E402

REGISTRY = {e["id"]: e for e in yaml.safe_load((ROOT / "config" / "experiments.yml").read_text())["experiments"]}
TRUTH_PATH = ROOT / "data" / "truth" / "true_effects.json"


@pytest.fixture(scope="module")
def results(wh):
    return {k: analyse(wh, e) for k, e in REGISTRY.items()}


@pytest.fixture(scope="module")
def truth():
    return json.loads(TRUTH_PATH.read_text())["experiments"]


@pytest.mark.parametrize("exp_id", ["EXP-01", "EXP-02"])
def test_valid_experiments_cover_the_true_effect(results, truth, exp_id):
    r = results[exp_id]
    assert not r["srm"]["srm_detected"]
    for name, m in r["metrics"].items():
        t = truth[exp_id]["true_effect"][name]
        assert m["cuped"]["ci_low"] <= t <= m["cuped"]["ci_high"], name


def test_srm_detected_and_traced_to_the_old_app(results):
    r = results["EXP-03"]
    assert r["srm"]["srm_detected"]
    assert r["srm_by_app_version"]["v1"]["srm_detected"]
    assert not r["srm_by_app_version"]["v2"]["srm_detected"]


def test_cuped_narrows_the_primary_metric_interval(results):
    m = results["EXP-01"]["metrics"]["on_time_topup_rate"]
    assert m["cuped"]["se"] < 0.85 * m["raw"]["se"]


def test_micro_topups_breach_the_fee_guardrail(results):
    fees = results["EXP-02"]["metrics"]["fees_per_revenue"]["cuped"]
    limit = REGISTRY["EXP-02"]["guardrails"][0]["max_increase"]
    assert fees["ci_low"] > limit
