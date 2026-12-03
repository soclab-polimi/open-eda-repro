# 00 — Baseline

**Status:** Done (2026-10-25) · **Prerequisite for:** all other campaigns

## Goal

Check that every pinned flow runs end-to-end on every technology, that metrics and artifact
hashes are collected correctly, and measure the cost of one run on the Linux server. The
results size the run budget of the later campaigns and are the **reference runs** they compare
against.

## Matrix

| Flow | Technologies | Designs | Execution |
|---|---|---|---|
| ORFS | sky130, nangate45, asap7, gf180mcu, ihp-sg13g2 | `gcd`, `aes`, `ibex`, `jpeg` (`gcd` on gf180: study-ported config) | server, official image, `linux/amd64` |
| LibreLane | sky130 | `gcd`, `aes` (config ported from ORFS) | server, official image, `linux/amd64` |

Plus, to prepare E1: `gcd` with the native build (server), and `gcd` on the Mac (LibreLane
`linux/arm64`; ORFS and LibreLane `linux/amd64` emulated) to measure the cost of those
conditions.

Default flow parameters from the ORFS/LibreLane design configs, default thread count, 1 run
per case (2 for `gcd`, as a first quick determinism check).

## Checks

- Flow completes, final GDS is produced, DRC/LVS results are recorded (not required to be clean,
  but must match what upstream CI reports for the same design).
- Every metric of the common schema is present and parsed (see `../README.md`).
- Provenance is complete, including host specs, the platform-specific image digest and, on the
  Mac, the emulation layer.
- Normalized-hash procedure is validated: two runs of `gcd` give identical normalized hashes, or
  the differing fields are identified.

Trial run of `ariane133` on nangate45 (ORFS, server, 1 run): its wall time and peak memory decide
whether the additional case study enters E1 and E2.

Server `kyoto` (recorded 2026-10-25): 2 × AMD EPYC 7282 (64 threads, 2 NUMA nodes, AVX2, no
AVX-512), 251 GB RAM, Ubuntu 24.04.3 LTS, kernel 6.8.0-147, Docker 29.1.3 from Ubuntu's `docker.io`.
The pinned ORFS image pulls in about 2 minutes and `openroad` starts (no AVX-512 needed).

## Results so far

| Case | Threads | Wall time | Effective clock period | Std-cell area | Power | DRC | LVS |
|---|---|---|---|---|---|---|---|
| `gcd` / sky130hd (ORFS, seeds = 1) | 4 | 129 s | 2.56677 ns (target 1.1, WNS −1.46677) | 5412.69 µm² | 9.859 mW | 0 | clean |
| `gcd` / sky130 (LibreLane, trial with uncommitted code) | 4 | 132 s | 2.465 ns (tt corner, WNS −1.365) | 3907.5 µm² | 7.417 mW | 0 | clean |

LibreLane runs reuse the ORFS design configuration (RTL, SDC through a wrapper that propagates
clocks after CTS as ORFS does, clock period, utilization); everything else is LibreLane's
default. Setup slack is taken at `nom_tt_025C_1v80`, the corner ORFS times on sky130hd
(LibreLane's aggregate `timing__setup__ws` is the minimum over all corners, −3.71 ns, dominated
by the slow corner). LibreLane exits with code 2 when deferred checks fail after completing all
steps (here: setup violations); the run records it and counts as complete when the final views
and metrics exist. Verilator lint errors (PyMTL pragmas in `gcd`) are logged but do not stop the
flow (`ERROR_ON_LINTER_ERRORS: false`).

First run on `kyoto` (2026-10-25, framework `e4e476e`; recorded as dirty only because of
untracked `__pycache__`, fixed in `1bf439b`). Compared with the unseeded development runs on the
Mac (QEMU): 35 of 46 common files are identical — synthesis, floorplan, placement and CTS —
and the runs diverge from global routing (`5_1_grt.odb`) on, the stage where `GRT_SEED`
switches the router to its randomized mode. An unseeded run on the server (184 s) separates the
two effects: it is **bit-identical** to the unseeded Mac runs (46/46 files after normalization,
identical primary metrics), so for `gcd` neither the host nor QEMU emulation changes the result,
and the difference above comes entirely from seeding (server unseeded vs seeded: divergence from
`5_1_grt.odb`; effective clock period 2.55954 vs 2.56677 ns, +0.28%).

### All ORFS cases (server, 2026-10-25/26)

One run per case, 4 threads, seeds = 1, six runs in parallel (load average ≈ 21–27 on 64
threads), so wall times include contention. Times in ns except asap7 (ps); area µm²; power mW.

