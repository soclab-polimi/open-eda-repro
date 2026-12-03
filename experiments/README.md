# Experiment plan

This folder holds the **plan** for every experimental campaign of the study. Run outputs are not
stored here: they go to `runs/` (git-ignored). Each numbered folder is one campaign, with its own
`README.md` describing goal, factors, designs, metrics, run budget and analysis.

Core question: **how much of the QoR variation reported for open EDA flows is real, and how
much is noise?**

| Campaign | ID | Question | Status |
|---|---|---|---|
| [`00-baseline`](00-baseline/README.md) | — | Do all pinned flows run end-to-end on every PDK, and how long does a run take? | Done (2026-10-25) |
| [`01-determinism`](01-determinism/README.md) | E1 | Same inputs, same result? One hidden factor at a time (ladder L0–L4: repetition, process state, threads, tool build, CPU and emulation), with the strongest result reached (R1–R4) | Done: L0, L1, L2, L3 (ORFS), L4 |
| [`02-intrinsic-noise`](02-intrinsic-noise/README.md) | E2 | Do equivalent inputs cause QoR changes comparable to published improvements? Noise threshold `T`, null tuner | Done (646 runs, 2026-10-28; follow-ups until 2026-11-28) |

**Deferred** (out of scope of the paper as planned for DAC, decided 2026-10-25; the paper now
targets IEEE TCAD, 2026-11-09, and they are not in it):
[`deferred/version-drift`](deferred/version-drift/README.md) (QoR across releases) and
[`deferred/cross-pdk`](deferred/cross-pdk/README.md) (rankings of flow configurations across
PDKs).

## Execution order

`00 → 01 (L0) → 02 → 01 (L1–L4)`. L0 runs first: if repeated identical runs differ, every
campaign needs repetitions even at fixed inputs. E2 runs before the rest of E1 because strength
R3 needs the noise threshold `T` of each case.

## Common methodology

### Pinned inputs

Every run uses only what is pinned in `configs/versions.yaml` (flow images by digest, tool
commits, PDK hashes) and `configs/technologies.yaml` (technology → ORFS platform / LibreLane PDK
and cell library). A campaign that varies one of these (e.g. the deferred version-drift
campaign) declares the alternative pins in its own folder; it never edits the defaults.

### Designs

ORFS designs from `flow/designs/<platform>/` at the pinned ORFS commit, with their default clock
period, utilization and pin constraints:

| Design | What it is | ORFS | LibreLane | RTL variants (E2) |
|---|---|---|---|---|
| `gcd` | GCD unit (PyMTL-generated Verilog), smallest design: many repetitions | sky130hd, nangate45, asap7, ihp-sg13g2, gf180 (config ported by the study) | sky130 | yes |
| `aes` | AES-128 cipher (`aes_cipher_top`), medium datapath | all five PDKs | sky130 (config ported from ORFS) | yes |
| `ibex` | lowRISC Ibex RV32 CPU core, SystemVerilog (slang frontend) | all five PDKs | — | no (seeds and class B only) |
| `jpeg` | JPEG encoder: DCT with multipliers, largest design without macros | all five PDKs | — | only if the equivalence proof finishes on the server |
| `ariane133` | **Additional case study, few runs.** Ariane (CVA6) RV64 CPU core with SRAM macros, Verilog from sv2v | nangate45 | — | no (seeds and class B only) |

The five ORFS PDKs are sky130hd, nangate45, asap7, gf180 and ihp-sg13g2 (20 ORFS cases), plus
`gcd` and `aes` on sky130 with LibreLane (2 cases). `gcd` on gf180 uses a configuration written by
the study (`configs/designs/gf180/gcd/`), the only case not configured by ORFS. `ariane133` is the
large case: AuDoPEDA reports single-run gains on it, and its macros go through the macro placer,
which has no user seed; it runs only if the trial run in `00-baseline` fits the budget.
`riscv32i` is not used. Per-design and per-PDK analysis (flow stress, expected results,
problems): [`designs.md`](designs.md).

### Metrics

Collected at the end of each stage (synthesis, floorplan, placement, CTS, routing, finish):

- **Artifacts** — SHA-256 of the synthesized netlist, the per-stage ODB/DEF, the final GDS.
  Raw hashes and **normalized** hashes (non-semantic fields removed: GDS `BGNLIB`/`BGNSTR`
  timestamps, tool banners, dates in headers). Bit-identity is judged on normalized hashes; the
  diff between raw and normalized is itself reported.
