"""Command-line entry point: `eda-repro`."""

from __future__ import annotations

import argparse
import csv
import json
import os
import platform
import signal
import sys
from pathlib import Path

from eda_repro import campaign as camp
from eda_repro.compare import compare_records, load_record
from eda_repro.executor import DockerExecutor, ExecutorError
from eda_repro.flows.librelane import LibreLaneJob, run_librelane
from eda_repro.flows.orfs import OrfsJob, reparse, run_orfs
from eda_repro.native import NativeBuildError
from eda_repro.pdk import setup_orfs_platforms
from eda_repro.perturbations import Perturbation, PerturbationError
from eda_repro.provenance import repo_state
from eda_repro.technologies import TechnologyError, load_technologies
from eda_repro.tools.install import install_tools
from eda_repro.versions import DEFAULT_VERSIONS_FILE, VersionsError, load_versions


def _setup_pdk(args: argparse.Namespace) -> int:
    versions = load_versions(args.versions)
    commit = versions["orfs"]["commit"]
    print(f"Fetching ORFS platforms at {versions['orfs']['release']} ({commit[:9]})...")
    for link in setup_orfs_platforms(versions, args.pdk_dir):
        print(f"  {link} -> {link.readlink()}")
    return 0


def _install_tools(args: argparse.Namespace) -> int:
    versions = load_versions(args.versions)
    for prefix in install_tools(versions, args.tools, prereqs=not args.skip_prereqs):
        print(f"  {prefix}")
    return 0


def _technologies(args: argparse.Namespace) -> int:
    technologies = load_technologies(load_versions(args.versions))
    for tech in technologies.values():
        orfs = tech.orfs.platform
        if tech.orfs.variables:
            orfs += " " + " ".join(f"{k}={v}" for k, v in tech.orfs.variables.items())
        ll = tech.librelane
        librelane = f"{ll.pdk} ({ll.scl})" if ll else "-"
        print(f"{tech.name:<12} orfs: {orfs:<22} librelane: {librelane}")
    return 0


def _run_orfs(args: argparse.Namespace) -> int:
    versions = load_versions(args.versions)
    technology = load_technologies(versions)[args.technology]
    variables = dict(v.split("=", 1) for v in args.var)
    job = OrfsJob(args.design, technology, args.threads, variables)
    executor = DockerExecutor()
    if args.pull:
        executor.pull(versions["orfs"]["image"], "linux/amd64")
    # On Linux, write outputs as the calling user; Docker Desktop maps ownership itself.
    user = None if platform.system() == "Darwin" else f"{os.getuid()}:{os.getgid()}"
    container_env = dict(v.split("=", 1) for v in args.env)
    record = run_orfs(
        job,
        args.out,
        versions,
        executor,
        perturbation=Perturbation.parse(args.perturb),
        user=user,
        container_env=container_env,
    )
    summary = {k: record.get(k) for k in ("returncode", "wall_time_s", "metrics", "metrics_error")}
    print(json.dumps(summary, indent=2, default=str))
    return 0 if record["returncode"] == 0 and record.get("metrics") else 1


def _run_librelane(args: argparse.Namespace) -> int:
    versions = load_versions(args.versions)
    technology = load_technologies(versions)[args.technology]
    job = LibreLaneJob(args.design, technology, args.threads)
    executor = DockerExecutor()
    if args.pull:
        executor.pull(versions["librelane"]["image"], "linux/amd64")
    user = None if platform.system() == "Darwin" else f"{os.getuid()}:{os.getgid()}"
    container_env = dict(v.split("=", 1) for v in args.env)
    record = run_librelane(
        job,
        args.out,
        versions,
        executor,
        args.pdk_root.resolve(),
        perturbation=Perturbation.parse(args.perturb),
        user=user,
        container_env=container_env,
    )
    keys = ("returncode", "flow_completed", "wall_time_s", "metrics", "outcome", "metrics_error")
    print(json.dumps({k: record.get(k) for k in keys}, indent=2, default=str))
    return 0 if record.get("flow_completed") else 1


