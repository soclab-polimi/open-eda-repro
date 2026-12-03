"""Compare two runs: bit-identity of artifacts, first diverging stage, metric differences."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from eda_repro.stats import TIMING_MARGINS, timing_pass

_STAGE = re.compile(r"^(\d+)_(\d+)?")  # ORFS artifact prefix, e.g. "3_3_place_gp.odb" -> (3, 3)
# Signoff (LVS) extraction outputs: hashed and compared, but reported apart and not part of R1,
# which is about the flow's results (decided 2026-10-26: KLayout's extraction reorders devices
# and renames internal nets between identical runs while LVS still matches).
_SIGNOFF = re.compile(r"(_lvs\.lvsdb|_extracted\.cir)$")


def is_signoff(path: str) -> bool:
    return bool(_SIGNOFF.search(Path(path).name))


@dataclass(frozen=True)
class RunComparison:
    identical: list[str]
    different: list[str]  # flow artifacts only (R1)
    only_in_a: list[str]
    only_in_b: list[str]
    first_divergence: str | None
    metric_deltas: dict[str, float | None]  # relative change B vs A, primary metrics
    r4: dict[float, dict[str, bool | None]]  # per timing margin, B checked with A as reference
    signoff_different: list[str] = field(default_factory=list)  # LVS extraction outputs


def _stage_key(name: str) -> tuple[int, int, str]:
    m = _STAGE.match(Path(name).name)
    if not m:
        return (99, 99, name)
    # "5_route.odb" (no substage) is the stage's final copy, written after 5_1, 5_2, ...
    return (int(m.group(1)), int(m.group(2) or 99), name)


def load_record(run_dir: Path) -> dict[str, Any]:
    return json.loads((run_dir / "run.json").read_text())


def _same(a: bool | None, b: bool | None) -> bool | None:
    return None if a is None or b is None else a == b


def r4_check(
    run: dict[str, Any], reference: dict[str, Any], margin: float
) -> dict[str, bool | None]:
    """R4 of `run` against the reference run of its case: timing at the relaxed period
    (1 + margin) · P_ref, DRC and LVS. `same_pass_fail` is None when a check is missing on one
    side; LVS counts only where both runs have it."""
    p = ((run.get("metrics") or {}).get("primary") or {}).get("effective_clock_period")
    p_ref = ((reference.get("metrics") or {}).get("primary") or {}).get("effective_clock_period")
    timing = None if p is None or p_ref is None else timing_pass(p, p_ref, margin)
    out, ref = run.get("outcome") or {}, reference.get("outcome") or {}
    checks = [_same(timing, None if p_ref is None else True)]
    checks.append(_same(out.get("drc_clean"), ref.get("drc_clean")))
    if out.get("lvs_clean") is not None or ref.get("lvs_clean") is not None:
        checks.append(_same(out.get("lvs_clean"), ref.get("lvs_clean")))
    return {
        "timing_pass": timing,
        "drc_clean": out.get("drc_clean"),
        "lvs_clean": out.get("lvs_clean"),
        "same_pass_fail": None if None in checks else all(checks),
    }


def compare_records(a: dict[str, Any], b: dict[str, Any]) -> RunComparison:
    ha = {x["path"]: x["normalized"] for x in a.get("artifacts", [])}
    hb = {x["path"]: x["normalized"] for x in b.get("artifacts", [])}
    common = sorted(set(ha) & set(hb), key=_stage_key)
    identical = [p for p in common if ha[p] == hb[p]]
    different = [p for p in common if ha[p] != hb[p] and not is_signoff(p)]
    signoff_different = [p for p in common if ha[p] != hb[p] and is_signoff(p)]

    pa = (a.get("metrics") or {}).get("primary") or {}
    pb = (b.get("metrics") or {}).get("primary") or {}
    deltas = {m: (pb[m] / pa[m] - 1.0 if m in pb and pa.get(m) else None) for m in pa}
    return RunComparison(
        identical=identical,
        different=different,
        only_in_a=sorted(set(ha) - set(hb), key=_stage_key),
        only_in_b=sorted(set(hb) - set(ha), key=_stage_key),
        first_divergence=different[0] if different else None,
        metric_deltas=deltas,
        r4={mu: r4_check(b, a, mu) for mu in TIMING_MARGINS},
        signoff_different=signoff_different,
    )
