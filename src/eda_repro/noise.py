"""E2 analysis per case: noise thresholds, class-B sensitivity, null tuner, R4 flips.

Implements the analysis of experiments/02-intrinsic-noise/README.md on the runs of a campaign
spec. Each case's reference run (shared with E1) is the unperturbed point: it counts as one
sample of every class-A type and as level 0 of every class-B sweep.

Two thresholds per case and metric (no pooled threshold enters R3 or the claims):

- `T_design` = max(`T_rename`, `T_reorder`), each the 95th percentile of |Δ_null| over its own
  type (with the reference): the main threshold. Types are never pooled (reorder is often
  exactly 0 and would lower the threshold); the design null tuner is the noisiest type's;
- `T_seed`: the same over the seeds (`seed`, all three ORFS seeds changed together). Expected
  to be an upper bound (GRT_SEED switches global routing to its randomized mode), but not always
  above `T_design`: the claims use the lower and the higher of the two (`claims.py`).

`T` is `T_design` where the case has RTL variants, otherwise `T_seed`. `T_all` (all class-A
types pooled) is kept as a diagnostic only. The single-seed kinds (`seed_gpl`, `seed_grt`,
`seed_or`) get their own thresholds, to show which step carries the seed noise.

Routed wirelength is analyzed too, as the claims metric (README): most published claims are on
it, so claims need its threshold, but it is not a primary metric and never decides R2/R3 or a
paired verdict.
"""

from __future__ import annotations

import hashlib
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Any

from eda_repro.campaign import RECORD, Trial
from eda_repro.compare import compare_records, load_record
from eda_repro.metrics import PRIMARY_METRICS
from eda_repro.perturbations import CLASS_A, CLASS_B, RTL_KINDS
from eda_repro.stats import (
    ALPHA,
    TIMING_MARGINS,
    equivalent_change,
    noise_threshold,
    null_tuner,
    runs_needed,
    sensitivity,
)

NULL_TUNER_N = (10, 100)
EFFECTS = (0.005, 0.01, 0.02, 0.05)  # true relative effects for runs_needed
MAX_PAIRS = 100
CLAIM_METRICS = ("wirelength",)  # claims metric: thresholds for published claims only
# The two noise groups: RTL variants (main threshold) and seeds.
GROUPS = {"design": RTL_KINDS, "seed": ("seed",)}


def _primary(record: dict[str, Any] | None) -> dict[str, float] | None:
    if not record or not record.get("metrics"):
        return None
    return record["metrics"].get("primary")


def _value(record: dict[str, Any], metric: str) -> float | None:
    m = record["metrics"]
    value = (m.get("primary") or {}).get(metric)
    return value if value is not None else (m.get("secondary") or {}).get(metric)


def _threshold(values: list[float]) -> float | None:
    return noise_threshold(values) if len(values) >= 2 else None


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def rtl_changed(run_dir: Path, record: dict[str, Any]) -> dict[str, Any]:
    """Whether an RTL variant really differs from the original: changed file contents, and a
    changed source-file order (the original order is the base names in sorted order, as ORFS's
    `$(sort $(wildcard ...))`; checked against the files in `inputs/original`)."""
    rtl, original = run_dir / "inputs" / "rtl", run_dir / "inputs" / "original"
    names = sorted(p.name for p in rtl.glob("*")) if rtl.is_dir() else []
    changed = [n for n in names if _sha256(rtl / n) != _sha256(original / n)]
    order = [
        Path(f).name for f in record.get("make_variables", {}).get("VERILOG_FILES", "").split()
    ]
    return {"files_changed": len(changed), "files": len(names), "order_changed": order != names}


def metric_values(trials: list[Trial], root: Path) -> dict[tuple, dict[str, list[float]]]:
    """Per (flow, technology, design, metric): the values of each class-A kind, the reference
    first (as in the thresholds)."""
    out: dict[tuple, dict[str, list[float]]] = {}
    references: dict[tuple, dict[str, Any] | None] = {}
    for t in trials:
        if t.perturbation.kind not in CLASS_A or not (t.path(root) / RECORD).exists():
            continue
        record = load_record(t.path(root))
        if not _primary(record):
            continue
        if t.case not in references:
            ref_dir = t.reference_path(root)
            ref = load_record(ref_dir) if (ref_dir / RECORD).exists() else None
            references[t.case] = ref if _primary(ref) else None
        for metric in (*PRIMARY_METRICS, *CLAIM_METRICS):
            value = _value(record, metric)
            if value is None:
                continue
            kinds = out.setdefault((*t.case, metric), {})
            if t.perturbation.kind not in kinds:
                ref = references[t.case]
                ref_value = _value(ref, metric) if ref else None
                kinds[t.perturbation.kind] = [ref_value] if ref_value is not None else []
            kinds[t.perturbation.kind].append(value)
    return out