def _reparse(args: argparse.Namespace) -> int:
    from eda_repro.flows import librelane

    for run_dir in args.runs:
        flow = load_record(run_dir).get("flow")
        record = librelane.reparse(run_dir) if flow == "librelane" else reparse(run_dir)
        print(run_dir, json.dumps(record["metrics"] or record["metrics_error"], default=str))
    return 0


def _prune(args: argparse.Namespace) -> int:
    from eda_repro.prune import prune

    run_dirs = [p.parent for root in args.roots for p in sorted(root.rglob("run.json"))]
    files = size = 0
    for run_dir in run_dirs:
        n, b = prune(run_dir, dry_run=args.dry_run)
        files, size = files + n, size + b
    verb = "would remove" if args.dry_run else "removed"
    print(f"{len(run_dirs)} runs: {verb} {files} files, {size / 1e9:.1f} GB")
    return 0


def _compare(args: argparse.Namespace) -> int:
    c = compare_records(load_record(args.a), load_record(args.b))
    print(
        f"artifacts identical: {len(c.identical)}, different: {len(c.different)}, "
        f"only in A: {len(c.only_in_a)}, only in B: {len(c.only_in_b)}"
    )
    print(f"first diverging artifact: {c.first_divergence or '-'}")
    for path in c.different:
        print(f"  differs: {path}")
    for path in c.signoff_different:
        print(f"  differs (signoff, not R1): {path}")
    for metric, delta in c.metric_deltas.items():
        print(f"  {metric}: " + ("n/a" if delta is None else f"{delta:+.4%}"))
    for margin, r4 in c.r4.items():
        print(f"R4 (B vs reference A, timing margin {margin:.0%}): {r4}")
    return 0


def _campaign_trials(args: argparse.Namespace) -> list[camp.Trial]:
    trials = camp.load_spec(args.spec)
    if args.only:
        trials = [t for t in trials if args.only in str(t.path(Path()))]
    return trials


def _campaign_run(args: argparse.Namespace) -> int:
    trials = _campaign_trials(args)
    if args.dry_run:
        for t in camp.pending(trials, args.runs):
            print(t.path(args.runs))
        return 0
    state = repo_state()
    if state["dirty"] and not args.allow_dirty:
        print(
            "Error: uncommitted changes; commit first (or --allow-dirty for tests)", file=sys.stderr
        )
        return 1
    versions = load_versions(args.versions)
    technologies = load_technologies(versions)
    executor = DockerExecutor()
    if args.pull:
        for flow, plat in sorted(
            {(t.flow, t.platform) for t in trials} | {("orfs", "linux/amd64")}
        ):
            executor.pull(versions[flow]["image"], plat)
        for name in sorted({t.orfs_version for t in trials if t.orfs_version}):
            executor.pull(versions["orfs_versions"][name]["image"], "linux/amd64")
    native = None
    if any(t.executor == "native" for t in camp.pending(trials, args.runs)):
        from eda_repro.native import NativeExecutor

        native = NativeExecutor(versions)

    def run_one(trial: camp.Trial) -> dict:
        return camp.run_trial(
            trial, args.runs, versions, technologies, executor, args.pdk_root.resolve(), native
        )

    def stop_all() -> None:
        executor.stop_all()
        if native:
            native.stop_all()

    def interrupt(signum, _frame):
        # Ignore further signals (`uv run` forwards the same SIGTERM again), so that they do
        # not interrupt the removal of the running containers.
        for s in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT):
            signal.signal(s, signal.SIG_IGN)
        raise KeyboardInterrupt(signal.Signals(signum).name)

    # kill/hangup behave like Ctrl-C: running containers are removed, no record is written.
    signal.signal(signal.SIGTERM, interrupt)
    signal.signal(signal.SIGHUP, interrupt)
    try:
        results = camp.run_campaign(trials, args.runs, run_one, jobs=args.jobs, on_abort=stop_all)
    except KeyboardInterrupt:
        print("interrupted: running trials stopped; rerun to resume", file=sys.stderr)
        return 130
    failed = [t for t, r in results if r is None or not r.get("metrics")]
    print(f"done: {len(results) - len(failed)} with metrics, {len(failed)} without")
    return 1 if failed else 0


