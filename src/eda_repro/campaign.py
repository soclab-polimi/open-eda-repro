"""Campaign specs: expand into trials, run them, and summarize the results per case.

A spec (YAML) names the campaign and a list of groups. Each group is one condition of one flow
(several groups may share a condition, e.g. to give some cases fewer perturbations):

    campaign: 01-determinism
    groups:
      - condition: L0-seeded
        flow: orfs                    # orfs | librelane
        cases: {sky130: [gcd, aes], nangate45: [gcd]}
        perturbations: [none]         # Perturbation.parse specs, class A also as ranges
                                      # (`seed:2..11`); default [none]
        reps: 5
        threads: 4
        env: {}                       # container environment (recorded)
        variables: {}                 # extra ORFS make variables
        aslr: true                    # false: ASLR off in the container (E1 L1)
        env_padding: 0                # bytes of one dummy environment variable (E1 L1)
        executor: docker              # native: ORFS flow on the host build (E1 L3)
        platform: linux/amd64         # linux/arm64: LibreLane only (E1 L4)
        seeding: fixed                # orfs-default: ORFS seed defaults, GRT in normal mode
        clock_period: 1.7             # ORFS: clock period (ns) of every run, replacing the
                                      # SDC's (default: the design's own)
        orfs_version: audopeda        # ORFS: another pinned version (versions.yaml
                                      # orfs_versions; default: the pinned `orfs`)
        reference: L0-seeded          # condition holding the reference run (default: itself);
                                      # <campaign>/<condition> for another campaign's run
        reference_perturbation: none  # perturbation of the reference run (default: none)

A trial is written to `runs/<campaign>/<condition>/<flow>/<technology>/<design>/<perturbation
id>/rep-NN/`. The reference run of a case is `<reference_perturbation>/rep-01` of the reference
condition (`none/rep-01` by default; `unseeded/rep-01` for the unseeded repetitions of L0). A trial
is done when its `run.json` exists; an interrupted trial (directory without `run.json`) is moved
aside, never resumed, so that ORFS does not reuse stale intermediate results.
"""

from __future__ import annotations

import os
import platform
import re
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml

from eda_repro.compare import compare_records, load_record
from eda_repro.metrics import PRIMARY_METRICS
from eda_repro.perturbations import CLASS_A, SEED_KINDS, SEEDING, Perturbation
from eda_repro.process_state import ProcessState, ProcessStateError
from eda_repro.stats import TIMING_MARGINS

FLOWS = ("orfs", "librelane")
EXECUTORS = ("docker", "native")
PLATFORMS = ("linux/amd64", "linux/arm64")
RECORD = "run.json"
_REP = re.compile(r"^rep-\d+$")


class CampaignError(ValueError):
    pass


@dataclass(frozen=True)
class Trial:
    campaign: str
    condition: str
    flow: str
    technology: str
    design: str
    perturbation: Perturbation
    rep: int
    threads: int
    env: dict[str, str] = field(default_factory=dict)
    variables: dict[str, str] = field(default_factory=dict)
    reference: str = ""
    reference_perturbation: Perturbation = field(default_factory=Perturbation)
    process_state: ProcessState = field(default_factory=ProcessState)
    executor: str = "docker"
    platform: str = "linux/amd64"
    seeding: str = "fixed"
    clock_period: float | None = None
    orfs_version: str | None = None

    @property
    def case(self) -> tuple[str, str, str]:
        return (self.flow, self.technology, self.design)

    def path(self, root: Path) -> Path:
        return (
            root
            / self.campaign
            / self.condition
            / self.flow
            / self.technology
            / self.design
            / self.perturbation.id
            / f"rep-{self.rep:02d}"
        )

    @property
    def is_reference(self) -> bool:
        return (
            self.condition == self.reference
            and self.perturbation == self.reference_perturbation
            and self.rep == 1
        )

    def reference_path(self, root: Path) -> Path:
        campaign, _, condition = self.reference.rpartition("/")
        ref = Trial(
            campaign or self.campaign,
            condition,
            *self.case,
            self.reference_perturbation,
            1,
            self.threads,
        )
        return ref.path(root)


