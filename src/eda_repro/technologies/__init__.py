"""Map flow-config `technology` names to ORFS platforms and LibreLane PDKs."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

DEFAULT_TECHNOLOGIES_FILE = Path("configs/technologies.yaml")

FLOWS = ("orfs", "librelane")


class TechnologyError(ValueError):
    pass


@dataclass(frozen=True)
class OrfsTarget:
    platform: str
    variables: dict[str, str] = field(default_factory=dict)
    lvs: bool = False  # the ORFS platform ships a KLayout LVS deck


@dataclass(frozen=True)
class LibrelaneTarget:
    family: str  # ciel PDK family, key of versions.yaml librelane.pdk_hashes
    pdk: str
    scl: str
    sta_corner: str | None = None  # corner compared with ORFS's single-corner timing


@dataclass(frozen=True)
class Technology:
    name: str
    orfs: OrfsTarget
    librelane: LibrelaneTarget | None = None

    def target(self, flow: str) -> OrfsTarget | LibrelaneTarget:
        if flow not in FLOWS:
            raise TechnologyError(f"unknown flow '{flow}', expected one of {FLOWS}")
        target = getattr(self, flow)
        if target is None:
            raise TechnologyError(f"technology '{self.name}' is not supported by {flow}")
        return target


def load_technologies(
    versions: dict[str, Any], path: Path = DEFAULT_TECHNOLOGIES_FILE
) -> dict[str, Technology]:
    with open(path) as f:
        raw = yaml.safe_load(f)
    return parse_technologies(raw, versions)


def parse_technologies(raw: dict[str, Any], versions: dict[str, Any]) -> dict[str, Technology]:
    """Build the mapping and check it against the pinned ORFS platforms and ciel PDKs."""
    platforms = set(versions["orfs"]["platforms"])
    families = set(versions["librelane"].get("pdk_hashes") or {})

    technologies = {}
    for name, entry in raw.items():
        orfs = entry.get("orfs")
        if not orfs or not orfs.get("platform"):
            raise TechnologyError(f"{name}: missing orfs.platform")
        if orfs["platform"] not in platforms:
            raise TechnologyError(
                f"{name}: ORFS platform '{orfs['platform']}' not in versions.yaml orfs.platforms"
            )
        variables = {k: str(v) for k, v in (orfs.get("variables") or {}).items()}

        librelane = None
        if "librelane" in entry:
            ll = entry["librelane"]
            missing = [k for k in ("family", "pdk", "scl") if not ll.get(k)]
            if missing:
                raise TechnologyError(f"{name}: librelane missing {', '.join(missing)}")
            if ll["family"] not in families:
                raise TechnologyError(
                    f"{name}: PDK family '{ll['family']}' not in versions.yaml librelane.pdk_hashes"
                )
            librelane = LibrelaneTarget(
                family=ll["family"], pdk=ll["pdk"], scl=ll["scl"], sta_corner=ll.get("sta_corner")
            )

        technologies[name] = Technology(
            name=name,
            orfs=OrfsTarget(orfs["platform"], variables, bool(orfs.get("lvs"))),
            librelane=librelane,
        )
    return technologies


def resolve(
    name: str, flow: str, technologies: dict[str, Technology]
) -> OrfsTarget | LibrelaneTarget:
    if name not in technologies:
        known = ", ".join(sorted(technologies))
        raise TechnologyError(f"unknown technology '{name}', expected one of: {known}")
    return technologies[name].target(flow)
