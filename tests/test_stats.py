"""Unit tests for the statistics engine on synthetic data with known answers (no warehouse needed)."""
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "experiments"))
from stats import holm, mean_metric, ratio_metric, srm_test  # noqa: E402


def test_confidence_intervals_cover_the_truth_95_percent_of_the_time():
    rng = np.random.default_rng(0)
    true_effect, covered = 0.3, 0
    for _ in range(400):
        y = rng.normal(5, 2, 2000)
        is_t = rng.random(2000) < 0.5
        y[is_t] += true_effect
        e = mean_metric("m", y, is_t)
        covered += e.ci_low <= true_effect <= e.ci_high
    assert 0.92 <= covered / 400 <= 0.98


def test_cuped_is_unbiased_and_shrinks_the_interval():
    rng = np.random.default_rng(1)
    estimates, ratios = [], []
    for _ in range(300):
        x = rng.normal(10, 3, 3000)                 # pre-period behaviour
        y = 0.8 * x + rng.normal(0, 1.5, 3000)       # in-experiment behaviour, correlated with x
        is_t = rng.random(3000) < 0.5
        y[is_t] += 0.2
        raw, adj = mean_metric("m", y, is_t), mean_metric("m", y, is_t, x)
        estimates.append(adj.effect)
        ratios.append(adj.se / raw.se)
    assert np.mean(estimates) == pytest.approx(0.2, abs=0.01)
    assert np.mean(ratios) < 0.6


def test_delta_method_matches_the_bootstrap():
    rng = np.random.default_rng(2)
    n = 4000
    den = rng.poisson(4, n) + 1
    num = rng.binomial(den, 0.7)
    is_t = rng.random(n) < 0.5
    se_delta = ratio_metric("r", num, den, is_t).se
    boots = []
    for _ in range(400):
        i = rng.integers(0, n, n)
        t = is_t[i]
        boots.append(num[i][t].sum() / den[i][t].sum() - num[i][~t].sum() / den[i][~t].sum())
    assert se_delta == pytest.approx(np.std(boots), rel=0.12)


def test_naive_per_topup_variance_would_be_too_small():
    """Treating each top-up as independent ignores that one customer contributes many correlated top-ups."""
    rng = np.random.default_rng(3)
    n = 4000
    den = rng.poisson(4, n) + 1
    p_user = rng.beta(2, 1, n)                       # each customer has their own on-time habit
    num = rng.binomial(den, p_user)
    is_t = rng.random(n) < 0.5
    delta_se = ratio_metric("r", num, den, is_t).se
    p = num.sum() / den.sum()
    naive_se = np.sqrt(p * (1 - p) / den[is_t].sum() + p * (1 - p) / den[~is_t].sum())
    assert delta_se > 1.3 * naive_se


def test_srm_check():
    assert not srm_test(5000, 5000)["srm_detected"]
    assert not srm_test(5000, 4900)["srm_detected"]   # small wobble: fine
    assert srm_test(5000, 4600)["srm_detected"]       # 8% short: broken


def test_holm():
    out = holm({"a": 0.01, "b": 0.04, "c": 0.03})
    assert out["a"]["significant"] and not out["c"]["significant"] and not out["b"]["significant"]
    assert out["a"]["p_adjusted"] == pytest.approx(0.03)
    assert out["c"]["p_adjusted"] == pytest.approx(0.06)
    assert out["b"]["p_adjusted"] == pytest.approx(0.06)
