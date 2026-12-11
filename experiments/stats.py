"""
Statistics engine for A/B tests. No external experimentation library: every method is implemented here
so it can be read, tested and explained.

All estimators work on per-user arrays, one value per randomisation unit, because customers (not top-ups
or sessions) are what get randomised. Ratio metrics whose numerator and denominator are both per-user
counts (on-time top-ups / top-ups) are handled with the delta method; ignoring that and treating each
top-up as independent would understate the variance.

Methods
  srm_test          chi-square test that the observed split matches the designed split
  mean_metric       difference in means (Welch) for per-user metrics
  ratio_metric      difference in ratios of sums, with delta-method variance
  ...with CUPED     variance reduction using a pre-experiment covariate (also for ratio metrics,
                    through the delta-method linearisation)
  holm              family-wise error control across several metrics
"""
from __future__ import annotations

from dataclasses import asdict, dataclass

import numpy as np
from scipy import stats


@dataclass
class Estimate:
    metric: str
    kind: str                 # "mean" or "ratio"
    control: float            # metric value in control
    treatment: float          # metric value in treatment
    effect: float             # treatment - control (absolute)
    se: float
    ci_low: float
    ci_high: float
    p_value: float
    relative_effect: float    # effect / control
    n_control: int
    n_treatment: int
    cuped: bool = False
    variance_reduction: float = 0.0   # share of variance removed by CUPED (0 if not used)

    def as_dict(self) -> dict:
        return {k: (float(v) if isinstance(v, (np.floating, float)) else v) for k, v in asdict(self).items()}


def _finish(metric, kind, c, t, effect, se, n_c, n_t, alpha, cuped=False, vr=0.0) -> Estimate:
    z = stats.norm.ppf(1 - alpha / 2)
    p = 2 * stats.norm.sf(abs(effect / se)) if se > 0 else float("nan")
    return Estimate(metric, kind, float(c), float(t), float(effect), float(se), float(effect - z * se),
                    float(effect + z * se), float(p), float(effect / c) if c else float("nan"),
                    int(n_c), int(n_t), cuped, float(vr))


# ------------------------------------------------------------------------------------------------
# Randomisation health
# ------------------------------------------------------------------------------------------------
def srm_test(n_control: int, n_treatment: int, treatment_share: float = 0.5) -> dict:
    """Sample ratio mismatch: is the split consistent with the design? Fail threshold p < 0.001,
    the usual industry convention, because SRM checks run on every experiment and false alarms are costly."""
    n = n_control + n_treatment
    expected = [n * (1 - treatment_share), n * treatment_share]
    chi2, p = stats.chisquare([n_control, n_treatment], f_exp=expected)
    return {"n_control": int(n_control), "n_treatment": int(n_treatment),
            "observed_treatment_share": n_treatment / n, "expected_treatment_share": treatment_share,
            "chi2": float(chi2), "p_value": float(p), "srm_detected": bool(p < 0.001)}


# ------------------------------------------------------------------------------------------------
# Linearisation: every metric becomes a per-user value whose mean difference estimates the effect
# ------------------------------------------------------------------------------------------------
def _linearise_ratio(num: np.ndarray, den: np.ndarray, r: float, den_mean: float) -> np.ndarray:
    """First-order Taylor expansion of sum(num)/sum(den) around the pooled ratio r (delta method).
    The mean of this per-user value, compared across arms, approximates the difference in ratios,
    and its variance is the delta-method variance."""
    return (num - r * den) / den_mean


def _cuped_theta(y: np.ndarray, x: np.ndarray) -> float:
    """theta = cov(y, x) / var(x), estimated on both arms pooled (valid because x is pre-treatment)."""
    vx = np.var(x, ddof=1)
    return float(np.cov(y, x, ddof=1)[0, 1] / vx) if vx > 0 else 0.0


def _diff_and_se(v: np.ndarray, is_t: np.ndarray) -> tuple[float, float]:
    a, b = v[is_t], v[~is_t]
    return float(a.mean() - b.mean()), float(np.sqrt(a.var(ddof=1) / len(a) + b.var(ddof=1) / len(b)))


def mean_metric(metric: str, y: np.ndarray, is_t: np.ndarray, x: np.ndarray | None = None,
                alpha: float = 0.05) -> Estimate:
    """Per-user mean (e.g. dark days per user). If x (pre-period covariate) is given, apply CUPED."""
    y = np.asarray(y, float)
    is_t = np.asarray(is_t, bool)
    c, t = y[~is_t].mean(), y[is_t].mean()
    effect, se = _diff_and_se(y, is_t)
    if x is None:
        return _finish(metric, "mean", c, t, effect, se, (~is_t).sum(), is_t.sum(), alpha)
    x = np.asarray(x, float)
    theta = _cuped_theta(y, x)
    y_adj = y - theta * (x - x.mean())
    effect_adj, se_adj = _diff_and_se(y_adj, is_t)
    vr = 1 - (se_adj / se) ** 2
    return _finish(metric, "mean", c, t, effect_adj, se_adj, (~is_t).sum(), is_t.sum(), alpha, True, vr)


def ratio_metric(metric: str, num: np.ndarray, den: np.ndarray, is_t: np.ndarray,
                 pre_num: np.ndarray | None = None, pre_den: np.ndarray | None = None,
                 alpha: float = 0.05) -> Estimate:
    """Ratio of sums (e.g. on-time top-ups / top-ups) with delta-method variance.
    With pre-period numerator and denominator, applies CUPED to the linearised metric."""
    num, den = np.asarray(num, float), np.asarray(den, float)
    is_t = np.asarray(is_t, bool)
    r_c = num[~is_t].sum() / den[~is_t].sum()
    r_t = num[is_t].sum() / den[is_t].sum()
    r_pool, d_pool = num.sum() / den.sum(), den.mean()
    lin = _linearise_ratio(num, den, r_pool, d_pool)
    _, se = _diff_and_se(lin, is_t)
    effect = r_t - r_c
    if pre_num is None:
        return _finish(metric, "ratio", r_c, r_t, effect, se, (~is_t).sum(), is_t.sum(), alpha)

    pre_num, pre_den = np.asarray(pre_num, float), np.asarray(pre_den, float)
    lin0 = _linearise_ratio(pre_num, pre_den, pre_num.sum() / pre_den.sum(), pre_den.mean())
    theta = _cuped_theta(lin, lin0)
    # adjust the ratio difference by the pre-period imbalance between arms, scaled by theta
    imbalance, _ = _diff_and_se(lin0, is_t)
    effect_adj = effect - theta * imbalance
    _, se_adj = _diff_and_se(lin - theta * lin0, is_t)
    vr = 1 - (se_adj / se) ** 2
    return _finish(metric, "ratio", r_c, r_t, effect_adj, se_adj, (~is_t).sum(), is_t.sum(), alpha, True, vr)


# ------------------------------------------------------------------------------------------------
# Multiple testing
# ------------------------------------------------------------------------------------------------
def holm(p_values: dict[str, float], alpha: float = 0.05) -> dict[str, dict]:
    """Holm-Bonferroni step-down: controls the chance of any false positive across the family,
    and is uniformly more powerful than plain Bonferroni."""
    items = sorted(p_values.items(), key=lambda kv: kv[1])
    m, out, still_rejecting = len(items), {}, True
    running_max = 0.0
    for i, (name, p) in enumerate(items):
        adj = min(1.0, max(running_max, (m - i) * p))
        running_max = adj
        still_rejecting = still_rejecting and p <= alpha / (m - i)
        out[name] = {"p_value": p, "p_adjusted": adj, "significant": still_rejecting}
    return out
