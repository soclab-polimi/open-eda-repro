import numpy as np
import pytest

from eda_repro.stats import (
    MIN_PAIRS,
    Verdict,
    equivalent_change,
    holm,
    noise_threshold,
    null_deltas,
    null_tuner,
    p_noise,
    paired_verdicts,
    runs_needed,
    sensitivity,
)

METRICS = ("effective_clock_period", "stdcell_area", "total_power")


def noisy(n, spread=0.01, seed=1):
    return 1.0 + np.random.default_rng(seed).uniform(-spread, spread, n)


def by_id(values):
    return {f"eps{i:02d}": float(v) for i, v in enumerate(values)}


def test_null_deltas_cover_all_ordered_pairs():
    assert null_deltas([1.0, 2.0, 4.0]).size == 6


def test_threshold_is_zero_without_noise():
    assert noise_threshold([3.0] * 5) == 0.0


def test_threshold_between_pairwise_differences():
    t = noise_threshold([1.0, 1.1])
    assert 1.0 / 1.1 - 1 < 0 and 0.0909 < t < 0.1001


def test_p_noise_bounds():
    values = noisy(20)
    assert p_noise(values, 0.0) == 1.0
    assert p_noise(values, 0.5) == 0.0


def test_rejects_non_positive_values():
    with pytest.raises(ValueError):
        noise_threshold([1.0, 0.0])


def test_sensitivity_recovers_linear_trend():
    levels = [-0.01, -0.005, 0.0, 0.005, 0.01]
    values = [100 * (1 + 2.0 * x) for x in levels]
    s = sensitivity(levels, values, reference=100.0)
    assert s.slope == pytest.approx(2.0)
    assert s.residual_std == pytest.approx(0.0, abs=1e-12)


def test_holm_matches_hand_computation():
    adjusted = holm({"a": 0.01, "b": 0.04, "c": 0.03})
    assert adjusted == pytest.approx({"a": 0.03, "c": 0.06, "b": 0.06})


def verdicts(factor, threshold, n=12):
    a = {m: by_id(noisy(n, seed=k)) for k, m in enumerate(METRICS)}
    b = {m: {i: v * factor for i, v in a[m].items()} for m in METRICS}
    return paired_verdicts(a, b, {m: threshold for m in METRICS})


def test_identical_configurations_are_indistinguishable():
    assert {r.verdict for r in verdicts(1.0, 0.02).values()} == {Verdict.INDISTINGUISHABLE}


def test_large_consistent_improvement_is_real():
    result = verdicts(0.9, 0.02)
    assert {r.verdict for r in result.values()} == {Verdict.REAL}
    assert result["stdcell_area"].median == pytest.approx(-0.1)


def test_consistent_but_small_improvement_is_below_noise():
    assert {r.verdict for r in verdicts(0.99, 0.05).values()} == {Verdict.BELOW_NOISE}


def test_significant_but_inconsistent_sign_is_indistinguishable():
    a = {"stdcell_area": by_id([100.0] * 12)}
    deltas = [-0.05] * 9 + [0.001] * 3  # Wilcoxon significant, sign consistency 0.75
    b = {"stdcell_area": by_id([100.0 * (1 + d) for d in deltas])}
    r = paired_verdicts(a, b, {"stdcell_area": 0.01})["stdcell_area"]
    assert r.p_adjusted < 0.05 and r.sign_consistency == 0.75
    assert r.verdict == Verdict.INDISTINGUISHABLE


def test_paired_requires_minimum_pairs_and_matching_ids():
    with pytest.raises(ValueError, match="pairs"):
        verdicts(0.9, 0.02, n=MIN_PAIRS - 1)
    a = {"stdcell_area": by_id(noisy(12))}
    b = {"stdcell_area": by_id(noisy(11))}
    with pytest.raises(ValueError, match="perturbation ids"):
        paired_verdicts(a, b, {"stdcell_area": 0.01})


def test_null_tuner_single_run_is_mean_over_median():
    import numpy as np

    values = noisy(20)
    assert null_tuner(values, 1) == pytest.approx(np.mean(values) / np.median(values) - 1)
    assert null_tuner([1.0, 2.0, 3.0], 1) == pytest.approx(0.0)


