import json
from pathlib import Path

import pytest

from eda_repro.executor import ContainerRun, ExecutorError, _require_digest
from eda_repro.flows.orfs import WORK, OrfsJob, lvs_result, outcome, output_base, run_orfs
from eda_repro.technologies import load_technologies
from eda_repro.versions import load_versions

METADATA = {
    "constraints__clocks__details": ["core_clock: 1.1"],
    "finish__timing__setup__ws": 0.1,
    "finish__design__instance__area__stdcell": 500.0,
    "finish__power__total": 0.002,
}


class FakeExecutor:
    """Stands in for Docker: writes what ORFS would write into the mounted work dir."""

    def __init__(self, returncode=0, metadata=METADATA):
        self.returncode, self.metadata, self.calls = returncode, metadata, []

    def info(self):
        return {"ServerVersion": "test"}

    def image_identity(self, image, platform):
        return {"reference": image, "platform": platform, "image_id": "sha256:test"}

    def run(self, image, platform, command, log, mounts=(), env=None, **kw):
        self.calls.append(
            {
                "image": image,
                "platform": platform,
                "command": command,
                "mounts": mounts,
                "env": env,
                **kw,
            }
        )
        work = next(m.host for m in mounts if m.container == WORK)
        results = work / "results" / "sky130hd" / "gcd" / "base"
        reports = work / "reports" / "sky130hd" / "gcd" / "base"
        results.mkdir(parents=True)
        reports.mkdir(parents=True)
        (results / "6_final.odb").write_bytes(b"odb")
        if self.metadata is not None:
            (reports / "metadata.json").write_text(json.dumps(self.metadata))
        log.write_text("flow log")
        return ContainerRun(self.returncode, 1.5, log, ["docker", "run"])


@pytest.fixture
def versions():
    return load_versions()


@pytest.fixture
def job(versions):
    return OrfsJob("gcd", load_technologies(versions)["sky130"], threads=4)


def test_command_uses_platform_dir_and_work_home(job):
    script = job.command()[-1]
    assert "DESIGN_CONFIG=./designs/sky130hd/gcd/config.mk" in script
    assert f"WORK_HOME={WORK}" in script and "NUM_CORES=4" in script
    assert "finish metadata-generate" in script  # no QoR check against the dashboard
    assert "metadata-check" not in script


def test_technology_variables_are_passed(versions):
    gf = OrfsJob("aes", load_technologies(versions)["gf180mcu"], threads=1)
    assert gf.make_variables()["TRACK_OPTION"] == "9t"


def test_run_records_metrics_hashes_and_provenance(job, versions, tmp_path):
    ex = FakeExecutor()
    record = run_orfs(job, tmp_path, versions, ex)
    call = ex.calls[0]
    assert call["image"] == versions["orfs"]["image"] and call["platform"] == "linux/amd64"
    assert record["metrics"]["primary"]["effective_clock_period"] == pytest.approx(1.0)
    assert record["artifacts"][0]["path"].endswith("6_final.odb")
    assert {"host", "docker", "image", "framework", "versions"} <= set(record)
    assert json.loads((tmp_path / "run.json").read_text())["returncode"] == 0


def test_missing_metadata_is_recorded_not_raised(job, versions, tmp_path):
    record = run_orfs(job, tmp_path, versions, FakeExecutor(returncode=2, metadata=None))
    assert record["metrics"] is None and "metrics_error" in record
    assert record["returncode"] == 2


def test_images_must_be_pinned_by_digest():
    with pytest.raises(ExecutorError, match="digest"):
        _require_digest("openroad/orfs:latest")
    _require_digest("openroad/orfs@sha256:" + "0" * 64)


def test_fake_paths_are_relative(job, versions, tmp_path):
    record = run_orfs(job, tmp_path, versions, FakeExecutor())
    assert not Path(record["artifacts"][0]["path"]).is_absolute()


def test_container_env_is_passed_and_recorded(job, versions, tmp_path):
    ex = FakeExecutor()
    record = run_orfs(job, tmp_path, versions, ex, container_env={"KMP_AFFINITY": "disabled"})
    assert ex.calls[0]["env"]["KMP_AFFINITY"] == "disabled"
    assert record["container_env"] == {"HOME": "/tmp", "KMP_AFFINITY": "disabled"}


def test_reference_run_is_seeded(job, versions, tmp_path):
    ex = FakeExecutor()
    record = run_orfs(job, tmp_path, versions, ex)
    assert "GRT_SEED=1" in ex.calls[0]["command"][-1]
    assert record["perturbation"]["id"] == "none"


def test_lvs_runs_after_the_flow_only_where_supported(versions):
    tech = load_technologies(versions)
    script = OrfsJob("gcd", tech["sky130"], 4).command()[-1]
    assert "finish metadata-generate; rc=$?" in script and script.endswith("exit $rc")
    assert " lvs" not in OrfsJob("aes", tech["asap7"], 4).command()[-1]


def test_lvs_verdict_and_outcome(tmp_path):
    ok, bad = tmp_path / "ok.log", tmp_path / "bad.log"
    ok.write_text("INFO : Congratulations! Netlists match.\n")
    bad.write_text("ERROR : Netlists don't match\n")
    assert lvs_result(ok) is True and lvs_result(bad) is False
    assert lvs_result(tmp_path / "missing.log") is None
    m = {"setup_ws": -0.1, "secondary": {"drc_errors": 0.0}}
    assert outcome(m, ok) == {"timing_met": False, "drc_clean": True, "lvs_clean": True}
    assert outcome(None, None)["timing_met"] is None


def test_ported_design_uses_local_config_and_mount(versions):
    gf = OrfsJob("gcd", load_technologies(versions)["gf180mcu"], threads=2)
    assert gf.local_config is not None
    assert gf.make_variables()["DESIGN_CONFIG"] == "/study-designs/gf180/gcd/config.mk"
    assert gf.mounts()[0].container == "/study-designs" and gf.mounts()[0].read_only
    assert OrfsJob("gcd", load_technologies(versions)["sky130"], 2).mounts() == []


def test_orfs_default_seeding_is_recorded(job, versions, tmp_path):
    ex = FakeExecutor()
    record = run_orfs(job, tmp_path, versions, ex, seeding="orfs-default")
    assert "SEED" not in ex.calls[0]["command"][-1]
    assert record["seeding"] == "orfs-default"


def test_output_base_follows_design_nickname(tmp_path):
    assert output_base(tmp_path, "nangate45", "bp_fe_top") == Path("nangate45/bp_fe_top/base")
    (tmp_path / "logs" / "nangate45" / "bp_fe").mkdir(parents=True)
    assert output_base(tmp_path, "nangate45", "bp_fe_top") == Path("nangate45/bp_fe/base")
    (tmp_path / "logs" / "nangate45" / "bp_fe_top").mkdir()
    assert output_base(tmp_path, "nangate45", "bp_fe_top") == Path("nangate45/bp_fe_top/base")


def test_older_orfs_metadata_target_and_file(job, tmp_path):
    from dataclasses import replace

    old = replace(job, metadata_target="genmetrics", metadata_file="metadata-base.json")
    script = old.command()[2]
    assert "finish && d=$(ls /work/logs/sky130hd)" in script
    assert "genMetrics.py -f /work -d $d -p sky130hd -v base" in script
    assert script.split("; rc=$?")[0].endswith("/base/metadata-base.json")
    assert old.metadata_path(tmp_path).name == "metadata-base.json"
