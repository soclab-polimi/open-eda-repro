# Version drift (deferred)

**Status:** Deferred — out of scope of the paper as planned for DAC (decided 2026-10-25). The paper now targets IEEE TCAD (2026-11-09); whether this campaign enters it is open. Experiment IDs here are not part of the current numbering.
**Depends on:** 00-baseline, 02-intrinsic-noise (noise threshold)

## Goal

How much does QoR change across releases of Yosys, OpenROAD, ORFS/LibreLane and the PDKs, and is
that change larger than the noise floor measured in E2?

## Factors

| ID | What changes | Levels | How | Notes |
|---|---|---|---|---|
| VD-a | ORFS release (tools + flow + platforms together) | 26Q1, 26Q2, 26Q3, 26Q4 | one image per release, pinned by digest | server |
| VD-b | LibreLane release (flow + tools via Nix) | 3.0.x releases, e.g. 3.0.10 → 3.0.16 | one image per release, pinned by digest | server |
| VD-c | LibreLane PDK version, flow fixed | ciel hashes from different LibreLane releases | same LibreLane image, different `pdk_hashes` | server |
| VD-d | Single tool (Yosys or OpenROAD), rest fixed | several Yosys / OpenROAD commits | **native** on the server: the native ORFS build of E1 level L3 with one tool swapped for another commit built by `eda-repro install-tools` (e.g. via ORFS `YOSYS_EXE` / `OPENROAD_EXE`) | baseline is the native run at the pinned commits, not the container run; valid only if E1 level L3 shows the two agree, or the offset is known |

VD-a/VD-b measure the drift a user actually sees when upgrading. VD-c/VD-d attribute it to one
component.

## Designs and technologies

Core set (`aes`, `ibex`, `jpeg`) + `gcd` on sky130 and nangate45 (ORFS); sky130 and ihp-sg13g2
(LibreLane). Designs whose configs changed between releases are run with the config of the
**newest** release on every version when it is compatible; otherwise the change is recorded.

## Design: paired comparisons

Every version is run on the **same 10 RTL variants** (renaming/reordering, from E2) of each
design, so consecutive versions are compared pairwise variant by variant. Seeds are not used for
pairing, since their meaning may change between versions.

## Metrics

Primary metrics (effective clock period, standard-cell area, total power) as paired relative
differences between versions; secondary metrics, runtime and peak memory descriptively.

## Run count

VD-a: 4 releases × 4 designs × 2 technologies × 10 variants = 320. VD-b: 7 releases would be 560;
start with 4 releases (every other one) = 320. VD-c (sky130 only): 3 PDK versions × 4 designs ×
10 variants = 120. VD-d: to size once E1 level L3 is done.

## Analysis

For each pair of consecutive versions, design, technology and primary metric: paired outcome
(*real*, *detectable below noise*, *indistinguishable*) as defined in the
[project README](../../../README.md#when-a-variation-is-real), plus the cumulative drift from the
oldest to the newest version. Report which release introduced real changes, and whether drifts
are monotonic.

## Open questions

- Exact ORFS image digests for 26Q1–26Q3 and LibreLane releases to include (to be pinned in this
  folder, e.g. `versions-e2.yaml`, not in the default `configs/versions.yaml`).
- Do older ORFS releases support all five platforms (in particular ihp-sg13g2)?
