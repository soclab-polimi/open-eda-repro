import pytest

from eda_repro.compare import compare_records, r4_check


def rec(hashes, area):
    return {
        "artifacts": [{"path": p, "raw": h, "normalized": h} for p, h in hashes.items()],
        "metrics": {"primary": {"stdcell_area": area}},
    }


def test_first_divergence_follows_stage_order():
    a = rec(
        {"1_2_yosys.v": "x", "3_place.odb": "p", "5_route.odb": "r", "2_floorplan.odb": "f"}, 100
    )
    b = rec(
        {"1_2_yosys.v": "x", "3_place.odb": "P", "5_route.odb": "R", "2_floorplan.odb": "f"}, 101
    )
    c = compare_records(a, b)
    assert c.identical == ["1_2_yosys.v", "2_floorplan.odb"]
    assert c.first_divergence == "3_place.odb"
    assert c.metric_deltas["stdcell_area"] == pytest.approx(0.01)


def test_identical_runs():
    a = rec({"6_final.gds": "g"}, 5)
    c = compare_records(a, a)
    assert c.first_divergence is None and c.metric_deltas["stdcell_area"] == 0


def r4_rec(period, drc=True, lvs=None):
    return {
        "artifacts": [],
        "metrics": {"primary": {"effective_clock_period": period}},
        "outcome": {"drc_clean": drc, "lvs_clean": lvs},
    }


def test_r4_relaxed_timing_is_one_sided():
    ref = r4_rec(2.0, lvs=True)
    assert r4_check(ref, ref, 0.01)["same_pass_fail"] is True
    assert r4_check(r4_rec(1.5, lvs=True), ref, 0.01)["timing_pass"] is True
    assert r4_check(r4_rec(2.02, lvs=True), ref, 0.01)["same_pass_fail"] is True
    slower = r4_rec(2.05, lvs=True)
    assert r4_check(slower, ref, 0.01)["same_pass_fail"] is False
    assert r4_check(slower, ref, 0.05)["same_pass_fail"] is True


def test_r4_drc_lvs_and_missing_checks():
    ref = r4_rec(2.0, lvs=True)
    assert r4_check(r4_rec(2.0, drc=False, lvs=True), ref, 0.01)["same_pass_fail"] is False
    assert r4_check(r4_rec(2.0, lvs=False), ref, 0.01)["same_pass_fail"] is False
    assert r4_check(r4_rec(2.0, lvs=None), ref, 0.01)["same_pass_fail"] is None
    no_lvs = r4_rec(2.0)
    assert r4_check(no_lvs, no_lvs, 0.01)["same_pass_fail"] is True
    assert set(compare_records(ref, ref).r4) == {0.01, 0.05}


def test_stage_final_copy_sorts_after_substages():
    a = rec({"5_1_grt.odb": "g", "5_2_route.odb": "r", "5_route.odb": "f"}, 1)
    b = rec({"5_1_grt.odb": "G", "5_2_route.odb": "R", "5_route.odb": "F"}, 1)
    assert compare_records(a, b).first_divergence == "5_1_grt.odb"


def test_lvs_extraction_outputs_are_not_r1():
    a = rec({"6_final.gds": "g", "6_lvs.lvsdb": "l", "gcd_extracted.cir": "c"}, 1)
    b = rec({"6_final.gds": "g", "6_lvs.lvsdb": "L", "gcd_extracted.cir": "C"}, 1)
    c = compare_records(a, b)
    assert c.different == [] and c.first_divergence is None
    assert c.signoff_different == ["6_lvs.lvsdb", "gcd_extracted.cir"]
