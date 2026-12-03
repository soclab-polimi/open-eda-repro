"""Noise thresholds, sensitivity, paired verdicts and the null tuner.

Implements the definitions in README.md ("What real and noise mean"). All QoR metrics are
lower-is-better and all changes are relative (`Q / Q_ref - 1`). The constants below are the
study's analysis parameters: change them here only, never per notebook or per campaign.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from itertools import combinations
from math import comb

import numpy as np
from scipy.stats import binom, chi2, wilcoxon

ALPHA = 0.05
NOISE_QUANTILE = 0.95
MIN_SIGN_CONSISTENCY = 0.8
MIN_PAIRS = 10
# R4 timing margins μ: a run passes timing if its effective clock period P <= (1 + μ) · P_ref,
# where P_ref is the effective period of the case's reference run. The first is the main one.
TIMING_MARGINS = (0.01, 0.05)
# Uncertainty of the thresholds (TCAD revision): level of every interval, Bayesian-bootstrap
# resamples, and subset size of the exact subsampling check.
CI_LEVEL = 0.95
BOOTSTRAP_RESAMPLES = 10_000
SUBSAMPLE_SIZE = 8
# Check of the intervals on a larger pool (P3): random pools of the E2 size drawn from it.
POOL_SIZE = 11
POOL_SUBSETS = 1000


class Verdict(StrEnum):
    REAL = "real"
    BELOW_NOISE = "detectable_below_noise"
    INDISTINGUISHABLE = "indistinguishable"


def _as_array(values: Sequence[float]) -> np.ndarray:
    arr = np.asarray(values, dtype=float)
    if arr.ndim != 1 or not np.all(np.isfinite(arr)) or np.any(arr <= 0):
        raise ValueError("values must be a 1-D sequence of finite, positive numbers")
    return arr


def null_deltas(values: Sequence[float]) -> np.ndarray:
    """Relative differences `Q_i / Q_j - 1` over all ordered pairs i != j of class-A runs.

    This is what a one-run-vs-one-run comparison shows when nothing has changed.
    """
    arr = _as_array(values)
    if arr.size < 2:
        raise ValueError("at least two runs are needed")
    ratios = arr[:, None] / arr[None, :] - 1.0
    return ratios[~np.eye(arr.size, dtype=bool)]


def noise_threshold(values: Sequence[float], quantile: float = NOISE_QUANTILE) -> float:
    """Noise threshold T: the `quantile` of |Δ_null| over class-A runs of one case."""
    return float(np.quantile(np.abs(null_deltas(values)), quantile))


def p_noise(values: Sequence[float], delta: float) -> float:
    """Probability that noise alone gives a relative difference at least as large as `delta`."""
    return float(np.mean(np.abs(null_deltas(values)) >= abs(delta)))


def relaxed_period(reference_period: float, margin: float) -> float:
    """Relaxed clock period P_r = (1 + μ) · P_ref used by the R4 timing check."""
    if reference_period <= 0 or margin < 0:
        raise ValueError("reference period must be positive and margin non-negative")
    return (1.0 + margin) * reference_period


def timing_pass(period: float, reference_period: float, margin: float) -> bool:
    """R4 timing check, one-sided: fails only if timing degrades beyond the margin.

    Exact without rerunning STA when the clock is single (ORFS's virtual I/O clock has the same
    period) and I/O delays stay fixed: then every setup slack shifts by P_r - target.
    """
    return period <= relaxed_period(reference_period, margin)


@dataclass(frozen=True)
class Sensitivity:
    slope: float  # relative QoR change per unit of relative parameter change
    intercept: float
    residual_std: float  # scatter around the trend (relative units)


def sensitivity(levels: Sequence[float], values: Sequence[float], reference: float) -> Sensitivity:
    """Linear trend of a class-B sweep.

    `levels` are relative parameter changes (e.g. -0.01 for -1% clock period), `values` the
    metric at each level, `reference` the metric of the unperturbed run.
    """
    x = np.asarray(levels, dtype=float)
    y = _as_array(values) / reference - 1.0
    if x.shape != y.shape or x.size < 3:
        raise ValueError("need at least three levels, one value each")
    slope, intercept = np.polyfit(x, y, 1)
    residuals = y - (slope * x + intercept)
    return Sensitivity(float(slope), float(intercept), float(np.std(residuals, ddof=2)))


def equivalent_change(delta: float, slope: float) -> float:
    """Class-B parameter change with the same expected effect as a relative QoR change `delta`.

    With `delta = T` this is p_eq = T / |S|: the noise expressed as an equivalent change of the
    clock period (or utilization). A published claim is expressed the same way, with `delta` the
    claimed improvement. Returns inf when the metric does not respond to the parameter.
    """
    if slope == 0:
        return float("inf")
    return abs(delta) / abs(slope)


@dataclass(frozen=True)
class PairedResult:
    deltas: np.ndarray  # Δ_i = Q_B(ε_i) / Q_A(ε_i) - 1, ordered by perturbation id
    median: float
    sign_consistency: float
    p_value: float  # raw Wilcoxon p-value
    p_adjusted: float  # Holm-adjusted over the metrics of the comparison
    threshold: float
    verdict: Verdict


def paired_deltas(a: Mapping[str, float], b: Mapping[str, float]) -> np.ndarray:
    """Relative differences of B vs A, matched by perturbation id."""
    if set(a) != set(b):
        raise ValueError(f"A and B must share perturbation ids; differ in {set(a) ^ set(b)}")
    ids = sorted(a)
    return _as_array([b[i] for i in ids]) / _as_array([a[i] for i in ids]) - 1.0


def holm(p_values: Mapping[str, float]) -> dict[str, float]:
    """Holm-Bonferroni adjusted p-values."""
    order = sorted(p_values, key=p_values.get)
    m = len(order)
    adjusted, running = {}, 0.0
    for rank, name in enumerate(order):
        running = max(running, min(1.0, (m - rank) * p_values[name]))
        adjusted[name] = running
    return adjusted


def _wilcoxon_p(deltas: np.ndarray) -> float:
    if np.all(deltas == 0):
        return 1.0
    return float(wilcoxon(deltas, zero_method="wilcox", alternative="two-sided").pvalue)


def _sign_consistency(deltas: np.ndarray, median: float) -> float:
    if median == 0:
        return 0.0
    return float(np.mean(np.sign(deltas) == np.sign(median)))


def paired_verdicts(
    a: Mapping[str, Mapping[str, float]],
    b: Mapping[str, Mapping[str, float]],
    thresholds: Mapping[str, float],
    alpha: float = ALPHA,
) -> dict[str, PairedResult]:
    """Classify B vs A per metric.

    `a` and `b` map metric -> {perturbation id -> value}; `thresholds` maps metric -> T of the
    case. Holm correction is applied across the metrics passed in (the primary metrics).
    """
    if set(a) != set(b) or set(a) - set(thresholds):
        raise ValueError("A, B and thresholds must cover the same metrics")
    deltas = {m: paired_deltas(a[m], b[m]) for m in a}
    for m, d in deltas.items():
        if d.size < MIN_PAIRS:
            raise ValueError(f"{m}: {d.size} pairs, at least {MIN_PAIRS} required")
    raw = {m: _wilcoxon_p(d) for m, d in deltas.items()}
    adjusted = holm(raw)

    results = {}
    for m, d in deltas.items():
        median = float(np.median(d))
        consistency = _sign_consistency(d, median)
        verdict = classify_paired(adjusted[m], consistency, median, thresholds[m], alpha)
        results[m] = PairedResult(
            d, median, consistency, raw[m], adjusted[m], thresholds[m], verdict
        )
    return results


def classify_paired(
    p_adjusted: float, consistency: float, median: float, threshold: float, alpha: float = ALPHA
) -> Verdict:
    """Verdict of one metric of a paired comparison (README, *When a variation is real*)."""
    if p_adjusted >= alpha or consistency < MIN_SIGN_CONSISTENCY:
        return Verdict.INDISTINGUISHABLE
    if abs(median) > threshold:
        return Verdict.REAL
    return Verdict.BELOW_NOISE


def median_interval(deltas: Sequence[float], level: float = CI_LEVEL) -> tuple[float, float, float]:
    """Distribution-free interval of the median from order statistics: (low, high, coverage).

    The pairs of a comparison are independent (one per perturbation id), so no resampling is
    needed: [x_(k), x_(n-k+1)] covers the median with probability 1 - 2 P(Bin(n, 1/2) < k), and
    k is the largest with coverage >= `level` (n = 10: x_(2)..x_(9), 97.9%; n = 13: x_(3)..x_(11)).
    """
    x = np.sort(np.asarray(deltas, dtype=float))
    n = x.size
    if n == 0:
        raise ValueError("no values")
    c = 0  # values cut from each side; coverage 1 - 2 P(Bin(n, 1/2) <= c)
    while 2 * (c + 1) <= n - 1 and 1 - 2 * binom.cdf(c + 1, n, 0.5) >= level:
        c += 1
    return float(x[c]), float(x[n - 1 - c]), float(1 - 2 * binom.cdf(c, n, 0.5))


def null_tuner(values: Sequence[float], n: int) -> float:
    """Expected apparent improvement of keeping the best of `n` equivalent runs.

    Runs are drawn with replacement from the empirical distribution of one perturbation type
    (RTL variants or seeds) of one case; the result is `E[min of n] / median - 1`, with the
    median of the same values (negative = apparent improvement, since all metrics are
    lower-is-better). Nothing real changes between the runs.
    """
    if n < 1:
        raise ValueError("n must be >= 1")
    v = np.sort(_as_array(values))
    m = v.size
    # P(min of n draws >= v_(k)) = ((m - k) / m)^n for 0-based k
    survival = ((m - np.arange(m)) / m) ** n
    prob_min = survival - np.append(survival[1:], 0.0)
    return float(np.dot(prob_min, v) / np.median(v) - 1.0)


def best_of_subset(values: Sequence[float], n: int) -> float:
    """Apparent improvement of the best of `n` distinct runs of an observed pool.

    The exact counterpart of `null_tuner` without replacement: a random subset of `n` of the
    `m` runs, `E[min] / median - 1`, where P(min = v_(k)) = C(m - 1 - k, n - 1) / C(m, n)
    for 0-based sorted k. At `n = m` it is the pool's minimum against its median.
    """
    v = np.sort(_as_array(values))
    m = v.size
    if not 1 <= n <= m:
        raise ValueError(f"n must be between 1 and {m}")
    k = np.arange(m)
    prob = np.array([comb(m - 1 - i, n - 1) for i in k], dtype=float) / comb(m, n)
    return float(np.dot(prob, v) / np.median(v) - 1.0)


_WILCOXON_BLOCK = 50  # simulated comparisons per scipy call in runs_needed


def runs_needed(
    noise_values: Sequence[float],
    effect: float,
    threshold: float,
    power: float = 0.8,
    max_pairs: int = 200,
    trials: int = 2000,
    alpha: float = ALPHA,
    seed: int = 0,
) -> int | None:
    """Smallest number of pairs giving a *real* verdict with probability >= `power`.

    Simulates B = A × (1 + effect) with independent class-A noise on both sides, drawn from
    `noise_values` (the unperturbed-design runs of one case). Conservative: real pairs share
    part of their noise, which this ignores. Returns None if `max_pairs` is not enough.
    Single-metric test: pass alpha / 3 to account for Holm over three metrics in the worst case.
    """
    rng = np.random.default_rng(seed)
    pool = _as_array(noise_values)
    for n in range(MIN_PAIRS, max_pairs + 1):
        a = rng.choice(pool, size=(trials, n))
        b = rng.choice(pool, size=(trials, n)) * (1.0 + effect)
        d = b / a - 1.0
        medians = np.median(d, axis=1)
        # In blocks: with ties or zeros and few pairs, scipy's exact (permutation) p-value
        # enumerates every sign flip for all rows at once (~11 GB for 2000 rows of 13 pairs).
        p = np.concatenate(
            [
                wilcoxon(block, axis=1, zero_method="wilcox", alternative="two-sided").pvalue
                for block in np.array_split(d, -(-trials // _WILCOXON_BLOCK))
            ]
        )
        consistency = np.mean(np.sign(d) == np.sign(medians)[:, None], axis=1)
        real = (p < alpha) & (consistency >= MIN_SIGN_CONSISTENCY) & (np.abs(medians) > threshold)
        if real.mean() >= power:
            return n
    return None


# --- Uncertainty of the thresholds and of the null tuner --------------------------------------
#
# A pool has few runs (reference + 10) and its 110 ordered pairs are not independent, so
# intervals resample the runs, not the pairs. The ordinary bootstrap draws runs with replacement:
# a run drawn twice adds pairs with Δ = 0 that no real comparison has, biasing T down. The
# Bayesian bootstrap gives each run a Dirichlet(1, ..., 1) weight instead and each pair i != j the
# weight w_i w_j: every run stays in, no zero pairs appear, and T is the weighted quantile. Like
# every bootstrap it cannot go beyond the largest observed difference, so its upper bound is
# optimistic for n = 11; `subsample_thresholds` and `gaussian_interval` are the cross-checks.


def _weighted_quantile(x: np.ndarray, w: np.ndarray, q: float) -> np.ndarray:
    """Quantile `q` of the sorted values `x` (shape (k,)) under each row of weights `w` (shape
    (B, k)), interpolated as numpy's default (Hyndman-Fan type 7), which it equals for equal
    weights: the value at sorted position j has plotting position (S_j - w_j) / (W - w_last)."""
    cum = np.cumsum(w, axis=1)
    pos = (cum - w) / (cum[:, -1:] - w[:, -1:])
    idx = np.clip((pos <= q).sum(axis=1) - 1, 0, x.size - 2)
    rows = np.arange(w.shape[0])
    p0, p1 = pos[rows, idx], pos[rows, idx + 1]
    frac = np.clip((q - p0) / np.where(p1 > p0, p1 - p0, 1.0), 0.0, 1.0)
    return x[idx] + frac * (x[idx + 1] - x[idx])


def dirichlet_weights(n: int, resamples: int = BOOTSTRAP_RESAMPLES, seed: int = 0) -> np.ndarray:
    """Bayesian-bootstrap weights of `n` runs, one row per resample."""
    return np.random.default_rng(seed).dirichlet(np.ones(n), size=resamples)


def bootstrap_thresholds(
    values: Sequence[float], weights: np.ndarray, quantile: float = NOISE_QUANTILE
) -> np.ndarray:
    """T of each Bayesian-bootstrap resample (`weights`: one row of run weights each)."""
    arr = _as_array(values)
    if weights.shape[1] != arr.size:
        raise ValueError("one weight per run is required")
    off = ~np.eye(arr.size, dtype=bool)
    d = np.abs(arr[:, None] / arr[None, :] - 1.0)[off]
    pair_w = (weights[:, :, None] * weights[:, None, :])[:, off]
    order = np.argsort(d, kind="stable")
    return _weighted_quantile(d[order], pair_w[:, order], quantile)


def bootstrap_null_tuner(values: Sequence[float], n: int, weights: np.ndarray) -> np.ndarray:
    """`null_tuner(values, n)` of each Bayesian-bootstrap resample: best of `n` draws from the
    weighted runs, against their weighted median."""
    if n < 1:
        raise ValueError("n must be >= 1")
    arr = _as_array(values)
    order = np.argsort(arr, kind="stable")
    v, w = arr[order], weights[:, order]
    survival = np.cumsum(w[:, ::-1], axis=1)[:, ::-1] ** n  # P(min >= v_k)
    prob_min = survival - np.concatenate([survival[:, 1:], np.zeros((w.shape[0], 1))], axis=1)
    return prob_min @ v / _weighted_quantile(v, w, 0.5) - 1.0


def subsample_thresholds(
    values: Sequence[float], size: int = SUBSAMPLE_SIZE, quantile: float = NOISE_QUANTILE
) -> np.ndarray:
    """T of every subset of `size` runs (exact, no randomness; 165 subsets of 8 out of 11).

    Smaller pools than the real one, so their spread overstates the uncertainty of T at n."""
    arr = _as_array(values)
    if not 2 <= size <= arr.size:
        raise ValueError(f"subset size must be between 2 and {arr.size}")
    return np.array(
        [noise_threshold(arr[list(c)], quantile) for c in combinations(range(arr.size), size)]
    )


def gaussian_interval(threshold: float, n: int, level: float = CI_LEVEL) -> tuple[float, float]:
    """Interval of T if the runs were Gaussian: T is then proportional to their standard
    deviation, whose interval with n - 1 degrees of freedom scales T by
    sqrt((n - 1) / chi2_{1 - a/2}) .. sqrt((n - 1) / chi2_{a/2}) (n = 11: x0.70 .. x1.75)."""
    a = 1 - level
    return (
        threshold * float(np.sqrt((n - 1) / chi2.ppf(1 - a / 2, n - 1))),
        threshold * float(np.sqrt((n - 1) / chi2.ppf(a / 2, n - 1))),
    )


def interval(samples: np.ndarray, level: float = CI_LEVEL) -> tuple[float, float]:
    """Percentile interval of resampled values."""
    a = (1 - level) / 2
    lo, hi = np.quantile(samples, [a, 1 - a])
    return float(lo), float(hi)
