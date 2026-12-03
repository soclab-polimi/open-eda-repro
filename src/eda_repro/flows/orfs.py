"""Run an ORFS design in the pinned ORFS image and record metrics, hashes and provenance."""

from __future__ import annotations

import json
import shlex
from dataclasses import asdict, dataclass, field, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from eda_repro.artifacts import hash_artifact
from eda_repro.designs import copy_from_image, resolve_design
from eda_repro.executor import DockerExecutor, Mount
from eda_repro.metrics import MetricsError, parse_orfs
from eda_repro.perturbations import Perturbation
from eda_repro.perturbations.apply import INPUTS, prepare
from eda_repro.perturbations.equivalence import check_equivalence
from eda_repro.process_state import PADDING_VARIABLE, ProcessState
from eda_repro.provenance import host_info, repo_state
from eda_repro.prune import pruned_paths
from eda_repro.technologies import Technology

ORFS_ROOT = "/OpenROAD-flow-scripts"
WORK = "/work"
PLATFORM = "linux/amd64"  # the official ORFS image is amd64-only
NEEDS_DESIGN = ("rename", "reorder", "clock", "utilization")  # resolved design variables
NEEDS_FILES = ("rename", "reorder", "clock")  # RTL/SDC copied out of the image
RECORD = "run.json"
GENMETRICS = "genmetrics"  # metadata_target: call genMetrics.py directly (older ORFS)
# Design configurations ported by the study (not in ORFS), mounted read-only in the container.
LOCAL_DESIGNS = Path(__file__).resolve().parents[3] / "configs" / "designs"
LOCAL_DESIGNS_MOUNT = "/study-designs"


@dataclass(frozen=True)
class OrfsJob:
    design: str
    technology: Technology
    threads: int
    variables: dict[str, str] = field(default_factory=dict)  # extra make variables
    # How the ORFS version writes its metrics (older versions: `metadata`, metadata-base.json).
    metadata_target: str = "metadata-generate"
    metadata_file: str = "metadata.json"

    @property
    def platform_dir(self) -> str:
        return self.technology.orfs.platform

    @property
    def local_config(self) -> Path | None:
        """The study's own configuration for this design and platform, if ORFS has none."""
        path = LOCAL_DESIGNS / self.platform_dir / self.design / "config.mk"
        return path if path.is_file() else None

    @property
    def design_config(self) -> str:
        if self.local_config:
            return f"{LOCAL_DESIGNS_MOUNT}/{self.platform_dir}/{self.design}/config.mk"
        return f"./designs/{self.platform_dir}/{self.design}/config.mk"

    def mounts(self) -> list[Mount]:
        return (
            [Mount(LOCAL_DESIGNS, LOCAL_DESIGNS_MOUNT, read_only=True)] if self.local_config else []
        )

    def make_variables(self) -> dict[str, str]:
        return {
            "DESIGN_CONFIG": self.design_config,
            "WORK_HOME": WORK,
            "NUM_CORES": str(self.threads),
            **self.technology.orfs.variables,
            **self.variables,
        }

    def command(self) -> list[str]:
        """Flow, then (where the platform has a deck) LVS. The exit code is the flow's; the LVS
        result is read from its log, so an LVS mismatch is not mistaken for a flow failure."""
        assignments = " ".join(f"{k}={shlex.quote(v)}" for k, v in self.make_variables().items())
        make = f"make -C {ORFS_ROOT}/flow {assignments}"
        if self.metadata_target == GENMETRICS:
            # Older ORFS: its `metadata` target runs genMetrics.py without --flowPath, which
            # then misses every file under a WORK_HOME outside flow/; call it directly instead.
            p = self.platform_dir
            metadata = (
                f"d=$(ls {WORK}/logs/{p}) && python3 {ORFS_ROOT}/flow/util/genMetrics.py "
                f"-f {WORK} -d $d -p {p} -v base -o {WORK}/reports/{p}/$d/base/{self.metadata_file}"
            )
            script = f"source {ORFS_ROOT}/env.sh >/dev/null && {make} finish && {metadata}"
        else:
            script = f"source {ORFS_ROOT}/env.sh >/dev/null && {make} finish {self.metadata_target}"
        if self.technology.orfs.lvs:
            script = f"{script}; rc=$?; if [ $rc -eq 0 ]; then {make} lvs; fi; exit $rc"
        return ["bash", "-c", script]

    def base(self, work: Path) -> Path:
        """`<platform>/<name>/base`, the path of this run's outputs under logs/, results/, ..."""
        return output_base(work, self.platform_dir, self.design)

    def lvs_log(self, work: Path) -> Path:
        return work / "logs" / self.base(work) / "6_lvs.log"

    def results_dir(self, work: Path) -> Path:
        return work / "results" / self.base(work)

    def metadata_path(self, work: Path) -> Path:
        return work / "reports" / self.base(work) / self.metadata_file


