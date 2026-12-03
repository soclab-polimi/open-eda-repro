"""Resolved configuration of an ORFS design, read from the pinned image."""

from __future__ import annotations

import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

ORFS_FLOW = "/OpenROAD-flow-scripts/flow"
_VARS = (
    "DESIGN_NAME",
    "VERILOG_FILES",
    "VERILOG_INCLUDE_DIRS",
    "SDC_FILE",
    "CORE_UTILIZATION",
    "SYNTH_HDL_FRONTEND",
)


@dataclass(frozen=True)
class DesignInfo:
    top: str
    verilog_files: tuple[str, ...]  # container paths, in the order ORFS uses them
    include_dirs: tuple[str, ...]
    sdc_file: str
    core_utilization: float | None
    hdl_frontend: str

    @property
    def is_verilog2005(self) -> bool:
        return not self.hdl_frontend and all(f.endswith(".v") for f in self.verilog_files)


def parse_printed(output: str) -> dict[str, str]:
    """Parse lines `NAME: value` printed by ORFS `make print-NAME`."""
    values = {}
    for line in output.splitlines():
        name, sep, value = line.partition(":")
        if sep and name.strip() in _VARS:
            values[name.strip()] = value.strip()
    return values


def design_info(values: dict[str, str]) -> DesignInfo:
    util = values.get("CORE_UTILIZATION", "")
    return DesignInfo(
        top=values["DESIGN_NAME"],
        verilog_files=tuple(values.get("VERILOG_FILES", "").split()),
        include_dirs=tuple(values.get("VERILOG_INCLUDE_DIRS", "").split()),
        sdc_file=values["SDC_FILE"],
        core_utilization=float(util) if util else None,
        hdl_frontend=values.get("SYNTH_HDL_FRONTEND", ""),
    )


def resolve_design(
    executor, image: str, platform: str, design_config: str, mounts=()
) -> DesignInfo:
    """Ask ORFS (in the image) for the resolved design variables."""
    targets = " ".join(f"print-{v}" for v in _VARS)
    script = (
        f"source /OpenROAD-flow-scripts/env.sh >/dev/null && "
        f"make --no-print-directory -C {ORFS_FLOW} DESIGN_CONFIG={design_config} {targets}"
    )
    with tempfile.TemporaryDirectory() as tmp:
        log = Path(tmp) / "print.log"
        run = executor.run(image, platform, ["bash", "-c", script], log=log, mounts=mounts)
        output = log.read_text()
    if run.returncode != 0:
        raise RuntimeError(f"could not resolve {design_config}:\n{output[-2000:]}")
    return design_info(parse_printed(output))


def copy_from_image(
    executor, image: str, platform: str, paths: list[str], dest: Path, mounts=()
) -> None:
    """Copy files out of the image (by digest) into `dest`, keeping their base names.

    Files under one of `mounts` (e.g. a design configuration written by the study, mounted at
    run time) are not in the image: they are copied from the mount's host directory."""
    dest.mkdir(parents=True, exist_ok=True)
    in_image = []
    for path in paths:
        mount = next((m for m in mounts if path.startswith(m.container.rstrip("/") + "/")), None)
        if mount is None:
            in_image.append(path)
            continue
        source = mount.host / path[len(mount.container.rstrip("/")) + 1 :]
        (dest / Path(path).name).write_bytes(source.read_bytes())
    if not in_image:
        return
    paths = in_image
    created = executor._docker("create", "--platform", platform, image)
    cid = created.stdout.strip()
    try:
        for path in paths:
            subprocess.run(
                [executor.docker, "cp", "-q", f"{cid}:{path}", str(dest)],
                check=True,
                env=executor.env,
                capture_output=True,
            )
    finally:
        executor._docker("rm", "-f", cid, check=False)
