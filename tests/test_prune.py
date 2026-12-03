import json
from pathlib import Path

from eda_repro.flows.orfs import reparse
from eda_repro.prune import prune, pruned_paths


def _orfs_run(tmp_path: Path, metrics: dict | None = None) -> Path:
    run = tmp_path / "run"
    results = run / "work" / "results" / "sky130hd" / "gcd" / "base"
    results.mkdir(parents=True)
    for name in ("1_synth.odb", "5_route.odb", "6_1_merged.gds", "6_final.odb", "6_final.def"):
        (results / name).write_bytes(name.encode())
    record = {
        "flow": "orfs",
        "orfs_platform": "sky130hd",
        "design": "gcd",
        "metrics": {"primary": {}} if metrics is None else metrics,
        "artifacts": [
            {"path": f"results/sky130hd/gcd/base/{n}", "sha256": n}
            for n in ("1_synth.odb", "5_route.odb", "6_1_merged.gds")
        ],
    }
    (run / "run.json").write_text(json.dumps(record))
    return run


def test_prune_orfs_keeps_final_views(tmp_path):
    run = _orfs_run(tmp_path)
    assert prune(run, dry_run=True)[0] == 3
    assert (run / "work/results/sky130hd/gcd/base/1_synth.odb").exists()

    assert prune(run) == (3, len("1_synth.odb5_route.odb6_1_merged.gds"))
    results = run / "work/results/sky130hd/gcd/base"
    assert sorted(p.name for p in results.iterdir()) == ["6_final.def", "6_final.odb"]
    assert "results/sky130hd/gcd/base/1_synth.odb" in pruned_paths(run / "work")


def test_prune_skips_failed_runs(tmp_path):
    run = _orfs_run(tmp_path, metrics={})
    assert prune(run) == (0, 0)
    assert not (run / "work" / "pruned.json").exists()


def test_reparse_keeps_hashes_of_pruned_files(tmp_path):
    run = _orfs_run(tmp_path)
    prune(run)
    record = reparse(run)
    paths = {a["path"]: a for a in record["artifacts"]}
    assert paths["results/sky130hd/gcd/base/1_synth.odb"]["sha256"] == "1_synth.odb"
    assert "results/sky130hd/gcd/base/6_final.def" in paths


def test_prune_librelane_keeps_final(tmp_path):
    run = tmp_path / "run"
    step = run / "work" / "runs" / "run" / "44-openroad-detailedrouting"
    final = run / "work" / "runs" / "run" / "final" / "def"
    step.mkdir(parents=True)
    final.mkdir(parents=True)
    (step / "aes.odb").write_bytes(b"x")
    (step / "or-drt.log").write_text("log")
    (final / "aes.def").write_text("def")
    (run / "run.json").write_text(json.dumps({"flow": "librelane", "metrics": {"a": 1}}))
    assert prune(run) == (1, 1)
    assert (step / "or-drt.log").exists() and (final / "aes.def").exists()


def test_prune_orfs_design_nickname(tmp_path):
    run = _orfs_run(tmp_path)
    work = run / "work"
    (work / "results/sky130hd/gcd").rename(work / "results/sky130hd/gcd_nick")
    (work / "logs/sky130hd/gcd_nick").mkdir(parents=True)
    assert prune(run)[0] == 3
    assert "results/sky130hd/gcd_nick/base/5_route.odb" in pruned_paths(work)
