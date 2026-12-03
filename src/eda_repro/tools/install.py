"""Build standalone tools at the commits pinned in versions.yaml (scripts/install_tools.sh)."""

from __future__ import annotations

import os
import subprocess
from collections.abc import Iterable
from pathlib import Path
from typing import Any

INSTALL_SCRIPT = Path("scripts/install_tools.sh")
DEFAULT_INSTALL_ROOT = Path("tools/install")


def install_prefix(tool: str, commit: str, install_root: Path = DEFAULT_INSTALL_ROOT) -> Path:
    """Per-version prefix, so several versions of a tool coexist."""
    return install_root / tool / commit[:12]


def install_tools(
    versions: dict[str, Any],
    names: Iterable[str] = (),
    *,
    prereqs: bool = True,
    install_root: Path = DEFAULT_INSTALL_ROOT,
) -> list[Path]:
    pinned = versions.get("tools") or {}
    names = list(names) or list(pinned)
    unknown = [n for n in names if n not in pinned]
    if unknown:
        raise KeyError(f"tools not pinned in versions.yaml: {', '.join(unknown)}")

    if prereqs:
        subprocess.run(["bash", str(INSTALL_SCRIPT), "prereqs"], check=True)

    prefixes = []
    for name in names:
        entry = pinned[name]
        prefix = install_prefix(name, entry["commit"], install_root).resolve()
        cmd = ["bash", str(INSTALL_SCRIPT), "build", name, entry["repo"], entry["commit"]]
        env = None
        if name == "openroad" and "swig" in pinned:
            swig = install_prefix("swig", pinned["swig"]["commit"], install_root).resolve()
            env = {**os.environ, "SWIG_EXECUTABLE": str(swig / "bin" / "swig")}
        subprocess.run([*cmd, str(prefix)], check=True, env=env)
        prefixes.append(prefix)
    return prefixes
