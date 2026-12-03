import pytest
from test_noise import SPEC, write

from eda_repro import campaign as camp
from eda_repro.noise import analyze
from eda_repro.uncertainty import load_ci, threshold_ci_rows


def _runs(tmp_path):
    (tmp_path / "spec.yaml").write_text(SPEC)
    trials = camp.load_spec(tmp_path / "spec.yaml")
    values = {"none": 2.0, "seed-002": 2.02, "seed-003": 1.98, "seed-004": 2.01}
    values |= {"rename-001": 2.1, "rename-002": 2.0}
    for t in trials:
        write(t.path(tmp_path), values.get(t.perturbation.id, 2.0), 100.0)
    return [t for t in trials if t.condition == "E2"]


def test_threshold_ci_rows(tmp_path):
    trials = _runs(tmp_path)
    rows = {r["metric"]: r for r in threshold_ci_rows(trials, tmp_path, resamples=500)}
    noise = {r["metric"]: r for r in analyze(trials, tmp_path)}
    clock = rows["effective_clock_period"]
    for q in ("T_seed", "T_rename", "T_design"):
        assert clock[q] == pytest.approx(noise["effective_clock_period"][q])
        assert clock[f"{q}_lo"] <= clock[q] <= clock[f"{q}_hi"]
    assert clock["T_high"] == pytest.approx(max(clock["T_seed"], clock["T_design"]))
    assert clock["T_low"] == pytest.approx(min(clock["T_seed"], clock["T_design"]))
    assert clock["G10_seed"] == pytest.approx(noise["effective_clock_period"]["null_tuner_seed_10"])
    assert clock["T_seed_sub_lo"] is None  # 4 values: no subsets of 8
    assert clock["n_seed"] == 4 and clock["n_reorder"] == 0 and clock["T_reorder"] is None
    area = rows["stdcell_area"]  # 100 in every run
    assert area["T_high"] == area["T_high_lo"] == area["T_high_hi"] == 0.0


def test_threshold_ci_rows_are_reproducible_and_loadable(tmp_path):
    import csv

    trials = _runs(tmp_path)
    a = threshold_ci_rows(trials, tmp_path, resamples=200)
    b = threshold_ci_rows(list(reversed(trials)), tmp_path, resamples=200)
    key = lambda r: r["metric"]  # noqa: E731
    assert sorted(a, key=key) == sorted(b, key=key)
    path = tmp_path / "ci.csv"
    with path.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(a[0]))
        w.writeheader()
        w.writerows(a)
    ci = load_ci(path)
    clock = ci[("orfs", "sky130", "gcd", "effective_clock_period")]
    assert clock["T_high_hi"] == pytest.approx(
        next(r for r in a if r["metric"] == "effective_clock_period")["T_high_hi"]
    )


POOL_SPEC = """
campaign: e2
groups:
  - condition: L0
    flow: orfs
    cases: {sky130: [gcd]}
  - condition: E2
    flow: orfs
    reference: L0
    perturbations: [seed:2..15]
    cases: {sky130: [gcd]}
"""


def test_pool_check_rows(tmp_path):
    import numpy as np

    from eda_repro.stats import noise_threshold
    from eda_repro.uncertainty import pool_check_rows

    (tmp_path / "spec.yaml").write_text(POOL_SPEC)
    trials = camp.load_spec(tmp_path / "spec.yaml")
    periods = {}
    for i, t in enumerate(trials):
        periods[t.perturbation.id] = 2.0 + 0.01 * ((7 * i) % 15) + (0.3 if i == 9 else 0)
        write(t.path(tmp_path), periods[t.perturbation.id], 100.0)
    e2 = [t for t in trials if t.condition == "E2"]
    ci = {
        ("orfs", "sky130", "gcd", "effective_clock_period"): {
            "T_seed": 0.01,
            "T_seed_lo": 0.005,
            "T_seed_hi": 0.02,
            "T_seed_sub_lo": None,
            "T_seed_sub_hi": None,
            "T_seed_gauss_lo": 0.007,
            "T_seed_gauss_hi": 1.0,
            "G10_seed": -0.01,
            "G10_seed_lo": -0.02,
            "G10_seed_hi": -0.005,
        }
    }
    rows = pool_check_rows(e2, tmp_path, ci, pool_size=11, subsets=50, resamples=200)
    by_metric = {r["metric"]: r for r in rows}
    clock = by_metric["effective_clock_period"]
    values = sorted(periods.values())
    assert clock["runs"] == 15
    assert clock["T_full"] == pytest.approx(noise_threshold(values))
    assert 0 <= clock["coverage"] <= 1
    assert clock["T_pool_p05"] <= clock["T_pool_median"] <= clock["T_pool_p95"]
    assert clock["covered_boot"] is False and clock["covered_gauss"] is True
    assert clock["covered_sub"] is None and clock["G10_ci"] == -0.01
    assert clock["best_all"] == pytest.approx(min(values) / np.median(values) - 1)
    assert clock["best_20"] is None and clock["best_10"] < clock["best_2"] < 0
    assert by_metric["wirelength"]["T_full"] == pytest.approx(clock["T_full"])  # 1000 x period
    area = by_metric["stdcell_area"]  # 100 everywhere, no ci row
    assert area["T_full"] == 0.0 and area["coverage"] == 1.0 and area["T_ci"] is None
    again = pool_check_rows(
        list(reversed(e2)), tmp_path, ci, pool_size=11, subsets=50, resamples=200
    )
    assert again == rows
    assert pool_check_rows(e2, tmp_path, ci, pool_size=15, subsets=5, resamples=10) == []