def _strings(mapping: Any, what: str) -> dict[str, str]:
    if mapping is None:
        return {}
    if not isinstance(mapping, dict):
        raise CampaignError(f"{what} must be a mapping")
    return {str(k): str(v) for k, v in mapping.items()}


def parse_perturbations(specs: list[str]) -> list[Perturbation]:
    """Perturbation specs; `kind:A..B` expands a class-A kind to seeds A, A+1, ..., B."""
    out = []
    for spec in specs:
        kind, _, arg = str(spec).partition(":")
        first, sep, last = arg.partition("..")
        if sep:
            if kind not in CLASS_A:
                raise CampaignError(f"ranges are for class-A perturbations only: {spec!r}")
            try:
                seeds = range(int(first), int(last) + 1)
            except ValueError as e:
                raise CampaignError(f"invalid range {spec!r}") from e
            out += [Perturbation(kind, seed=n) for n in seeds]
        else:
            out.append(Perturbation.parse(str(spec)))
    if len(set(out)) != len(out):
        raise CampaignError(f"duplicate perturbations in {specs}")
    return out


def load_spec(path: Path) -> list[Trial]:
    """Trials of a campaign spec, in spec order (groups, cases, perturbations, reps)."""
    spec = yaml.safe_load(path.read_text()) or {}
    campaign = spec.get("campaign")
    if not campaign or not isinstance(spec.get("groups"), list):
        raise CampaignError(f"{path}: needs 'campaign' and a list of 'groups'")
    trials: list[Trial] = []
    conditions: set[str] = set()
    for group in spec["groups"]:
        condition, flow = group.get("condition"), group.get("flow")
        if not condition or flow not in FLOWS:
            raise CampaignError(f"{path}: each group needs a 'condition' and a flow in {FLOWS}")
        conditions.add(condition)
        cases = group.get("cases")
        if not isinstance(cases, dict) or not cases:
            raise CampaignError(f"{path}: group {condition!r} needs 'cases' (technology: designs)")
        reps = int(group.get("reps", 1))
        threads = int(group.get("threads", 4))
        if reps < 1 or threads < 1:
            raise CampaignError(f"{path}: group {condition!r}: reps and threads must be >= 1")
        perturbations = parse_perturbations(group.get("perturbations", ["none"]))
        if flow == "librelane" and any(p.kind in (*SEED_KINDS, "unseeded") for p in perturbations):
            raise CampaignError(f"{path}: LibreLane exposes no seed ({condition!r})")
        env = _strings(group.get("env"), "env")
        variables = _strings(group.get("variables"), "variables")
        if variables and flow != "orfs":
            raise CampaignError(f"{path}: 'variables' are ORFS make variables ({condition!r})")
        reference = group.get("reference", condition)
        reference_perturbation = Perturbation.parse(group.get("reference_perturbation", "none"))
        try:
            state = ProcessState(
                aslr=bool(group.get("aslr", True)), env_padding=int(group.get("env_padding", 0))
            )
        except ProcessStateError as e:
            raise CampaignError(f"{path}: group {condition!r}: {e}") from e
        executor = group.get("executor", "docker")
        platform_ = group.get("platform", "linux/amd64")
        if platform_ not in PLATFORMS or (platform_ != "linux/amd64" and flow != "librelane"):
            raise CampaignError(f"{path}: {condition!r}: platform {platform_!r} (arm64: LibreLane)")
        if executor not in EXECUTORS or (executor == "native" and flow != "orfs"):
            raise CampaignError(f"{path}: {condition!r}: executor {executor!r} (native: ORFS only)")
        seeding = group.get("seeding", "fixed")
        if seeding not in SEEDING or (seeding != "fixed" and flow != "orfs"):
            raise CampaignError(f"{path}: {condition!r}: seeding {seeding!r} (ORFS: {SEEDING})")
        clock_period = group.get("clock_period")
        if clock_period is not None:
            if flow != "orfs" or isinstance(clock_period, bool):
                raise CampaignError(f"{path}: {condition!r}: clock_period is ORFS only")
            try:
                clock_period = float(clock_period)
            except (TypeError, ValueError) as e:
                raise CampaignError(f"{path}: {condition!r}: clock_period must be a number") from e
            if clock_period <= 0:
                raise CampaignError(f"{path}: {condition!r}: clock_period must be positive")
        orfs_version = group.get("orfs_version")
        if orfs_version is not None:
            if flow != "orfs" or executor != "docker":
                raise CampaignError(f"{path}: {condition!r}: orfs_version is ORFS (docker) only")
            if any(p.kind in SEED_KINDS for p in perturbations):
                # Older ORFS has no GPL_RANDOM_SEED: a seed would silently change only OR_SEED.
                raise CampaignError(f"{path}: {condition!r}: no seeds with orfs_version yet")
            orfs_version = str(orfs_version)
        for technology, designs in cases.items():
            for design in designs:
                for perturbation in perturbations:
                    for rep in range(1, reps + 1):
                        trials.append(
                            Trial(
                                campaign,
                                condition,
                                flow,
                                technology,
                                design,
                                perturbation,
                                rep,
                                threads,
                                env,
                                variables,
                                reference,
                                reference_perturbation,
                                state,
                                executor,
                                platform_,
                                seeding,
                                clock_period,
                                orfs_version,
                            )
                        )
    paths = {t.path(Path()) for t in trials}
    if len(paths) != len(trials):
        raise CampaignError(f"{path}: the same trial appears in more than one group")
    internal = [t for t in trials if "/" not in t.reference]
    unknown = {t.reference for t in internal} - conditions
    if unknown:
        raise CampaignError(f"{path}: reference conditions not in the spec: {sorted(unknown)}")
    missing = {t.reference_path(Path()) for t in internal} - paths
    if missing:
        raise CampaignError(f"{path}: reference runs not in the spec: {sorted(map(str, missing))}")
    return trials