def output_base(work: Path, platform: str, design: str) -> Path:
    """ORFS names its output directories after DESIGN_NICKNAME, which some designs set to
    something other than the design directory (nangate45/bp_fe_top -> bp_fe). A work directory
    holds one design, so a single directory under logs/<platform>/ is taken as that name."""
    logs = work / "logs" / platform
    if not (logs / design).is_dir() and logs.is_dir():
        names = [d.name for d in logs.iterdir() if d.is_dir()]
        if len(names) == 1:
            design = names[0]
    return Path(platform) / design / "base"


def run_orfs(
    job: OrfsJob,
    out_dir: Path,
    versions: dict[str, Any],
    executor: DockerExecutor,
    perturbation: Perturbation | None = None,
    user: str | None = None,
    container_env: dict[str, str] | None = None,
    process_state: ProcessState | None = None,
    flow_executor: Any = None,
    seeding: str = "fixed",
    clock_period: float | None = None,
) -> dict[str, Any]:
    """Run one trial; write `out_dir/run.json` and return the record.

    `executor` reads the design and runs the equivalence check in the image; `flow_executor`
    (default: the same) runs the flow, e.g. a NativeExecutor for E1 level L3.

    RTL perturbations are formally checked against the original design before the flow runs;
    a variant that is not proven equivalent is recorded and the flow is not run.
    """
    image = versions["orfs"]["image"]
    job = replace(
        job,
        metadata_target=versions["orfs"].get("metadata_target", job.metadata_target),
        metadata_file=versions["orfs"].get("metadata_file", job.metadata_file),
    )
    perturbation = perturbation or Perturbation()
    out_dir.mkdir(parents=True, exist_ok=True)
    work = out_dir / "work"
    work.mkdir(exist_ok=True)
    state = process_state or ProcessState()
    env = {"HOME": "/tmp", **(container_env or {}), **state.env()}
    mounts = [Mount(work, WORK), *job.mounts()]

    applied: dict[str, Any] = perturbation.to_dict()
    equivalence = None
    inputs = out_dir / "inputs"
    originals = inputs / "original"
    design = None
    if perturbation.kind in NEEDS_DESIGN or clock_period is not None:
        design = resolve_design(
            executor, image, PLATFORM, job.make_variables()["DESIGN_CONFIG"], job.mounts()
        )
    if perturbation.kind in NEEDS_FILES or clock_period is not None:
        copy_from_image(
            executor,
            image,
            PLATFORM,
            [*design.verilog_files, design.sdc_file],
            originals,
            job.mounts(),
        )
    prepared = prepare(perturbation, design, originals, inputs, seeding, clock_period)
    job = replace(job, variables={**job.variables, **prepared.make_variables})
    applied.update(
        make_variables=prepared.make_variables,
        renamed_signals={m: len(x) for m, x in prepared.mappings.items()},
        module_order=prepared.module_order,
    )
    if prepared.mappings:
        (inputs / "rename_map.json").write_text(json.dumps(prepared.mappings, indent=1))
    if prepared.needs_equivalence:
        equivalence = check_equivalence(
            executor,
            image,
            PLATFORM,
            design,
            inputs,
            prepared.rtl_files,
            prepared.mappings,
            INPUTS,
        )
    if inputs.exists():
        mounts.append(Mount(inputs, INPUTS, read_only=True))

    record: dict[str, Any] = {
        "schema": 1,
        "flow": "orfs",
        "design": job.design,
        "technology": job.technology.name,
        "orfs_platform": job.platform_dir,
        "design_config": job.design_config,
        "design_ported": job.local_config is not None,
        "threads": job.threads,
        "make_variables": job.make_variables(),
        "perturbation": applied,
        "seeding": seeding,
        "clock_period": clock_period,
        "equivalence": None
        if equivalence is None
        else {
            "equivalent": equivalence.equivalent,
            "returncode": equivalence.returncode,
            "log_tail": equivalence.log_tail,
        },
        "container_env": {k: v for k, v in env.items() if k != PADDING_VARIABLE},
        "process_state": state.to_dict(),
        "versions": {"orfs": versions["orfs"]},
        "framework": repo_state(),
        "host": host_info(),
        "executor": "docker" if flow_executor is None else "native",
        "docker": (flow_executor or executor).info(),
        "image": (flow_executor or executor).image_identity(image, PLATFORM),
        "started": datetime.now(UTC).isoformat(),
    }

    if equivalence is not None and not equivalence.equivalent:
        record.update(
            returncode=None,
            aborted="RTL variant not proven equivalent",
            artifacts=[],
            metrics=None,
            metrics_error="flow not run",
        )
        (out_dir / RECORD).write_text(json.dumps(record, indent=2, default=str))
        return record

    run = (flow_executor or executor).run(
        image,
        PLATFORM,
        state.command(job.command()),
        log=out_dir / "flow.log",
        mounts=mounts,
        env=env,
        user=user,
        security_opts=state.security_opts(out_dir),
    )
    record.update(
        finished=datetime.now(UTC).isoformat(),
        returncode=run.returncode,
        wall_time_s=run.wall_time_s,
        docker_command=run.command,
        load_average_after=list(host_info()["load_average"]),
    )

    record["artifacts"] = hash_results(job.results_dir(work), work)
    record.update(collect_metrics(job.metadata_path(work)))
    record["outcome"] = outcome(
        record.get("metrics"), job.lvs_log(work) if job.technology.orfs.lvs else None
    )
    (out_dir / RECORD).write_text(json.dumps(record, indent=2, default=str))
    return record