def _write_csv(path: Path | None, rows: list[dict]) -> None:
    if not path:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]) if rows else [])
        writer.writeheader()
        writer.writerows(rows)


def _fmt(value, spec: str) -> str:
    return "-" if value is None else format(value, spec)


def _campaign_noise(args: argparse.Namespace) -> int:
    from eda_repro.noise import analyze

    rows = analyze(_campaign_trials(args), args.runs)
    _write_csv(args.csv, rows)
    for r in rows:
        print(
            f"{r['flow']:<9} {r['technology']:<10} {r['design']:<9} {r['metric']:<22} "
            f"{r['completed']}/{r['trials']} T_design {_fmt(r['T_design'], '.3%')} "
            f"(rename {_fmt(r['T_rename'], '.3%')}, reorder {_fmt(r['T_reorder'], '.3%')}) "
            f"T_seed {_fmt(r['T_seed'], '.3%')} S_clock {_fmt(r['S_clock'], '.3f')} "
            f"null10 design {_fmt(r['null_tuner_design_10'], '.3%')} "
            f"seed {_fmt(r['null_tuner_seed_10'], '.3%')} "
            f"reorder identical {r['reorder_identical_to_reference']}/{r['reorder_runs']}"
        )
    return 0


def _load_ci(args: argparse.Namespace):
    from eda_repro.uncertainty import load_ci

    return load_ci(args.noise_ci) if args.noise_ci else None


def _campaign_noise_ci(args: argparse.Namespace) -> int:
    from eda_repro.uncertainty import threshold_ci_rows

    rows = threshold_ci_rows(_campaign_trials(args), args.runs)
    _write_csv(args.csv, rows)
    for r in rows:
        parts = []
        for q in ("T_seed", "T_design", "T_high", "G10_seed"):
            if r[q] is not None:
                parts.append(f"{q} {r[q]:.2%} [{r[q + '_lo']:.2%}, {r[q + '_hi']:.2%}]")
        print(
            f"{r['flow']:<9} {r['technology']:<10} {r['design']:<9} {r['metric']:<22} "
            + "  ".join(parts)
        )
    return 0


def _campaign_pool_check(args: argparse.Namespace) -> int:
    from eda_repro.uncertainty import pool_check_rows

    rows = pool_check_rows(_campaign_trials(args), args.runs, _load_ci(args))
    _write_csv(args.csv, rows)
    for r in rows:
        ci = (
            f" T_seed(11) {r['T_ci']:.2%} covers: boot {r['covered_boot']},"
            f" sub {r['covered_sub']}, gauss {r['covered_gauss']}"
            if r["T_ci"] is not None
            else ""
        )
        print(
            f"{r['flow']:<9} {r['technology']:<10} {r['design']:<9} {r['metric']:<22} "
            f"n={r['runs']} T {r['T_full']:.2%} [{r['T_full_lo']:.2%}, {r['T_full_hi']:.2%}] "
            f"pools {r['T_pool_median']:.2%} coverage {r['coverage']:.0%}{ci} "
            f"G10 {r['G10_full']:.2%} best_all {r['best_all']:.2%}"
        )
    return 0


