import pytest
from test_noise import write

from eda_repro import campaign as camp
from eda_repro.paired import load_thresholds, paired_rows

SPEC = """
campaign: e2
groups:
  - condition: L0
    flow: orfs
    cases: {sky130: [gcd]}
  - condition: E2
    flow: orfs
    reference: L0
    perturbations: [seed:2..11]
    cases: {sky130: [gcd]}
  - condition: B
    flow: orfs
    reference: L0
    variables: {GPL_TIMING_DRIVEN: "0"}
    perturbations: [none, seed:2..11]
    cases: {sky130: [gcd]}
"""


def _write_runs(tmp_path, trials, scale=0.001):
    for t in trials:
        seed = t.perturbation.seed if t.perturbation.kind == "seed" else 1
        noise = scale * (seed % 3 - 1)  # equal in A and B: the pairs cancel it
        period = 2.0 * (1 + noise) * (1.03 if t.condition == "B" else 1.0)  # B: 3% slower
        area = 100.0 * (1 + noise) * (1.001 if t.condition == "B" else 1.0)  # B: +0.1%
        write(t.path(tmp_path), period, area)


def test_paired_rows(tmp_path):
    (tmp_path / "spec.yaml").write_text(SPEC)
    trials = camp.load_spec(tmp_path / "spec.yaml")
    _write_runs(tmp_path, trials)
    (tmp_path / "noise.csv").write_text(
        "flow,technology,design,metric,T_seed,T_design\n"
        "orfs,sky130,gcd,effective_clock_period,0.01,0.05\n"
        "orfs,sky130,gcd,stdcell_area,0.01,\n"
        "orfs,sky130,gcd,total_power,0.01,\n"
    )
    rows = paired_rows(
        trials,
        tmp_path,
        "E2",
        load_thresholds(tmp_path / "noise.csv"),
    )
    by = {r["metric"]: r for r in rows}
    assert {r["condition"] for r in rows} == {"B"} and {r["kind"] for r in rows} == {"seed"}
    assert by["stdcell_area"]["pairs"] == 10
    clock = by["effective_clock_period"]
    assert clock["verdict_kind"] == "real"  # 3% > T_seed = 1%
    assert clock["verdict"] == "detectable_below_noise"  # 3% < T_high = T_design = 5%
    assert clock["T_high"] == 0.05 and clock["T_kind"] == 0.01
    assert clock["single_run_delta"] == pytest.approx(0.03)
    assert by["stdcell_area"]["verdict"] == "detectable_below_noise"  # 0.1% < T = 1%
    assert by["total_power"]["verdict"] == "not_testable"  # power = 1.0 in every run
    assert by["wirelength"]["T_high"] == 0.0  # no threshold in the table
    assert clock["variables"] == "GPL_TIMING_DRIVEN=0"


def test_paired_rows_identical_a_runs_are_not_testable(tmp_path):
    (tmp_path / "spec.yaml").write_text(SPEC)
    trials = camp.load_spec(tmp_path / "spec.yaml")
    _write_runs(tmp_path, trials, scale=0.0)  # every A run gives the same values
    (tmp_path / "noise.csv").write_text("flow,technology,design,metric,T_seed,T_design\n")
    rows = paired_rows(trials, tmp_path, "E2", load_thresholds(tmp_path / "noise.csv"))
    by = {r["metric"]: r for r in rows}
    assert by["effective_clock_period"]["verdict_kind"] == "real"
    assert {r["verdict"] for r in rows} == {"not_testable"}


def test_paired_rows_with_threshold_intervals(tmp_path):
    (tmp_path / "spec.yaml").write_text(SPEC)
    trials = camp.load_spec(tmp_path / "spec.yaml")
    _write_runs(tmp_path, trials)
    (tmp_path / "noise.csv").write_text(
        "flow,technology,design,metric,T_seed,T_design\n"
        "orfs,sky130,gcd,effective_clock_period,0.01,0.05\n"
    )
    key = ("orfs", "sky130", "gcd", "effective_clock_period")
    ci = {key: {"T_high_lo": 0.02, "T_high_hi": 0.08}}
    rows = paired_rows(trials, tmp_path, "E2", load_thresholds(tmp_path / "noise.csv"), ci)
    clock = next(r for r in rows if r["metric"] == "effective_clock_period")
    assert clock["verdict"] == "detectable_below_noise"
    assert clock["verdict_lo"] == "real" and clock["verdict_hi"] == "detectable_below_noise"
    assert clock["median_lo"] <= clock["median_delta"] <= clock["median_hi"]
    assert clock["median_coverage"] > 0.95
    area = next(r for r in rows if r["metric"] == "stdcell_area")
    assert area["T_high_lo"] == 0.0  # no interval for this metric
    assert next(r for r in rows if r["metric"] == "total_power")["verdict_lo"] == "not_testable"
