"""Load and validate the pinned versions file (configs/versions.yaml)."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import yaml

DEFAULT_VERSIONS_FILE = Path("configs/versions.yaml")

_SHA1 = re.compile(r"^[0-9a-f]{40}$")
_DIGEST_REF = re.compile(r"^[^@\s]+@sha256:[0-9a-f]{64}$")


class VersionsError(ValueError):
    pass


def load_versions(path: Path = DEFAULT_VERSIONS_FILE) -> dict[str, Any]:
    with open(path) as f:
        versions = yaml.safe_load(f)
    validate_versions(versions)
    return versions


def validate_versions(versions: dict[str, Any]) -> None:
    """Reject anything that is not fully pinned (moving refs, image tags)."""
    for flow in ("orfs", "librelane"):
        entry = versions.get(flow)
        if not isinstance(entry, dict):
            raise VersionsError(f"missing section: {flow}")
        if not _SHA1.match(str(entry.get("commit", ""))):
            raise VersionsError(f"{flow}.commit must be a full 40-char commit SHA")
        if not _DIGEST_REF.match(str(entry.get("image", ""))):
            raise VersionsError(f"{flow}.image must be pinned by digest (name@sha256:...)")

    for name, entry in (versions.get("orfs_versions") or {}).items():
        if not isinstance(entry, dict):
            raise VersionsError(f"orfs_versions.{name} must be a mapping")
        if not _SHA1.match(str(entry.get("commit", ""))):
            raise VersionsError(f"orfs_versions.{name}.commit must be a full 40-char commit SHA")
        if not _DIGEST_REF.match(str(entry.get("image", ""))):
            raise VersionsError(f"orfs_versions.{name}.image must be pinned by digest")

    if not versions["orfs"].get("platforms"):
        raise VersionsError("orfs.platforms must list at least one platform")

    for pdk, rev in (versions["librelane"].get("pdk_hashes") or {}).items():
        if not _SHA1.match(str(rev)):
            raise VersionsError(f"librelane.pdk_hashes.{pdk} must be a full commit SHA")

    for tool, entry in (versions.get("tools") or {}).items():
        if not isinstance(entry, dict) or not entry.get("repo"):
            raise VersionsError(f"tools.{tool} must define repo and commit")
        if not _SHA1.match(str(entry.get("commit", ""))):
            raise VersionsError(f"tools.{tool}.commit must be a full 40-char commit SHA")


def orfs_version(versions: dict[str, Any], name: str | None) -> dict[str, Any]:
    """`versions` with `orfs` replaced by the named entry of `orfs_versions` (None: unchanged)."""
    if name is None:
        return versions
    entries = versions.get("orfs_versions") or {}
    if name not in entries:
        raise VersionsError(f"unknown orfs_version {name!r} (known: {sorted(entries)})")
    return {**versions, "orfs": {"name": name, **entries[name]}}