def pending(trials: Iterable[Trial], root: Path) -> list[Trial]:
    return [t for t in trials if not (t.path(root) / RECORD).exists()]


def set_aside(run_dir: Path) -> Path | None:
    """Move an interrupted trial (no run.json) out of the way; return its new path."""
    if not run_dir.exists() or (run_dir / RECORD).exists():
        return None
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    target = run_dir.with_name(f"{run_dir.name}.interrupted-{stamp}")
    run_dir.rename(target)
    return target


def run_trial(
    trial: Trial,
    root: Path,
    versions: dict[str, Any],
    technologies: dict[str, Any],
    executor: Any,
    pdk_root: Path,
    native_executor: Any = None,
) -> dict[str, Any]:
    from eda_repro.flows.librelane import LibreLaneJob, run_librelane
    from eda_repro.flows.orfs import OrfsJob, run_orfs
    from eda_repro.versions import orfs_version

    out = trial.path(root)
    set_aside(out)
    technology = technologies[trial.technology]
    # On Linux, write outputs as the calling user; Docker Desktop maps ownership itself.
    user = None if platform.system() == "Darwin" else f"{os.getuid()}:{os.getgid()}"
    if trial.flow == "orfs":
        job = OrfsJob(trial.design, technology, trial.threads, trial.variables)
        if trial.executor == "native" and native_executor is None:
            raise CampaignError("native trial without a native build")
        record = run_orfs(
            job,
            out,
            orfs_version(versions, trial.orfs_version),
            executor,
            trial.perturbation,
            user,
            trial.env,
            trial.process_state,
            native_executor if trial.executor == "native" else None,
            trial.seeding,
            trial.clock_period,
        )
    else:
        job = LibreLaneJob(trial.design, technology, trial.threads)
        record = run_librelane(
            job,
            out,
            versions,
            executor,
            pdk_root,
            trial.perturbation,
            user,
            trial.env,
            trial.process_state,
            trial.platform,
        )
    return record


