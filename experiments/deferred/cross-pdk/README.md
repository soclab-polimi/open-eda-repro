# Cross-PDK transferability (deferred)

**Status:** Deferred — out of scope of the paper as planned for DAC (decided 2026-10-25). The paper now targets IEEE TCAD (2026-11-09); whether this campaign enters it is open. Experiment IDs here are not part of the current numbering.
**Depends on:** 00-baseline, 02-intrinsic-noise

## Goal

Does the **ranking of flow configurations** found on one PDK hold when switching PDK? If the
best configuration on sky130 is not the best on ASAP7, results tuned on one PDK do not transfer.

## Flow configurations

A set of K ≈ 8 configurations that vary well-known knobs, the same for every PDK, e.g.:

| Knob | ORFS | LibreLane |
|---|---|---|
| Synthesis strategy | area vs speed ABC scripts (`ABC_AREA`) | `SYNTH_STRATEGY` |
| Hierarchy | flat vs hierarchical (`SYNTH_HIERARCHICAL`) | equivalent to identify |
| Placement density | `PLACE_DENSITY` (2 levels) | `PL_TARGET_DENSITY_PCT` |
| Timing-driven placement | on / off | on / off |

The exact list is fixed before running and stored in this folder (`configurations.yaml`, to be
created); the same configurations are used on every technology.

## Designs and technologies

Core set (`aes`, `ibex`, `jpeg`) on all five technologies (ORFS) and on sky130, gf180mcu,
ihp-sg13g2 (LibreLane). The five-PDK comparison is ORFS-only, since LibreLane does not support
ASAP7 or NanGate45.

## Metrics

Each configuration is run on the same 10 class-A perturbations (RTL variants from E2, plus seeds
since the version is fixed). One **ranking per primary metric** (effective clock period,
standard-cell area, total power), per design and PDK — no combined score.

## Run count

K configurations × 3 designs × 5 technologies × 10 perturbations = 8 × 3 × 5 × 10 = 1200 runs
(ORFS), plus 8 × 3 × 3 × 10 = 720 (LibreLane). Start with `aes` on sky130, nangate45 and asap7
(8 × 3 × 10 = 240 runs, ORFS), extend if the run budget measured in 00-baseline allows it.

## Analysis

- Pairwise paired comparisons between configurations on each PDK; two configurations whose
  outcome is not *real* ([definition](../../../README.md#when-a-variation-is-real)) are **tied**.
- Kendall τ / Spearman ρ (tie-aware) between the rankings of every PDK pair, per design and
  primary metric.
- Report which configurations are consistently good, and which rank changes are real.

## Open questions

- Configuration knobs whose names or meaning differ between ORFS and LibreLane: which ones can be
  mapped one-to-one?
