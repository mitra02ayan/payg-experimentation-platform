"""Checks that the simulated data behaves like the design says, before any analysis touches it."""
import json

from conftest import ROOT
from scipy.stats import chisquare

TRUTH = ROOT / "data" / "truth" / "true_effects.json"


def srm_pvalue(con, exp_id):
    counts = [r[0] for r in con.execute(
        "select count(*) from experiment_assignments where experiment_id = ? group by variant order by variant",
        [exp_id]).fetchall()]
    return chisquare(counts).pvalue


def test_randomisation_is_healthy_for_exp01_and_exp02(con):
    assert srm_pvalue(con, "EXP-01") > 0.01
    assert srm_pvalue(con, "EXP-02") > 0.01


def test_exp03_has_the_planted_sample_ratio_mismatch(con):
    assert srm_pvalue(con, "EXP-03") < 0.001


def test_each_user_assigned_once_per_experiment(con):
    dupes = con.execute(
        "select count(*) from (select experiment_id, user_id from experiment_assignments group by 1, 2 having count(*) > 1)"
    ).fetchone()[0]
    assert dupes == 0


def test_topups_are_consistent(con):
    bad = con.execute("""
        select count(*) from topups t join users u using (user_id)
        where t.topup_ts::date < u.signup_date            -- no payment before signup
           or t.credit_end_after < t.topup_ts::date       -- a top-up always buys light from today
           or t.amount <= 0 or t.days_bought < 1
    """).fetchone()[0]
    assert bad == 0


def test_true_effects_point_the_way_the_design_says():
    e = json.loads(TRUTH.read_text())["experiments"]
    assert e["EXP-01"]["true_effect"]["on_time_topup_rate"] > 0.015
    assert abs(e["EXP-01"]["true_effect"]["sms_opt_out_rate"]) < 0.002
    assert e["EXP-02"]["true_effect"]["dark_days_per_user"] < -0.1
    assert e["EXP-02"]["true_effect"]["fees_per_revenue"] > 0.003
    assert e["EXP-03"]["true_effect"]["upgrade_rate"] > 0.01


def test_upgrade_banner_effect_fades_after_week_one(con):
    rows = dict(con.execute("""
        select case when u.upgrade_ts::date < date '2025-05-19' then 'week1' else 'later' end, count(*)
        from upgrades u join experiment_assignments a
          on a.user_id = u.user_id and a.experiment_id = 'EXP-03' and a.variant = 'treatment'
        where u.upgrade_ts::date between date '2025-05-12' and date '2025-06-08'
        group by 1
    """).fetchall())
    assert rows["week1"] / 7 > 2 * rows["later"] / 21  # daily upgrade rate in week 1 is well above later weeks
