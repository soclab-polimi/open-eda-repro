"""Host and repository state recorded with every run."""

from __future__ import annotations

import json
import os
import platform
import subprocess
from pathlib import Path

DOCKER_DESKTOP_SETTINGS = (
    Path.home() / "Library" / "Group Containers" / "group.com.docker" / "settings-store.json"
)


def _run(*cmd: str) -> str | None:
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, check=True)
    except (OSError, subprocess.CalledProcessError):
        return None
    return result.stdout.strip()


def _cpu_model() -> str | None:
    if platform.system() == "Darwin":
        return _run("sysctl", "-n", "machdep.cpu.brand_string")
    try:
        for line in Path("/proc/cpuinfo").read_text().splitlines():
            if line.lower().startswith("model name"):
                return line.split(":", 1)[1].strip()
    except OSError:
        pass
    return platform.processor() or None


def _memory_bytes() -> int | None:
    if platform.system() == "Darwin":
        value = _run("sysctl", "-n", "hw.memsize")
        return int(value) if value else None
    try:
        for line in Path("/proc/meminfo").read_text().splitlines():
            if line.startswith("MemTotal:"):
                return int(line.split()[1]) * 1024
    except OSError:
        pass
    return None


def host_info() -> dict:
    info = {
        "hostname": platform.node(),
        "system": platform.system(),
        "release": platform.release(),
        "machine": platform.machine(),
        "cpu_model": _cpu_model(),
        "cpu_count": os.cpu_count(),
        "memory_bytes": _memory_bytes(),
        "load_average": list(os.getloadavg()),
    }
    if platform.system() == "Darwin":
        info["macos_version"] = platform.mac_ver()[0]
        info["docker_desktop"] = docker_desktop_settings()
    return info


def docker_desktop_settings() -> dict | None:
    """VM resources and emulation settings of Docker Desktop (macOS)."""
    try:
        data = json.loads(DOCKER_DESKTOP_SETTINGS.read_text())
    except (OSError, json.JSONDecodeError):
        return None
    keys = ("Cpus", "MemoryMiB", "UseVirtualizationFramework", "UseVirtualizationFrameworkRosetta")
    return {k: data.get(k) for k in keys}


def repo_state(path: Path = Path(".")) -> dict:
    """Commit of this framework, and whether the working tree had uncommitted changes."""
    commit = _run("git", "-C", str(path), "rev-parse", "HEAD")
    status = _run("git", "-C", str(path), "status", "--porcelain")
    return {"commit": commit, "dirty": bool(status) if status is not None else None}
