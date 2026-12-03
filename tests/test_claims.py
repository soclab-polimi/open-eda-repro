import pytest
from test_noise import SPEC, write

from eda_repro import campaign as camp
from eda_repro.claims import classify, evaluate, group_counts, technology_names


@pytest.mark.parametrize(
    ("delta", "t_design", "t_seed", "group"),
    [
        (-0.01, 0.02, 0.05, "within_low"),
        (-0.03, 0.02, 0.05, "between"),
        (-0.03, 0.05, 0.02, "between"),  # seed noise below design noise
        (0.06, 0.02, 0.05, "above_high"),
        (-0.03, None, 0.05, "within_low"),  # one threshold: no middle group
        (-0.06, None, 0.05, "above_high"),
        (-0.02, 0.02, 0.05, "within_low"),  # on the threshold: within
    ],
)
def test_classify(delta, t_design, t_seed, group):
    assert classify(delta, t_design, t_seed)["group"] == group


def test_classify_without_thresholds():
    assert classify(-0.01, None, None) == {"T_low": None, "T_high": None, "group": None}


def test_technology_names(tmp_path):
    path = tmp_path / "technologies.yaml"
    path.write_text(
        "sky130:\n  orfs: {platform: sky130hd}\nihp-sg13g2:\n  orfs: {platform: ihp-sg13g2}\n"
    )
    assert technology_names(path) == {
        "sky130": "sky130",
        "sky130hd": "sky130",
        "ihp-sg13g2": "ihp-sg13g2",
    }


def test_evaluate(tmp_path):
    (tmp_path / "spec.yaml").write_text(SPEC)
    trials = camp.load_spec(tmp_path / "spec.yaml")
    values = {"none": 2.0, "seed-002": 2.02, "seed-003": 1.98, "seed-004": 2.0}
    values |= {"rename-001": 2.2, "rename-002": 2.0}
    for t in trials:
        write(t.path(tmp_path), values.get(t.perturbation.id, 2.0), 100.0)
    claim = {
        "paper": "P",
        "flow": "ORFS",
        "design": "gcd",
        "pdk": "sky130hd",
        "metric": "routed_wirelength",
        "n_iterations": "10",
    }
    claims = [
        {**claim, "claimed_delta": "-0.015"},
        {**claim, "claimed_delta": "-0.05"},
        {**claim, "claimed_delta": "-0.5"},
        {**claim, "design": "aes", "claimed_delta": "-0.05"},
    ]
    e2 = [t for t in trials if t.condition == "E2"]
    rows = evaluate(claims, e2, tmp_path, {"sky130hd": "sky130"})
    assert rows[0]["case"] == "orfs/sky130/gcd/wirelength"
    assert rows[0]["T_low"] == rows[0]["T_seed"] < rows[0]["T_high"] == rows[0]["T_design"]
    assert [r["group"] for r in rows] == ["within_low", "between", "above_high", None]
    assert rows[1]["P_noise_seed"] == 0 and rows[1]["P_noise_design"] > 0
    assert rows[2]["P_noise_design"] == 0
    assert rows[0]["null_tuner_seed_N"] < 0
    assert rows[3]["case"] is None and rows[3]["P_noise_design"] is None
    assert group_counts(rows)["routed_wirelength"] == {
        "within_low": 1,
        "between": 1,
        "above_high": 1,
    }
    # threshold intervals: groups with both thresholds at the low and at the high end
    ci = {
        ("orfs", "sky130", "gcd", "wirelength"): {
            "T_low_lo": 0.001,
            "T_high_lo": 0.002,
            "T_low_hi": 0.06,
            "T_high_hi": 0.6,
        }
    }
    rows = evaluate(claims, e2, tmp_path, {"sky130hd": "sky130"}, ci)
    assert [r["group_lo"] for r in rows] == ["above_high"] * 3 + [None]
    assert [r["group_hi"] for r in rows] == ["within_low", "within_low", "between", None]
    assert group_counts(rows, "group_hi")["all"]["within_low"] == 2
