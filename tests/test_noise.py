import json

import pytest

from eda_repro import campaign as camp
from eda_repro.noise import analyze

SPEC = """
campaign: e2
groups:
  - condition: L0
    flow: orfs
    cases: {sky130: [gcd]}
  - condition: E2
    flow: orfs
    reference: L0
    perturbations:
      [seed:2..4, rename:1..2, clock:-0.01, clock:+0.01, utilization:-1, utilization:+1]
    cases: {sky130: [gcd]}
"""


def write(run_dir, period, area, power=1.0, drc=True):
    run_dir.mkdir(parents=True)
    (run_dir / "run.json").write_text(
        json.dumps(
            {
                "artifacts": [],
                "metrics": {
                    "primary": {
                        "effective_clock_period": period,
                        "stdcell_area": area,
                        "total_power": power,
                    },
                    "secondary": {"wirelength": 1000 * period},
                },
                "outcome": {"drc_clean": drc, "lvs_clean": None},
            }
        )
    )


def test_analyze_case(tmp_path):
    (tmp_path / "spec.yaml").write_text(SPEC)
    trials = camp.load_spec(tmp_path / "spec.yaml")
    values = {
        "none": 2.0,
        "seed-002": 2.02,
        "seed-003": 1.98,
        "seed-004": 2.0,
        "rename-001": 2.05,  # beyond the 1% R4 margin: one flip
        "rename-002": 2.0,
        "clock-0.01": 1.98,
        "clock+0.01": 2.02,
        "utilization-1": 2.0,
        "utilization+1": 2.0,
    }
    for t in trials:
        write(t.path(tmp_path), values[t.perturbation.id], 100.0)
    rows = {r["metric"]: r for r in analyze([t for t in trials if t.condition == "E2"], tmp_path)}
    period = rows["effective_clock_period"]
    assert period["completed"] == 9
    assert period["n_seed"] == 3 and period["T_seed"] > 0
    assert period["n_design"] == 2 and period["T"] == period["T_design"] > period["T_seed"]
    assert period["T_design"] == period["T_rename"] and period["T_design_type"] == "rename"
    assert period["T_source"] == "design" and period["T_all"] is not None
    assert period["S_clock"] == pytest.approx(1.0)
    assert period["p_eq_clock_design"] == pytest.approx(period["T_design"])
    assert period["p_eq_clock_seed"] == pytest.approx(period["T_seed"])
    assert period["null_tuner_seed_10"] < 0
    assert period["R4_flips_design_1%"] == 1 and period["R4_flips_design_5%"] == 0
    assert period["R4_flips_seed_1%"] == 0
    assert period["rename_runs"] == 2
    wl = rows["wirelength"]
    assert wl["primary"] is False and wl["T_design"] == pytest.approx(period["T_design"])
    area = rows["stdcell_area"]
    assert area["T"] == 0 and area["S_clock"] == pytest.approx(0.0)


def test_seed_only_case_uses_t_seed(tmp_path):
    (tmp_path / "spec.yaml").write_text(SPEC.replace("rename:1..2, ", ""))
    trials = camp.load_spec(tmp_path / "spec.yaml")
    for t in trials:
        write(t.path(tmp_path), 2.0 + 0.01 * t.perturbation.seed, 100.0)
    rows = analyze([t for t in trials if t.condition == "E2"], tmp_path)
    assert rows[0]["T_design"] is None and rows[0]["T"] == rows[0]["T_seed"]
    assert rows[0]["T_source"] == "seed"


def test_rtl_changed(tmp_path):
    from eda_repro.noise import rtl_changed

    for d, text in (("rtl", "b"), ("original", "a")):
        (tmp_path / "inputs" / d).mkdir(parents=True)
        (tmp_path / "inputs" / d / "x.v").write_text(text)
        (tmp_path / "inputs" / d / "y.v").write_text("same")
    record = {"make_variables": {"VERILOG_FILES": "/inputs/rtl/y.v /inputs/rtl/x.v"}}
    assert rtl_changed(tmp_path, record) == {"files_changed": 1, "files": 2, "order_changed": True}


