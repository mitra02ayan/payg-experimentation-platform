"""Numbers in the experiment and launch plans match the sizing report and the companion's trust checks."""
import json

import pytest

from analysis import sizing
from analysis.common import COMPANION, REPORTS, ROOT

EXP = (ROOT / "docs" / "experiment_plan.md").read_text()
LAUNCH = (ROOT / "docs" / "launch_plan.md").read_text()


@pytest.fixture(scope="module")
def res(wh):
    sizing.main()
    return json.loads((REPORTS / "sizing" / "sizing.json").read_text())


def test_power_table(res):
    s, w = res["ever_dark_stratum"], res["whole_market"]
    assert f"| {s['customers']:,} | {s['expected_effect']:+.3f} dark days | {s['mde']:.3f} | **{s['power']:.0%}** |".replace("-", "−") in EXP
    assert f"| {w['customers']:,} | {w['expected_effect']:+.3f} dark days | {w['mde']:.3f} | {w['power']:.0%} |".replace("-", "−") in EXP
    assert f"{s['share_of_customers']:.0%} of customers and {s['share_of_dark_days']:.0%} of dark days" in EXP
    assert s["power"] > 0.8 > w["power"]      # the reason the stratum is primary


def test_fee_guardrail(res):
    f = res["fee_guardrail"]
    assert f"about ±{f['ci_half_width_pts']:.3f} pts" in EXP
    assert f"+{f['expected_pts']:.2f} pts, there is a {f['prob_guardrail_cleared']:.0%} chance" in EXP


def test_gaming_signal(res):
    g = res["gaming_signal"]["by_gaming_level"]
    for doc in (EXP, LAUNCH):
        assert f"{g['0.0']['relative_change']:+.1%})" in doc
        assert f"{-g['0.3']['relative_change']:.1%}" in doc and f"{-g['0.5']['relative_change']:.1%}" in doc
    assert f"(z = {g['0.5']['z_in_a_50_50_test']:+.1f})".replace("-", "−") in EXP
    assert f"benefit would drop to {-g['0.3']['dark_days_effect']:.3f}" in LAUNCH
    assert f"benefit would drop to {-g['0.5']['dark_days_effect']:.3f}" in LAUNCH


def test_monitoring_numbers_match_trust_checks():
    t = json.loads((COMPANION / "reports" / "trust" / "trust.json").read_text())
    bounds = ", ".join(f"{b:.2f}" for b in t["sequential_exp02"]["obf_bounds"])
    assert bounds in EXP
    assert f"{t['peeking']['fpr_peeking_daily']:.1%}" in EXP
    assert f"{t['peeking']['fpr_obrien_fleming_weekly']:.1%}" in EXP
