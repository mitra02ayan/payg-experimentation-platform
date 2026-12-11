"""
Can the experimentation pipeline be trusted? Four checks, each run on the real simulated data.

1. A/A tests     Re-split control customers at random 1,000 times. With no real difference, a correct
                 pipeline flags a "significant" result about 5% of the time.
   (daily replays use CUPED-adjusted cumulative dark days, as the final analysis does)
2. Peeking       Analysts who check results every day and stop at the first p < 0.05 inflate that
                 rate far above 5%. Replayed day by day on the same A/A splits.
3. Sequential    Two valid ways to look early:
                 - mSPRT (mixture sequential probability ratio test): always-valid p-values, safe to check
                   every day, but conservative.
                 - O'Brien-Fleming group sequential design: four planned weekly looks with strict early
                   boundaries; keeps the overall rate at 5% and can stop a winning test early.
4. Power / MDE   How many customers each experiment needed to detect its minimum effect, with and
                 without CUPED, and an empirical check that the power formula is right.

Usage
  python experiments/trust.py
"""
from __future__ import annotations

import json
from pathlib import Path

import duckdb
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import yaml  # noqa: E402
from scipy import stats  # noqa: E402
from stats import mean_metric  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
WAREHOUSE = ROOT / "data" / "warehouse.duckdb"
OUT = ROOT / "reports" / "trust"
REGISTRY = {e["id"]: e for e in yaml.safe_load((ROOT / "config" / "experiments.yml").read_text())["experiments"]}
ALPHA = 0.05
# O'Brien-Fleming boundaries for 4 equally spaced looks, two-sided alpha 0.05: z_k = 2.024 * sqrt(4 / k)
OBF_LOOK_DAYS = [7, 14, 21, 28]
OBF_BOUNDS = 2.024 * np.sqrt(4 / np.arange(1, 5))


# ------------------------------------------------------------------------------------------------
# Data
# ------------------------------------------------------------------------------------------------
def control_users(con, exp_id: str) -> dict[str, np.ndarray]:
    """Control-arm customers only: nobody was treated, so any 'effect' between random halves is noise."""
    cur = con.cursor()
    cur.execute("select dark_days, pre_dark_days from marts.exp_user_metrics "
                "where experiment_id = ? and variant = 'control' order by user_id", [exp_id])
    rows = np.array(cur.fetchall(), float)
    return {"y": rows[:, 0], "x": rows[:, 1]}


def daily_cumulative(con, exp_id: str, control_only: bool) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """users x days matrix of cumulative dark days, CUPED-adjusted with pre-period dark days.
    Returns (cumulative matrix, is_treatment, pre-period covariate)."""
    arm = "and d.variant = 'control'" if control_only else ""
    r = con.sql(f"""
        select d.user_id, d.variant, d.day_number, d.is_dark, m.pre_dark_days
        from marts.exp_user_day_metrics d
        join marts.exp_user_metrics m using (experiment_id, user_id)
        where d.experiment_id = '{exp_id}' {arm}
        order by d.user_id, d.day_number
    """).fetchnumpy()
    days = int(r["day_number"].max())
    cum = np.cumsum(r["is_dark"].reshape(-1, days).astype(float), axis=1)
    is_t = r["variant"].reshape(-1, days)[:, 0] == "treatment"
    x = r["pre_dark_days"].reshape(-1, days)[:, 0].astype(float)
    return cuped_daily(cum, x), is_t, x


# ------------------------------------------------------------------------------------------------
# 1. A/A tests
# ------------------------------------------------------------------------------------------------
def aa_tests(y: np.ndarray, x: np.ndarray | None, n_sims: int = 1000, seed: int = 0) -> dict:
    rng = np.random.default_rng(seed)
    p = np.array([mean_metric("aa", y, rng.random(len(y)) < 0.5, x).p_value for _ in range(n_sims)])
    return {"n_sims": n_sims, "false_positive_rate": float((p < ALPHA).mean()),
            "p_values_uniform_ks_p": float(stats.kstest(p, "uniform").pvalue)}


