"""The pipeline's own error rates, measured on the simulated data rather than assumed."""
import sys

import numpy as np
import pytest
from conftest import ROOT

sys.path.insert(0, str(ROOT / "experiments"))
import trust  # noqa: E402


@pytest.fixture(scope="module")
def control(wh):
    return trust.control_users(wh, "EXP-02")


def test_aa_false_positive_rate_is_about_five_percent(control):
    for x in (None, control["x"]):
        fpr = trust.aa_tests(control["y"], x, n_sims=1000)["false_positive_rate"]
        assert 0.03 <= fpr <= 0.07


def test_peeking_inflates_errors_and_sequential_designs_do_not(wh):
    cum = trust.daily_cumulative(wh, "EXP-02", control_only=True)[0]
    r = trust.peeking_experiment(cum, tau=0.2, n_sims=1000)
    assert r["fpr_peeking_daily"] > 0.10
    assert r["fpr_msprt_daily"] <= 0.05
    assert r["fpr_obrien_fleming_weekly"] <= 0.065


def test_exp02_can_stop_early_with_obrien_fleming(wh):
    cum, is_t, _ = trust.daily_cumulative(wh, "EXP-02", control_only=False)
    seq = trust.sequential_monitor(cum, is_t, tau=0.2)
    assert seq["obf_stop_day"] is not None and seq["obf_stop_day"] < 28


def test_power_formulas_round_trip_and_match_simulation(control):
    sd = 6.0
    assert trust.sample_size(sd, trust.mde(sd, 10_000)) == pytest.approx(10_000, rel=0.01)
    sd = float(np.std(control["y"], ddof=1))
    n = len(control["y"]) / 2
    analytic = trust.power_at(sd, n, 0.3)
    empirical = trust.empirical_power(control["y"], None, 0.3, n_sims=300)
    assert abs(analytic - empirical) < 0.08