def run_campaign(
    trials: list[Trial],
    root: Path,
    run_one: Callable[[Trial], dict[str, Any]],
    jobs: int = 1,
    log: Callable[[str], None] | None = None,
    on_abort: Callable[[], None] | None = None,
) -> list[tuple[Trial, dict[str, Any] | None]]:
    """Run the pending trials, `jobs` at a time; failures of one trial do not stop the others.

    Reference runs go first so that partial campaigns can already be compared. If the campaign
    is interrupted (KeyboardInterrupt, SystemExit), queued trials are cancelled and `on_abort`
    stops the running ones before the worker threads are joined.
    """
    log = log or (lambda line: print(line, flush=True))
    todo = sorted(pending(trials, root), key=lambda t: not t.is_reference)
    log(f"{len(todo)} of {len(trials)} trials pending, {jobs} at a time")
    results: list[tuple[Trial, dict[str, Any] | None]] = []
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        futures = {pool.submit(run_one, t): t for t in todo}
        try:
            done = list(_collect(futures, root, len(todo), log))
        except BaseException:
            pool.shutdown(wait=False, cancel_futures=True)
            if on_abort:
                on_abort()
            raise
        results.extend(done)
    return results


def _collect(futures, root, total, log):
    """Yield (trial, record or None) as trials finish, logging one line each."""
    for i, future in enumerate(as_completed(futures), 1):
        t = futures[future]
        name = t.path(root).relative_to(root)
        try:
            record = future.result()
        except Exception as e:  # noqa: BLE001 - one broken trial must not stop the campaign
            log(f"[{i}/{total}] {name}: error: {e}")
            yield t, None
            continue
        status = "ok" if record.get("metrics") else f"no metrics ({record.get('metrics_error')})"
        wall = record.get("wall_time_s") or 0
        log(f"[{i}/{total}] {name}: rc={record.get('returncode')} {status} {wall:.0f}s")
        yield t, record


@dataclass
class CaseSummary:
    campaign: str
    condition: str
    case: tuple[str, str, str]
    perturbation: str
    runs: int = 0
    completed: int = 0
    identical: int = 0  # R1: all common flow artifacts identical to the reference
    signoff_different: int = 0  # runs whose LVS extraction outputs differ (not part of R1)
    same_metrics: int = 0  # R2
    first_divergence: dict[str, int] = field(default_factory=dict)
    max_abs_delta: dict[str, float] = field(default_factory=dict)
    same_pass_fail: dict[float, int] = field(default_factory=dict)
    wall_time_s: list[float] = field(default_factory=list)
    reference_missing: bool = False

    @property
    def strength(self) -> str:
        """Strongest result held by every completed run (R3 needs T_high from E2: not decided
        here; no E1 group falls below R2)."""
        if self.reference_missing or self.completed == 0:
            return "-"
        if self.completed < self.runs:
            return "incomplete"
        if self.identical == self.completed:
            return "R1"
        if self.same_metrics == self.completed:
            return "R2"
        if self.same_pass_fail.get(TIMING_MARGINS[0]) == self.completed:
            return "R4 (R3 pending T)"
        return "none (R3 pending T)"