def hash_results(results: Path, work: Path) -> list[dict[str, str]]:
    """Raw and normalized hashes of every file in the ORFS results directory."""
    if not results.is_dir():
        return []
    return [
        asdict(hash_artifact(p)) | {"path": str(p.relative_to(work))}
        for p in sorted(results.iterdir())
        if p.is_file()
    ]


def lvs_result(log: Path) -> bool | None:
    """True/False from the KLayout LVS log; None if LVS did not run or gave no verdict."""
    try:
        text = log.read_text(errors="replace")
    except OSError:
        return None
    if "Netlists match" in text and "don't match" not in text:
        return True
    if "don't match" in text or "do not match" in text:
        return False
    return None


def outcome(metrics: dict[str, Any] | None, lvs_log: Path | None) -> dict[str, bool | None]:
    """Pass/fail results for strength R4: timing met, DRC clean, LVS clean (None = not known)."""
    if not metrics:
        return {"timing_met": None, "drc_clean": None, "lvs_clean": None}
    drc = metrics["secondary"].get("drc_errors")
    return {
        "timing_met": metrics["setup_ws"] >= 0,
        "drc_clean": None if drc is None else drc == 0,
        "lvs_clean": None if lvs_log is None else lvs_result(lvs_log),
    }


def collect_metrics(metadata_path: Path) -> dict[str, Any]:
    """Metrics from an ORFS `metadata.json`, or the reason they are missing."""
    try:
        metrics = parse_orfs(json.loads(metadata_path.read_text()))
    except (OSError, json.JSONDecodeError, MetricsError) as e:
        return {"metrics": None, "metrics_error": str(e)}
    return {
        "metrics": {
            "primary": metrics.primary(),
            "clock_period": metrics.clock_period,
            "setup_ws": metrics.setup_ws,
            "secondary": metrics.secondary,
        },
        "metrics_error": None,
    }


def reparse(out_dir: Path) -> dict[str, Any]:
    """Recompute hashes and metrics of an existing run (e.g. after a parser or normalization
    fix) without rerunning it."""
    path = out_dir / RECORD
    record = json.loads(path.read_text())
    work = out_dir / "work"
    base = output_base(work, record["orfs_platform"], record["design"])
    pruned = pruned_paths(work)  # removed files keep the hashes recorded before pruning
    kept = [a for a in record.get("artifacts", []) if a["path"] in pruned]
    record["artifacts"] = kept + hash_results(work / "results" / base, work)
    metadata_file = record.get("versions", {}).get("orfs", {}).get("metadata_file", "metadata.json")
    record.update(collect_metrics(work / "reports" / base / metadata_file))
    lvs_log = work / "logs" / base / "6_lvs.log"
    record["outcome"] = outcome(record.get("metrics"), lvs_log if lvs_log.exists() else None)
    record.setdefault("reparsed", []).append(
        {"framework": repo_state(), "at": datetime.now(UTC).isoformat()}
    )
    path.write_text(json.dumps(record, indent=2, default=str))
    return record
