import pytest

from eda_repro.metrics import MetricsError, parse_librelane, parse_orfs

# Subset of a real ORFS metadata file (sky130hd/aes, ORFS v3.0 metadata-base-ok.json).
ORFS = {
    "constraints__clocks__details": ["clk: 5.6000"],
    "finish__timing__setup__ws": -0.0352567,
    "finish__design__instance__area__stdcell": 146762,
    "finish__power__total": 0.150205,
    "detailedroute__route__wirelength": "ERR",
}


def test_parse_orfs_primary_metrics():
    m = parse_orfs(ORFS)
    assert m.effective_clock_period == pytest.approx(5.6 + 0.0352567)
    assert m.primary() == pytest.approx(
        {"effective_clock_period": 5.6352567, "stdcell_area": 146762, "total_power": 0.150205}
    )


def test_unextracted_secondary_metric_is_none():
    m = parse_orfs(ORFS)
    assert m.secondary["wirelength"] is None
    assert m.secondary["setup_tns"] is None


def test_missing_primary_metric_is_an_error():
    data = {**ORFS, "finish__power__total": "ERR"}
    with pytest.raises(MetricsError, match="finish__power__total"):
        parse_orfs(data)


def test_virtual_clock_with_same_period_accepted():
    # gcd/sky130hd: core_clock plus a virtual clock for I/O constraints
    data = {
        **ORFS,
        "constraints__clocks__details": ["core_clock: 1.1000", "vclk_core_clock: 1.1000"],
    }
    assert parse_orfs(data).clock_period == pytest.approx(1.1)


def test_clocks_with_different_periods_need_a_name():
    data = {**ORFS, "constraints__clocks__details": ["a: 1.0", "b: 2.0"]}
    with pytest.raises(MetricsError, match="different periods"):
        parse_orfs(data)
    assert parse_orfs(data, clock="b").clock_period == 2.0


def test_parse_librelane_uses_resolved_clock_period():
    data = {
        "timing__setup__ws": 0.25,
        "design__instance__area__stdcell": 1000.0,
        "power__total": 0.01,
        "route__wirelength": 12345,
    }
    m = parse_librelane(data, clock_period=10.0)
    assert m.effective_clock_period == pytest.approx(9.75)
    assert m.secondary["wirelength"] == 12345


def test_librelane_corner_slack_matches_orfs_corner():
    data = {
        "timing__setup__ws": -3.7,
        "timing__setup__ws__corner:nom_tt_025C_1v80": -1.4,
        "design__instance__area__stdcell": 1000.0,
        "power__total": 0.01,
    }
    assert parse_librelane(data, 1.1).setup_ws == -3.7
    assert parse_librelane(data, 1.1, "nom_tt_025C_1v80").effective_clock_period == pytest.approx(
        2.5
    )