def analyze(trials: list[Trial], root: Path) -> list[dict[str, Any]]:
    """One row per case and metric (primary metrics, then the claims metric)."""
    cases: dict[tuple, list[Trial]] = defaultdict(list)
    for t in trials:
        cases[t.case].append(t)
    rows = []
    for case, case_trials in cases.items():
        ref_dir = case_trials[0].reference_path(root)
        reference = load_record(ref_dir) if (ref_dir / RECORD).exists() else None
        ref_primary = _primary(reference)
        runs = []  # (trial, record) with metrics
        for t in case_trials:
            if (t.path(root) / RECORD).exists():
                record = load_record(t.path(root))
                if _primary(record):
                    runs.append((t, record))
        flips = {(g, mu): 0 for g in GROUPS for mu in TIMING_MARGINS}
        rtl = {k: {"runs": 0, "inputs_changed": 0, "identical_to_reference": 0} for k in RTL_KINDS}
        for t, r in runs:
            kind = t.perturbation.kind
            comparison = compare_records(reference, r) if reference else None
            for group, kinds in GROUPS.items():
                if kind in kinds and comparison:
                    for mu, r4 in comparison.r4.items():
                        flips[(group, mu)] += r4["same_pass_fail"] is False
            if kind in RTL_KINDS:
                changed = rtl_changed(t.path(root), r)
                rtl[kind]["runs"] += 1
                rtl[kind]["inputs_changed"] += bool(
                    changed["files_changed"] or changed["order_changed"]
                )
                if comparison and not (
                    comparison.different or comparison.only_in_a or comparison.only_in_b
                ):
                    rtl[kind]["identical_to_reference"] += 1
        for metric in (*PRIMARY_METRICS, *CLAIM_METRICS):
            ref_value = _value(reference, metric) if ref_primary else None
            valid = [(t, r) for t, r in runs if _value(r, metric) is not None]
            row: dict[str, Any] = {
                "flow": case[0],
                "technology": case[1],
                "design": case[2],
                "metric": metric,
                "primary": metric in PRIMARY_METRICS,
                "trials": len(case_trials),
                "completed": len(runs),
                "reference": ref_value,
            }
            base = [ref_value] if ref_value is not None else []

            def values_of(kinds, valid=valid, base=base, metric=metric):
                return base + [_value(r, metric) for t, r in valid if t.perturbation.kind in kinds]

            for kind in CLASS_A:
                values = values_of((kind,))
                row[f"T_{kind}"] = _threshold(values)
                row[f"n_{kind}"] = len(values) - len(base)
            # Each group's threshold is the largest of its types' thresholds, and its null tuner
            # that of the same (noisiest) type: types are never pooled.
            for g, kinds in GROUPS.items():
                typed = [(row[f"T_{k}"], k) for k in kinds if row[f"T_{k}"] is not None]
                noisiest = max(typed)[1] if typed else None
                row[f"T_{g}"] = max(typed)[0] if typed else None
                row[f"T_{g}_type"] = noisiest
                row[f"n_{g}"] = sum(row[f"n_{k}"] for k in kinds)
                values = values_of((noisiest,)) if noisiest else []
                for n in NULL_TUNER_N:
                    row[f"null_tuner_{g}_{n}"] = null_tuner(values, n) if len(values) >= 2 else None
            for kind in RTL_KINDS:
                values = values_of((kind,))
                for n in NULL_TUNER_N:
                    row[f"null_tuner_{kind}_{n}"] = (
                        null_tuner(values, n) if len(values) >= 2 else None
                    )
            row["T"] = row["T_design"] if row["T_design"] is not None else row["T_seed"]
            row["T_source"] = (
                "design" if row["T_design"] is not None else "seed" if row["T_seed"] else None
            )
            row["T_all"] = _threshold(values_of(CLASS_A))  # diagnostic only
            for kind in CLASS_B:
                levels = [0.0] if base else []
                values = list(base)
                for t, r in valid:
                    if t.perturbation.kind == kind:
                        levels.append(t.perturbation.value)
                        values.append(_value(r, metric))
                slope = None
                if base and len(levels) >= 3:
                    fit = sensitivity(levels, values, ref_value)
                    slope = fit.slope
                    row[f"residual_std_{kind}"] = fit.residual_std
                else:
                    row[f"residual_std_{kind}"] = None
                row[f"S_{kind}"] = slope
                for g in GROUPS:
                    threshold = row[f"T_{g}"]
                    row[f"p_eq_{kind}_{g}"] = (
                        equivalent_change(threshold, slope)
                        if slope is not None and threshold is not None
                        else None
                    )
            for g in GROUPS:
                for mu in TIMING_MARGINS:
                    row[f"R4_flips_{g}_{mu:.0%}"] = flips[(g, mu)] if reference else None
            for kind, counts in rtl.items():
                for key, value in counts.items():
                    row[f"{kind}_{key}"] = value
            rows.append(row)
    return rows