def test_run_rows(tmp_path):
    (tmp_path / "spec.yaml").write_text(SPEC)
    trials = camp.load_spec(tmp_path / "spec.yaml")
    for t in trials:
        write(t.path(tmp_path), 2.05 if t.perturbation.id == "rename-001" else 2.0, 100.0)
    rows = {r["perturbation"]: r for r in camp.run_rows(trials, tmp_path)}
    r = rows["rename-001"]
    assert r["kind"] == "rename" and r["condition"] == "E2"
    assert r["effective_clock_period"] == 2.05 and r["effective_clock_period_ref"] == 2.0
    assert r["effective_clock_period_delta"] == pytest.approx(0.025)
    assert r["wirelength_delta"] == pytest.approx(0.025)
    assert r["timing_pass_1%"] is False and r["timing_pass_5%"] is True
    assert r["same_pass_fail_1%"] is False and r["drc_clean"] is True
    assert rows["seed-002"]["stdcell_area_delta"] == 0


def test_orfs_stage():
    assert camp.orfs_stage("results/x/1_2_yosys.v") == "synth"
    assert camp.orfs_stage("results/x/5_1_grt.odb") == "grt"
    assert camp.orfs_stage("results/x/5_route.odb") == "route"
    assert camp.orfs_stage("results/x/6_final.gds") == "final"
    assert camp.orfs_stage("results/x/mem.json") is None


def test_runs_needed_rows(tmp_path, monkeypatch):
    from eda_repro import noise
    from eda_repro.noise import runs_needed_rows

    monkeypatch.setattr(noise, "MAX_PAIRS", 12)

    (tmp_path / "spec.yaml").write_text(SPEC)
    trials = camp.load_spec(tmp_path / "spec.yaml")
    periods = {"seed-002": 2.02, "seed-003": 1.98, "seed-004": 2.0}
    for t in trials:
        write(t.path(tmp_path), periods.get(t.perturbation.id, 2.0), 100.0)
    rows = runs_needed_rows([t for t in trials if t.condition == "E2"], tmp_path, (0.005, 0.05))
    by = {(r["metric"], r["group"]): r for r in rows}
    seed = by[("effective_clock_period", "seed")]
    assert seed["T"] > 0.005 and seed["pairs_0.5%"] == "below_T"
    assert isinstance(seed["pairs_5.0%"], int)
    assert seed["detect_0.5%"] != "below_T"  # detection has no threshold
    assert seed["T_high"] == seed["T"]  # the RTL variants have no clock noise
    # Identical values: the pairs repeat one comparison.
    assert by[("stdcell_area", "design")]["pairs_0.5%"] == "not_testable"
    assert by[("effective_clock_period", "design")]["T_high"] == seed["T"]


def test_stage_rows():
    def run(kind, stages, different, delta=0.0):
        row = {"flow": "orfs", "kind": kind, "different": "; ".join(different)}
        row |= {f"stage_{s}": ("differs" if s in stages else "same") for s in camp.STAGES}
        return row | {f"{m}_delta": delta for m in camp.PRIMARY_METRICS}

    later = ("place", "cts", "grt", "route", "final")
    rows = {
        r["kind"]: r
        for r in camp.stage_rows(
            [
                run("seed", later, ["3_3_place_gp.odb", "6_final.def"], 0.01),
                run("seed", ("synth", *later), ["1_synth.odb", "6_final.def"], 0.01),
                run("reorder", ("synth", "final"), ["1_2_yosys.v", "6_final.odb"]),
            ]
        )
    }
    assert rows["seed"]["synth"] == 0 and rows["seed"]["hierarchical_odb"] == 1
    assert rows["seed"]["place"] == 2 and rows["seed"]["metrics"] == 2
    assert rows["reorder"]["synth"] == 1 and rows["reorder"]["final_views"] == 0
    assert rows["reorder"]["metrics"] == 0