| Case | Wall time | Target | Effective clock period | Std-cell area | Power | DRC | LVS |
|---|---|---|---|---|---|---|---|
| gcd / sky130hd | 2.2 min | 1.1 | 2.567 | 5 413 | 9.86 | 0 | clean |
| gcd / nangate45 | 2.3 min | 0.25 | 0.418 | 997 | 6.80 | 0 | — |
| gcd / asap7 | 1.4 min | 310 | 351.1 | 45 | 1.37 | 0 | — |
| gcd / gf180 (ported) | 1.3 min | 1.1 | 2.988 | 21 038 | 268.2 | 0 | — |
| gcd / ihp-sg13g2 | 1.9 min | 1.5 | 1.739 | 6 686 | 5.17 | 0 | — |
| aes / sky130hd | 41 min | 3.6 | 3.827 | 130 827 | 571.9 | 0 | clean |
| aes / nangate45 | 9.5 min | 0.82 | 0.836 | 18 880 | 434.9 | 0 | — |
| aes / asap7 | 12 min | 380 | 386.6 | 1 453 | 83.4 | 0 | — |
| aes / gf180 | 20 min | 3.0 | 3.800 | 710 344 | 13 437 | 0 | — |
| aes / ihp-sg13g2 | 47 min | 2.0 | 2.561 | 205 056 | 251.0 | 0 | — |
| ibex / sky130hd | 52 min | 8.0 | 8.598 | 174 477 | 66.6 | 0 | clean |
| ibex / nangate45 | 11 min | 2.2 | 2.207 | 29 486 | 22.1 | 0 | — |
| ibex / asap7 | 31 min | 900 | 943.6 | 2 482 | 28.9 | 0 | — |
| ibex / gf180 | 30 min | 8.0 | 9.380 | 715 171 | 848.8 | 0 | — |
| ibex / ihp-sg13g2 | 57 min | 8.0 | 8.164 | 278 614 | 47.9 | 0 | — |
| jpeg / sky130hd | 74 min | 5.0 | 5.606 | 452 090 | 530.1 | 0 | clean |
| jpeg / nangate45 | 33 min | 1.0 | 1.123 | 91 920 | 534.4 | 0 | — |
| jpeg / asap7 | 45 min | 545 | 632.3 | 7 332 | 212.3 | 0 | — |
| jpeg / gf180 | 35 min | 6.0 | 6.066 | 2 152 010 | 26 122 | 0 | — |
| jpeg / ihp-sg13g2 | 105 min | 4.0 | 4.204 | 1 068 980 | 401.2 | 0 | — |
| ariane133 / nangate45 | 145 min | 3.0 | 3.299 | 304 470 | 251.8 | 0 | — |

All 21 runs completed with 0 DRC violations; no case meets timing at its target clock (hence the
relaxed clock in R4, see 01-determinism). Every case has one clock (plus ORFS's virtual I/O clock
with the same period). LVS: clean on all sky130hd
cases; not available elsewhere in ORFS (nangate45's LVS deck is missing from the image).
Provenance caveat: runs started after 06:48 on 2026-10-25 used framework files synced from the
Mac for LibreLane development (`framework.dirty: true`); the ORFS runner logic was unchanged,
but these runs are for sizing only and are repeated with committed code in E1/E2.

**Budget estimate** (E2 per-case run counts × these wall times, six in parallel): about 240
run-hours, i.e. **≈ 40 hours of server time** for E2 (≈ 16 more hours with `jpeg` RTL
variants); E1 is of the same order. The plan fits before 2026-11-18; `ariane133` alone costs
2.4 h per run.

## Outputs

- Wall time and peak memory per stage, per design, per technology → run budget table for the
  later campaigns (in this README once measured).
- Server specs (CPU, cores, RAM, OS/kernel, Docker version), frozen for the study.
- Whether `build_native.sh` builds the ORFS tools on the server at the commits of the pinned
  image, and whether a native `gcd` run completes (needed by E1 level L3).
- Run time of the Mac conditions (arm64, emulated amd64) relative to the server, to size E1 level L4.
- Whether an ORFS `linux/arm64` image can be built locally from `orfs.commit` (and how long it
  takes). If yes, its digest is pinned for E1 level L4. It is never used for regular runs.
- List of design × technology cases that fail and why; those are excluded from later campaigns.

## Run count

ORFS: 4 designs × 5 PDKs = 20 runs; LibreLane: 2 runs; `ariane133` trial: 1 run. About 23 runs,
plus the second `gcd` run per case.

## Open questions

- Is the server shared? If yes, how to schedule runs so runtime measurements are comparable.
- Docker Desktop VM resources on the Mac (proposed 8 CPUs / 24 GB): confirm, then freeze them
  with the Docker Desktop version.
