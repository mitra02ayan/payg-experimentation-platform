"""
Data access and planning maths for the dashboard. No Streamlit imports here, so everything is unit-tested.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd
import yaml
from scipy import stats

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "experiments"))
from analyze import METRICS  # noqa: E402
from readout import GOOD_DIRECTION, decide  # noqa: E402

WAREHOUSE = ROOT / "data" / "warehouse.duckdb"
REPORTS = ROOT / "reports"
REGISTRY = {e["id"]: e for e in yaml.safe_load((ROOT / "config" / "experiments.yml").read_text())["experiments"]}

__all__ = ["METRICS", "GOOD_DIRECTION", "REGISTRY", "decide"]


# ------------------------------------------------------------------------------------------------
# Loading
# ------------------------------------------------------------------------------------------------
def connect() -> duckdb.DuckDBPyConnection:
    return duckdb.connect(str(WAREHOUSE), read_only=True)


def query(con, sql: str) -> pd.DataFrame:
    return con.sql(sql).df()


def daily_kpis(con) -> pd.DataFrame:
    return query(con, "select * from marts.mart_daily_kpis order by day")


def funnel(con) -> pd.DataFrame:
    # first and last weeks are partial: drop them so rates are comparable
    df = query(con, "select * from marts.mart_topup_funnel_weekly order by week_start")
    return df.iloc[1:-1].reset_index(drop=True)


def retention(con, max_week: int = 12) -> pd.DataFrame:
    return query(con, f"select * from marts.mart_retention_cohorts where week_n <= {max_week} order by cohort_week, week_n")


def kpi_change(kpis: pd.DataFrame, col: str, days: int = 28) -> tuple[float, float]:
    """Average of `col` over the last `days` days and over the `days` before that."""
    last, prev = kpis[col].iloc[-days:], kpis[col].iloc[-2 * days:-days]
    return float(last.mean()), float(prev.mean())


def analysis(exp_id: str) -> dict:
    return json.loads((REPORTS / "analysis" / f"{exp_id}.json").read_text())


def trust() -> dict:
    return json.loads((REPORTS / "trust" / "trust.json").read_text())


def readout_md(exp_id: str) -> str:
    return (REPORTS / "readouts" / f"{exp_id}.md").read_text()


def effects_table(res: dict) -> pd.DataFrame:
    """One row per metric: CUPED-adjusted effect, CI, p-value and whether the move is good for the business."""
    rows = []
    for name, m in res["metrics"].items():
        e = m["cuped"]
        significant = e["ci_low"] > 0 or e["ci_high"] < 0
        good = GOOD_DIRECTION.get(name)
        impact = ("not significant" if not significant else "neutral" if good is None
                  else "good" if np.sign(e["effect"]) == good else "bad")
        rows.append({"metric": name, "label": m["label"], "role": m["role"], "control": e["control"],
                     "treatment": e["treatment"], "effect": e["effect"], "ci_low": e["ci_low"],
                     "ci_high": e["ci_high"], "relative": e["relative_effect"], "p_value": e["p_value"],
                     "holm_p": m.get("holm", {}).get("p_adjusted"), "ci_narrower": ci_narrowing(m),
                     "impact": impact})
    return pd.DataFrame(rows)


def ci_narrowing(m: dict) -> float:
    raw, adj = m["raw"], m["cuped"]
    return 1 - (adj["ci_high"] - adj["ci_low"]) / (raw["ci_high"] - raw["ci_low"])


# ------------------------------------------------------------------------------------------------
# Experiment planner
# ------------------------------------------------------------------------------------------------
def metric_baseline(con, metric: str) -> dict:
    """Per-customer spread of a metric and its correlation with the pre-period, from the control group of the
    most recent experiment that measured it. Ratio metrics are linearised (delta method) first."""
    exp_id = max(k for k, e in REGISTRY.items()
                 if metric in [e["primary"]["metric"], *e["secondary"], *[g["metric"] for g in e["guardrails"]]])
    m = METRICS[metric]
    d = con.sql(f"select * from marts.exp_user_metrics where experiment_id = '{exp_id}' "
                "and variant = 'control'").df()
    if m["kind"] == "ratio":
        num, den = d[m["num"]].astype(float), d[m["den"]].astype(float)
        mean = num.sum() / den.sum()
        y = (num - mean * den) / den.mean()
        pn, pd_ = d[m["pre"][0]].astype(float), d[m["pre"][1]].astype(float)
        x = (pn - (pn.sum() / pd_.sum()) * pd_) / pd_.mean()
    else:
        y = d[m["col"]].astype(float)
        mean = float(y.mean())
        x = d[m["pre"]].astype(float) if m["pre"] else None
    rho = float(np.corrcoef(y, x)[0, 1]) if x is not None and x.std() > 0 else 0.0
    n_eligible = con.sql(f"select count(*) from marts.exp_user_metrics where experiment_id = '{exp_id}'").fetchall()[0][0]
    return {"metric": metric, "label": m["label"], "source": exp_id, "mean": float(mean),
            "sd": float(y.std(ddof=1)), "rho": rho, "eligible": int(n_eligible)}


def _z(alpha: float, power: float) -> float:
    return stats.norm.ppf(1 - alpha / 2) + stats.norm.ppf(power)


def effective_sd(sd: float, rho: float, cuped: bool) -> float:
    """CUPED removes the share of variance explained by the pre-period: sd * sqrt(1 - rho^2)."""
    return sd * np.sqrt(1 - rho ** 2) if cuped else sd


def required_total(sd: float, effect: float, share: float = 0.5, alpha: float = 0.05, power: float = 0.8) -> int:
    """Customers needed across both arms, with `share` of them in treatment."""
    return int(np.ceil(_z(alpha, power) ** 2 * sd ** 2 * (1 / share + 1 / (1 - share)) / effect ** 2))


def detectable_effect(sd: float, n_total: float, share: float = 0.5, alpha: float = 0.05, power: float = 0.8) -> float:
    return float(_z(alpha, power) * sd * np.sqrt((1 / share + 1 / (1 - share)) / n_total))


def power_for(sd: float, n_total: float, effect: float, share: float = 0.5, alpha: float = 0.05) -> float:
    se = sd * np.sqrt((1 / share + 1 / (1 - share)) / n_total)
    return float(stats.norm.sf(stats.norm.ppf(1 - alpha / 2) - abs(effect) / se))


def plan(base: dict, effect: float, share: float, alpha: float, power: float, eligible: int) -> dict:
    out = {}
    for label, cuped in (("raw", False), ("cuped", True)):
        sd = effective_sd(base["sd"], base["rho"], cuped)
        need = required_total(sd, effect, share, alpha, power)
        out[label] = {"sd": sd, "needed": need, "feasible": need <= eligible,
                      "share_of_eligible": need / eligible,
                      "power_with_all": power_for(sd, eligible, effect, share, alpha),
                      "mde_with_all": detectable_effect(sd, eligible, share, alpha, power)}
    return out


def power_curve(base: dict, eligible: int, share: float, alpha: float, max_effect: float) -> pd.DataFrame:
    effects = np.linspace(0, max_effect, 60)
    rows = []
    for label, cuped in (("Without CUPED", False), ("With CUPED", True)):
        sd = effective_sd(base["sd"], base["rho"], cuped)
        rows += [{"effect": e, "power": power_for(sd, eligible, e, share, alpha), "analysis": label} for e in effects]
    return pd.DataFrame(rows)
