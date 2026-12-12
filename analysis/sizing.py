"""
Experiment sizing and monitoring thresholds for the rescue top-up test.

1. Power for dark days per customer, using the companion project's planner (CUPED, same formulas as its dashboard),
   for the whole market and for the pre-registered 'ever dark' stratum (customers with 1+ dark day in the 28 days
   before launch), where the simulated effect is concentrated.
2. Precision of the fee guardrail.
3. An observable gaming signal. The rescue top-up should leave top-ups made while the light is on unchanged;
   customers who wait for the light to go off on purpose make fewer of them. So lit top-ups per customer,
   treatment vs control, is the signal, simulated at each level of gaming to set the launch plan's kill threshold.

Writes reports/sizing/sizing.json.
"""
from __future__ import annotations

import json
import sys

import numpy as np
from scipy import stats

from analysis.common import COMPANION, REPORTS
from analysis.options import OPTIONS, Replayer, sim

sys.path.insert(0, str(COMPANION / "app"))
import data as planner  # noqa: E402  (the companion dashboard's tested planning maths)

OUT = REPORTS / "sizing"
ALPHA, POWER = 0.05, 0.8
GAMING_LEVELS = [0.0, 0.1, 0.2, 0.3, 0.5]


def stratum_baseline(con, ever_dark: bool | None) -> dict:
    """Per-customer SD of dark days and its correlation with pre-period dark days, in the EXP-02 control group."""
    where = "" if ever_dark is None else ("and pre_dark_days > 0" if ever_dark else "and pre_dark_days = 0")
    d = con.sql(f"""select dark_days::double y, pre_dark_days::double x from marts.exp_user_metrics
                    where experiment_id = 'EXP-02' and variant = 'control' {where}""").df()
    n = con.sql(f"select count(*) from marts.exp_user_metrics where experiment_id = 'EXP-02' {where}").fetchall()[0][0]
    return {"sd": float(d.y.std(ddof=1)), "rho": float(np.corrcoef(d.y, d.x)[0, 1]), "customers": int(n)}


def power_block(base: dict, effect: float) -> dict:
    sd = planner.effective_sd(base["sd"], base["rho"], cuped=True)
    return {**base, "expected_effect": effect, "sd_cuped": float(sd),
            "customers_needed": planner.required_total(sd, abs(effect), 0.5, ALPHA, POWER),
            "mde": planner.detectable_effect(sd, base["customers"], 0.5, ALPHA, POWER),
            "power": planner.power_for(sd, base["customers"], abs(effect), 0.5, ALPHA)}


def run() -> dict:
    opts = json.loads((REPORTS / "options" / "options.json").read_text())
    disc = json.loads((REPORTS / "discovery" / "discovery.json").read_text())
    d = opts["options"]["D"]
    n = {s["segment"]: s["customers"] for s in disc["segments"]}
    dark_segs = ["Dark 1-7 days", "Dark 8-27 days", "Dark all month"]
    eff_stratum = sum(d["by_segment"][k]["dark_days"] * n[k] for k in dark_segs) / sum(n[k] for k in dark_segs)

    con = planner.connect()
    whole = power_block(stratum_baseline(con, None), d["effect"]["dark_days"])
    stratum = power_block(stratum_baseline(con, True), eff_stratum)
    stratum["share_of_customers"] = stratum["customers"] / whole["customers"]
    stratum["share_of_dark_days"] = sum(s["share_of_dark_days"] for s in disc["segments"] if s["segment"] in dark_segs)

    fee = planner.metric_baseline(con, "fees_per_revenue")
    fee_sd = planner.effective_sd(fee["sd"], fee["rho"], cuped=True)
    fee_se_pts = float(fee_sd * np.sqrt(4 / fee["eligible"]) * 100)
    expected_fee = d["effect"]["fee_pts"]
    guard = opts["guardrail_fee_pts"]
    fee_block = {"se_pts": fee_se_pts, "ci_half_width_pts": 1.96 * fee_se_pts, "expected_pts": expected_fee,
                 "expected_upper_bound_pts": expected_fee + 1.96 * fee_se_pts,
                 "prob_guardrail_cleared": float(stats.norm.cdf((guard - expected_fee - 1.96 * fee_se_pts) / fee_se_pts))}

    # gaming signal: top-ups made while the light is on, per customer, over the 28 days
    r = Replayer()

    def lit_topups(w) -> np.ndarray:
        tp = sim.topups_frame(w)
        tp = tp[(tp.day >= r.start) & (tp.day <= r.end) & tp.u.isin(r.idx) & (tp.before >= tp.day)]
        return np.bincount(tp.u, minlength=len(r.users))[r.idx]

    base = lit_topups(r.status_quo)
    half = len(base) / 2                      # each arm of a 50/50 test
    gaming = {}
    for g in GAMING_LEVELS:
        w = r.world({**OPTIONS["D"]["policy"], "wait_for_dark": g})
        t = lit_topups(w)
        diff = float(t.mean() - base.mean())
        se = float(np.sqrt(t.var(ddof=1) / half + base.var(ddof=1) / half))
        gaming[str(g)] = {"relative_change": diff / float(base.mean()), "z_in_a_50_50_test": diff / se,
                          "dark_days_effect": r.metrics(w)["dark_days_per_customer"] - r.metrics(r.status_quo)["dark_days_per_customer"]}
    return {"alpha": ALPHA, "power_target": POWER, "whole_market": whole, "ever_dark_stratum": stratum,
            "fee_guardrail": fee_block,
            "gaming_signal": {"metric": "lit top-ups per customer", "control_mean": float(base.mean()),
                              "by_gaming_level": gaming}}


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    res = run()
    (OUT / "sizing.json").write_text(json.dumps(res, indent=2))
    for k in ["whole_market", "ever_dark_stratum"]:
        b = res[k]
        print(f"{k:18} customers {b['customers']:>6,}  expected {b['expected_effect']:+.3f}  MDE {b['mde']:.3f}  "
              f"power {b['power']:.0%}  needed {b['customers_needed']:,}")
    f = res["fee_guardrail"]
    print(f"fee guardrail: expected +{f['expected_pts']:.2f} pts, 95% CI half-width {f['ci_half_width_pts']:.3f} pts, "
          f"chance the upper bound clears +0.30: {f['prob_guardrail_cleared']:.0%}")
    g = res["gaming_signal"]
    print(f"lit top-ups per customer vs control (control {g['control_mean']:.2f}): " + ", ".join(
        f"gaming {float(k):.0%}: {v['relative_change']:+.1%} (z {v['z_in_a_50_50_test']:+.1f})" for k, v in g["by_gaming_level"].items()))
    print("wrote reports/sizing/sizing.json")


if __name__ == "__main__":
    main()
