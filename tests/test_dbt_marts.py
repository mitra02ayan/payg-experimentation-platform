"""The dbt layer must reproduce, from raw logs alone, exactly what the simulator knows happened."""
import csv
import json

import pytest
import yaml
from conftest import ROOT

TRUTH = json.loads((ROOT / "data" / "truth" / "true_effects.json").read_text())["experiments"] \
    if (ROOT / "data" / "truth" / "true_effects.json").exists() else {}

ARM_METRICS = """
    select variant,
           sum(on_time_topups) / sum(topups) as on_time_topup_rate,
           avg(dark_days)                     as dark_days_per_user,
           avg(topups)                        as topups_per_user,
           avg(revenue)                       as revenue_per_user,
           sum(fees) / sum(revenue)           as fees_per_revenue,
           avg(upgraded)                      as upgrade_rate,
           avg(opted_out)                     as sms_opt_out_rate
    from marts.exp_user_metrics where experiment_id = ? group by variant
"""


def arms(wh, exp_id):
    cur = wh.cursor()
    cur.execute(ARM_METRICS, [exp_id])
    cols = [d[0] for d in cur.description]
    return {r[0]: dict(zip(cols[1:], r[1:], strict=True)) for r in cur.fetchall()}


@pytest.mark.parametrize("exp_id", ["EXP-01", "EXP-02"])
def test_experiment_metrics_reconcile_with_simulator(wh, exp_id):
    got = arms(wh, exp_id)
    for variant in ("control", "treatment"):
        expected = TRUTH[exp_id]["observed_arms"][variant]
        for metric, value in expected.items():
            assert got[variant][metric] == pytest.approx(value, abs=1e-6), (variant, metric)


def test_exp03_control_reconciles_but_treatment_is_missing_customers(wh):
    got = arms(wh, "EXP-03")
    for metric, value in TRUTH["EXP-03"]["observed_arms"]["control"].items():
        assert got["control"][metric] == pytest.approx(value, abs=1e-6), metric
    treated_logged = wh.sql(
        "select count(*) from marts.exp_user_metrics where experiment_id='EXP-03' and variant='treatment'"
    ).fetchall()[0][0]
    assert treated_logged < 0.95 * TRUTH["EXP-03"]["population"] / 2


def test_audit_finds_exposed_customers_without_an_assignment_record(wh):
    rows = wh.sql("""
        select app_version, exposed_users from marts.exp_assignment_audit
        where experiment_id = 'EXP-03' and variant = 'not logged'
    """).fetchall()
    assert dict(rows).get("v1", 0) > 100   # old-app customers saw the banner but were never logged
    assert "v2" not in dict(rows)          # the new app logs correctly


def test_app_retention_decays_like_a_real_product(wh):
    curve = dict(wh.sql("""
        select week_n, sum(retained_users) / sum(cohort_size)
        from marts.mart_retention_cohorts group by 1
    """).fetchall())
    assert curve[0] > 0.95 and curve[4] < curve[1] and curve[12] < curve[4]


def test_dbt_seed_matches_experiment_registry():
    registry = yaml.safe_load((ROOT / "config" / "experiments.yml").read_text())["experiments"]
    with (ROOT / "dbt" / "seeds" / "experiments.csv").open() as f:
        seed = {r["experiment_id"]: r for r in csv.DictReader(f)}
    for e in registry:
        assert seed[e["id"]]["start_date"] == str(e["start"])
        assert seed[e["id"]]["end_date"] == str(e["end"])