- **QoR, primary** — effective clock period (target period − setup WNS), standard-cell area,
  total power, all post-route. Only these classify a result (see
  [definitions](../README.md#what-real-and-noise-mean)).
- **QoR, secondary** — cell count, core utilization, WNS/TNS (setup), worst hold slack, routed
  wirelength, via count, DRC violations. Reported descriptively.
- **Cost** — wall time and peak memory per stage.

QoR is read from each flow's own reports (ORFS `metadata.json`, LibreLane `metrics.json`) and
normalized into one schema, so the two flows are comparable.

### Provenance

Each run records: image reference **and platform-specific digest** (the pinned digests are
multi-arch indexes: `docker pull` resolves them to a per-architecture image, which is the one
that actually ran), tool commits, PDK hashes, the full resolved config, perturbation parameters,
thread count, host (OS, CPU model, core count, memory), container runtime and emulation layer if
any, and the metrics/hashes above.

### Output layout

```
runs/<campaign>/<condition>/<flow>/<technology>/<design>/<perturbation>/<rep>/
```

e.g. `runs/01-determinism/L2-threads-4/orfs/sky130/aes/none/rep-03/`. Each campaign level is a
spec (`experiments/<campaign>/<level>.yaml`) that expands into trials; `eda-repro campaign run`
runs the pending ones (refusing uncommitted framework changes, so every run's provenance is
clean), and `eda-repro campaign summary` compares every run with the reference run of its case
(R1, R2, R4, first diverging artifact, largest primary-metric change). The `00-baseline` runs
predate the runner and have no `<perturbation>` level.

### Statistics

The definitions of noise, sensitivity and "real" are in the
[project README](../README.md#what-real-and-noise-mean). In short:

- **Case** = design × PDK × flow × flow version. Noise is measured per case.
- **Class A** (seeds, renaming, reordering, execution conditions) → two noise thresholds, the
  95th percentile of `|Q(ε_i)/Q(ε_j) − 1|` over pairs of runs: `T_design` = max of the RTL
  types' thresholds (rename, reorder; main), `T_seed` over the seeds; `T` = `T_design` where it exists, otherwise
  `T_seed`; never pooled.
- **Class B** (clock ±0.5/1%, utilization ±1%) → linear trend per metric: slope = sensitivity,
  residual scatter = noise around the trend.
- **Comparisons** (e.g. published claims, tuned vs default configurations) are **paired**: A and B under the same N ≥ 10 class-A perturbations.
  Across versions, pairing uses RTL perturbations only. Outcome per primary metric: *real*,
  *detectable below noise*, *indistinguishable* (Wilcoxon signed-rank, α = 0.05, Holm over the
  three primary metrics; sign consistency ≥ 80% for real and detectable; |median Δ| > `T_high`
  for real; *not testable* when the A runs of a pairing kind are all identical).
- E1 strengths per level: R1 same normalized hashes of the flow artifacts (LVS extraction
  outputs reported apart), R2 same primary metrics, R3 primary
  metrics within `T_high` = max(`T_design`, `T_seed`) of the case (`|Q_b/Q_a − 1| ≤ T_high`;
  R3 = R2 for a metric with `T_high` = 0), R4 same pass/fail (timing at the relaxed clock `(1 + μ) · P_ref`, μ = 1%
  and 5%, see 01-determinism; DRC = 0; LVS clean where available: LibreLane, and ORFS on sky130hd
  only).
- Seeds: every run uses fixed seeds (1) unless seeds are the factor under study; the reference
  run of a case is shared by E1 and E2.

## Execution environment

Two hosts, with fixed roles:

| Host | Role | Execution |
|---|---|---|
| **Linux server** `kyoto`: 2 × AMD EPYC 7282 (Zen 2, 16 cores, 2 threads/core = 64 threads, 2 NUMA nodes; AVX2, no AVX-512), 251 GB RAM, Ubuntu 24.04.3 LTS, kernel 6.8.0-147, Docker 29.1.3 (Ubuntu `docker.io`, containerd snapshotter, cgroup v2, AppArmor + seccomp) | **All regular runs** of every campaign; native execution | Docker (official images, `linux/amd64`, no emulation) and native builds |
| **Apple M4 Mac** (4P + 6E cores, 32 GB, arm64) | Development; only the arm64 and emulation conditions of E1 | Docker Desktop (`linux/arm64` native, `linux/amd64` emulated) |

- **Regular runs always use the official pinned images on the server**, as `linux/amd64`, so
  results are those any other researcher gets by pulling the same digests on an x86_64 machine.
  LibreLane runs as amd64 too, so both flows share the architecture.
- **Native execution** (server only) uses tools built from the **exact commits contained in the
  pinned images** (`build_native.sh`, to be written; tool recipes in `scripts/install_tools.sh`).
  It is an experimental condition (E1 level L3), never a
  substitute for the official images in regular runs.
- **Locally built images** (rebuilt from the same commits, or arm64 builds) are used only as
  explicit E1 conditions.
- **The Mac is used only where its difference is the point**: real arm64 and amd64 emulation
  (E1 level L4). Its runtime is Docker Desktop, with version, VM resources (proposed 8 CPUs,
  24 GB) and emulation layer fixed and recorded. The official ORFS image does not run under
  Rosetta (no AVX), so amd64 runs on the Mac use QEMU with `KMP_AFFINITY=disabled`; see the
  development findings in `01-determinism/`.
- **Host = condition.** The host (and for the server: CPU model, kernel, Docker version) is part
  of every run's provenance. Results from the two hosts are never pooled outside E1.
- **Server load.** If the server is shared, other jobs change runtime but must not change QoR or
  artifacts; runtime and memory are compared only between runs made under the same load
  conditions (record load average at start and end of each run).
- **Architecture comparisons** (E1 level L4) are real arm64 vs real x86_64, but on different
  hosts and OSes (macOS VM vs Linux): an architecture effect is not fully separated from a host
  effect. The same amd64 image on the server vs emulated on the Mac bounds the host/emulation
  part. No second x86_64 machine is used.

## Open questions

- Which papers to include in the claimed-improvements table (E2).
- Porting the core designs to LibreLane: who validates that the ported configs are equivalent?
- Server specs to record and freeze: CPU model and core count, RAM, OS and kernel, Docker
  version; is the server shared with other jobs?
- Docker Desktop VM resources on the Mac: confirm 8 CPUs / 24 GB.
