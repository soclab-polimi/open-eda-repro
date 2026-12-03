"""Uncertainty of the E2 noise thresholds and of the null tuner (TCAD revision, P1).

`T` is the 95th percentile of |Δ_null| over the pairs of 11 runs (reference + 10); the pairs are
not independent, so its intervals resample the runs (`stats.bootstrap_thresholds`, Bayesian
bootstrap). Per case and metric, each class-A type (`seed`, `rename`, `reorder`) gets its own
resamples; `T_design`, `T_low` and `T_high` are recomputed in every resample from the types'
values (max of the RTL types; min and max of design and seed), so their intervals keep the
max/min structure of the point estimates. The reference run belongs to every type's pool and
is weighted independently in each: a small approximation that makes the intervals of the
combined thresholds slightly too narrow.

Each type also gets the exact subsampling range (every subset of 8 of the 11 runs) and the
Gaussian interval, the two checks on the bootstrap's optimistic upper bound. `G10_*` is the
null tuner with 10 runs of the group's noisiest type, as in `noise.analyze`.

The intervals feed the sensitivity of the verdicts: `campaign claims`, `paired` and
`runs-needed` accept `--noise-ci` and recompute groups and verdicts with every threshold at the
low and at the high end of its interval.

`pool_check_rows` (P3) checks the intervals on larger seed pools (`E2-pool.yaml`, 41 runs):
the threshold of the whole pool against the 11-run intervals of `noise-ci`, the coverage of the
bootstrap interval over random 11-run pools drawn from it, and the null tuner observed directly
as the best of N distinct runs.
"""

from __future__ import annotations

import csv
import hashlib
from pathlib import Path
from typing import Any

import numpy as np

from eda_repro.campaign import Trial
from eda_repro.metrics import PRIMARY_METRICS
from eda_repro.noise import CLAIM_METRICS, metric_values
from eda_repro.perturbations import RTL_KINDS
from eda_repro.stats import (
    BOOTSTRAP_RESAMPLES,
    POOL_SIZE,
    POOL_SUBSETS,
    SUBSAMPLE_SIZE,
    best_of_subset,
    bootstrap_null_tuner,
    bootstrap_thresholds,
    dirichlet_weights,
    gaussian_interval,
    interval,
    noise_threshold,
    null_tuner,
    subsample_thresholds,
)

KINDS = ("seed", *RTL_KINDS)
NULL_TUNER_N = 10
BOUNDS = ("lo", "hi")
BEST_OF = (2, 5, 10, 20, 40)
POOL_METRICS = (*PRIMARY_METRICS, *CLAIM_METRICS)


def _seed(*key: str) -> int:
    """Resample seed of one pool, fixed by its name so that results do not depend on order."""
    return int.from_bytes(hashlib.sha256("/".join(key).encode()).digest()[:8], "little")


def _put(row: dict[str, Any], name: str, point: float | None, samples: np.ndarray | None):
    row[name] = point
    lo, hi = interval(samples) if samples is not None else (None, None)
    row[f"{name}_lo"], row[f"{name}_hi"] = lo, hi


def threshold_ci_rows(
    trials: list[Trial], root: Path, resamples: int = BOOTSTRAP_RESAMPLES
) -> list[dict[str, Any]]:
    """One row per case and metric: each threshold and G(10) with its interval."""
    rows = []
    for key, kinds in metric_values(trials, root).items():
        flow, technology, design, metric = key
        row: dict[str, Any] = {
            "flow": flow,
            "technology": technology,
            "design": design,
            "metric": metric,
            "primary": metric in PRIMARY_METRICS,
        }
        points, samples, weights = {}, {}, {}
        for kind in KINDS:
            values = sorted(kinds.get(kind, []))  # order-free resamples
            row[f"n_{kind}"] = len(values)
            if len(values) < 2:
                _put(row, f"T_{kind}", None, None)
                for col in ("sub_lo", "sub_hi", "gauss_lo", "gauss_hi"):
                    row[f"T_{kind}_{col}"] = None
                continue
            weights[kind] = dirichlet_weights(len(values), resamples, _seed(*key, kind))
            points[kind] = noise_threshold(values)
            samples[kind] = bootstrap_thresholds(values, weights[kind])
            _put(row, f"T_{kind}", points[kind], samples[kind])
            if len(values) > SUBSAMPLE_SIZE:
                sub = interval(subsample_thresholds(values))
            else:
                sub = (None, None)
            row[f"T_{kind}_sub_lo"], row[f"T_{kind}_sub_hi"] = sub
            row[f"T_{kind}_gauss_lo"], row[f"T_{kind}_gauss_hi"] = gaussian_interval(
                points[kind], len(values)
            )
        rtl = [k for k in RTL_KINDS if k in points]
        design_t = max(points[k] for k in rtl) if rtl else None
        design_s = np.max([samples[k] for k in rtl], axis=0) if rtl else None
        _put(row, "T_design", design_t, design_s)
        groups = [
            (t, s)
            for t, s in ((design_t, design_s), (points.get("seed"), samples.get("seed")))
            if t is not None
        ]
        if groups:
            _put(row, "T_low", min(t for t, _ in groups), np.min([s for _, s in groups], axis=0))
            _put(row, "T_high", max(t for t, _ in groups), np.max([s for _, s in groups], axis=0))
        else:
            _put(row, "T_low", None, None)
            _put(row, "T_high", None, None)
        noisiest = {"seed": "seed" if "seed" in points else None}
        noisiest["design"] = max((points[k], k) for k in rtl)[1] if rtl else None
        for group, kind in noisiest.items():
            if kind is None:
                _put(row, f"G{NULL_TUNER_N}_{group}", None, None)
                continue
            values = sorted(kinds[kind])
            _put(
                row,
                f"G{NULL_TUNER_N}_{group}",
                null_tuner(values, NULL_TUNER_N),
                bootstrap_null_tuner(values, NULL_TUNER_N, weights[kind]),
            )
        rows.append(row)
    return rows


