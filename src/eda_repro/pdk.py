"""Fetch ORFS platforms (PDKs) for native runs, pinned to the ORFS commit of the image."""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

ORFS_URL = "https://github.com/The-OpenROAD-Project/OpenROAD-flow-scripts.git"


def _git(repo: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", "-C", str(repo), *args], check=True, capture_output=True, text=True
    )
    return result.stdout.strip()


def setup_orfs_platforms(versions: dict[str, Any], pdk_dir: Path) -> list[Path]:
    """Sparse, blobless ORFS clone in <pdk_dir>/.orfs at orfs.commit.

    Each platform except `common` gets a symlink <pdk_dir>/<platform>. Existing paths
    that are not the expected symlink are reported, never removed.
    """
    commit = versions["orfs"]["commit"]
    platforms = versions["orfs"]["platforms"]
    orfs_dir = pdk_dir / ".orfs"
    pdk_dir.mkdir(parents=True, exist_ok=True)

    conflicts = []
    for platform in platforms:
        link = pdk_dir / platform
        target = Path(".orfs/flow/platforms") / platform
        if platform != "common" and (link.exists() or link.is_symlink()):
            if not (link.is_symlink() and Path(link.readlink()) == target):
                conflicts.append(link)
    if conflicts:
        names = ", ".join(str(c) for c in conflicts)
        raise FileExistsError(f"remove these paths (not ORFS platform symlinks): {names}")

    if not (orfs_dir / ".git").exists():
        subprocess.run(
            ["git", "clone", "--filter=blob:none", "--no-checkout", ORFS_URL, str(orfs_dir)],
            check=True,
        )
    _git(orfs_dir, "sparse-checkout", "set", *(f"flow/platforms/{p}" for p in platforms))
    _git(orfs_dir, "fetch", "--filter=blob:none", "origin", commit)
    _git(orfs_dir, "-c", "advice.detachedHead=false", "checkout", "--detach", commit)

    head = _git(orfs_dir, "rev-parse", "HEAD")
    if head != commit:
        raise RuntimeError(f"ORFS checkout is at {head}, expected {commit}")

    links = []
    for platform in platforms:
        if platform == "common":
            continue
        link = pdk_dir / platform
        if not link.is_symlink():
            link.symlink_to(Path(".orfs/flow/platforms") / platform)
        links.append(link)
    return links
