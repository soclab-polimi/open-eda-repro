import json
from pathlib import Path

import pytest

from eda_repro import campaign as camp

SPEC = """
campaign: test
groups:
  - condition: L0
    flow: orfs
    reps: 3
    cases: {sky130: [gcd], nangate45: [aes]}
  - condition: L0
    flow: librelane
    reps: 2
    cases: {sky130: [gcd]}
  - condition: L0-unseeded
    flow: orfs
    reps: 2
    perturbations: [unseeded]
    reference_perturbation: unseeded
    cases: {sky130: [gcd]}
"""


def spec(tmp_path, text=SPEC):
    path = tmp_path / "spec.yaml"
    path.write_text(text)
    return path


def write_run(run_dir: Path, period=2.0, area=100.0, gds="g", drc=True):
    run_dir.mkdir(parents=True)
    record = {
        "returncode": 0,
        "wall_time_s": 10.0,
        "artifacts": [{"path": "6_final.gds", "raw": gds, "normalized": gds}],
        "metrics": {
            "primary": {
                "effective_clock_period": period,
                "stdcell_area": area,
                "total_power": 1.0,
            }
        },
        "outcome": {"drc_clean": drc, "lvs_clean": None},
    }
    (run_dir / "run.json").write_text(json.dumps(record))


def test_expand_and_paths(tmp_path):
    trials = camp.load_spec(spec(tmp_path))
    assert len(trials) == 3 + 3 + 2 + 2
    t = trials[0]
    assert t.path(tmp_path) == tmp_path / "test/L0/orfs/sky130/gcd/none/rep-01"
    assert t.is_reference
    unseeded = [x for x in trials if x.condition == "L0-unseeded"]
    assert unseeded[1].reference_path(tmp_path) == unseeded[0].path(tmp_path)


@pytest.mark.parametrize(
    "bad",
    [
        "campaign: x\ngroups: [{condition: a, flow: other, cases: {sky130: [gcd]}}]",
        "campaign: x\ngroups: [{condition: a, flow: librelane, perturbations: ['seed:2'],"
        " cases: {sky130: [gcd]}}]",
        "campaign: x\ngroups: [{condition: a, flow: orfs, reference: b, cases: {sky130: [gcd]}}]",
        "campaign: x\ngroups: [{condition: a, flow: orfs, perturbations: ['seed:2'],"
        " cases: {sky130: [gcd]}}]",
        "campaign: x\ngroups: [{condition: a, flow: orfs, cases: {sky130: [gcd]}},"
        " {condition: a, flow: orfs, cases: {sky130: [gcd]}}]",
    ],
)
def test_invalid_specs(tmp_path, bad):
    with pytest.raises(camp.CampaignError):
        camp.load_spec(spec(tmp_path, bad))


def test_run_campaign_skips_done_and_runs_references_first(tmp_path):
    trials = camp.load_spec(spec(tmp_path))
    write_run(trials[0].path(tmp_path))
    partial = trials[1].path(tmp_path)
    partial.mkdir(parents=True)
    order = []

    def run_one(t):
        order.append(t)
        if t.design == "aes" and t.rep == 2:
            raise RuntimeError("boom")
        assert not t.path(tmp_path).exists()  # interrupted trials are set aside by run_trial
        return {"returncode": 0, "metrics": {}}

    camp.set_aside(partial)
    results = camp.run_campaign(trials, tmp_path, run_one, jobs=1, log=lambda _: None)
    assert len(results) == len(trials) - 1
    refs = [t.is_reference for t in order]
    assert refs == sorted(refs, reverse=True)
    assert any(r is None for _, r in results)
    assert list(partial.parent.glob("rep-02.interrupted-*"))


def test_summary_strengths(tmp_path):
    trials = [t for t in camp.load_spec(spec(tmp_path)) if t.flow == "orfs"]
    by_case = {}
    for t in trials:
        by_case.setdefault((t.condition, t.design), []).append(t)
    gcd = by_case[("L0", "gcd")]
    for t in gcd:
        write_run(t.path(tmp_path))  # identical: R1
    aes = by_case[("L0", "aes")]
    write_run(aes[0].path(tmp_path))
    write_run(aes[1].path(tmp_path), gds="x")  # same metrics, different file: R2
    write_run(aes[2].path(tmp_path), period=2.03, gds="y")  # beyond 1% but within 5%
    unseeded = by_case[("L0-unseeded", "gcd")]
    write_run(unseeded[0].path(tmp_path))

    rows = {
        (r["condition"], r["design"]): r
        for r in camp.summary_rows(camp.summarize(trials, tmp_path))
    }
    assert rows[("L0", "gcd")]["strength"] == "R1"
    aes_row = rows[("L0", "aes")]
    assert aes_row["strength"] == "none (R3 pending T)"
    assert aes_row["R2_same_metrics"] == 2 and aes_row["R4_same_1%"] == 2
    assert aes_row["R4_same_5%"] == 3
    assert aes_row["max_abs_delta_effective_clock_period"] == pytest.approx(0.015)
    assert "6_final.gds x2" in aes_row["first_divergence"]
    assert rows[("L0-unseeded", "gcd")]["strength"] == "incomplete"


