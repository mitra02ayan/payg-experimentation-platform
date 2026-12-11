"""
Analyse every experiment in config/experiments.yml from the dbt mart marts.exp_user_metrics.

For each experiment:
  1. Check randomisation health (SRM). A failed check marks the experiment untrustworthy.
  2. Estimate every metric in the registry (primary, secondary, guardrails): raw and CUPED.
  3. Correct secondary metrics for multiple testing (Holm).
Writes reports/analysis/<experiment>.json. Never reads data/truth/: grading is a separate step.

Usage
  python experiments/analyze.py
"""
from __future__ import annotations

import json
from pathlib import Path

import duckdb
import numpy as np
import yaml
from stats import holm, mean_metric, ratio_metric, srm_test

ROOT = Path(__file__).resolve().parents[1]
WAREHOUSE = ROOT / "data" / "warehouse.duckdb"
OUT = ROOT / "reports" / "analysis"
REGISTRY = yaml.safe_load((ROOT / "config" / "experiments.yml").read_text())["experiments"]

# How each metric is computed from exp_user_metrics columns, and which pre-period columns CUPED uses.
METRICS = {
    "on_time_topup_rate": {"kind": "ratio", "num": "on_time_topups", "den": "topups",
                           "pre": ("pre_on_time_topups", "pre_topups"), "label": "On-time top-up rate"},
    "dark_days_per_user": {"kind": "mean", "col": "dark_days", "pre": "pre_dark_days", "label": "Dark days per user"},
    "topups_per_user": {"kind": "mean", "col": "topups", "pre": "pre_topups", "label": "Top-ups per user"},
    "revenue_per_user": {"kind": "mean", "col": "revenue", "pre": "pre_revenue", "label": "Revenue per user"},
    "fees_per_revenue": {"kind": "ratio", "num": "fees", "den": "revenue", "pre": ("pre_fees", "pre_revenue"),
                         "label": "Fees per revenue"},
    "upgrade_rate": {"kind": "mean", "col": "upgraded", "pre": "pre_sessions", "label": "Upgrade rate"},
    "sms_opt_out_rate": {"kind": "mean", "col": "opted_out", "pre": None, "label": "SMS opt-out rate"},
}


def load(con, exp_id: str) -> dict[str, np.ndarray]:
    cur = con.cursor()
    cur.execute("select * from marts.exp_user_metrics where experiment_id = ? order by user_id", [exp_id])
    cols = [d[0] for d in cur.description]
    rows = cur.fetchall()
    return {c: np.array([r[i] for r in rows]) for i, c in enumerate(cols)}


def estimate(name: str, d: dict, is_t: np.ndarray, cuped: bool):
    m = METRICS[name]
    if m["kind"] == "ratio":
        pre = m["pre"] if cuped else (None, None)
        return ratio_metric(name, d[m["num"]], d[m["den"]], is_t,
                            d[pre[0]] if pre[0] else None, d[pre[1]] if pre[1] else None)
    x = d[m["pre"]] if (cuped and m["pre"]) else None
    return mean_metric(name, d[m["col"]], is_t, x)


def analyse(con, exp: dict) -> dict:
    d = load(con, exp["id"])
    is_t = d["variant"] == "treatment"
    share = exp["split"]["treatment"]
    srm = srm_test(int((~is_t).sum()), int(is_t.sum()), share)

    metric_names = [exp["primary"]["metric"], *exp["secondary"], *[g["metric"] for g in exp["guardrails"]]]
    results = {}
    for name in metric_names:
        raw = estimate(name, d, is_t, cuped=False)
        adj = estimate(name, d, is_t, cuped=True) if METRICS[name]["pre"] else raw
        results[name] = {"role": ("primary" if name == exp["primary"]["metric"]
                                  else "guardrail" if name in [g["metric"] for g in exp["guardrails"]]
                                  else "secondary"),
                         "label": METRICS[name]["label"], "raw": raw.as_dict(), "cuped": adj.as_dict()}

    secondary = {n: results[n]["cuped"]["p_value"] for n in exp["secondary"]}
    for n, h in holm(secondary).items():
        results[n]["holm"] = h

    # where did the SRM come from? split by app version
    by_version = {}
    for v in np.unique(d["app_version"]):
        m = d["app_version"] == v
        by_version[str(v)] = srm_test(int((~is_t & m).sum()), int((is_t & m).sum()), share)

    return {"experiment_id": exp["id"], "name": exp["name"], "start": str(exp["start"]), "end": str(exp["end"]),
            "srm": srm, "srm_by_app_version": by_version, "metrics": results}


def fmt(x: float, name: str) -> str:
    return f"{x:+.2f}" if name in ("revenue_per_user", "dark_days_per_user", "topups_per_user") else f"{x * 100:+.2f}pt"


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(WAREHOUSE), read_only=True)
    for exp in REGISTRY:
        res = analyse(con, exp)
        (OUT / f"{exp['id']}.json").write_text(json.dumps(res, indent=2))
        s = res["srm"]
        print(f"\n{exp['id']} {exp['name']}  |  control {s['n_control']:,} vs treatment {s['n_treatment']:,}  "
              f"|  SRM p={s['p_value']:.2g}{'  <-- SAMPLE RATIO MISMATCH' if s['srm_detected'] else ''}")
        print(f"  {'metric':<22}{'role':<10}{'control':>12}{'effect':>12}{'95% CI':>26}{'p':>9}{'CUPED var cut':>15}")
        for name, r in res["metrics"].items():
            e = r["cuped"]
            ci = f"[{fmt(e['ci_low'], name)}, {fmt(e['ci_high'], name)}]"
            ctrl = f"{e['control']:.4f}" if e["control"] < 10 else f"{e['control']:.1f}"
            print(f"  {name:<22}{r['role']:<10}{ctrl:>12}{fmt(e['effect'], name):>12}{ci:>26}"
                  f"{e['p_value']:>9.3g}{e['variance_reduction']:>14.0%}")
    print(f"\nwrote {OUT.relative_to(ROOT)}/")


if __name__ == "__main__":
    main()
