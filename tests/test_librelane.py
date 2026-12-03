import json

import pytest

from eda_repro.flows.librelane import (
    SDC_WRAPPER,
    THREAD_VARIABLES,
    LibreLaneJob,
    collect,
    librelane_config,
    sdc_values,
)
from eda_repro.perturbations import PerturbationError
from eda_repro.technologies import load_technologies
from eda_repro.versions import load_versions

SDC = "current_design gcd\nset clk_port_name clk\nset clk_period 1.1\ncreate_clock ...\n"


@pytest.fixture
def job():
    return LibreLaneJob("gcd", load_technologies(load_versions())["sky130"], threads=4)


def test_command_pins_pdk_threads_and_no_ciel(job):
    cmd = job.command()
    assert "--manual-pdk" in cmd and cmd[cmd.index("--pdk-root") + 1] == "/pdk"
    assert cmd[cmd.index("-j") + 1] == "4"
    assert cmd[cmd.index("--scl") + 1] == "sky130_fd_sc_hd"


def test_config_reuses_orfs_constraints_and_sets_every_thread_variable(job):
    cfg = librelane_config(job, "gcd", ["/inputs/original/gcd.v"], SDC, 38.0)
    assert cfg["CLOCK_PORT"] == "clk" and cfg["CLOCK_PERIOD"] == 1.1
    assert cfg["FP_CORE_UTIL"] == 38.0
    assert cfg["PNR_SDC_FILE"] == cfg["SIGNOFF_SDC_FILE"] == "/inputs/librelane.sdc"
    assert all(cfg[v] == 4 for v in THREAD_VARIABLES)


def test_sdc_wrapper_propagates_clocks_after_cts():
    text = SDC_WRAPPER.format(sdc="/inputs/original/constraint.sdc")
    assert text.startswith("# Generated") and "source /inputs/original/constraint.sdc" in text
    assert "set_propagated_clock [all_clocks]" in text


def test_sdc_without_orfs_variables_is_rejected():
    with pytest.raises(PerturbationError):
        sdc_values("create_clock -period 1.0 [get_ports clk]")


def test_collect_uses_reference_corner_and_lvs(tmp_path):
    final = tmp_path / "runs" / "run" / "final"
    (final / "gds").mkdir(parents=True)
    (final / "gds" / "gcd.gds").write_bytes(b"\x00\x04\x04\x00")
    (final / "metrics.json").write_text(
        json.dumps(
            {
                "timing__setup__ws": -3.7,
                "timing__setup__ws__corner:nom_tt_025C_1v80": -1.365,
                "design__instance__area__stdcell": 3907.5,
                "power__total": 0.0074,
                "route__drc_errors": 0,
                "design__lvs_error__count": 0,
            }
        )
    )
    out = collect(final, tmp_path, 1.1, "nom_tt_025C_1v80")
    assert out["metrics"]["primary"]["effective_clock_period"] == pytest.approx(2.465)
    assert out["outcome"] == {"timing_met": False, "drc_clean": True, "lvs_clean": True}
    assert {a["path"] for a in out["artifacts"]} >= {"runs/run/final/gds/gcd.gds"}


def test_seed_perturbations_do_not_apply_to_librelane(job, tmp_path):
    from eda_repro.flows.librelane import run_librelane
    from eda_repro.perturbations import Perturbation

    with pytest.raises(PerturbationError, match="no seed"):
        run_librelane(job, tmp_path, load_versions(), None, tmp_path, Perturbation("seed", seed=2))
