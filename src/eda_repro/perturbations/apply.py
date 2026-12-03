"""Turn a perturbation into ORFS inputs: rewritten files under `/inputs` and make variables."""

from __future__ import annotations

import random
import re
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

from eda_repro.designs import DesignInfo
from eda_repro.perturbations import (
    DEFAULT_SEED,
    SEED_KINDS,
    SEED_VARIABLE,
    SEEDING,
    Perturbation,
    PerturbationError,
)
from eda_repro.perturbations.verilog import rename_signals, reorder_modules

INPUTS = "/inputs"  # mount point of the trial's inputs directory in the container
_CLK_PERIOD = re.compile(r"^(\s*set\s+clk_period\s+)(\S+)(.*)$", re.MULTILINE)


@dataclass
class Prepared:
    make_variables: dict[str, str] = field(default_factory=dict)
    rtl_files: list[str] = field(default_factory=list)  # container paths of the variant RTL
    mappings: dict[str, dict[str, str]] = field(default_factory=dict)  # rename: module -> map
    module_order: dict[str, list[str]] = field(default_factory=dict)  # reorder: file -> modules
    needs_equivalence: bool = False


_PERIOD_OPTION = re.compile(r"(-period\s+)([0-9.]+)")
_WAVEFORM = re.compile(r"(-waveform\s+\{\s*0\s+)([0-9.]+)(\s*\})")


def scale_clock(
    sdc: str, relative: float = 0.0, period: float | None = None
) -> tuple[str, float, float]:
    """Rewrite the clock period of an ORFS SDC to `period` (default: the SDC's own) times
    (1 + relative).

    Either the single `set clk_period X` (most designs) or, without it, every literal
    `-period X` (all equal) with any `-waveform {0 X/2}` (e.g. nangate45 ariane136).
    """
    matches = _CLK_PERIOD.findall(sdc)
    if len(matches) > 1:
        raise PerturbationError(f"expected one 'set clk_period', found {len(matches)}")
    if matches:
        old = float(matches[0][1])
    else:
        periods = {float(m[1]) for m in _PERIOD_OPTION.findall(sdc)}
        if len(periods) != 1:
            raise PerturbationError(f"expected one clock period in the SDC, found {periods}")
        old = periods.pop()
    new = round((old if period is None else period) * (1.0 + relative), 6)
    if matches:
        return _CLK_PERIOD.sub(lambda m: f"{m.group(1)}{new:g}{m.group(3)}", sdc), old, new
    for m in _WAVEFORM.finditer(sdc):
        if abs(float(m.group(2)) - old / 2) > 1e-9:
            raise PerturbationError(f"waveform {m.group(0)!r} is not a 50% duty cycle")
    sdc = _PERIOD_OPTION.sub(lambda m: f"{m.group(1)}{new:g}", sdc)
    return _WAVEFORM.sub(lambda m: f"{m.group(1)}{new / 2:g}{m.group(3)}", sdc), old, new


def seed_variables(seed: int) -> dict[str, str]:
    return {"GPL_RANDOM_SEED": str(seed), "GRT_SEED": str(seed), "OR_SEED": str(seed)}


def prepare(
    p: Perturbation,
    design: DesignInfo | None,
    originals: Path,
    inputs: Path,
    seeding: str = "fixed",
    clock_period: float | None = None,
) -> Prepared:
    """`originals` holds host copies of the design's RTL and SDC (base names); rewritten
    files go to `inputs`, mounted at INPUTS. With `fixed` seeding every run except `unseeded`
    is seeded; with `orfs-default` only the seeds the perturbation changes are set.
    `clock_period` (ns) replaces the SDC's period in every run of the case; a clock
    perturbation then scales it."""
    if seeding not in SEEDING:
        raise PerturbationError(f"unknown seeding {seeding!r}, expected {SEEDING}")
    out = _prepare(p, design, originals, inputs, clock_period)
    if seeding == "orfs-default":
        if p.kind == "seed_grt":
            raise PerturbationError("GRT_SEED switches global routing to its randomized mode")
        if p.kind == "seed":
            seeds = {"GPL_RANDOM_SEED": str(p.seed), "OR_SEED": str(p.seed)}
        elif p.kind in SEED_VARIABLE:
            seeds = {SEED_VARIABLE[p.kind]: str(p.seed)}
        else:
            seeds = {}
        out.make_variables = {**seeds, **out.make_variables}
    elif p.kind != "unseeded":
        seeds = seed_variables(p.seed if p.kind == "seed" else DEFAULT_SEED)
        if p.kind in SEED_VARIABLE:
            seeds[SEED_VARIABLE[p.kind]] = str(p.seed)
        out.make_variables = {**seeds, **out.make_variables}
    return out


def _prepare(
    p: Perturbation,
    design: DesignInfo | None,
    originals: Path,
    inputs: Path,
    clock_period: float | None = None,
) -> Prepared:
    if p.kind in SEED_KINDS and p.seed == DEFAULT_SEED:
        raise PerturbationError(f"seed {DEFAULT_SEED} is the reference seed, use 2, 3, ...")
    out = _perturb(p, design, originals, inputs, clock_period)
    if clock_period is not None and p.kind != "clock":
        sdc = _write_sdc(design, originals, inputs, 0.0, clock_period)
        out.make_variables = {**out.make_variables, "SDC_FILE": sdc}
    return out


def _write_sdc(
    design: DesignInfo, originals: Path, inputs: Path, relative: float, period: float | None
) -> str:
    name = PurePosixPath(design.sdc_file).name
    sdc, _, _ = scale_clock((originals / name).read_text(), relative, period)
    inputs.mkdir(parents=True, exist_ok=True)
    (inputs / name).write_text(sdc)
    return f"{INPUTS}/{name}"


def _perturb(
    p: Perturbation,
    design: DesignInfo | None,
    originals: Path,
    inputs: Path,
    clock_period: float | None,
) -> Prepared:
    out = Prepared()
    if p.kind in ("none", "unseeded", *SEED_KINDS):
        return out
    if p.kind == "utilization":
        if design.core_utilization is None:
            raise PerturbationError("design has no CORE_UTILIZATION to perturb")
        out.make_variables = {"CORE_UTILIZATION": f"{design.core_utilization + p.value:g}"}
        return out
    if p.kind == "clock":
        sdc = _write_sdc(design, originals, inputs, p.value, clock_period)
        out.make_variables = {"SDC_FILE": sdc}
        return out

    # RTL rewrites (rename, reorder)
    if not design.is_verilog2005:
        raise PerturbationError("RTL perturbations support Verilog-2005 designs only")
    names = [PurePosixPath(f).name for f in design.verilog_files]
    if len(set(names)) != len(names):
        raise PerturbationError("RTL files with the same base name")
    rng = random.Random(f"{p.kind}:{p.seed}")
    rtl = inputs / "rtl"
    rtl.mkdir(parents=True, exist_ok=True)
    for name in names:
        text = (originals / name).read_text()
        if p.kind == "rename":
            text, mapping = rename_signals(text, rng)
            for module, m in mapping.items():
                if module in out.mappings and m:
                    raise PerturbationError(f"module {module} defined in several files")
                out.mappings.setdefault(module, {}).update(m)
        else:
            text, order = reorder_modules(text, rng)
            out.module_order[name] = order
        (rtl / name).write_text(text)
    if p.kind == "reorder":
        rng.shuffle(names)  # source-file order is part of the perturbation
    out.rtl_files = [f"{INPUTS}/rtl/{n}" for n in names]
    out.make_variables = {"VERILOG_FILES": " ".join(out.rtl_files)}
    out.needs_equivalence = True
    return out
