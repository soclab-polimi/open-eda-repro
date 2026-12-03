"""Published claims judged against the E2 noise of the matching case.

Each claim (a row of `experiments/02-intrinsic-noise/claimed-improvements.csv`) is compared with
the two thresholds of its case and metric (README, *Comparing against the literature*). Since
`T_seed` is not always above `T_design` (decided 2026-10-28), the groups use
`T_low = min(T_design, T_seed)` and `T_high = max(T_design, T_seed)`:

- `within_low`: |Δ| <= T_low, within both kinds of noise;
- `between`: T_low < |Δ| <= T_high, within one kind of noise only;
- `above_high`: |Δ| > T_high, above both.

With one threshold only (no RTL variants, or no seeds) T_low = T_high and `between` is empty.
`P_noise` and the null tuner at the claim's number of iterations are given for both groups.
With the threshold intervals (`uncertainty.py`), `group_lo` and `group_hi` are the groups with
both thresholds at the low and at the high end of their intervals.
"""

from __future__ import annotations

import csv
from enum import StrEnum
from pathlib import Path
from typing import Any

import yaml

from eda_repro.campaign import Trial
from eda_repro.noise import GROUPS, analyze, metric_values
from eda_repro.stats import null_tuner, p_noise

# Claims CSV names -> the study's names.
FLOWS = {"orfs": "orfs", "librelane": "librelane"}
METRICS = {"routed_wirelength": "wirelength"}


class ClaimGroup(StrEnum):
    WITHIN_LOW = "within_low"
    BETWEEN = "between"
    ABOVE_HIGH = "above_high"


def classify(delta: float, t_design: float | None, t_seed: float | None) -> dict[str, Any]:
    """Group of a claimed relative change `delta` given the case's two thresholds."""
    thresholds = [t for t in (t_design, t_seed) if t is not None]
    if not thresholds:
        return {"T_low": None, "T_high": None, "group": None}
    low, high = min(thresholds), max(thresholds)
    return {"T_low": low, "T_high": high, "group": group_of(delta, low, high)}


def group_of(delta: float, low: float, high: float) -> str:
    if abs(delta) <= low:
        return ClaimGroup.WITHIN_LOW.value
    if abs(delta) <= high:
        return ClaimGroup.BETWEEN.value
    return ClaimGroup.ABOVE_HIGH.value


def technology_names(path: Path) -> dict[str, str]:
    """Technology name for each name a claim may use: the name itself or its ORFS platform."""
    raw = yaml.safe_load(path.read_text())
    names = {name: name for name in raw}
    names.update({e["orfs"]["platform"]: name for name, e in raw.items() if "orfs" in e})
    return names


def load_claims(path: Path) -> list[dict[str, str]]:
    with path.open(newline="") as f:
        return list(csv.DictReader(f))


def _int(value: str) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def evaluate(
    claims: list[dict[str, str]],
    trials: list[Trial],
    root: Path,
    technologies: dict[str, str],
    ci: dict[tuple, dict[str, float | None]] | None = None,
) -> list[dict[str, Any]]:
    """One row per claim: the claim's fields, its case's thresholds, group, P_noise, null tuner;
    with `ci` (`uncertainty.load_ci`), also the groups at the ends of the threshold intervals."""
    rows = {
        (r["flow"], r["technology"], r["design"], r["metric"]): r for r in analyze(trials, root)
    }
    values = metric_values(trials, root)
    out = []
    for claim in claims:
        flow = FLOWS.get(claim["flow"].lower(), claim["flow"].lower())
        technology = technologies.get(claim["pdk"], claim["pdk"])
        metric = METRICS.get(claim["metric"], claim["metric"])
        key = (flow, technology, claim["design"], metric)
        row = rows.get(key)
        delta = float(claim["claimed_delta"])
        n = _int(claim.get("n_iterations", ""))
        result: dict[str, Any] = {
            **claim,
            "case": "/".join(key) if row else None,
            "T_design": row["T_design"] if row else None,
            "T_seed": row["T_seed"] if row else None,
        }
        result.update(classify(delta, result["T_design"], result["T_seed"]))
        if ci is not None:
            c = ci.get(key) if row else None
            for b in ("lo", "hi"):
                low, high = (c[f"T_low_{b}"], c[f"T_high_{b}"]) if c else (None, None)
                result[f"T_low_{b}"], result[f"T_high_{b}"] = low, high
                result[f"group_{b}"] = group_of(delta, low, high) if low is not None else None
        for g in GROUPS:
            kind = row[f"T_{g}_type"] if row else None
            v = values.get(key, {}).get(kind, []) if kind else []
            result[f"P_noise_{g}"] = p_noise(v, delta) if len(v) >= 2 else None
            result[f"null_tuner_{g}_N"] = null_tuner(v, n) if n and len(v) >= 2 else None
        out.append(result)
    return out


def group_counts(rows: list[dict[str, Any]], column: str = "group") -> dict[str, dict[str, int]]:
    """Number of claims per group, overall and per metric (claims without a case are skipped)."""
    counts: dict[str, dict[str, int]] = {}
    for r in rows:
        if r.get(column) is None:
            continue
        for scope in ("all", r["metric"]):
            counts.setdefault(scope, {g.value: 0 for g in ClaimGroup})[r[column]] += 1
    return counts