def _campaign_claims(args: argparse.Namespace) -> int:
    from eda_repro import claims

    rows = claims.evaluate(
        claims.load_claims(args.claims),
        _campaign_trials(args),
        args.runs,
        claims.technology_names(args.technologies),
        _load_ci(args),
    )
    _write_csv(args.csv, rows)
    for r in rows:
        print(
            f"{r['paper'][:24]:<24} {r['design']:<13} {r['pdk']:<9} {r['metric']:<22} "
            f"{float(r['claimed_delta']):+.2%} T_low {_fmt(r['T_low'], '.2%')} "
            f"T_high {_fmt(r['T_high'], '.2%')} {r['group'] or 'no case'}"
        )
    for column in ("group", "group_lo", "group_hi") if args.noise_ci else ("group",):
        for scope, counts in claims.group_counts(rows, column).items():
            print(f"{column} {scope}: " + ", ".join(f"{g} {n}" for g, n in counts.items()))
    return 0


def _campaign_runs(args: argparse.Namespace) -> int:
    rows = camp.run_rows(_campaign_trials(args), args.runs)
    _write_csv(args.csv, rows)
    print(f"{len(rows)} completed runs" + (f" -> {args.csv}" if args.csv else ""))
    return 0


def _campaign_stages(args: argparse.Namespace) -> int:
    rows = camp.stage_rows(camp.run_rows(_campaign_trials(args), args.runs))
    _write_csv(args.csv, rows)
    for r in rows:
        stages = " ".join(f"{s} {r[s]}" for s in camp.STAGES)
        print(
            f"{r['kind']:<12} {r['runs']:>4} runs: {stages}; final views {r['final_views']}, "
            f"metrics {r['metrics']}, hierarchical ODB {r['hierarchical_odb']}"
        )
    return 0


def _campaign_runs_needed(args: argparse.Namespace) -> int:
    from eda_repro.noise import runs_needed_rows

    t_high, columns = None, ("pairs", "detect")
    if args.noise_ci:
        if not args.bound:
            raise KeyError("--noise-ci needs --bound lo or hi")
        t_high = {k: v[f"T_high_{args.bound}"] for k, v in _load_ci(args).items()}
        columns = ("pairs",)  # detect_* does not depend on T
    rows = runs_needed_rows(
        _campaign_trials(args), args.runs, jobs=args.jobs, t_high=t_high, columns=columns
    )
    _write_csv(args.csv, rows)
    for r in rows:
        pairs = " ".join(f"{k}={v}" for k, v in r.items() if k.startswith(("pairs_", "detect_")))
        print(
            f"{r['flow']:<9} {r['technology']:<10} {r['design']:<9} {r['metric']:<22} "
            f"{r['group']:<6} T {_fmt(r['T'], '.3%')} {pairs}"
        )
    return 0


def _campaign_paired(args: argparse.Namespace) -> int:
    from eda_repro.paired import load_thresholds, paired_rows

    rows = paired_rows(
        _campaign_trials(args),
        args.runs,
        args.baseline,
        load_thresholds(args.noise),
        _load_ci(args),
    )
    _write_csv(args.csv, rows)
    for r in rows:
        print(
            f"{r['condition']:<22} {r['technology']:<10} {r['design']:<5} {r['kind']:<7} "
            f"{r['metric']:<22} single {_fmt(r['single_run_delta'], '+.2%')} "
            f"median {r['median_delta']:+.2%} sign {r['sign_consistency']:.0%} "
            f"p {r['p_adjusted']:.3g} T_high {r['T_high']:.2%} {r['verdict']}"
            + (f" (lo {r['verdict_lo']}, hi {r['verdict_hi']})" if args.noise_ci else "")
        )
    return 0


def _campaign_summary(args: argparse.Namespace) -> int:
    rows = camp.summary_rows(camp.summarize(_campaign_trials(args), args.runs))
    _write_csv(args.csv, rows)
    for r in rows:
        deltas = " ".join(
            f"{k.removeprefix('max_abs_delta_')}={'-' if v is None else f'{v:.3%}'}"
            for k, v in r.items()
            if k.startswith("max_abs_delta_")
        )
        print(
            f"{r['condition']:<14} {r['flow']:<9} {r['technology']:<10} {r['design']:<9} "
            f"{r['perturbation']:<10} {r['completed']}/{r['runs']} {r['strength']:<20} "
            f"R1 {r['R1_identical']} R2 {r['R2_same_metrics']} max|d| {deltas}"
            + (f"  first: {r['first_divergence']}" if r["first_divergence"] else "")
        )
    return 0