def test_l0_spec_is_valid():
    trials = camp.load_spec(Path("experiments/01-determinism/L0.yaml"))
    assert len(trials) == 21 * 5 + 7 * 5 + 2 * 5
    assert len({t.path(Path()) for t in trials}) == len(trials)


def test_interrupt_cancels_queue_and_calls_abort(tmp_path):
    trials = camp.load_spec(spec(tmp_path))
    aborted = []

    def collect_interrupt(*_):
        raise KeyboardInterrupt  # stands in for a signal arriving in the main thread
        yield

    real = camp._collect
    camp._collect = collect_interrupt
    try:
        with pytest.raises(KeyboardInterrupt):
            camp.run_campaign(
                trials,
                tmp_path,
                lambda t: {},
                jobs=2,
                log=lambda _: None,
                on_abort=lambda: aborted.append(True),
            )
    finally:
        camp._collect = real
    assert aborted == [True]


def test_external_reference(tmp_path):
    text = """
campaign: e2
groups:
  - condition: E2
    flow: orfs
    reference: e1/L0
    perturbations: ['seed:2']
    cases: {sky130: [gcd]}
  - condition: E2
    flow: orfs
    reference: e1/L0
    perturbations: ['clock:+0.01']
    cases: {sky130: [gcd]}
"""
    trials = camp.load_spec(spec(tmp_path, text))
    assert [t.path(tmp_path).parent.name for t in trials] == ["seed-002", "clock+0.01"]
    assert trials[0].reference_path(tmp_path) == tmp_path / "e1/L0/orfs/sky130/gcd/none/rep-01"


def test_perturbation_ranges():
    ps = camp.parse_perturbations(["seed:2..4", "rename:1..2", "clock:-0.01"])
    assert [p.id for p in ps] == [
        "seed-002",
        "seed-003",
        "seed-004",
        "rename-001",
        "rename-002",
        "clock-0.01",
    ]
    for bad in (["clock:1..2"], ["seed:a..b"], ["seed:2", "seed:2..3"]):
        with pytest.raises(camp.CampaignError):
            camp.parse_perturbations(bad)


def test_e2_spec_is_valid():
    trials = camp.load_spec(Path("experiments/02-intrinsic-noise/E2.yaml"))
    assert len(trials) == 586 + 60
    assert all(t.reference == "01-determinism/L0-seeded" for t in trials)
    l0 = {t.path(Path()) for t in camp.load_spec(Path("experiments/01-determinism/L0.yaml"))}
    assert {t.reference_path(Path()) for t in trials} <= l0
    nangate_aes = [t for t in trials if t.case == ("orfs", "nangate45", "aes")]
    assert not any(t.perturbation.kind == "utilization" for t in nangate_aes)


def test_l1_spec_is_valid():
    trials = camp.load_spec(Path("experiments/01-determinism/L1.yaml"))
    assert len(trials) == 4 * 3 * 3 + 4 * 3
    l0 = {t.path(Path()) for t in camp.load_spec(Path("experiments/01-determinism/L0.yaml"))}
    assert {t.reference_path(Path()) for t in trials} <= l0
    off = [t for t in trials if t.condition == "L1-aslr-off"]
    assert off and all(not t.process_state.aslr for t in off)
    assert all(t.process_state.env_padding == 1000 for t in trials if "padding" in t.condition)


def test_l3_spec_is_valid():
    trials = camp.load_spec(Path("experiments/01-determinism/L3.yaml"))
    assert len(trials) == 6 * 3 and all(t.executor == "native" for t in trials)
    l0 = {t.path(Path()) for t in camp.load_spec(Path("experiments/01-determinism/L0.yaml"))}
    assert {t.reference_path(Path()) for t in trials} <= l0


def test_platform_option(tmp_path):
    group = (
        "campaign: x\ngroups: [{{condition: a, flow: {}, platform: {}, cases: {{sky130: [gcd]}}}}]"
    )
    assert camp.load_spec(spec(tmp_path, group.format("librelane", "linux/arm64")))[0].platform == (
        "linux/arm64"
    )
    for flow, plat in (("orfs", "linux/arm64"), ("librelane", "linux/riscv64")):
        with pytest.raises(camp.CampaignError):
            camp.load_spec(spec(tmp_path, group.format(flow, plat)))


def test_l4_spec_is_valid():
    trials = camp.load_spec(Path("experiments/01-determinism/L4-mac.yaml"))
    assert len(trials) == 4 * 3 + 2 * 3
    l0 = {t.path(Path()) for t in camp.load_spec(Path("experiments/01-determinism/L0.yaml"))}
    assert {t.reference_path(Path()) for t in trials} <= l0
    assert {t.platform for t in trials if t.condition == "L4-arm64"} == {"linux/arm64"}


