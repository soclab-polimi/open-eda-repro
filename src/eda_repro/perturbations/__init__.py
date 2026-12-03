"""Perturbations of a trial (README: "Two classes of perturbation").

Class A (noise, equivalent inputs): `seed`, `rename`, `reorder`; and, as a diagnostic of which
step carries the seed noise, `seed_gpl`, `seed_grt`, `seed_or` (one ORFS seed variable changed,
the other two left at DEFAULT_SEED).
Class B (sensitivity, tiny real changes): `clock` (relative change of the clock period),
`utilization` (absolute change of CORE_UTILIZATION, in percentage points).
`none` is the unperturbed reference.

Seeds: ORFS exposes GPL_RANDOM_SEED (global placement), GRT_SEED (global routing) and OR_SEED
(detailed routing). Setting GRT_SEED switches global routing to its randomized mode, so a seeded
run is not the same condition as an unseeded one. Therefore **every** run (reference, class A,
class B, all E1 levels) is seeded: with DEFAULT_SEED for all three unless the perturbation is
`seed`, which uses seeds 2, 3, ... (seed 1 is the reference). `unseeded` (ORFS defaults, no seed
variables) exists only to check, at E1 level L0, that this choice does not change the result.

Seeding of a campaign group (`SEEDING`): `fixed` is the above. `orfs-default` (TCAD revision,
global routing in its normal mode) leaves every seed variable at ORFS's default, i.e. unset or
the design configuration's own value, except those the perturbation changes: `seed` sets
GPL_RANDOM_SEED and OR_SEED, never GRT_SEED; `seed_grt` is not allowed. Its reference is the
`none` (or `unseeded`) run of the same seeding, which is what a default ORFS run gives.
"""

from __future__ import annotations

from dataclasses import dataclass

SEED_KINDS = ("seed", "seed_gpl", "seed_grt", "seed_or")
RTL_KINDS = ("rename", "reorder")
CLASS_A = (*SEED_KINDS, *RTL_KINDS)
# Seed variable changed by each single-seed kind (`seed` changes all three).
SEED_VARIABLE = {"seed_gpl": "GPL_RANDOM_SEED", "seed_grt": "GRT_SEED", "seed_or": "OR_SEED"}
CLASS_B = ("clock", "utilization")
KINDS = ("none", "unseeded", *CLASS_A, *CLASS_B)
DEFAULT_SEED = 1
SEEDING = ("fixed", "orfs-default")


class PerturbationError(ValueError):
    pass


@dataclass(frozen=True)
class Perturbation:
    kind: str = "none"
    seed: int = 0  # class A: seed of the perturbation (tool seed or RTL rewrite)
    value: float = 0.0  # class B: relative clock change, or utilization points

    def __post_init__(self):
        if self.kind not in KINDS:
            raise PerturbationError(f"unknown perturbation {self.kind!r}, expected {KINDS}")

    @property
    def cls(self) -> str:
        return "A" if self.kind in CLASS_A else "B" if self.kind in CLASS_B else "reference"

    @property
    def id(self) -> str:
        if self.kind in CLASS_A:
            return f"{self.kind}-{self.seed:03d}"
        if self.kind in CLASS_B:
            return f"{self.kind}{self.value:+g}"
        return self.kind

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "class": self.cls,
            "kind": self.kind,
            "seed": self.seed,
            "value": self.value,
        }

    @classmethod
    def parse(cls, spec: str) -> Perturbation:
        """`none`, `seed:7`, `rename:3`, `reorder:1`, `clock:-0.01`, `utilization:+1`."""
        kind, _, arg = spec.partition(":")
        if kind in ("none", "unseeded"):
            return cls(kind)
        if not arg:
            raise PerturbationError(f"{kind} needs an argument, e.g. {kind}:1")
        try:
            return cls(kind, seed=int(arg)) if kind in CLASS_A else cls(kind, value=float(arg))
        except ValueError as e:
            raise PerturbationError(f"invalid perturbation {spec!r}: {e}") from e
