# 01 — Reproducibility ladder (E1)

**Status:** L0 done (150 runs), L1 done (48 runs, all R1), L3 done (18 runs, ORFS, all R2), L2 done (114 runs, all R1), L4 done (18 runs, Mac) · **Depends on:** 00-baseline; R3 needs the thresholds `T_high` of
[02-intrinsic-noise](../02-intrinsic-noise/README.md)

## Goal

**Same inputs, same result?** Tools, PDK, design and scripts (seeds included) are fixed; one
hidden factor at a time is changed. For each level of the ladder we report the strongest result
that still holds, and the first stage where the runs diverge.

## Ladder (one hidden factor per level)

| Level | Factor changed | Conditions | Fixed | Host |
|---|---|---|---|---|
| **L0** | Nothing (repetition) | 5 identical runs | everything | server |
| **L1** | Process state | ASLR on / off; `PYTHONHASHSEED` random / `0`; locale C / C.UTF-8; environment size default / plus one 1000-byte dummy variable (Mytkowicz et al., ASPLOS 2009) | image, threads, host | server |
| **L2** | Number of threads | 1, 2, 4, 8, 16 (`NUM_CORES` in ORFS; LibreLane: see open questions) | everything else | server |
| **L3** | Tool build | official image vs native build at the image's commits (`build_native.sh`); optional: image rebuilt locally from the same commits | threads, host | server |
| **L4** | CPU and emulation | `linux/amd64` on the server vs `linux/arm64` on the Mac; the same amd64 image native on the server vs QEMU on the Mac | image index digest, threads | server + Mac |

Notes:

- **Seeds.** Every run is seeded with fixed values (`GPL_RANDOM_SEED`, `GRT_SEED`, `OR_SEED` all
  1): `GRT_SEED` switches global routing to its randomized mode, so seeded and unseeded runs are
  different conditions. Only the factor under study changes; the reference run of each case is
  the same for E1 and E2. At L0, ORFS cases are also repeated **unseeded** (ORFS defaults,
  `--perturb unseeded`) to check that seeding does not change the L0 result.
- **L1, ASLR.** Docker's default seccomp profile (moby/profiles `seccomp/v0.1.0`, the one of
  Docker 29.1.3) allows `personality()` only for a few values, not `ADDR_NO_RANDOMIZE`: `setarch
  -R` fails with "Operation not permitted" in the ORFS image, and the LibreLane image has no
  `setarch`. The condition therefore runs with that default profile plus **one** rule allowing
  `personality(ADDR_NO_RANDOMIZE)` (`configs/seccomp/`), and a small Python wrapper sets the
  persona before exec'ing the flow; every child inherits it (`src/eda_repro/process_state.py`).
  Checked on the server in both images: the stack address is the same in every process
  (`7ffffffde000`) and `/proc/self/personality` is `00040000`; with the modified profile alone
  ASLR stays on, so the profile changes nothing else. `seccomp=unconfined` (a second factor) and
  `kernel.randomize_va_space=0` (host-wide, needs root) are not used.
- **L1, locale.** The images contain no locale other than C and C.UTF-8 (ORFS sets none, i.e.
  C; LibreLane sets `LC_ALL=C.UTF-8`); a missing locale such as `it_IT.UTF-8` silently falls
  back to C. The condition switches each flow to the other available locale.
- **L1, conditions.** The reference is the L0 run of the case: ASLR on, `PYTHONHASHSEED` unset
  (random), the image's default locale, default environment. Each condition changes one
  setting; spec [`L1.yaml`](L1.yaml).
