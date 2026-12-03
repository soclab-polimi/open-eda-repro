# Designs and PDKs

Analysis of the benchmark designs and PDKs used by the study, from the pinned ORFS image (26Q4,
`ecb3cfd`). Clock periods are those of the ORFS `constraint.sdc` (ns; ps for ASAP7).

## Cases

A **case** is a design × PDK × flow × flow version.

| Design | sky130hd | nangate45 | asap7 | gf180 | ihp-sg13g2 | LibreLane (sky130) | RTL variants (E2) |
|---|:-:|:-:|:-:|:-:|:-:|:-:|---|
| `gcd` | ✓ | ✓ | ✓ | ported | ✓ | ✓ | yes |
| `aes` | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ (config ported) | yes |
| `ibex` | ✓ | ✓ | ✓ | ✓ | ✓ | — | no (SystemVerilog) |
| `jpeg` | ✓ | ✓ | ✓ | ✓ | ✓ | — | conditional (proof must finish on the server) |
| `ariane133` | — | ✓ | — | — | — | — | no — additional case study, few runs |

`gcd` has no ORFS configuration for gf180: the study ports one (`configs/designs/gf180/gcd/`,
clock 1.1 ns as on sky130hd and utilization 50%, from the gf180/sky130hd ratios of the other
ORFS designs). It is the only case not configured by ORFS, and the paper says so.

## Cross-cutting findings

- **The synthesis tool depends on the case.** ORFS sets `SYNTH_USE_SYN=1` (synthesis with the
  `syn` tool built into OpenROAD instead of Yosys) for `gcd`, `aes`, `jpeg` and `swerv_wrapper` on
  asap7, and for `gcd` and `aes` on ihp-sg13g2. The flow is therefore not the same across PDKs.
- **Some configurations already fix a seed**: `ariane133` (nangate45) and `swerv_wrapper` (asap7)
  set `GPL_RANDOM_SEED`. The study's fixed seed replaces it, so the reference run differs from the
  stock ORFS configuration for those cases.
- **Fixed floorplans**: `aes` on nangate45 starts from a floorplan DEF (`FLOORPLAN_DEF`), and
  `swerv_wrapper` on nangate45 has a fixed `DIE_AREA`: the utilization perturbation (class B) does
  not apply there.
- **Repeatable builds**: `gcd` on nangate45 sets `SYNTH_REPEATABLE_BUILD`, which removes paths
  and timestamps from synthesis so that builds are bit-identical — a sign that without it they may
  not be.
- **Signoff checks per PDK** (KLayout decks shipped by ORFS):

  | PDK | DRC deck | LVS deck | Notes |
  |---|---|---|---|
  | sky130hd | yes | yes | the only ORFS PDK with LVS for R4 |
  | nangate45 | yes (FreePDK45) | named by the platform but missing from the image | no LVS (`make lvs` fails) |
  | asap7 | yes | no | |
  | ihp-sg13g2 | yes (`sg13g2_minimal`, a subset of the rules) | no | |
  | gf180 | no | no | |

  The DRC count used everywhere is the detailed router's (`detailedroute__route__drc_errors`).

## PDKs

### sky130hd (SkyWater 130 nm)
- **Profile:** the reference open PDK; the only PDK shared by ORFS and LibreLane in the study.
  `sky130_fd_sc_hd` cells in both flows. Real SRAM macros exist (`sky130ram` platform, OpenRAM).
- **Interesting:** cross-flow comparison (ORFS vs LibreLane); full R4 with LVS.
- **Problematic:** none specific; the LibreLane configuration of `aes` must be ported.

### nangate45 (FreePDK45 + NanGate cells)
- **Profile:** academic 45 nm PDK, widely used in papers; memories are `fakeram45` macros
  (abstract LEF/LIB only, no layout).
- **Interesting:** most published claims (AuDoPEDA) use it, including the large designs.
- **Problematic:** fixed floorplan for `aes` (no utilization perturbation); with fakeram, LVS of
  designs with macros is probably not meaningful (to check for `ariane133`).

### asap7 (7 nm predictive)
- **Profile:** predictive FinFET PDK, times in ps; `fakeram7` macros.
- **Interesting:** used by ORFS-agent and AuDoPEDA; the most advanced node; ORFS-agent's only
  repeated experiment is `ibex` on asap7.
- **Problematic:** synthesis with `syn` instead of Yosys for `gcd`, `aes`, `jpeg`; no LVS deck;
  not a real process.

