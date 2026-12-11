import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))
sys.path.insert(0, str(ROOT / "experiments"))


@pytest.fixture(scope="module")
def D(wh):  # noqa: N802 - the warehouse fixture skips these tests when data is missing
    import data
    return data


def test_planner_matches_trust_report(D, wh):
    """The planner and trust.py must agree on how many customers EXP-02 needed."""
    import json
    power = {p["experiment_id"]: p for p in json.loads((ROOT / "reports/trust/trust.json").read_text())["power"]}
    base = D.metric_baseline(wh, "dark_days_per_user")
    p = D.plan(base, 0.2, 0.5, 0.05, 0.8, base["eligible"])
    assert abs(p["raw"]["needed"] / 2 - power["EXP-02"]["n_per_arm_needed_raw"]) <= 1
    assert abs(p["cuped"]["needed"] / 2 - power["EXP-02"]["n_per_arm_needed_cuped"]) <= 1
    assert p["cuped"]["needed"] < p["raw"]["needed"]


def test_planner_formulas_are_consistent(D):
    sd, share = 5.0, 0.3
    n = D.required_total(sd, 0.4, share)
    assert D.power_for(sd, n, 0.4, share) == pytest.approx(0.8, abs=0.005)
    assert D.detectable_effect(sd, n, share) == pytest.approx(0.4, rel=0.01)
    # an uneven split needs more customers than 50/50
    assert n > D.required_total(sd, 0.4, 0.5)


def test_ratio_baseline_is_linearised(D, wh):
    base = D.metric_baseline(wh, "on_time_topup_rate")
    assert 0.6 < base["mean"] < 0.9 and 0 < base["rho"] < 1 and base["source"] == "EXP-01"


def test_effects_table_flags_business_impact(D):
    t = D.effects_table(D.analysis("EXP-02")).set_index("metric")
    assert t.loc["dark_days_per_user", "impact"] == "good"
    assert t.loc["fees_per_revenue", "impact"] == "bad"
    assert t.loc["revenue_per_user", "impact"] == "not significant"


def test_dashboard_renders_every_view(wh):
    from streamlit.testing.v1 import AppTest
    at = AppTest.from_file(str(ROOT / "app" / "streamlit_app.py"), default_timeout=120).run()
    assert not at.exception
    assert len(at.tabs) == 4
    for exp_id in ["EXP-01", "EXP-02", "EXP-03"]:
        at.selectbox[0].set_value(exp_id).run()
        assert not at.exception
    assert "INVALID" in " ".join(e.value for e in at.error)
    for metric in ["on_time_topup_rate", "revenue_per_user", "upgrade_rate", "topups_per_user"]:
        at.selectbox[1].set_value(metric).run()
        assert not at.exception