def summarize(trials: list[Trial], root: Path) -> list[CaseSummary]:
    """Per condition, case and perturbation: every run compared with the case's reference."""
    groups: dict[tuple, CaseSummary] = {}
    for t in trials:
        key = (t.condition, t.case, t.perturbation.id)
        s = groups.setdefault(key, CaseSummary(t.campaign, t.condition, t.case, t.perturbation.id))
        s.runs += 1
        run_dir = t.path(root)
        if not (run_dir / RECORD).exists():
            continue
        record = load_record(run_dir)
        if not record.get("metrics"):
            continue
        s.completed += 1
        if record.get("wall_time_s"):
            s.wall_time_s.append(record["wall_time_s"])
        ref_dir = t.reference_path(root)
        if not (ref_dir / RECORD).exists():
            s.reference_missing = True
            continue
        c = compare_records(load_record(ref_dir), record)
        if c.signoff_different:
            s.signoff_different += 1
        if not c.different and not c.only_in_a and not c.only_in_b:
            s.identical += 1
        else:
            first = c.first_divergence or "(different file sets)"
            s.first_divergence[first] = s.first_divergence.get(first, 0) + 1
        deltas = [c.metric_deltas.get(m) for m in PRIMARY_METRICS]
        if all(d == 0 for d in deltas):
            s.same_metrics += 1
        for m, d in zip(PRIMARY_METRICS, deltas, strict=True):
            if d is not None:
                s.max_abs_delta[m] = max(s.max_abs_delta.get(m, 0.0), abs(d))
        for margin, r4 in c.r4.items():
            if r4["same_pass_fail"]:
                s.same_pass_fail[margin] = s.same_pass_fail.get(margin, 0) + 1
    return list(groups.values())


def summary_rows(summaries: list[CaseSummary]) -> list[dict[str, Any]]:
    rows = []
    for s in summaries:
        flow, technology, design = s.case
        row: dict[str, Any] = {
            "condition": s.condition,
            "flow": flow,
            "technology": technology,
            "design": design,
            "perturbation": s.perturbation,
            "runs": s.runs,
            "completed": s.completed,
            "strength": s.strength,
            "R1_identical": s.identical,
            "R2_same_metrics": s.same_metrics,
            "signoff_different": s.signoff_different,
        }
        for margin in TIMING_MARGINS:
            row[f"R4_same_{margin:.0%}"] = s.same_pass_fail.get(margin, 0)
        for m in PRIMARY_METRICS:
            row[f"max_abs_delta_{m}"] = s.max_abs_delta.get(m)
        row["first_divergence"] = "; ".join(
            f"{Path(k).name} x{v}" for k, v in sorted(s.first_divergence.items())
        )
        row["mean_wall_time_s"] = sum(s.wall_time_s) / len(s.wall_time_s) if s.wall_time_s else None
        rows.append(row)
    return rows


# Metrics exported per run: the primary ones and the routed wirelength (claims metric).
RUN_METRICS = (*PRIMARY_METRICS, "wirelength")
# ORFS stages by artifact prefix ("5_1_grt.odb" -> grt, "5_2_route.odb" -> route).
ORFS_STAGES = {"1": "synth", "2": "floorplan", "3": "place", "4": "cts", "6": "final"}


def _metric(record: dict[str, Any], metric: str) -> float | None:
    m = record.get("metrics") or {}
    value = (m.get("primary") or {}).get(metric)
    return value if value is not None else (m.get("secondary") or {}).get(metric)


def orfs_stage(path: str) -> str | None:
    name = Path(path).name
    prefix = name.split("_", 1)[0]
    if prefix == "5":
        return "grt" if name.startswith("5_1_") else "route"
    return ORFS_STAGES.get(prefix)


