"""Remove intermediate layout files from finished runs to free disk space.

The analyses read only run.json, which already holds the hashes of every artifact. ORFS: the
intermediate ODBs and the merged GDS (written again as 6_final.gds) in the results directory go;
the final views (6_final.*), logs, reports and metadata stay. LibreLane: the layout views
written by each step go; final/ (the hashed outputs), logs and reports stay. The removed paths
(relative to work/) are listed in work/pruned.json, and the ORFS reparse keeps their recorded
hashes, so a pruned run compares as before.
"""

from __future__ import annotations

import json
from pathlib import Path

from eda_repro.compare import load_record

PRUNED = "pruned.json"
LIBRELANE_VIEWS = (".odb", ".def", ".gds", ".v", ".spef", ".sdf", ".mag")


def pruned_paths(work: Path) -> set[str]:
    """Paths (relative to work/) removed from a run, empty if it was never pruned."""
    path = work / PRUNED
    return set(json.loads(path.read_text())["removed"]) if path.exists() else set()


def _orfs_candidates(work: Path, record: dict) -> list[Path]:
    from eda_repro.flows.orfs import output_base  # the ORFS runner imports this module

    results = work / "results" / output_base(work, record["orfs_platform"], record["design"])
    if not results.is_dir():
        return []
    return [
        p
        for p in sorted(results.iterdir())
        if p.is_file()
        and ((p.suffix == ".odb" and p.name != "6_final.odb") or p.name == "6_1_merged.gds")
    ]


def _librelane_candidates(work: Path) -> list[Path]:
    runs = work / "runs"
    if not runs.is_dir():
        return []
    return [
        p
        for p in sorted(runs.rglob("*"))
        if p.is_file() and p.suffix in LIBRELANE_VIEWS and "final" not in p.relative_to(runs).parts
    ]


def prune(run_dir: Path, dry_run: bool = False) -> tuple[int, int]:
    """Remove the intermediate files of a completed run; returns (files, bytes) removed."""
    record = load_record(run_dir)
    if not record.get("metrics"):
        return 0, 0  # keep failed runs whole, for debugging
    work = run_dir / "work"
    if record.get("flow") == "librelane":
        files = _librelane_candidates(work)
    else:
        files = _orfs_candidates(work, record)
    size = sum(p.stat().st_size for p in files)
    if files and not dry_run:
        removed = pruned_paths(work) | {str(p.relative_to(work)) for p in files}
        (work / PRUNED).write_text(json.dumps({"removed": sorted(removed)}, indent=2))
        for p in files:
            p.unlink()
    return len(files), size