def test_seeding_option(tmp_path):
    text = SPEC + "    seeding: orfs-default\n"
    trials = camp.load_spec(spec(tmp_path, text))
    assert {t.seeding for t in trials if t.condition == "L0-unseeded"} == {"orfs-default"}
    assert {t.seeding for t in trials if t.condition == "L0"} == {"fixed"}
    for bad in ("    seeding: random\n", None):
        broken = (
            SPEC.replace(
                "    cases: {sky130: [gcd]}\n  - condition: L0-unseeded",
                "    seeding: orfs-default\n    cases: {sky130: [gcd]}\n  - condition: L0-unseeded",
            )
            if bad is None
            else SPEC + bad
        )
        with pytest.raises(camp.CampaignError, match="seeding"):
            camp.load_spec(spec(tmp_path, broken))


def test_e2_normal_and_pool_specs_are_valid():
    normal = camp.load_spec(Path("experiments/02-intrinsic-noise/E2-normal.yaml"))
    assert len(normal) == 324 and {t.seeding for t in normal} == {"orfs-default"}
    assert len({t.case for t in normal}) == 21
    l0 = {t.path(Path()) for t in camp.load_spec(Path("experiments/01-determinism/L0.yaml"))}
    external = {t.reference_path(Path()) for t in normal if "/" in t.reference}
    assert len(external) == 7 and external <= l0
    ariane = {t.perturbation.id for t in normal if t.design == "ariane133"}
    assert "seed-003" not in ariane and len(ariane) == 11
    pool = camp.load_spec(Path("experiments/02-intrinsic-noise/E2-pool.yaml"))
    e2 = {t.path(Path()) for t in camp.load_spec(Path("experiments/02-intrinsic-noise/E2.yaml"))}
    paired = {
        t.path(Path()) for t in camp.load_spec(Path("experiments/02-intrinsic-noise/paired.yaml"))
    }
    new = {t.path(Path()) for t in pool} - e2 - paired
    assert len(new) == 76


def test_clock_period_option(tmp_path):
    group = "campaign: x\ngroups: [{{condition: a, flow: {}, {}cases: {{nangate45: [gcd]}}}}]"
    trial = camp.load_spec(spec(tmp_path, group.format("orfs", "clock_period: 1.7, ")))[0]
    assert trial.clock_period == 1.7
    assert camp.load_spec(spec(tmp_path, group.format("orfs", "")))[0].clock_period is None
    for flow, opt in (
        ("librelane", "clock_period: 1.7, "),
        ("orfs", "clock_period: -1, "),
        ("orfs", "clock_period: fast, "),
    ):
        with pytest.raises(camp.CampaignError, match="clock_period"):
            camp.load_spec(spec(tmp_path, group.format(flow, opt)))


def test_e2_claims_spec_is_valid():
    trials = camp.load_spec(Path("experiments/02-intrinsic-noise/E2-claims.yaml"))
    assert len(trials) == 3 * 15 + 11 and {t.seeding for t in trials} == {"orfs-default"}
    clocks = {t.design: t.clock_period for t in trials}
    assert clocks == {"ariane136": 3.0, "swerv_wrapper": 1.7, "bp_fe_top": 1.53, "ariane133": 3.4}
    assert [t for t in trials if t.is_reference] == [
        t for t in trials if "/none/" in str(t.path(Path()))
    ]


def test_e2_claims_wl_spec_is_valid():
    trials = camp.load_spec(Path("experiments/02-intrinsic-noise/E2-claims-wl.yaml"))
    assert len(trials) == 3 * 15 and {t.seeding for t in trials} == {"orfs-default"}
    assert {t.clock_period for t in trials} == {None}
    assert {t.design for t in trials} == {"ariane136", "swerv_wrapper", "bp_fe_top"}


def test_e2_pool41_specs_extend_existing_trials():
    root = Path("experiments/02-intrinsic-noise")
    for pool, base in (("E2-pool41-fixed", "E2"), ("E2-pool41-normal", "E2-normal")):
        trials = camp.load_spec(root / f"{pool}.yaml")
        existing = {t.path(Path()) for t in camp.load_spec(root / f"{base}.yaml")}
        existing |= {t.path(Path()) for t in camp.load_spec(root / "E2-pool.yaml")}
        new = [t for t in trials if t.path(Path()) not in existing]
        assert len(new) == 30 * (1 if pool.endswith("fixed") else 3)
        assert {t.perturbation.kind for t in new} == {"seed"}


def test_d2_pilot_spec_uses_paper_versions():
    trials = camp.load_spec(Path("experiments/02-intrinsic-noise/D2-pilot.yaml"))
    assert {t.orfs_version for t in trials} == {"orfs-agent", "audopeda"}
    assert len(trials) == 3
    assert {t.perturbation.kind for t in trials} == {"none"}


def test_orfs_version_rejects_seeds_and_librelane(tmp_path):
    base = """campaign: t
groups:
  - condition: c
    flow: {flow}
    orfs_version: audopeda
    perturbations: [{pert}]
    cases: {{sky130: [aes]}}
"""
    for flow, pert in (("orfs", "seed:2..3"), ("librelane", "none")):
        path = tmp_path / f"{flow}.yaml"
        path.write_text(base.format(flow=flow, pert=pert))
        with pytest.raises(camp.CampaignError, match="orfs_version"):
            camp.load_spec(path)
