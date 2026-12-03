"""Paired comparison of a configuration B against the baseline configuration A.

Implements the paired verdicts of README ("What real and noise mean") on campaign trials: per
case and pairing kind (`seed`, `rename`, `reorder`), the B runs and the A runs (the baseline
condition) share the perturbation id, and `stats.paired_verdicts` classifies each primary metric
(Holm over the three) as real, detectable below noise or indistinguishable. The threshold is that
of the case, `T_high` = max(`T_seed`, `T_design`) from the E2 noise table (decided 2026-10-30, as
for the claims and R3); the verdict with the kind's own threshold (`T_seed` for seeds, `T_design`
for RTL variants) is kept for reference. A kind whose A runs all have the same value of a metric
(e.g. renames where `T_design` = 0) repeats one comparison N times: its pairs are not
independent and the metric is `not_testable` for that kind. Wirelength (the claims metric) gets
the same test on its own, outside the Holm correction. The single-run delta (B's unperturbed run
against A's reference run) is the comparison a paper would report. Each median has its
distribution-free interval (`stats.median_interval`); with the threshold intervals
(`uncertainty.py`), `verdict_lo` and `verdict_hi` use `T_high` at the ends of its interval.
"""

from __future__ import annotations

import csv
import hashlib
from collections import defaultdict
from dataclasses import replace
from pathlib import Path
from typing import Any

from eda_repro.campaign import RECORD, Trial
from eda_repro.compare import load_record
from eda_repro.metrics import PRIMARY_METRICS
from eda_repro.noise import CLAIM_METRICS, NOT_TESTABLE, _value
from eda_repro.perturbations import RTL_KINDS
from eda_repro.stats import MIN_PAIRS, classify_paired, median_interval, paired_verdicts

KIND_GROUP = {"seed": "seed", **{k: "design" for k in RTL_KINDS}}


def load_thresholds(path: Path) -> dict[tuple, dict[str, float | None]]:
    """(flow, technology, design, metric) -> {"seed": T_seed, "design": T_design} from the
    E2 noise table (`campaign noise --csv`)."""

    def number(value: str) -> float | None:
        return float(value) if value else None

    with path.open(newline="") as f:
        return {
            (r["flow"], r["technology"], r["design"], r["metric"]): {
                "seed": number(r["T_seed"]),
                "design": number(r["T_design"]),
            }
            for r in csv.DictReader(f)
        }


def _record(path: Path) -> dict[str, Any] | None:
    if not (path / RECORD).exists():
        return None
    record = load_record(path)
    return record if record.get("metrics") else None


def _inputs_hash(run_dir: Path) -> str:
    rtl = run_dir / "inputs" / "rtl"
    h = hashlib.sha256()
    for p in sorted(rtl.glob("*")) if rtl.is_dir() else []:
        h.update(p.name.encode() + p.read_bytes())
    return h.hexdigest()


def _verdicts(a_vals: dict, b_vals: dict, t_case: dict[str, float]) -> dict[str, Any]:
    """Primary metrics with Holm, then each claim metric on its own."""
    results = paired_verdicts(
        {m: a_vals[m] for m in PRIMARY_METRICS},
        {m: b_vals[m] for m in PRIMARY_METRICS},
        {m: t_case[m] for m in PRIMARY_METRICS},
    )
    for m in CLAIM_METRICS:
        if len(a_vals[m]) >= MIN_PAIRS:
            results |= paired_verdicts({m: a_vals[m]}, {m: b_vals[m]}, {m: t_case[m]})
    return results