def test_null_tuner_matches_order_statistics():
    # values 1..10, best of 2 draws with replacement: E[min] = sum_j (j/10)^2 = 3.85
    assert null_tuner(range(1, 11), 2) == pytest.approx(3.85 / 5.5 - 1)


def test_null_tuner_gain_grows_with_n():
    values = noisy(30, spread=0.05)
    gains = [null_tuner(values, n) for n in (1, 2, 10, 100)]
    assert gains == sorted(gains, reverse=True)
    assert gains[-1] < 0


def test_runs_needed_small_for_large_effect():
    assert runs_needed(noisy(30, 0.005), -0.05, 0.01, trials=200) == MIN_PAIRS


def test_runs_needed_none_when_effect_inside_noise():
    assert runs_needed(noisy(30, 0.01), -0.001, 0.02, max_pairs=15, trials=200) is None


def test_equivalent_change_is_threshold_over_slope():
    # area changes by -0.5% per +1% clock period: a 2% noise threshold equals a 4% clock change
    assert equivalent_change(0.02, -0.5) == pytest.approx(0.04)
    assert equivalent_change(0.02, 0.0) == float("inf")


def test_timing_pass_relaxed_period():
    from eda_repro.stats import TIMING_MARGINS, relaxed_period, timing_pass

    assert TIMING_MARGINS[0] == 0.01
    assert relaxed_period(2.0, 0.05) == pytest.approx(2.1)
    assert timing_pass(2.0, 2.0, 0.0)
    assert timing_pass(2.019, 2.0, 0.01) and not timing_pass(2.021, 2.0, 0.01)
    with pytest.raises(ValueError):
        relaxed_period(0.0, 0.01)


def test_median_interval_order_statistics():
    from eda_repro.stats import median_interval

    assert median_interval(range(1, 11)) == pytest.approx((2.0, 9.0, 0.978515625))
    lo, hi, coverage = median_interval(range(1, 14))
    assert (lo, hi) == (3.0, 11.0) and coverage >= 0.95


def test_bootstrap_with_equal_weights_gives_the_point_estimates():
    from eda_repro.stats import bootstrap_null_tuner, bootstrap_thresholds

    values = noisy(11, spread=0.05)
    equal = np.full((1, 11), 1 / 11)
    assert bootstrap_thresholds(values, equal)[0] == pytest.approx(noise_threshold(values))
    assert bootstrap_null_tuner(values, 10, equal)[0] == pytest.approx(null_tuner(values, 10))


def test_threshold_intervals_contain_the_estimate():
    from eda_repro.stats import (
        bootstrap_thresholds,
        dirichlet_weights,
        gaussian_interval,
        interval,
        subsample_thresholds,
    )

    values = noisy(11, spread=0.05)
    t = noise_threshold(values)
    lo, hi = interval(bootstrap_thresholds(values, dirichlet_weights(11, 2000)))
    assert lo < t < hi
    assert subsample_thresholds(values).size == 165
    g_lo, g_hi = gaussian_interval(t, 11)
    assert g_lo == pytest.approx(0.699 * t, rel=1e-3) and g_hi == pytest.approx(1.755 * t, rel=1e-3)
    # identical runs: no noise in any resample
    assert set(bootstrap_thresholds([2.0] * 11, dirichlet_weights(11, 100))) == {0.0}


def test_classify_paired_matches_paired_verdicts():
    from eda_repro.stats import classify_paired

    assert classify_paired(0.01, 0.9, -0.05, 0.02) == Verdict.REAL
    assert classify_paired(0.01, 0.9, -0.05, 0.06) == Verdict.BELOW_NOISE
    assert classify_paired(0.01, 0.7, -0.05, 0.02) == Verdict.INDISTINGUISHABLE
    assert classify_paired(0.2, 0.9, -0.05, 0.02) == Verdict.INDISTINGUISHABLE


def test_best_of_subset_matches_enumeration():
    from itertools import combinations

    from eda_repro.stats import best_of_subset

    values = [2.0, 1.9, 2.3, 2.05, 1.95, 2.2]
    med = np.median(values)
    for n in (1, 2, 4, 6):
        mins = [min(c) for c in combinations(values, n)]
        assert best_of_subset(values, n) == pytest.approx(np.mean(mins) / med - 1)
    assert best_of_subset(values, 6) == pytest.approx(min(values) / med - 1)
    with pytest.raises(ValueError):
        best_of_subset(values, 7)
