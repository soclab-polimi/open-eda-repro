import copy

import pytest
import yaml

from eda_repro.technologies import (
    DEFAULT_TECHNOLOGIES_FILE,
    LibrelaneTarget,
    OrfsTarget,
    TechnologyError,
    load_technologies,
    parse_technologies,
    resolve,
)
from eda_repro.versions import load_versions


@pytest.fixture
def versions():
    return load_versions()


@pytest.fixture
def raw():
    with open(DEFAULT_TECHNOLOGIES_FILE) as f:
        return yaml.safe_load(f)


@pytest.fixture
def technologies(versions):
    return load_technologies(versions)


def test_all_study_pdks_are_mapped(technologies):
    assert set(technologies) == {"sky130", "gf180mcu", "ihp-sg13g2", "asap7", "nangate45"}


def test_example_config_technology_resolves(technologies):
    with open("examples/example.yaml") as f:
        name = yaml.safe_load(f)["technology"]
    assert resolve(name, "orfs", technologies) == OrfsTarget("sky130hd", lvs=True)
    assert resolve(name, "librelane", technologies) == LibrelaneTarget(
        "sky130", "sky130A", "sky130_fd_sc_hd", "nom_tt_025C_1v80"
    )


def test_gf180mcu_uses_same_cell_library_in_both_flows(technologies):
    orfs = resolve("gf180mcu", "orfs", technologies).variables
    librelane = resolve("gf180mcu", "librelane", technologies)
    assert orfs == {
        "TRACK_OPTION": "9t",
        "POWER_OPTION": "5v0",
        "METAL_OPTION": "5LM_1TM",
        "KVALUE": "9",
    }
    assert librelane.scl == f"gf180mcu_fd_sc_mcu{orfs['TRACK_OPTION']}{orfs['POWER_OPTION']}"


@pytest.mark.parametrize("name", ["asap7", "nangate45"])
def test_orfs_only_technologies_reject_librelane(technologies, name):
    with pytest.raises(TechnologyError, match="not supported by librelane"):
        resolve(name, "librelane", technologies)


def test_unknown_technology(technologies):
    with pytest.raises(TechnologyError, match="unknown technology"):
        resolve("sky90", "orfs", technologies)


def test_rejects_unpinned_orfs_platform(raw, versions):
    bad = copy.deepcopy(versions)
    bad["orfs"]["platforms"].remove("asap7")
    with pytest.raises(TechnologyError, match="orfs.platforms"):
        parse_technologies(raw, bad)


def test_rejects_unpinned_librelane_family(raw, versions):
    bad = copy.deepcopy(versions)
    del bad["librelane"]["pdk_hashes"]["gf180mcu"]
    with pytest.raises(TechnologyError, match="pdk_hashes"):
        parse_technologies(raw, bad)