def paired_rows(
    trials: list[Trial],
    root: Path,
    baseline: str,
    thresholds: dict[tuple, dict[str, Any]],
    ci: dict[tuple, dict[str, float | None]] | None = None,
) -> list[dict[str, Any]]:
    """One row per B condition, case, pairing kind and metric (baseline trials are skipped);
    `ci` (`uncertainty.load_ci`) adds the verdicts at the ends of the `T_high` interval."""
    groups: dict[tuple, list[Trial]] = defaultdict(list)
    for t in trials:
        if t.condition == baseline:
            continue
        groups[(t.condition, t.case)].append(t)
    rows = []
    for (condition, case), group_trials in groups.items():
        single: dict[str, float | None] = {}
        none = [t for t in group_trials if t.perturbation.kind == "none"]
        if none:
            b, a = _record(none[0].path(root)), _record(none[0].reference_path(root))
            for m in (*PRIMARY_METRICS, *CLAIM_METRICS):
                vb, va = (_value(b, m) if b else None), (_value(a, m) if a else None)
                single[m] = vb / va - 1.0 if vb is not None and va else None
        by_kind: dict[str, list[Trial]] = defaultdict(list)
        for t in group_trials:
            if t.perturbation.kind in KIND_GROUP:
                by_kind[t.perturbation.kind].append(t)
        for kind, kind_trials in by_kind.items():
            a_vals: dict[str, dict[str, float]] = defaultdict(dict)
            b_vals: dict[str, dict[str, float]] = defaultdict(dict)
            inputs_differ = 0
            for t in kind_trials:
                a_dir = replace(t, condition=baseline).path(root)
                b, a = _record(t.path(root)), _record(a_dir)
                if not (a and b):
                    continue
                if kind in RTL_KINDS:
                    inputs_differ += _inputs_hash(t.path(root)) != _inputs_hash(a_dir)
                for m in (*PRIMARY_METRICS, *CLAIM_METRICS):
                    vb, va = _value(b, m), _value(a, m)
                    if vb is not None and va is not None:
                        a_vals[m][t.perturbation.id] = va
                        b_vals[m][t.perturbation.id] = vb
            pairs = min((len(a_vals[m]) for m in PRIMARY_METRICS), default=0)
            if pairs < MIN_PAIRS:
                continue
            group = KIND_GROUP[kind]
            t_kind, t_high = {}, {}
            for m in (*PRIMARY_METRICS, *CLAIM_METRICS):
                t = thresholds.get((*case, m)) or {}
                t_kind[m] = t.get(group) or 0.0
                t_high[m] = max((v for v in t.values() if v is not None), default=0.0)
            results = _verdicts(a_vals, b_vals, t_high)
            by_kind_t = _verdicts(a_vals, b_vals, t_kind)
            variables = " ".join(f"{k}={v}" for k, v in sorted(kind_trials[0].variables.items()))
            for m, r in results.items():
                testable = len(set(a_vals[m].values())) > 1
                median_lo, median_hi, coverage = median_interval(r.deltas)
                row = {
                    "condition": condition,
                    "variables": variables,
                    "flow": case[0],
                    "technology": case[1],
                    "design": case[2],
                    "kind": kind,
                    "metric": m,
                    "primary": m in PRIMARY_METRICS,
                    "pairs": len(r.deltas),
                    "inputs_differ": inputs_differ,
                    "single_run_delta": single.get(m),
                    "median_delta": r.median,
                    "median_lo": median_lo,
                    "median_hi": median_hi,
                    "median_coverage": coverage,
                    "min_delta": float(r.deltas.min()),
                    "max_delta": float(r.deltas.max()),
                    "sign_consistency": r.sign_consistency,
                    "p_value": r.p_value,
                    "p_adjusted": r.p_adjusted,
                    "T_kind": by_kind_t[m].threshold,
                    "verdict_kind": str(by_kind_t[m].verdict),
                    "T_high": r.threshold,
                    "verdict": str(r.verdict) if testable else NOT_TESTABLE,
                }
                if ci is not None:
                    c = ci.get((*case, m)) or {}
                    for b in ("lo", "hi"):
                        t = c.get(f"T_high_{b}")
                        t = 0.0 if t is None else t
                        row[f"T_high_{b}"] = t
                        verdict = classify_paired(r.p_adjusted, r.sign_consistency, r.median, t)
                        row[f"verdict_{b}"] = str(verdict) if testable else NOT_TESTABLE
                rows.append(row)
    return rows