### gf180 (GlobalFoundries 180 nm MCU)
- **Profile:** 9-track, 5 V cells (`gf180mcu_fd_sc_mcu9t5v0`, the same library used for
  LibreLane's gf180mcuD in `configs/technologies.yaml`); 5 metal layers with a thick top metal. No
  SRAM macros in ORFS.
- **Interesting:** the oldest node with the slowest cells: tests whether the noise relative to the
  QoR is node-dependent; also supported by LibreLane (possible extension).
- **Problematic:** no KLayout DRC or LVS deck in ORFS (R4 relies on the router's DRC count and
  timing only); no `gcd` configuration in ORFS (ported by the study); `aes` sets `DESIGN_TYPE` and `ABC_AREA` (area-
  oriented synthesis), unlike the other PDKs; no published claims to compare.

### ihp-sg13g2 (IHP 130 nm SiGe BiCMOS)
- **Profile:** a real, manufacturable open PDK (MPW shuttles); real SRAM macros
  (`RM_IHPSG13_1P_*`); metal fill enabled for several designs (`USE_FILL`).
- **Interesting:** the only open PDK of the set with real SRAM macros of many sizes and an active
  shuttle; also supported by LibreLane.
- **Problematic:** only a minimal DRC deck and no LVS deck; synthesis with `syn` for `gcd` and
  `aes`; no published claims to compare.

## Designs

### gcd — small
- **Characteristics:** GCD unit, PyMTL-generated Verilog (757 lines, 10 modules); 548 standard
  cells on sky130; Yosys infers 2 latches. Clock: 1.1 (sky130hd), 0.25 (nangate45), 310 ps (asap7),
  1.5 (ihp-sg13g2), 1.1 (gf180, study-ported).
- **Flow stress:** timing repair (resizing, buffering) on aggressive clocks; placement and routing
  are trivial.
- **Interesting:** cheapest case for many repetitions; shows whether relative noise is larger on
  small designs; first test of every E1 level.
- **Problematic:** far from timing closure (WNS −1.46 ns at 1.1 ns on sky130), so the effective
  clock period is driven by repair heuristics and timing at the target clock always fails (R4
  uses a relaxed clock, see 01-determinism); a small case may not
  represent real designs; `syn` instead of Yosys on asap7 and ihp-sg13g2; the gf180 configuration is our
  own, not ORFS's.

### aes — medium
- **Characteristics:** AES-128 cipher (`aes_cipher_top`, 1406 lines, 6 modules); S-boxes are large
  combinational tables. Clock: 3.6 (sky130hd), 0.82 (nangate45), 380 ps (asap7), 3 (gf180),
  2 (ihp-sg13g2).
- **Flow stress:** logic synthesis (ABC on the S-boxes), global-routing congestion (custom
  `fastroute.tcl` on sky130), CTS (custom clustering), timing repair.
- **Interesting:** most published claims (AuDoPEDA: −2.99%, −3.92%, −5.49% routed wirelength on
  asap7, sky130hd, nangate45; ORFS-agent); the only medium design also run with LibreLane.
- **Problematic:** fixed floorplan on nangate45 (class B reduced to the clock: 4 runs); `syn` on
  asap7 and ihp-sg13g2; area-oriented synthesis on gf180; LibreLane config to port with the same
  clock, utilization and pin constraints.

### ibex — RV32 CPU
- **Characteristics:** lowRISC Ibex, SystemVerilog (11 350 lines) via the slang frontend; pipeline,
  flip-flop register file, multiplier/divider, no macros. Clock: 8.0 (sky130hd, gf180,
  ihp-sg13g2), 2.2 (nangate45), 900 ps (asap7).
- **Flow stress:** synthesis frontend (slang) and hierarchy, CTS with many flip-flops, critical
  paths through ALU and multiplier, placement density.
- **Interesting:** strongest case against the literature: AuDoPEDA reports tiny wirelength
  changes (+0.52%, −0.60%, −0.09%), likely within noise; ORFS-agent's repeated experiment (10 or
  20 runs on asap7) can be compared with the null tuner directly.
- **Problematic:** no RTL variants (SystemVerilog), so `T` comes from seeds and class B only and
  may be lower than with RTL variants; results also depend on the slang version; `ENABLE_DPO` on
  asap7.

### jpeg — larger datapath
- **Characteristics:** JPEG encoder (2585 lines, 13 modules): DCT with multipliers
  (`dct_mac`), divider pipelines, zig-zag buffer (memories), an included cosine table, 7 processes
  with asynchronous reset. Clock: 5 (sky130hd), 1.0 (nangate45), 545 ps (asap7), 6.0 (gf180),
  4.0 (ihp-sg13g2); utilization up to 80%.
- **Flow stress:** synthesis of multipliers (ABC), placement density at high utilization, routing
  congestion, timing repair on arithmetic paths.
- **Interesting:** the largest design available on all five PDKs without macros: the cross-PDK
  view of the noise with a realistic datapath.
- **Problematic:** the formal equivalence proof of its RTL variants did not finish in 50 minutes
  under QEMU (multipliers are hard for SAT): RTL variants only if the proof finishes on the
  server, otherwise seeds and class B only; `syn` on asap7; renaming skips the module with an
  `include.

### ariane133 — additional case study (few runs)
- **Characteristics:** Ariane (CVA6) RV64 CPU, Verilog from sv2v (251 578 lines); `fakeram45_256x16`
  SRAM macros (no layout); clock 3.0 ns; hierarchical synthesis, macro-placer parameters
  (`RTLMP_*`), and a fixed `GPL_RANDOM_SEED` in its configuration.
- **Flow stress:** macro placement (no user seed: noise we cannot control), global placement with
  macros, routing congestion around macros, run time and memory.
- **Interesting:** largest published gains (AuDoPEDA: −4.6% effective clock period, −3.9% routed
  wirelength, single run); whether noise grows with size; determinism of macro placement.
- **Problematic:** run time (probably hours per run, to measure in 00-baseline); no RTL variants;
  LVS probably not meaningful with fakeram; one PDK only; our fixed seed replaces the one in its
  configuration.

### Considered and not used
- **microwatt** (sky130hd only): POWER 64-bit CPU with real hard macros (RAM512, RAM32_1RW1R, FP
  register file, 64×64 multiplier) and ORFS's `LEC_CHECK`; the only large design on sky130, but no
  published claims and long run time.
- **swerv_wrapper** (nangate45, asap7): SweRV EH1 with fakeram; AuDoPEDA reports −1.65% wirelength
  on nangate45; fixed die area on nangate45 and `syn` plus a fixed seed on asap7.
- **cva6** (nangate45, asap7): same core as Ariane, SystemVerilog with slang; no published claims.
- **riscv32i**: missing on nangate45, fakeram on asap7.