def _build_native(args: argparse.Namespace) -> int:
    from eda_repro import native

    versions = load_versions(args.versions)
    if args.action == "fetch":
        src = native.fetch(versions)
        print(f"ORFS {versions['orfs']['commit'][:12]} with submodules verified in {src}")
        print(f"Next, install the system dependencies (root):\n  sudo {src.resolve()}/setup.sh")
        print("then: uv run eda-repro build-native build --threads 16")
    else:
        print(f"build info: {native.build(versions, args.threads)}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="eda-repro")
    parser.add_argument("--versions", type=Path, default=DEFAULT_VERSIONS_FILE)
    sub = parser.add_subparsers(dest="command", required=True)

    setup_pdk = sub.add_parser("setup-pdk", help="fetch pinned ORFS platforms into pdk/")
    setup_pdk.add_argument("--pdk-dir", type=Path, default=Path("pdk"))
    setup_pdk.set_defaults(func=_setup_pdk)

    tools = sub.add_parser("install-tools", help="build pinned standalone tools into tools/")
    tools.add_argument("tools", nargs="*", help="tools to build (default: all pinned)")
    tools.add_argument("--skip-prereqs", action="store_true", help="skip apt/brew packages")
    tools.set_defaults(func=_install_tools)

    technologies = sub.add_parser("technologies", help="list technologies and flow targets")
    technologies.set_defaults(func=_technologies)

    run = sub.add_parser("run-orfs", help="run one ORFS design in the pinned image")
    run.add_argument("design", help="ORFS design name, e.g. gcd")
    run.add_argument("technology", help="key of configs/technologies.yaml, e.g. sky130")
    run.add_argument("--out", type=Path, required=True, help="run directory")
    run.add_argument("--threads", type=int, default=4)
    run.add_argument(
        "--var",
        action="append",
        default=[],
        metavar="NAME=VALUE",
        help="extra ORFS make variable (repeatable)",
    )
    run.add_argument(
        "--env",
        action="append",
        default=[],
        metavar="NAME=VALUE",
        help="environment variable for the container (repeatable, recorded)",
    )
    run.add_argument(
        "--perturb",
        default="none",
        metavar="KIND[:ARG]",
        help="none | unseeded | seed:N | rename:N | reorder:N | clock:REL | utilization:PTS",
    )
    run.add_argument("--pull", action="store_true", help="pull the pinned image first")
    run.set_defaults(func=_run_orfs)

    ll = sub.add_parser("run-librelane", help="run one design in the pinned LibreLane image")
    ll.add_argument("design", help="ORFS design whose configuration is reused, e.g. gcd")
    ll.add_argument("technology", help="key of configs/technologies.yaml, e.g. sky130")
    ll.add_argument("--out", type=Path, required=True, help="run directory")
    ll.add_argument("--threads", type=int, default=4)
    ll.add_argument(
        "--pdk-root",
        type=Path,
        default=Path("pdk/ciel"),
        help="ciel PDK root with the pinned PDK version",
    )
    ll.add_argument(
        "--perturb",
        default="none",
        metavar="KIND[:ARG]",
        help="none | rename:N | reorder:N | clock:REL | utilization:PTS",
    )
    ll.add_argument("--env", action="append", default=[], metavar="NAME=VALUE")
    ll.add_argument("--pull", action="store_true", help="pull the pinned image first")
    ll.set_defaults(func=_run_librelane)

    rp = sub.add_parser("reparse", help="recompute metrics of existing runs")
    rp.add_argument("runs", nargs="+", type=Path, help="run directories")
    rp.set_defaults(func=_reparse)

    pr = sub.add_parser("prune", help="remove intermediate layout files from finished runs")
    pr.add_argument("roots", nargs="+", type=Path, help="directories searched for run.json")
    pr.add_argument("--dry-run", action="store_true", help="only report what would go")
    pr.set_defaults(func=_prune)

    cmp = sub.add_parser("compare", help="compare two runs (hashes and primary metrics)")
    cmp.add_argument("a", type=Path)
    cmp.add_argument("b", type=Path)
    cmp.set_defaults(func=_compare)

    bn = sub.add_parser("build-native", help="native ORFS build at the pinned commit (E1 L3)")
    bn.add_argument("action", choices=("fetch", "build"))
    bn.add_argument("--threads", type=int, default=16)
    bn.set_defaults(func=_build_native)

    cg = sub.add_parser("campaign", help="run or summarize a campaign spec")
    cg_sub = cg.add_subparsers(dest="action", required=True)
    for name, func, help_ in (
        ("run", _campaign_run, "run the pending trials of a spec"),
        ("summary", _campaign_summary, "compare every run with its case's reference"),
        ("noise", _campaign_noise, "E2 analysis: noise thresholds, sensitivity, null tuner"),
        ("noise-ci", _campaign_noise_ci, "E2: intervals of the thresholds and of G(10)"),
        ("pool-check", _campaign_pool_check, "E2: threshold intervals checked on larger pools"),
        ("claims", _campaign_claims, "E2: published claims against the noise thresholds"),
        ("runs", _campaign_runs, "one row per run: signed deltas, R4, differing files"),
        ("stages", _campaign_stages, "per perturbation kind: ORFS stages whose files differ"),
        ("runs-needed", _campaign_runs_needed, "E2: pairs needed for a real verdict per effect"),
        ("paired", _campaign_paired, "paired verdicts of each condition against a baseline"),
    ):
        c = cg_sub.add_parser(name, help=help_)
        c.add_argument("spec", type=Path, help="campaign spec (YAML)")
        c.add_argument("--runs", type=Path, default=Path("runs"), help="runs root")
        c.add_argument("--only", help="only trials whose path contains this text")
        c.set_defaults(func=func)
        if name == "run":
            c.add_argument("--jobs", type=int, default=1, help="trials in parallel")
            c.add_argument("--pdk-root", type=Path, default=Path("pdk/ciel"))
            c.add_argument("--pull", action="store_true", help="pull the pinned images first")
            c.add_argument("--dry-run", action="store_true", help="list pending trials")
            c.add_argument("--allow-dirty", action="store_true", help=argparse.SUPPRESS)
        else:
            c.add_argument("--csv", type=Path, help="also write the table as CSV")
        if name == "paired":
            c.add_argument("--baseline", required=True, help="condition of configuration A")
            c.add_argument("--noise", type=Path, required=True, help="E2 noise table (CSV)")
        if name == "runs-needed":
            c.add_argument("--jobs", type=int, default=1, help="processes in parallel")
            c.add_argument("--bound", choices=("lo", "hi"), help="end of the T_high interval")
        if name in ("claims", "paired", "runs-needed", "pool-check"):
            c.add_argument("--noise-ci", type=Path, help="threshold intervals (noise-ci CSV)")
        if name == "claims":
            c.add_argument(
                "--claims",
                type=Path,
                default=Path("experiments/02-intrinsic-noise/claimed-improvements.csv"),
            )
            c.add_argument("--technologies", type=Path, default=Path("configs/technologies.yaml"))

    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except (
        camp.CampaignError,
        NativeBuildError,
        ExecutorError,
        FileExistsError,
        FileNotFoundError,
        KeyError,
        PerturbationError,
        TechnologyError,
        VersionsError,
    ) as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