NOT_TESTABLE = "not_testable"


def _pairs(values: list[float], effect: float, threshold: float, alpha: float) -> int | str:
    if effect <= threshold:
        return "below_T"
    found = runs_needed(values, effect, threshold, max_pairs=MAX_PAIRS, alpha=alpha)
    return "more" if found is None else found


def runs_needed_rows(
    trials: list[Trial],
    root: Path,
    effects: tuple[float, ...] = EFFECTS,
    jobs: int = 1,
    t_high: dict[tuple, float | None] | None = None,
    columns: tuple[str, ...] = ("pairs", "detect"),
) -> list[dict[str, Any]]:
    """Per case, metric and noise group: the pairs a paired comparison needs, with power 0.8
    (`stats.runs_needed`), to call a true effect of each size *real* (`pairs_*`, |median| >
    `T_high`) or at least detectable (`detect_*`: Wilcoxon and sign consistency, no |median| >
    T). The noise pool is the group's (design: its noisiest RTL type, as `T_design`; seed:
    `seed`); the threshold is `T_high` = max(`T_design`, `T_seed`) of the case, as for the
    paired verdicts. An effect not above `T_high` can never be real ("below_T"); "more" means
    above `MAX_PAIRS`; a pool of identical values ("not_testable") gives pairs that repeat one
    comparison. Primary metrics use ALPHA / 3 (Holm over the three metrics, worst case).
    `t_high` replaces the case's `T_high` (e.g. an end of its interval, `uncertainty.py`), and
    `columns` restricts the output to `pairs` or `detect` (which does not depend on T)."""
    rows, cells = [], []
    for (flow, technology, design, metric), kinds in metric_values(trials, root).items():
        alpha = ALPHA / len(PRIMARY_METRICS) if metric in PRIMARY_METRICS else ALPHA
        pools = {}
        for group, group_kinds in GROUPS.items():
            typed = [(_threshold(kinds[k]), k) for k in group_kinds if k in kinds]
            typed = [(t, k) for t, k in typed if t is not None]
            if typed:
                pools[group] = max(typed)
        case_t_high = max((t for t, _ in pools.values()), default=0.0)
        if t_high is not None:
            case_t_high = t_high.get((flow, technology, design, metric)) or 0.0
        for group, (threshold, kind) in pools.items():
            row: dict[str, Any] = {
                "flow": flow,
                "technology": technology,
                "design": design,
                "metric": metric,
                "group": group,
                "type": kind,
                "n_values": len(kinds[kind]),
                "T": threshold,
                "T_high": case_t_high,
            }
            rows.append(row)
            testable = len(set(kinds[kind])) > 1
            for effect in effects:
                for column, t in (("pairs", case_t_high), ("detect", 0.0)):
                    if column not in columns:
                        continue
                    key = f"{column}_{effect:.1%}"
                    if testable:
                        cells.append((row, key, (kinds[kind], effect, t, alpha)))
                    else:
                        row[key] = NOT_TESTABLE
    if jobs == 1:
        for row, key, args in cells:
            row[key] = _pairs(*args)
        return rows
    with ProcessPoolExecutor(max_workers=jobs) as pool:
        futures = [(row, key, pool.submit(_pairs, *args)) for row, key, args in cells]
        for row, key, future in futures:
            row[key] = future.result()
    return rows