- **L3, native build.** `scripts/build_native.sh` (`src/eda_repro/native.py`) clones ORFS at
  the pinned commit with its submodules, checks that OpenROAD and Yosys are at the commits
  pinned in `versions.yaml`, and builds with ORFS's own recipe (`build_openroad.sh --local`):
  OpenROAD with Bazel `--config=release` (-O3, ThinLTO, hermetic LLVM toolchain: the image's
  `openroad` was built with clang/LLD 22.1.8), Yosys and kepler-formal with CMake and the host
  compiler (the image's Yosys: GCC 11.4 on Ubuntu 22.04; the server: Ubuntu 24.04), system
  dependencies from ORFS's `setup.sh` (root). The build records submodule commits, compilers,
  binary hashes and shared libraries (`build-info.json`); the image's binaries carry no commit
  (`openroad -version` prints "unknown"), so the commit match rests on the ORFS commit of the
  image tag. Native trials (`executor: native`, spec [`L3.yaml`](L3.yaml)) run the same make
  command on the host with container paths mapped to host paths and a minimal environment;
  design resolution and equivalence checks still use the image.
- **L3, rebuilding the pinned commit (2026-10-28).** Two obstacles, both results in themselves:
  (1) OpenROAD's `.bazelrc` reads prebuilt actions from the project's remote cache
  (`bazel.precisioninno.com`), so a default "build from source" downloads part of the
  binaries; the native build turns the remote and disk caches off (`user.bazelrc`, recorded in
  `build-info.json`). (2) Seven months after the pin, the build failed: the GitHub archive of
  slang (`sv-lang` in the Bazel Central Registry) no longer matched its pinned sha256. The
  archive is still reproducible bit for bit (`git archive` + `gzip -n -6`), but slang's
  `.git_archival.txt` uses `export-subst`, and GitHub now abbreviates the commit in
  `describe-name` to 10 characters instead of 9, because the repository has grown. Rebuilt
  with `core.abbrev=9`, the archive matches the pinned sha256; `native.py` puts it in Bazel's
  repository cache (`REBUILT_ARCHIVES`). Pinning a commit and a checksum is therefore not enough
  to rebuild from source: the bytes of a source archive can depend on the state of the hosting
  repository.
- **L3.** If the native build differs from the official image, the locally rebuilt image tells
  build effects (compiler, flags, libraries) from container effects. For LibreLane, a locally
  built image is available (`docker/Dockerfile.librelane`, `scripts/docker_build_librelane.sh`,
  `scripts/docker_run_librelane.sh`); it is used only for this condition, never for regular
  runs, and its build inputs must be pinned before it is used.
- **L4.** The two hosts differ in more than the CPU (macOS VM vs Linux). Comparing the same amd64
  image native on the server and under QEMU on the Mac bounds the host/emulation part. Rosetta is
  not a condition: the official ORFS image does not run under it (see findings below); for
  LibreLane it is still to be checked. The ORFS arm64 condition needs an arm64 image built
  locally from the pinned commits (see 00-baseline).
- **L4, setup.** Docker Desktop 29.9.2 on the M4, 8 CPUs, 24 GB (24576 MiB), Rosetta off
  (checked in Docker Desktop's settings), so `linux/amd64` runs under QEMU. Under QEMU the flow
  needs `KMP_AFFINITY=disabled` (see the development findings); `L1-kmp-affinity-disabled`
  runs the same cases on the server with that setting alone, so an L4 difference can be told
  from the effect of the variable. The arm64 condition uses the `linux/arm64` image of the same
  pinned LibreLane index digest. The Mac runs under `caffeinate -i` (no sleep during runs).
- **L4, case-sensitive files on the Mac.** macOS's APFS is case-insensitive: copying the pinned
  sky130 PDK (ciel `8afc8346`) collapsed two pairs of files that differ only in case
  (`sky130_fd_io__sio_clamp_Pcap_4x5.mag` / `..._pcap_4x5.mag`, in sky130A and sky130B). On the
  Mac the PDK (`pdk/ciel`) and the run directories (`runs/01-determinism`) are therefore on
  case-sensitive APFS sparse images (`hdiutil attach -nobrowse -mountpoint pdk/ciel
  pdk/pdk-case-sensitive.sparseimage`, same for `runs/.images/runs-case-sensitive.sparseimage`).
  Checked: the hash of all PDK files is the same as on the server (`fbf8e059…`), and the two
  files stay distinct inside the containers.
- No second x86_64 machine is needed.

## Result strength per level

| Strength | Holds when |
|---|---|
| **R1** | Same files: identical normalized hashes of every flow artifact after every stage (LVS extraction outputs are compared and reported apart, see below) |
| **R2** | Same primary metrics (effective clock period, standard-cell area, total power) |
| **R3** | Each primary metric changes by at most `T_high` = max(`T_design`, `T_seed`) of the case (from E2; R3 = R2 where `T_high` = 0). No E1 level falls below R2, so R3 decides no result (2026-10-29) |
| **R4** | Same pass/fail: timing at the relaxed clock (below), zero DRC violations, and LVS clean where available |

Timing in R4 is checked at a **relaxed clock**, because at ORFS's default clocks no case meets
timing (00-baseline) and a WNS ≥ 0 check could never change. The relaxed period is
`P_r = (1 + μ) · P_ref`, where `P_ref` is the effective clock period (target − setup WNS, at the
corner used for the case) of the case's reference run; a run passes timing if its effective
period `P ≤ P_r`. Main margin μ = 1%, also reported for μ = 5% (`stats.TIMING_MARGINS`). The
check is one-sided: the reference always passes, and another run fails only if its timing
degrades beyond the margin. It is computed from the effective period, without rerunning STA
(`compare.r4_check`, printed by `eda-repro compare`). This is exact because every case has a
single clock: ORFS also defines a virtual I/O clock (`vclk_*`) with the same period, and the I/O
delays in the SDC are fixed values, so changing both periods to `P_r` shifts every setup slack by
the same amount (checked on all 21 baseline cases; `jpeg` on asap7 has no virtual clock).
`outcome.timing_met` in `run.json` (WNS ≥ 0 at the target clock) is kept for reference only.

R1 covers the flow's results (netlists, ODB/DEF per stage, SPEF, GDS, LibreLane's final views).
The outputs of the LVS extraction (`6_lvs.lvsdb`, `<design>_extracted.cir`) are hashed and
compared too, but reported separately (`signoff_different`) and not part of R1 (decided
2026-10-26): in L0, KLayout's extraction reorders devices and renames internal nets between
otherwise identical runs while LVS still matches.

DRC count: violations of the detailed router (`detailedroute__route__drc_errors`) in both flows.
LVS: LibreLane; ORFS on sky130hd only, with KLayout (`make lvs` after the flow, recorded
as `outcome.lvs_clean` in `run.json`); not available for ORFS on asap7. ORFS also has KLayout DRC
decks (`make drc`), not used here.

Each level reports the strongest strength reached by all its runs, and the first diverging stage
when R1 fails.

## Designs and technologies

`gcd`, `aes`, `ibex` on sky130 and nangate45 (ORFS); `gcd`, `aes` on sky130 (LibreLane).
`aes` on asap7 (ORFS) for L0 and L2 only, because the published claims compared in E2 also use
ASAP7. L1 uses `gcd` and `aes` on sky130 (ORFS) and `gcd` on sky130 (LibreLane).
**L0 on every other ORFS case** (5 seeded runs each): `gcd` on asap7, gf180, ihp-sg13g2; `aes`
on gf180, ihp-sg13g2; `ibex` on asap7, gf180, ihp-sg13g2; `jpeg` on all five PDKs — 13 cases, so
that determinism is checked on every PDK and design used in E2.
**Additional case study:** `ariane133` on nangate45 (ORFS) for L0 (5 runs) and L2 with 4, 8, 16
threads (9 runs), if the trial run in 00-baseline fits the budget.

## Run count

- L0 (spec [`L0.yaml`](L0.yaml)): all 20 ORFS cases, `ariane133` and the 2 LibreLane cases × 5
  seeded runs = 115, plus unseeded repetitions on 6 ORFS cases + `aes`/asap7 = 7 × 5 = 35.
  L0 total 150 (about 75 h of server time at 4 threads, about 10 h with 8 trials in parallel).
- L1 (spec [`L1.yaml`](L1.yaml)): 3 cases × 4 changes × 3 runs = 36 (the reference is the L0
  run), plus the `KMP_AFFINITY=disabled` control (4 cases × 3 = 12): 48.
- L2 (spec [`L2.yaml`](L2.yaml)): 9 cases (the 8 above and `aes`/asap7) × 4 thread levels
  (1, 2, 8, 16; the 4-thread level is the L0 reference) × 3 runs = 108, plus `ariane133` at 8
  and 16 threads × 3 = 6: 114.
- L3 (spec [`L3.yaml`](L3.yaml)): 6 ORFS cases × 3 native runs = 18 (the image side is L0),
  plus one native build. Native LibreLane and a locally rebuilt image were not run (see open
  questions).
- L4 (spec [`L4-mac.yaml`](L4-mac.yaml), on the Mac; the server side is L0): QEMU, 4 amd64
  cases (`gcd`, `aes` on sky130, ORFS and LibreLane) × 3 = 12; arm64, 2 LibreLane cases × 3 =
  6. ORFS has no arm64 image, so the architecture comparison is LibreLane only. Control on the
  server: `L1-kmp-affinity-disabled` (4 cases × 3 = 12, in [`L1.yaml`](L1.yaml)).


Total: 348 runs (L0 150, L1 48, L2 114, L3 18 on the server; L4 18 on the Mac).

## Analysis

Per level: strength reached (R1–R4), fraction of bit-identical runs, first diverging stage, and
QoR spread when not identical. If L0 fails (repeated identical runs differ), every campaign must
use repetitions even at fixed inputs, and the L0 spread becomes part of the noise of E2.

## Results

### L0 — repetition (server, 2026-10-25/26)

150 runs (spec [`L0.yaml`](L0.yaml), framework `8db62dc`, official images, 4 threads, 8 trials in
parallel), all completed; hashes re-normalized with `ac1ecb7` (`eda-repro reparse`), summary
`runs/01-determinism/L0.csv`. Each run is compared with rep 1 of its case.

- **Primary metrics identical in every case** (R2 holds everywhere: 23 seeded cases, 7
  unseeded), and pass/fail (R4) identical in every run, at μ = 1% and 5%. LVS clean in all
  sky130hd and LibreLane runs. Seeded and unseeded repetitions behave the same.
- **R1 in 29 of the 30 case groups.** All 120 repetitions have identical primary metrics; 118
  have identical flow artifacts after normalization (111 also identical LVS extraction
  outputs). Normalization was needed for GDS timestamps, the Yosys banner, SPEF/SDF
  dates, Magic `.mag` timestamps (LibreLane) and the date in KLayout's extracted netlist.
- **The non-identical runs**, in two groups:
  - **KLayout LVS extraction** (ORFS, sky130hd): `6_lvs.lvsdb` and `<design>_extracted.cir`
    differ in device order and internal net names (e.g. `synth_7` vs `synth_3`) in 4/4
    repetitions of `gcd` and 2/4 of `ibex` (1/4 unseeded), never in `aes` or `jpeg`. Every
    flow artifact up to the final GDS is identical, and LVS always matches: the
    nondeterminism is in the signoff extraction, not in the design. Not part of R1 (above);
    these cases are R1.
  - **Hierarchical OpenROAD flow** (`jpeg`, gf180): in 2/5 runs `1_synth.odb` and every later
    ODB differ (sizes differ by a few KB; the difference is in the stored hierarchy, e.g. bus
    port names of modules), while the Yosys netlist, DEF, SPEF, final Verilog and normalized
    GDS are identical. The configuration sets `OPENROAD_HIERARCHICAL = 1`, which OpenROAD
    itself flags as "in development" (ORD-0011); 9 of the 21 ORFS cases use it (sky130hd
    `gcd`/`aes`/`ibex`, nangate45 `aes`, asap7 `ibex`, gf180 `gcd`/`ibex`/`jpeg`, ihp-sg13g2
    `ibex`), only this one showed it in L0. This case is R2 (the only one). E2 later showed the
    same ODB difference at synthesis in 1 of 10 seed runs of `gcd`/sky130hd and of
    `ibex`/gf180 (and 8/10 of `jpeg`/gf180); rerun with the same seed, `1_synth.odb` matched
    the reference and every final view (DEF, normalized GDS, Verilog, SPEF) and metric matched
    the original run: no seed reaches synthesis, and the difference never reaches the layout.

- **Consequence for E2:** at fixed inputs the flows repeat their primary metrics exactly, so E2
  needs no repetitions at fixed inputs, and the noise it measures comes from the perturbations
  alone.
- Run times with 8 trials in parallel were within a few percent of the single-trial baseline
  (e.g. `aes`/nangate45 577 s vs 570 s); `ariane133` ≈ 2.4 h per run.

### L1 — process state (server, 2026-10-28)

48 runs (spec [`L1.yaml`](L1.yaml), framework `78854c8`), summary `runs/01-determinism/L1.csv`,
per run `L1-runs.csv`. Conditions: ASLR off (`personality(ADDR_NO_RANDOMIZE)`, allowed by the
default seccomp profile plus one rule), `PYTHONHASHSEED=0`, the other locale (ORFS
`LC_ALL=C.UTF-8`; LibreLane `C`), the environment larger by 1000 bytes (one padding variable),
and the `KMP_AFFINITY=disabled` control for L4.

- **R1 in all 16 case × condition groups and all 48 runs**: every flow artifact is
  bit-identical to the L0 reference, in both flows. No process-state factor changes anything.
- Only the KLayout LVS extraction differs (not part of R1), as in L0: ORFS `gcd` in 2–3 of 3
  runs per condition, ORFS `aes` in 1 of 15 runs; LibreLane (Netgen) never.
- `KMP_AFFINITY=disabled` is neutral on x86_64, so the L4 results are not caused by it.

### L3 — native build (server, 2026-10-28)

Native build at the image's commits (framework `0d84868`, `build-info.json` next to the
install): OpenROAD with Bazel 9.1.1 `--config=release` and the hermetic clang/LLD 22.1.8 (the
image's compiler), 15,518 actions run locally (of 18,076; the rest are Bazel-internal), no
remote cache; Yosys and kepler-formal with the server's GCC 13.3 (image: GCC 11.4); about 50
minutes with 16 threads. 18 runs (spec [`L3.yaml`](L3.yaml)), summary `runs/01-determinism/L3.csv`.

- **R2 in all 6 cases and 18 runs**: primary metrics and pass/fail identical, and the final
  DEF, GDS and final Verilog bit-identical to the image's: the native build gives the same
  layout.
- The differences are metadata only. In all runs: `1_1_yosys_canonicalize.rtlil` and
  `mem.json` (Yosys version banner, source paths in `src` attributes: `/OpenROAD-flow-scripts/`
  in the container, the host checkout natively) and the SPEF header (`*DATE`, OpenROAD
  `*VERSION`). In 15/18 runs (not `gcd`/nangate45) also the Yosys netlist and every ODB, which
  embed the `src` attributes. Same factor as the input path of the E2 RTL variants; a
  metadata-normalized R1 would hold.
- The image does not record its tool commits (Yosys: "git sha1 UNKNOWN"; OpenROAD: version
  "unknown"); the native build does.

### L2 — threads (server, 2026-10-28/29)

114 runs (spec [`L2.yaml`](L2.yaml), framework `c6b941e`, 6 trials at a time), each compared
with the L0 reference run at 4 threads. **R1 in all 38 groups**: 1, 2, 8 and 16 threads give the
same files as 4 threads for every ORFS case (sky130, nangate45, asap7, `ariane133` at 8/16) and
for LibreLane (sky130 `aes`, `gcd`). With the thread count set explicitly, threads change only
the wall time (ORFS sky130 `ibex`: 8493 s at 1 thread, 2106 s at 16; LibreLane sky130 `aes`:
4732 s and 1858 s). Outputs: `runs/01-determinism/L2.csv`, `L2-runs.csv`.

### L4 — CPU and emulation (Mac, 2026-10-26/27)

18 runs (spec [`L4-mac.yaml`](L4-mac.yaml), framework `44ecb7b`, M4 Mac, Docker Desktop 29.9.2,
8 CPUs, 24 GB, Rosetta off), each compared with the L0 reference run on the server (x86_64,
EPYC 7282). All completed.

- **ORFS, amd64 image under QEMU: R1 in 6/6 runs** (`gcd`, `aes`): every flow artifact is
  bit-identical to the server's after normalization, so the same image gives the same result
  on a native x86_64 CPU and under QEMU on arm64. Only the KLayout LVS extraction differs (not
  part of R1); for `aes` it was stable between repetitions on the server, so its variability
  also depends on the host.
- **LibreLane, amd64 under QEMU and the arm64 image: R2 in 12/12 runs.** Primary metrics and
  pass/fail identical, every final view identical (DEF, GDS, netlists, SPEF, SDF, Magic)
  except the final ODB. The ODBs of all Mac runs (QEMU and arm64, every repetition) are
  identical to each other and differ from the server's only in the **order of the cell
  libraries**: LibreLane resolves `CELL_LEFS` from a glob over the PDK directory, in the order
  the filesystem lists the files, which is `[sky130_fd_sc_hd.lef, sky130_ef_sc_hd.lef]` on the
  server (ext4) and the reverse on the Mac (APFS, which lists by name). So the arm64 image and
  the amd64 image under QEMU give the same result; what differs from the server is a host
  property (the filesystem's directory order) that LibreLane lets into its configuration.
  ORFS lists its LEFs explicitly and is not affected.
- Cost under QEMU: ORFS `aes` 2.9–3.3 h (server 0.7 h), LibreLane `aes` 3.2 h; arm64 native
  LibreLane `aes` 17–20 min.

Pruned on 2026-11-23 (`eda-repro prune`, server runs L0–L3), to free disk for the E2
revision campaigns: 325 runs, 114.5 GB. Intermediate ODBs and the merged GDS (ORFS) and per-step
layout views (LibreLane) are removed; final views, logs, reports and `run.json` (with the hashes
of every removed file, listed in `work/pruned.json`) are kept. `jpeg` on gf180 in L0-seeded
(the hierarchical-ODB difference) is left complete. The summaries `L0`–`L3` and the per-run
exports regenerate byte-identical.

## Development findings (Mac, not study data)

Runs of `gcd` on sky130 with the pinned ORFS image on the Apple M4 Mac (Docker Desktop 29.9.2,
8 CPUs, 24 GB), October 2026. They validate the framework; they are not E1 results.

- **Rosetta cannot run the official ORFS image.** Rosetta in the Docker Desktop VM exposes an
  x86 CPU with at most SSE4.2 (no AVX/AVX2); `openroad` dies at startup with `Illegal
  instruction`, while Yosys runs. AVX-512 is not required: the same image runs on the server's
  Zen 2 CPUs (AVX2, no AVX-512), so the binary dispatches AVX-512 at run time and the crash comes
  from missing AVX/AVX2. Rosetta is therefore not an L4 condition for ORFS; it is itself a
  portability result.
- **QEMU runs it, with one change.** With Rosetta disabled, OpenROAD starts under QEMU but LLVM
  OpenMP aborts in global placement while reading the CPU topology
  (`kmp_affinity.cpp: count[level] > 0`). `KMP_AFFINITY=disabled` fixes it; it changes thread
  pinning only, and is recorded in the run's `container_env`.
- **Two identical runs are bit-identical.** Two runs with 4 threads under QEMU: all 46 files in
  `results/` identical after normalization (netlist, every ODB, GDS), primary metrics identical.
  Normalization was needed for the Yosys banner, GDS timestamps and the SPEF `*DATE` line.
- **Cost.** About 12.5 minutes per `gcd` run under QEMU (751 s).
- Metrics of `gcd`/sky130hd at the pinned version: effective clock period 2.560 ns (target 1.1 ns,
  WNS −1.460 ns), standard-cell area 5412.7 µm², total power 9.85 mW, wirelength 11 728 µm, 0 DRC.
- `gcd`/gf180 with the study-ported configuration (one run, 4 threads, QEMU, 438 s): flow
  complete; effective clock period 2.988 ns (target 1.1 ns, WNS −1.888 ns, a timing pressure
  similar to sky130hd), 516 standard cells, standard-cell area 21 038 µm², total power 268 mW,
  wirelength 17 135 µm, 0 DRC; no LVS (no deck for gf180).

## Open questions

- LibreLane threads (resolved, LibreLane 3.0.16 source and image): the default of every thread
  setting is the machine's core count (`_OPENLANE_MAX_CORES`, else `os.cpu_count()`, which
  inside Docker is the host's count — 64 on the server — even with `--cpus`/`--cpuset-cpus`):
  the step thread pool (`-j/--jobs`), `STA_THREADS` (parallel STA corners), `DRT_THREADS`
  (TritonRoute), `KLAYOUT_XOR_THREADS`, `KLAYOUT_DRC_THREADS`, `KLAYOUT_DENSITY_THREADS`.
  The other OpenROAD steps never call `set_thread_count`, so they run with OpenROAD's default of
  1 thread (checked). The runner therefore sets `-j`, `_OPENLANE_MAX_CORES` and all these
  variables explicitly to the L2 thread count; only detailed routing, STA and KLayout follow it.
  This is a "controllability" result for the paper: with defaults, a LibreLane run depends on
  the machine's core count.
- Native LibreLane (L3): build from its Nix flake on the server, or limit L3 to ORFS? For the
  paper L3 is ORFS only (2026-10-28); the locally rebuilt image is not part of it either.
- Mac: macOS does not let Docker Desktop pin vCPUs to performance/efficiency cores — record as a
  known limitation for the Mac conditions.