# ------------------------------------------------------------------------------------------------
# 2 + 3. Peeking and the mSPRT
# ------------------------------------------------------------------------------------------------
def cuped_daily(cum: np.ndarray, x: np.ndarray) -> np.ndarray:
    """CUPED for each day of a cumulative metric: subtract theta_day * (pre-period value - its mean)."""
    xc = x - x.mean()
    theta = (xc @ (cum - cum.mean(0))) / (xc @ xc)
    return cum - np.outer(xc, theta)


def daily_z_and_var(cum: np.ndarray, masks: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """For every split (row of masks) and every day: difference in mean cumulative metric, its variance, z."""
    t, c = masks.astype(float), (~masks).astype(float)
    nt, nc = t.sum(1, keepdims=True), c.sum(1, keepdims=True)
    mt, mc = t @ cum / nt, c @ cum / nc
    vt = (t @ cum**2 / nt - mt**2) * nt / (nt - 1)
    vc = (c @ cum**2 / nc - mc**2) * nc / (nc - 1)
    diff, var = mt - mc, vt / nt + vc / nc
    return diff, var, diff / np.sqrt(var)


def msprt_lambda(diff: np.ndarray, var: np.ndarray, tau: float) -> np.ndarray:
    """Normal-mixture SPRT likelihood ratio (Johari et al.). Reject H0 once it exceeds 1/alpha."""
    t2 = tau**2
    return np.sqrt(var / (var + t2)) * np.exp(t2 * diff**2 / (2 * var * (var + t2)))


def peeking_experiment(cum: np.ndarray, tau: float, n_sims: int = 1000, seed: int = 1) -> dict:
    rng = np.random.default_rng(seed)
    masks = rng.random((n_sims, cum.shape[0])) < 0.5
    diff, var, z = daily_z_and_var(cum, masks)
    sig_daily = np.abs(z) > stats.norm.ppf(1 - ALPHA / 2)
    days = cum.shape[1]
    lam = msprt_lambda(diff, var, tau)
    return {
        "n_sims": n_sims,
        "fpr_single_look_at_end": float(sig_daily[:, -1].mean()),
        "fpr_peeking_daily": float(sig_daily.any(axis=1).mean()),
        "fpr_by_days_peeked": [float(sig_daily[:, :d].any(axis=1).mean()) for d in range(1, days + 1)],
        "fpr_msprt_daily": float((lam >= 1 / ALPHA).any(axis=1).mean()),
        "fpr_obrien_fleming_weekly": float((np.abs(z[:, [d - 1 for d in OBF_LOOK_DAYS]]) > OBF_BOUNDS).any(axis=1).mean()),
    }


def sequential_monitor(cum: np.ndarray, is_t: np.ndarray, tau: float) -> dict:
    """Replay a real experiment day by day with both the naive test and the mSPRT."""
    diff, var, z = daily_z_and_var(cum, is_t[None, :])
    diff, var, z = diff[0], var[0], z[0]
    lam = msprt_lambda(diff, var, tau)
    always_valid_p = np.minimum.accumulate(np.minimum(1.0, 1 / lam))
    stop = np.flatnonzero(lam >= 1 / ALPHA)
    obf_hits = [d for d, b in zip(OBF_LOOK_DAYS, OBF_BOUNDS, strict=True) if abs(z[d - 1]) > b]
    return {"day": list(range(1, len(z) + 1)), "effect_cumulative": diff.tolist(), "z": z.tolist(),
            "naive_p": (2 * stats.norm.sf(np.abs(z))).tolist(), "always_valid_p": always_valid_p.tolist(),
            "msprt_stop_day": int(stop[0] + 1) if len(stop) else None,
            "obf_look_days": OBF_LOOK_DAYS, "obf_bounds": OBF_BOUNDS.tolist(),
            "obf_stop_day": obf_hits[0] if obf_hits else None}


# ------------------------------------------------------------------------------------------------
# 4. Power and minimum detectable effect
# ------------------------------------------------------------------------------------------------
def mde(sd: float, n_per_arm: float, alpha: float = ALPHA, power: float = 0.8) -> float:
    return float((stats.norm.ppf(1 - alpha / 2) + stats.norm.ppf(power)) * sd * np.sqrt(2 / n_per_arm))


def sample_size(sd: float, effect: float, alpha: float = ALPHA, power: float = 0.8) -> int:
    return int(np.ceil(2 * ((stats.norm.ppf(1 - alpha / 2) + stats.norm.ppf(power)) * sd / effect) ** 2))


def power_at(sd: float, n_per_arm: float, effect: float, alpha: float = ALPHA) -> float:
    se = sd * np.sqrt(2 / n_per_arm)
    return float(stats.norm.sf(stats.norm.ppf(1 - alpha / 2) - abs(effect) / se))


def empirical_power(y: np.ndarray, x: np.ndarray | None, effect: float, n_sims: int = 500, seed: int = 2) -> float:
    """Inject a known effect into random halves of control customers and count how often it is detected."""
    rng = np.random.default_rng(seed)
    hits = 0
    for _ in range(n_sims):
        is_t = rng.random(len(y)) < 0.5
        hits += mean_metric("p", y + effect * is_t, is_t, x).p_value < ALPHA
    return hits / n_sims


def power_table(con) -> list[dict]:
    rows = []
    for k in ("EXP-01", "EXP-02"):
        exp = REGISTRY[k]
        d = control_users(con, k)
        n_actual = con.sql(f"select count(*) / 2 from marts.exp_user_metrics where experiment_id = '{k}'").fetchall()[0][0]
        sd = float(np.std(d["y"], ddof=1))
        rho = float(np.corrcoef(d["y"], d["x"])[0, 1])
        sd_cuped = sd * np.sqrt(1 - rho**2)
        target = REGISTRY["EXP-02"]["primary"]["mde"]  # dark days per user, the shared metric
        rows.append({
            "experiment_id": k, "metric": "dark_days_per_user", "sd": sd, "pre_post_correlation": rho,
            "target_mde": target, "n_per_arm_actual": int(n_actual),
            "n_per_arm_needed_raw": sample_size(sd, target), "n_per_arm_needed_cuped": sample_size(sd_cuped, target),
            "mde_at_actual_n_raw": mde(sd, n_actual), "mde_at_actual_n_cuped": mde(sd_cuped, n_actual),
            "power_raw": power_at(sd, n_actual, target), "power_cuped": power_at(sd_cuped, n_actual, target),
        })
        if exp["primary"]["metric"] != "dark_days_per_user":
            rows[-1]["note"] = "secondary metric in this experiment"
    return rows


# ------------------------------------------------------------------------------------------------
def charts(peek: dict, seq: dict, out: Path) -> None:
    fig, ax = plt.subplots(figsize=(7, 4))
    days = range(1, len(peek["fpr_by_days_peeked"]) + 1)
    ax.plot(days, [v * 100 for v in peek["fpr_by_days_peeked"]], color="#c0392b", lw=2,
            label="Naive test, checked every day")
    ax.axhline(peek["fpr_msprt_daily"] * 100, color="#2471a3", lw=2, label="mSPRT, checked every day")
    ax.axhline(peek["fpr_obrien_fleming_weekly"] * 100, color="#27ae60", lw=2, label="O'Brien-Fleming, 4 weekly looks")
    ax.axhline(5, color="grey", ls="--", lw=1, label="Promised 5%")
    ax.set(xlabel="Days the analyst looked at results", ylabel="False-positive rate (%)",
           title="A/A tests: peeking inflates false positives")
    ax.legend(frameon=False)
    ax.spines[["top", "right"]].set_visible(False)
    fig.tight_layout()
    fig.savefig(out / "peeking.png", dpi=150)
    plt.close(fig)

    fig, ax = plt.subplots(figsize=(7, 4))
    ax.plot(seq["day"], np.abs(seq["z"]), color="#2c3e50", lw=2, label="|z| for EXP-02, recomputed daily")
    ax.axhline(stats.norm.ppf(1 - ALPHA / 2), color="#c0392b", ls="--", lw=1,
               label="Naive 1.96 line (invalid if checked daily)")
    ax.step([0, *seq["obf_look_days"]], [seq["obf_bounds"][0], *seq["obf_bounds"]], where="pre",
            color="#2471a3", lw=2, label="O'Brien-Fleming boundary (weekly looks)")
    ax.scatter(seq["obf_look_days"], [abs(seq["z"][d - 1]) for d in seq["obf_look_days"]], color="#2471a3", zorder=3)
    if seq["obf_stop_day"]:
        ax.annotate(f"crosses at day {seq['obf_stop_day']}: stop, a week early",
                    (seq["obf_stop_day"], abs(seq["z"][seq["obf_stop_day"] - 1])),
                    xytext=(seq["obf_stop_day"] - 13, 4.3), color="#2471a3",
                    arrowprops={"arrowstyle": "->", "color": "#2471a3"})
    ax.set(xlabel="Day of experiment", ylabel="|z|", ylim=(0, 4.8),
           title="EXP-02 monitored over time: dark days per user")
    ax.legend(frameon=False, loc="lower right", fontsize=8)
    ax.spines[["top", "right"]].set_visible(False)
    fig.tight_layout()
    fig.savefig(out / "sequential_exp02.png", dpi=150)
    plt.close(fig)


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(WAREHOUSE), read_only=True)
    tau = REGISTRY["EXP-02"]["primary"]["mde"]

    d = control_users(con, "EXP-02")
    aa_raw, aa_cuped = aa_tests(d["y"], None), aa_tests(d["y"], d["x"], seed=3)
    peek = peeking_experiment(daily_cumulative(con, "EXP-02", control_only=True)[0], tau)
    cum, is_t, _ = daily_cumulative(con, "EXP-02", control_only=False)
    seq = sequential_monitor(cum, is_t, tau)
    power = power_table(con)
    sd = float(np.std(d["y"], ddof=1))
    n_half = len(d["y"]) / 2
    emp = {"injected_effect": tau, "n_per_arm": n_half, "analytic_power": power_at(sd, n_half, tau),
           "empirical_power": empirical_power(d["y"], None, tau)}

    result = {"aa_raw": aa_raw, "aa_cuped": aa_cuped, "peeking": peek, "sequential_exp02": seq,
              "power": power, "power_check": emp}
    (OUT / "trust.json").write_text(json.dumps(result, indent=2))
    charts(peek, seq, OUT)

    print("1. A/A tests on EXP-02 control customers (1,000 random re-splits, no real difference)")
    print(f"   false-positive rate: raw {aa_raw['false_positive_rate']:.1%}, CUPED {aa_cuped['false_positive_rate']:.1%}"
          f"  (target 5%; p-values uniform: KS p={aa_raw['p_values_uniform_ks_p']:.2f})")
    print("2. Peeking: same A/A splits, checked every day for 28 days")
    print(f"   one look at the end: {peek['fpr_single_look_at_end']:.1%}   stop at first p<0.05: "
          f"{peek['fpr_peeking_daily']:.1%}")
    print(f"3. Valid early looks: mSPRT daily {peek['fpr_msprt_daily']:.1%} (conservative), "
          f"O'Brien-Fleming weekly {peek['fpr_obrien_fleming_weekly']:.1%}")
    print(f"   EXP-02 replayed: O'Brien-Fleming stops on day {seq['obf_stop_day']} of 28; "
          f"mSPRT stop day: {seq['msprt_stop_day']} (final |z| {abs(seq['z'][-1]):.2f})")
    print("4. Power for dark days per user (target MDE 0.2 days)")
    for r in power:
        print(f"   {r['experiment_id']}: need {r['n_per_arm_needed_raw']:,}/arm raw vs "
              f"{r['n_per_arm_needed_cuped']:,}/arm with CUPED (corr {r['pre_post_correlation']:.2f}); "
              f"had {r['n_per_arm_actual']:,} -> power {r['power_raw']:.0%} raw, {r['power_cuped']:.0%} CUPED")
    print(f"   power formula check: analytic {emp['analytic_power']:.0%} vs empirical {emp['empirical_power']:.0%}")
    print(f"wrote {OUT.relative_to(ROOT)}/ (trust.json, peeking.png, sequential_exp02.png)")


if __name__ == "__main__":
    main()