def pool_check_rows(
    trials: list[Trial],
    root: Path,
    ci: dict[tuple, dict[str, float | None]] | None = None,
    pool_size: int = POOL_SIZE,
    subsets: int = POOL_SUBSETS,
    resamples: int = BOOTSTRAP_RESAMPLES,
) -> list[dict[str, Any]]:
    """One row per case and metric (primary, then the claims metric) of a seed pool larger
    than `pool_size`.

    - `T_full`: T of the whole pool (reference included) with its bootstrap interval.
    - `T_pool_*`: T of `subsets` random pools of `pool_size` runs; `coverage` is the share of
      them whose bootstrap interval contains `T_full` (nominal `CI_LEVEL`).
    - With `ci` (from `noise-ci` on the smaller campaign): its `T_seed`, whether its
      bootstrap, subsampling and Gaussian intervals contain `T_full`, and its G(10).
    - `G10_full`: the null tuner on the whole pool; `best_N`: the best of N distinct runs
      (`stats.best_of_subset`); `best_all`: the pool's minimum against its median.
    """
    rows = []
    for key, kinds in metric_values(trials, root).items():
        if key[3] not in POOL_METRICS or len(kinds.get("seed", [])) <= pool_size:
            continue
        values = np.sort(kinds["seed"])
        n = values.size
        flow, technology, design, metric = key
        row: dict[str, Any] = {
            "flow": flow,
            "technology": technology,
            "design": design,
            "metric": metric,
            "runs": n,
        }
        t_full = noise_threshold(values)
        _put(
            row,
            "T_full",
            t_full,
            bootstrap_thresholds(values, dirichlet_weights(n, resamples, _seed(*key, "full"))),
        )
        rng = np.random.default_rng(_seed(*key, "pools"))
        pool_weights = dirichlet_weights(pool_size, resamples, _seed(*key, "pool"))
        points, covered = [], 0
        for _ in range(subsets):
            pool = np.sort(rng.choice(values, pool_size, replace=False))
            points.append(noise_threshold(pool))
            lo, hi = interval(bootstrap_thresholds(pool, pool_weights))
            covered += lo <= t_full <= hi
        row["T_pool_p05"], row["T_pool_median"], row["T_pool_p95"] = (
            float(q) for q in np.quantile(points, [0.05, 0.5, 0.95])
        )
        row["coverage"] = covered / subsets
        small = (ci or {}).get(key, {})
        row["T_ci"] = small.get("T_seed")
        for name, (lo, hi) in {
            "boot": ("T_seed_lo", "T_seed_hi"),
            "sub": ("T_seed_sub_lo", "T_seed_sub_hi"),
            "gauss": ("T_seed_gauss_lo", "T_seed_gauss_hi"),
        }.items():
            lo, hi = small.get(lo), small.get(hi)
            row[f"T_ci_{name}_lo"], row[f"T_ci_{name}_hi"] = lo, hi
            row[f"covered_{name}"] = None if lo is None or hi is None else lo <= t_full <= hi
        for col in ("", "_lo", "_hi"):
            row[f"G{NULL_TUNER_N}_ci{col}"] = small.get(f"G{NULL_TUNER_N}_seed{col}")
        row[f"G{NULL_TUNER_N}_full"] = null_tuner(values, NULL_TUNER_N)
        for size in BEST_OF:
            row[f"best_{size}"] = best_of_subset(values, size) if size <= n else None
        row["best_all"] = best_of_subset(values, n)
        rows.append(row)
    return rows


def load_ci(path: Path) -> dict[tuple, dict[str, float | None]]:
    """(flow, technology, design, metric) -> the numeric columns of `campaign noise-ci --csv`."""

    def number(value: str) -> float | None:
        return float(value) if value not in ("", None) else None

    with path.open(newline="") as f:
        return {
            (r["flow"], r["technology"], r["design"], r["metric"]): {
                k: number(v) for k, v in r.items() if k.startswith(("T_", "G"))
            }
            for r in csv.DictReader(f)
        }
