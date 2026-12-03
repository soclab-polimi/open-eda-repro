"""Formal equivalence of an RTL variant with the original design (Yosys, in the flow image).

Both designs are elaborated and flattened; for renamed variants the original names are restored
in each module first, using the recorded mapping, so that equiv_make can pair every signal and
register. equiv_struct merges structurally identical logic, then equiv_simple + equiv_induct
prove the rest; `equiv_status -assert` fails on
any unproven pair. Checked against a negative control (a variant with `-` changed to `+` fails).
"""

from __future__ import annotations

import tempfile
from dataclasses import dataclass
from pathlib import Path

from eda_repro.designs import DesignInfo


@dataclass(frozen=True)
class EquivalenceResult:
    equivalent: bool
    returncode: int
    script: str
    log_tail: str


def _yosys_id(name: str) -> str:
    return "\\" + name


def equivalence_script(
    design: DesignInfo, variant_files: list[str], mappings: dict[str, dict[str, str]]
) -> str:
    inc = " ".join(f"-I{d}" for d in design.include_dirs)

    def elaborate(files: list[str], label: str, renames: list[str]) -> list[str]:
        return [
            f"read_verilog {inc} {' '.join(files)}".replace("  ", " "),
            *renames,
            f"hierarchy -check -top {design.top}",
            "proc; memory; flatten; async2sync; opt_clean",
            f"rename {design.top} {label}",
            f"design -stash {label}",
        ]

    back = []
    for module, mapping in sorted(mappings.items()):
        if mapping:
            back.append(f"cd {module}")
            back += [f"rename {_yosys_id(new)} {_yosys_id(old)}" for old, new in mapping.items()]
            back.append("cd ..")
    lines = [
        *elaborate(list(design.verilog_files), "gold", []),
        *elaborate(variant_files, "gate", back),
        "design -copy-from gold -as gold gold",
        "design -copy-from gate -as gate gate",
        "equiv_make gold gate equiv",
        "hierarchy -top equiv",
        "equiv_struct",  # merges structurally identical logic first (cheap for these variants)
        "equiv_simple -seq 5",
        "equiv_induct -seq 5",
        "equiv_status -assert",
    ]
    return "\n".join(lines) + "\n"


def check_equivalence(
    executor,
    image: str,
    platform: str,
    design: DesignInfo,
    inputs: Path,
    variant_files: list[str],
    mappings: dict[str, dict[str, str]],
    inputs_mount: str,
    timeout_s: int = 7200,
) -> EquivalenceResult:
    from eda_repro.executor import Mount

    script = equivalence_script(design, variant_files, mappings)
    (inputs / "equivalence.ys").write_text(script)
    with tempfile.TemporaryDirectory() as tmp:
        log = Path(tmp) / "yosys.log"
        run = executor.run(
            image,
            platform,
            [
                "bash",
                "-c",
                "source /OpenROAD-flow-scripts/env.sh >/dev/null && "
                f"timeout {timeout_s} yosys -q -s {inputs_mount}/equivalence.ys",
            ],
            log=log,
            mounts=[Mount(inputs, inputs_mount, read_only=True)],
        )
        tail = "\n".join(
            line for line in log.read_text().splitlines()[-20:] if "Latch inferred" not in line
        )
    return EquivalenceResult(run.returncode == 0, run.returncode, script, tail)