def run_rows(trials: list[Trial], root: Path) -> list[dict[str, Any]]:
    """One row per completed run: signed relative deltas against the case's reference, R4 per
    timing margin, and which flow artifacts differ (per ORFS stage: same | differs)."""
    rows = []
    references: dict[Path, dict[str, Any] | None] = {}
    for t in trials:
        if not (t.path(root) / RECORD).exists():
            continue
        record = load_record(t.path(root))
        ref_dir = t.reference_path(root)
        if ref_dir not in references:
            references[ref_dir] = load_record(ref_dir) if (ref_dir / RECORD).exists() else None
        reference = references[ref_dir]
        flow, technology, design = t.case
        row: dict[str, Any] = {
            "condition": t.condition,
            "flow": flow,
            "technology": technology,
            "design": design,
            "kind": t.perturbation.kind,
            "perturbation": t.perturbation.id,
            "value": t.perturbation.value,
            "rep": t.rep,
            "threads": t.threads,
            "executor": t.executor,
            "platform": t.platform,
        }
        for m in RUN_METRICS:
            v = _metric(record, m)
            ref = _metric(reference, m) if reference else None
            row[m] = v
            row[f"{m}_ref"] = ref
            row[f"{m}_delta"] = v / ref - 1.0 if v is not None and ref else None
        comparison = compare_records(reference, record) if reference else None
        for mu in TIMING_MARGINS:
            r4 = comparison.r4[mu] if comparison else {}
            row[f"timing_pass_{mu:.0%}"] = r4.get("timing_pass")
            row[f"same_pass_fail_{mu:.0%}"] = r4.get("same_pass_fail")
        outcome, ref_outcome = record.get("outcome") or {}, (reference or {}).get("outcome") or {}
        row["drc_clean"], row["ref_drc_clean"] = (
            outcome.get("drc_clean"),
            ref_outcome.get("drc_clean"),
        )
        row["lvs_clean"], row["ref_lvs_clean"] = (
            outcome.get("lvs_clean"),
            ref_outcome.get("lvs_clean"),
        )
        different = comparison.different if comparison else []
        row["identical_files"] = len(comparison.identical) if comparison else None
        row["different_files"] = len(different) if comparison else None
        row["first_divergence"] = comparison.first_divergence if comparison else None
        row["different"] = "; ".join(Path(p).name for p in different)
        row["signoff_different"] = "; ".join(
            Path(p).name for p in (comparison.signoff_different if comparison else [])
        )
        if flow == "orfs" and comparison:
            for stage in ("synth", "floorplan", "place", "cts", "grt", "route", "final"):
                files = [p for p in comparison.identical + different if orfs_stage(p) == stage]
                row[f"stage_{stage}"] = (
                    None
                    if not files
                    else "differs"
                    if any(orfs_stage(p) == stage for p in different)
                    else "same"
                )
        rows.append(row)
    return rows


STAGES = ("synth", "floorplan", "place", "cts", "grt", "route", "final")
FINAL_VIEWS = ("6_final.def", "6_final.gds", "6_final.v")
# The OPENROAD_HIERARCHICAL ODB nondeterminism (01-determinism, L0): only this synthesis file
# differs, with the same netlist.
HIERARCHICAL_ODB = "1_synth.odb"


def stage_rows(runs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Where each kind of perturbation first changes the ORFS flow, from `run_rows` rows: per
    kind, the runs whose artifacts of each stage differ from the reference, whose final views
    (DEF, GDS, netlist) differ, and whose primary metrics differ. A synthesis difference only in
    the ODB (`hierarchical_odb`) is the known nondeterminism, not counted as a synthesis change.
    """
    by_kind: dict[str, list[dict[str, Any]]] = {}
    for r in runs:
        if r["flow"] == "orfs" and r.get("stage_final") is not None:
            by_kind.setdefault(r["kind"], []).append(r)
    rows = []
    for kind, rs in by_kind.items():
        row: dict[str, Any] = {"kind": kind, "runs": len(rs)}
        hier = 0
        for r in rs:
            different = [p for p in (r["different"] or "").split("; ") if p]
            synth = [p for p in different if orfs_stage(p) == "synth"]
            r_hier = synth == [HIERARCHICAL_ODB]
            hier += r_hier
            for stage in STAGES:
                differs = r[f"stage_{stage}"] == "differs" and not (stage == "synth" and r_hier)
                row[stage] = row.get(stage, 0) + differs
            row["final_views"] = row.get("final_views", 0) + any(
                p in FINAL_VIEWS for p in different
            )
            row["metrics"] = row.get("metrics", 0) + any(
                float(r[f"{m}_delta"] or 0) != 0 for m in PRIMARY_METRICS
            )
        row["hierarchical_odb"] = hier
        rows.append(row)
    return rows
