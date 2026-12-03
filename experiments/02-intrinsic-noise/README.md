# 02 — Equivalent inputs and the null tuner (E2)

**Status:** Done (646 runs, 2026-10-26/28; follow-ups E2-normal, E2-pool, P4 and the 41-run
pools until 2026-11-28; results below; campaign closed for the TCAD submission) · **Depends on:** 00-baseline, 01-determinism (L0)

## Goal

Do **semantically irrelevant perturbations** cause QoR variations comparable to the improvements
claimed in the literature? This campaign measures the **noise threshold** `T` and the
**sensitivity** of each case, as defined in the
[project README](../../README.md#what-real-and-noise-mean). `T` is used by E1 (strength R3) and to
judge published claims; the same runs give the **null tuner**.

## Perturbations

| Kind | Class | Levels | Implementation (`src/eda_repro/perturbations/`) |
|---|---|---|---|
| `seed` | A | 10 seeds (2–11) | ORFS: `GPL_RANDOM_SEED` (global placement), `GRT_SEED` (global routing), `OR_SEED` (detailed routing), all set to the same value. LibreLane: not available (see notes) |
| `rename` | A | 10 renamed variants | internal signals renamed in the RTL (ports, arrays, function locals, names used by macros unchanged) |
| `reorder` | A | 10 orderings | module definitions permuted within each file, and source files permuted |
| `seed_gpl`, `seed_grt`, `seed_or` | A (diagnostic) | 10 seeds (2–11) each, `aes` on sky130hd and nangate45 | one ORFS seed variable changed, the other two at 1: which step carries the seed noise |
| `clock` | B (small real change) | −1%, −0.5%, 0, +0.5%, +1% | `set clk_period` rewritten in a copy of the SDC (ORFS) / `CLOCK_PERIOD` (LibreLane) |
| `utilization` | B (small real change) | −1, 0, +1 percentage points | `CORE_UTILIZATION` (ORFS) / `FP_CORE_UTIL` (LibreLane) |

Notes:

- **All runs are seeded.** Setting `GRT_SEED` switches global routing to its randomized mode
  (`set_global_routing_random`), so seeded and unseeded runs are different conditions. Every run
  (reference, rename, reorder, class B) uses seed 1 for all three variables; the `seed` class uses
  seeds 2–11. The reference run of each case is shared with E1. The RTL macro placer has no
  user-settable seed (OpenROAD issue #11315).
- **LibreLane has no user seed.** Detailed routing is called with a hard-coded `-or_seed 42`
  (`scripts/openroad/drt.tcl`); global placement and global routing are run without a seed.
  Three scripts use Python's `random` without seeding it: `io_place.py` (`Odb.CustomIOPlacement`),
  `diodes.py` (`Odb.DiodesOnPorts`, `Odb.HeuristicDiodeInsertion`) and `random_place.py` (used
  by no step). All are off for our cases (checked in the `gcd` run of L0: no
  `FP_PIN_ORDER_CFG`, `DIODE_ON_PORTS = none`, `RUN_HEURISTIC_DIODE_INSERTION = False`; the
  steps log "skipping"); the runner sets none of these variables. Antenna repair is OpenROAD's
  `repair_antennas`. The `seed` class therefore does not exist for LibreLane cases, and the
  fixed-seed policy of ORFS does not apply to them.
- **Formal equivalence.** Every `rename`/`reorder` variant is proven equivalent to the original
  RTL before the flow runs (Yosys `equiv_make` + `equiv_simple` + `equiv_induct`, after
  restoring the original names in the variant; `async2sync` for asynchronous resets). A variant
  that is not proven is recorded and not run. Negative control: changing one `-` into `+` in
  `gcd` leaves 135 equivalence cells unproven.
- **Verilog only.** RTL perturbations support Verilog-2005 sources. `ibex` is SystemVerilog
  (slang frontend): for `ibex` only `seed` and class B are available.
- Variants are generated from a recorded seed, so they are reproducible; they are reused as the
  pairing key for paired comparisons.

Equivalence checks on the pinned image (Mac, QEMU): `gcd` and `aes` proven for 2 rename and 2
reorder variants each (`aes`: 187 renamed signals, about 1.5 minutes per proof with `equiv_struct`). `jpeg` (not in
the plan) needed `memory` and `async2sync`; its proof did not finish after more than 50 minutes
under QEMU, probably because of the multipliers in the DCT.

## Designs and technologies

All 20 ORFS cases (`gcd`, `aes`, `ibex`, `jpeg` on sky130hd, nangate45, asap7, gf180 and
ihp-sg13g2; `gcd` on gf180 with the study-ported configuration) and `gcd`, `aes` on sky130 with
LibreLane. ASAP7 and NanGate45 are included because the published claims compared here
(ORFS-agent, AuDoPEDA) use them; gf180 and ihp-sg13g2 show whether the noise depends on the node
and on the PDK. Notes per case:

- `aes` on nangate45 has a fixed floorplan: class B uses the clock only (4 runs).
- On asap7 (`gcd`, `aes`, `jpeg`) and ihp-sg13g2 (`gcd`, `aes`), ORFS synthesizes with OpenROAD's
  `syn` instead of Yosys: noise there includes a different synthesis engine.
- `jpeg`: RTL variants only if their equivalence proof finishes on the server (it did not in
  50 minutes under QEMU); otherwise seeds and class B only.
- **Additional case study:** `ariane133` on nangate45, seeds and class B only (10 + 1 + 6 = 17
  runs), if the trial run in 00-baseline fits the budget; AuDoPEDA reports its largest gains on
  this design.

Details per design and PDK: [`../designs.md`](../designs.md).

## Metrics

Primary metrics (effective clock period, standard-cell area, total power); secondary metrics
descriptively. All as relative differences.

Total power is vectorless (checked 2026-11-30 at the pinned commits): ORFS
(`flow/scripts/report_metrics.tcl`) and LibreLane (`scripts/openroad/sta/corner.tcl`) only call
`report_power`; no `set_power_activity`, VCD or SAIF anywhere in their scripts. OpenSTA's defaults
apply (`power/Power.cc`, OpenSTA e983e15 in OpenROAD c487fc7): primary inputs toggle with density
0.1 per period of the fastest clock and duty 0.5, clocks twice per period, and activities are
propagated through combinational logic and across registers (D→Q, capped at 2·d·(1−d)·f_clk).
Power is therefore comparable between runs of a case, not an absolute value.

Null tuner (`stats.null_tuner`): `E[min of N draws with replacement] / median − 1` over the pool
of one perturbation type of a case (negative = apparent improvement; the paper reports
`G(N) = 1 − E[min_N] / median`, the maximum over the types). For N = 1 it is `1 − mean / median`.

Pass/fail (R4 definition of [01-determinism](../01-determinism/README.md#result-strength-per-level)):
every E2 run is also checked against the reference run of its case — timing at the relaxed
clock `P_r = (1 + μ) · P_ref` (pass if the effective period `P ≤ P_r`; μ = 1%, also 5%;
one-sided), DRC = 0, LVS where available. Reported as the fraction of equivalent runs that
change pass/fail: a perturbation with no real effect that still flips the timing check shows
that a single run cannot decide timing closure within that margin. For class B, the clock
perturbation changes the target, not `P_ref`.

## Reference: claimed improvements

Claims from papers on ORFS and LibreLane are in [`claimed-improvements.csv`](claimed-improvements.csv)
(all 28 rows checked against the papers on 2026-11-30: AuDoPEDA arXiv v2 Tables 2 and 4,
ORFS-agent arXiv v3 Tables 3 and 5; `claimed_delta` is the printed value where it differs
slightly from the one recomputed from the values; ORFS-agent's improved values are the
Sonnet 3.5 entries, and its N is the selection set, 600 iterations × 25 parallel runs, 12 for
`jpeg`). Columns: `paper`, `flow`,
`flow_version` (the paper's ORFS/OpenROAD commit), `design`, `pdk`, `metric`, `claimed_delta`
(relative, negative = improvement), `baseline_value`, `improved_value`, `runs_reported`,
`baseline` (default with one run, or best of N), `n_iterations` (the N of the method, for the
null tuner), `clock` (the paper's clock vs the ORFS default), `source_location`, `matching_case`,
`verified`, `notes`. First entries: AuDoPEDA (routed wirelength on 12 designs/PDKs, effective
clock period on 4 NanGate45 designs at tightened clocks) and ORFS-agent (best of 600 iterations
vs one default run, wirelength and effective clock period on `aes`, `ibex`, `jpeg`, sky130hd and
asap7; deltas computed by us from its Tables II and III). For each claim the outputs are
`P_noise` and whether it is within the noise threshold of the matching case.

Most claims are on **routed wirelength**, a secondary metric that is also the study's **claims
metric** (decided 2026-10-25): `eda-repro campaign noise` computes its `T`, sensitivity and null
tuner (`noise.CLAIM_METRICS`), and claims on it are judged against that threshold. It never
decides R2/R3 or a paired verdict.

## Run count

Per case: 30 class A + 1 reference + 6 class B (the 0 level is the reference) = 37 runs, ≈ 38
with reruns; without RTL perturbations (`ibex`, `jpeg` unless its proof finishes): 10 seeds + 1 +
6 = 17.

- `gcd` (ORFS, 5 PDKs): 5 × 38 = 190.
- `aes` (ORFS, 5 PDKs): 4 × 38 + nangate45 36 (no utilization) = 188.
- `ibex` (ORFS, 5 PDKs): 5 × 17 = 85.
- `jpeg` (ORFS, 5 PDKs): 5 × 17 = 85; +100 if its RTL variants are proven.
- `gcd`, `aes` (LibreLane, sky130; no seed class): 2 × (20 + 1 + 6 = 27, ≈ 28) = 56.

Spec: [`E2.yaml`](E2.yaml), 646 trials (the reference runs come from E1 L0, rep 1): ORFS
`gcd`/`aes` 358, `ibex`/`jpeg` 160, `ariane133` 16, LibreLane 52, single seeds 60 (`aes` on
sky130hd and nangate45, 3 variables × 10). `jpeg` has no RTL variants: the rename proof did not
close (1422 unproven equivalence cells after 104 minutes on the server, induction depth 5).
The single-seed group was added on 2026-10-26 while the first 586 ran; it runs after them (the
campaign is restarted with the updated spec, and only the 60 new trials are pending), about 3 h
with 8 trials in parallel.

## Analysis

- **Two thresholds per case and metric** (decided 2026-10-26; no pooled threshold):
  `T_design` = max(`T_rename`, `T_reorder`), each the 95th percentile of `|Δ_null|` over its
  own type (with the reference), the **main** threshold (types are never pooled: reorder is
  exactly 0 in the data so far and would lower the threshold; in practice `T_design` =
  `T_rename`, reported in `T_design_type`); `T_seed` = the same over the seeds (`seed`), expected to be an
  upper bound since `GRT_SEED` switches global routing to its randomized mode, but not always
  above `T_design` in the data (`gf180mcu`/`nangate45` `aes`). Without RTL variants (`ibex`,
  `jpeg`, `ariane133`) only `T_seed` exists; without seeds (LibreLane) only `T_design`. `T`
  without a label is `T_design` where it exists, otherwise `T_seed`. R3 uses `T` and is also
  reported with `T_seed`. The pooled `T_all` stays in the CSV as a diagnostic only, never in R3
  or in the claims. Each type's own threshold (`T_rename`, `T_reorder`, `T_seed_gpl`, ...) is
  reported too: whether the types give similar spreads is itself a result.
- **`T_design` near zero** (decided 2026-10-26: a result, not a defect; the method does not
  change). When the RTL variants change almost nothing, e.g. because synthesis produces the same
  netlist (`gcd` on ihp-sg13g2 with `syn`: `T_design` ≤ 0.13% on every metric, `T_seed` 5–9%),
  `T_design` is only a lower bound of the noise and a claim between the two lands in the
  middle claim group. R3 still uses `T_design` where it exists. Whether synthesis is robust to
  RTL variants is compared between `syn` (asap7, ihp-sg13g2) and Yosys (the other PDKs).
- **Reorder check.** When an RTL type gives exactly the reference result, the analysis checks
  (a) that the variant's RTL really differs (file hashes and source-file order vs
  `inputs/original`: `reorder_inputs_changed`) and (b) whether every flow artifact is identical
  to the reference (`reorder_identical_to_reference`); the earliest artifact tells where the
  difference vanishes (`1_1_yosys_canonicalize.rtlil` with Yosys; the synthesized netlist with
  `syn`, which writes no RTLIL). First result (ihp-sg13g2, `syn`): `gcd`'s reorder variants
  change the file (module order), `aes`'s change only the source-file order (one module per
  file); all 43 flow artifacts are identical to the reference in both, so the order is
  neutralized by synthesis. With Yosys (sky130hd, 2026-10-26): the 10 reorder variants of `gcd`
  and of `aes` are bit-identical to each other on all 49 artifacts, and `T_reorder` = 0 on
  every metric; against the reference they differ only in **source locations** (the variants
  are read from `/inputs/rtl/`, the reference from the ORFS design directory, and for `gcd` the
  module moves inside the file): the canonicalized RTLIL (`1_1_yosys_canonicalize.rtlil`) is
  identical once file paths and line/column positions are removed, and the final DEF, Verilog,
  normalized GDS and SPEF are identical to the reference. The module and file order therefore
  vanishes in Yosys's frontend; only `src` attributes and the ODBs, which embed them, change.
  Decision (2026-10-26): no reorder variants for `jpeg`.
- **Input path as a hidden factor.** Every RTL variant is read from a different path than the
  reference, and Yosys records paths in `src` attributes and process names. The reorder
  variants are path-only controls: the path changes intermediate files (RTLIL, Yosys netlist,
  ODBs, `mem.json`) but not the layout or any metric. Bit-level comparisons between a variant
  and the reference (R1-style) are therefore not meaningful for RTL variants; metric deltas
  are.
- Class B ("small real changes"): linear trend per metric and parameter over the levels →
  slope `S` and residual scatter. For the clock, `S` is the relative metric change per relative
  change of the period; for utilization, per absolute percentage point. The
  noise is expressed as an equivalent parameter change `p_eq = T / |S|`, for both thresholds
  (`p_eq_clock_design`, `p_eq_clock_seed`, ...), and each claimed improvement as an equivalent
  clock change (`stats.equivalent_change`).
- **Null tuner**, one per type (`null_tuner_rename_N`, `null_tuner_reorder_N`,
  `null_tuner_seed_N`): expected apparent improvement of the best of N runs of one type,
  relative to the **median** of the same type; for the claims, the design null tuner is the
  noisiest RTL type's (`null_tuner_design_N`)
  (`stats.null_tuner`; N = 10 and 100 in the CSV), compared with the gains reported by tuning
  papers on the same designs and PDKs at a similar N.
- **Minimum detectable effect**: number of paired runs needed to support a given improvement.
- Claims, in three groups per claim (decided 2026-10-28, since `T_seed` is not always the
  larger): `|Δ| ≤ T_low`; `T_low < |Δ| ≤ T_high`; `|Δ| > T_high`, with `T_low` = min(`T_design`,
  `T_seed`) and `T_high` = max; with one threshold only the middle group is empty. Plus
  `P_noise` and the null tuner at the claim's `n_iterations`, for both groups, and the number
  of claims per group, overall and per metric: `eda-repro campaign claims E2.yaml`
  (`claims.py`).
- R4 flips are counted per group (`R4_flips_design_1%`, `R4_flips_seed_1%`, ...).

## Results (server, 2026-10-26/28)

646 runs, all with metrics (586 with framework `8575ecc`; the 24 `gcd`/gf180 trials that failed
on `/study-designs` and the 60 single-seed trials with `0248cc0`). Outputs in
`runs/02-intrinsic-noise/`: `E2-noise.csv` (thresholds, sensitivity, null tuner, R4 flips per
case and metric), `E2-claims.csv`, `E2-summary.csv`, `E2-runs.csv` (one row per run, signed
deltas), `E2-null-tuner-curve.csv` (G(N) per case, metric and kind).

Pruned on 2026-10-29 (`eda-repro prune`, `61f2ef1`): intermediate ODBs and the merged GDS
(ORFS) and per-step layout views (LibreLane) removed, 245 GB; final views, logs, reports and
`run.json` (with the hashes of every removed file, listed in `work/pruned.json`) kept. The
exports above regenerate byte-identical.

- **Reorder never changes a metric** (`T_reorder` = 0 in every case, both flows); its variants
  are bit-identical to the reference with `syn` (ihp-sg13g2, asap7) and differ only through the
  input path with Yosys. `T_design` = `T_rename` everywhere.
- **`T_design` = 0 for `gcd`** on every Yosys PDK (sky130hd, gf180, nangate45) and in
  LibreLane; ≤ 0.4% with `syn`. On `aes` `T_design` is 0.1–9% (largest: LibreLane, clock 8.7%).
- **`T_seed` is not always above `T_design`**: lower on gf180 `aes` (area, power, wirelength)
  and on nangate45 `aes` (all metrics); hence `T_low`/`T_high` for the claims (2026-10-28).
- **Single seeds** (`aes` on sky130hd, nangate45): `OR_SEED` changes no metric; global
  placement carries the area, power and wirelength noise; timing comes from both, on sky130hd
  mainly from `GRT_SEED` (10.5% alone vs 7.0% with all three seeds).
- **Null tuner**, best of 10 equivalent runs: up to 5% on clock and power (LibreLane `aes`),
  typically 0.5–2.5%; G(N) is a bootstrap over 11 values and saturates near N = 50.
- **R4 at μ = 1%**: pass/fail flips where the reference is close to the clock (ihp-sg13g2
  `aes` 8/10 seeds and 9/20 RTL variants; ihp-sg13g2 `jpeg` 8/10; sky130hd `ibex` 7/10); no
  flip in 8 of the 21 ORFS cases. At 5%: only ihp-sg13g2 `aes` (1/10) and `jpeg` (3/10) seeds.
- **Claims** (table then still unverified; verified 2026-11-30): 22 of 28 have a matching case; 4 within
  `T_low` (AuDoPEDA wirelength on `ibex` ×3 and nangate45 `jpeg`), none between, 18 above
  `T_high` (all 12 of ORFS-agent, 6 of AuDoPEDA).
- **Runs needed** (`campaign runs-needed`, `E2-runs-needed.csv`, `510eb0c`; power 0.8, α/3,
  2000 simulated comparisons, A and B drawn independently from the group's noise pool, so
  conservative): a *real* verdict needs |median| > `T_high` (as for the paired verdicts,
  2026-10-30), so it depends on the effect against `T_high`, not on N. Of 528 cells (132 rows ×
  4 effects), 72 are `not_testable` (18 RTL-variant pools of 11 identical values, all `gcd`);
  of the rest, 10 pairs suffice in 135, 11–100 in 14, and 307 are at or below `T_high`, never
  real. *Detectable below noise* is mostly 10 pairs or more than 100 (243 vs 175 testable
  cells, 38 in between): sign consistency ≥ 0.8 is a per-pair property, so more pairs rarely
  help. With the seed noise (21 ORFS cases), a true clock gain of 0.5/1/2/5% is real in
  0/1/8/17 cases and detectable within 100 pairs in 1/9/15/21; area real in 2/8/10/16, power in
  1/3/8/15. The previous run with the group's own threshold is kept as
  `E2-runs-needed-Tkind.csv`.
- **Stages** (`campaign stages`, `E2-stages.csv`, ORFS): each perturbation first changes the
  expected stage and every later one (rename and clock: synthesis; utilization: floorplan;
  `GPL_SEED`: placement; `GRT_SEED`: global routing); `OR_SEED` changes no file; reorder never
  changes a final view; rename leaves the final views of `gcd` on sky130hd and gf180 unchanged.
- `1_synth.odb` differs from the reference in 10 of 210 ORFS seed runs (`jpeg`/gf180 8,
  `ibex`/gf180 1, `gcd`/sky130hd 1): the `OPENROAD_HIERARCHICAL` ODB nondeterminism of E1 L0,
  not a seed effect (see 01-determinism, L0).

### Paired comparison (server, 2026-10-29/30)

`paired.yaml`: three ORFS changes (B) against the default (A = E2) on the same seeds and rename
variants, 4 cases; `campaign paired --baseline E2`, `E2-paired.csv` (`ed09a3f`). 280 runs,
268 with metrics. Verdicts use `T_high` = max(`T_seed`, `T_design`) of the case (decided
2026-10-30, as for the claims and R3); `verdict_kind` keeps the verdict with the pairing kind's
own threshold. A kind whose A runs all give the same value of a metric is `not_testable` (its
pairs repeat one comparison): the renames of sky130hd `gcd`, where `T_design` = 0. A significant
test with sign consistency below 80% is *indistinguishable* (decided 2026-10-30, README table).

- **Failures**: `GPL_TIMING_DRIVEN=0` on sky130hd `aes` failed 12 of 35 runs (24 seeds, 10
  renames, `none`): 6 global-routing congestion (GRT-0232), 3 PDN connectivity (PSM-0069),
  2 segfaults in `5_1_grt`, 1 detailed-routing internal error (DRT-9419). Seeds 12..25 were
  added to reach 13 seed pairs; renames keep 9 pairs and are not tested.
- **`GPL_ROUTABILITY_DRIVEN=0` is a no-op** except on sky130hd `aes` (all deltas exactly 0:
  routability mode never triggers); there it lowers area, power and wirelength (5–8%; real
  under seed pairs, area detectable below noise under rename pairs) and is indistinguishable on
  the clock, while detailed routing takes 1–6 h instead of about 1 h.
- **Real effects**: `GPL_TIMING_DRIVEN=0` on asap7 `aes` (+8–12% on every metric, both
  pairings) and the nangate45 `aes` clock (+3%); its +7% wirelength on sky130hd `aes` is real,
  the primary metrics there are detectable below noise. `TNS_END_PERCENT=5` is real only on
  asap7 `aes` area (−1 to −2%, both pairings) and power (−1.8%, rename pairs).
- **Without `T_high` and `not_testable`**, sky130hd `gcd` would be real under rename pairing
  for every B (the variants reproduce the single-run delta exactly, e.g. −13% area), while
  seed pairing finds only detectable-below-noise or indistinguishable effects (`T_seed` 5–27%).
- **Single runs mislead**: e.g. `GPL_TIMING_DRIVEN=0` on sky130hd `gcd` shows −19% power in the
  single run, median −3% over seed pairs (below `T_seed` 15%).

### Uncertainty of the thresholds (analysis only, 2026-11-22)

`T` comes from 11 runs, and its 110 pairs are not independent, so the intervals resample the
runs (`uncertainty.py`, `e9960fc`; 95%, 10,000 resamples). The method is a Bayesian bootstrap:
each run gets a Dirichlet weight and each pair i ≠ j the weight w_i·w_j. With an ordinary
bootstrap, a run drawn twice adds pairs with Δ = 0, which bias `T` down.

- `T_design`, `T_low` and `T_high` are recomputed in every resample from the types' values.
- Two cross-checks per type: exact subsampling (all 165 subsets of 8 of the 11 runs) and the
  Gaussian interval (×0.70–×1.75 for n = 11).
- Paired medians get a distribution-free interval from order statistics (10 pairs: x(2)..x(9);
  13 pairs: x(3)..x(11)).
- Commands: `campaign noise-ci` writes `E2-noise-ci.csv`. `campaign claims`, `paired` and
  `runs-needed` accept `--noise-ci` and add the groups or verdicts with every threshold at the
  low and at the high end of its interval. Outputs: `E2-claims-ci.csv`, `E2-paired-ci.csv` (the
  new columns of `E2-paired.csv`) and `E2-runs-needed-{lo,hi}.csv` (pairs columns only; detect
  does not depend on `T`).

Results:

- **Width of the intervals.** Lower bound about 0.66 × `T` (median over cases; 0.36–0.86).
  Upper bound about 1.18 × `T` (1.05–1.66). The interval is asymmetric because a bootstrap
  cannot go beyond the largest difference observed. Subsampling gives the same picture
  (0.66 / 1.07–1.10). The Gaussian upper bound, 1.75 × `T`, is the pessimistic one.
- **Claims** (22 with a case; groups within / between / above):
  - at the point estimates: 4 / 0 / 18;
  - all thresholds at the low ends: 3 / 0 / 19;
  - all thresholds at the high ends: 5 / 1 / 16.

  Three claims change group, all AuDoPEDA wirelength:
  - `jpeg`/nangate45 (−1.96%): above at the low ends;
  - `jpeg`/asap7 (−1.46%): within at the high ends;
  - `aes`/sky130hd (−3.92%): between at the high ends.

  ORFS-agent stays above in every case.
- **Runs needed.** Cells with 10 / 11–100 / below `T_high` / not testable:

  | `T_high` | 10 | 11–100 | below `T_high` | not testable |
  |---|---|---|---|---|
  | low end | 184 | 21 | 251 | 72 |
  | point | 135 | 14 | 307 | 72 |
  | high end | 114 | 14 | 328 | 72 |

  With seed noise (21 ORFS cases), a true effect of 0.5 / 1 / 2 / 5% is real in this many
  cases:

  | Metric | low end | point | high end |
  |---|---|---|---|
  | clock | 1/3/13/20 | 0/1/8/17 | 0/0/6/14 |
  | area | 6/11/13/20 | 2/8/10/16 | 2/5/10/15 |
  | power | 1/6/11/19 | 1/3/8/15 | 1/2/7/13 |

  So "1% on the clock is real in 1 of 21 cases" is 0–3 of 21.
- **Paired verdicts.** 9 of 92 rows change, always between *real* and *detectable below noise*.
  Primary metrics (69 rows), real / detectable / indistinguishable / not testable:
  - at the point estimates: 16 / 12 / 32 / 9;
  - at the low ends: 20 / 8 / 32 / 9;
  - at the high ends: 13 / 15 / 32 / 9.

  Effects that stay real at both ends:
  - `GPL_TIMING_DRIVEN=0` on asap7 `aes` (all metrics, both pairings), on the nangate45 `aes`
    clock, and on the sky130hd `aes` wirelength;
  - `GPL_ROUTABILITY_DRIVEN=0` on sky130hd `aes` power and wirelength;
  - `TNS_END_PERCENT=5` on asap7 `aes` (rename pairs, area and power).

  Effects that become detectable at the high ends: `GPL_ROUTABILITY_DRIVEN=0` area (seed) and
  power (rename) on sky130hd `aes`, and `TNS_END_PERCENT=5` area (seed) on asap7 `aes`.
- **G(10)** of the seeds is still an apparent gain in every resample. Example: sky130hd `aes`
  clock −1.6% [−4.4, −0.5]; ihp-sg13g2 `jpeg` −4.2% [−6.1, −1.9].

### Global routing in its normal mode and larger pools (server, 2026-11-22/23)

Every other ORFS run of the study sets `GRT_SEED`, which switches global routing to its
randomized mode. A default ORFS run, like the baselines of the published claims, does not set
it. On their own, the seeds of global routing give 10.5% on the clock of sky130hd `aes`. The
seeded reference also differs from the default run, e.g. −21% wirelength on nangate45 `gcd`
(L0-unseeded vs L0-seeded; the two runs diverge from `5_1_grt.odb` on in all 7 cases).

- **`E2-normal.yaml`** (P2, option b): 324 runs, about 160 run-hours, all 21 ORFS cases.
  - `seeding: orfs-default` leaves every seed at ORFS's default, except those the
    perturbation changes. `seed:N` sets `GPL_RANDOM_SEED` = `OR_SEED` = N and never
    `GRT_SEED`; RTL variants set no seed.
  - Each case: reference + 10 seeds; `gcd` and `aes` also get 10 renames. Reorder is left out,
    since it never changes a metric.
  - References: `01-determinism/L0-unseeded` for the 7 cases that have it (same command);
    otherwise the condition's own `none` run.
  - `ariane133` keeps its configuration's `GPL_RANDOM_SEED = 3` in the reference, so its seeds
    are 2 and 4–12. Fixed E2 overrides this value with 1.
  - Analysis: `campaign noise E2-normal.yaml`, as a second set of `T_seed` and `T_design`.
    Class B and the paired campaign stay in fixed seeding (A and B there share the mode).
- **`E2-pool.yaml`** (P3): seeds 2–41 for `aes` on sky130hd, asap7 and nangate45 in fixed
  seeding (condition E2), i.e. 41-run pools. 76 new runs, about 23 run-hours. Seeds 2–11 come
  from `E2.yaml`, and 12–25 of sky130hd from `paired.yaml`.
  - Goal: check the intervals of 11-run pools against T from 41 runs, and observe G(N)
    directly up to N = 41.

Results of `E2-normal` (324 of 324 runs with metrics; no `set_global_routing_random` in any
`5_1_grt.log`; outputs `E2-normal-{noise,noise-ci,claims}.csv`, `E2-normal-runs-needed{,-lo,-hi}.csv`):

- **Seed thresholds barely move.** `T_seed` normal / fixed: median ratio 1.00 (0.56–4.54) over
  63 case × metric rows, larger in 30. The seeds of placement and repair alone make about the
  same noise as all seeds together.
- **RTL thresholds shrink.** `T_design` normal / fixed: median 0.70 over the 19 nonzero rows;
  e.g. ihp-sg13g2 `aes` clock 2.4% → 0.3%. In fixed seeding part of the rename noise came
  through randomized global routing.
- **One tail event.** sky130hd `aes` seed 11: clock 4.92 ns against 3.63–3.94 for the other
  20 runs (+33%), so `T_seed` of that clock is 31.9% (fixed: 7.0%).
- **Claims** (point / low ends / high ends): 4/1/17, 3/0/19, 5/2/15. The only change from fixed
  seeding is ORFS-agent's sky130hd `aes` clock (−16.1%), now between because of the tail event.
- **Runs needed**, seed noise, 0.5 / 1 / 2 / 5% real in this many of 21 cases: clock 0/2/5/16,
  area 2/9/9/17, power 1/4/9/15 (fixed: 0/1/8/17, 2/8/10/16, 1/3/8/15). Same conclusions.

Results of `E2-pool` (75 of 76 runs with metrics), from `campaign pool-check E2-pool.yaml
--noise-ci E2-noise-ci.csv --csv E2-pool-check.csv` (1000 random 11-run pools per case,
10,000 resamples):

- **A seed can break the flow.** sky130hd `aes` seed 32 stops in global routing (GRT-0232,
  congestion), so its pool has 40 runs. The same pool has a clock outlier of +20.6%.
- **11-run pools underestimate `T`.** `T` from 41 runs / E2's `T_seed`: median 1.50 (1.02–2.61),
  larger in 9 of 9 rows. Random 11-run pools give a median of 0.68–0.97 × `T_41`, and E2's own
  pools were low draws on asap7 and nangate45.
- **The P1 intervals are too narrow.** The 95% bootstrap interval of a random 11-run pool covers
  `T_41` in 26–77% of pools (nominal 95%). E2's intervals cover it in 3 of 9 rows, the
  subsampling range in 2 of 9, the Gaussian interval in 6 of 9. The bootstrap cannot reach
  the rare large differences that a larger pool contains.
- **G(10) holds up.** G(10) from 41 runs lies inside E2's interval in 7 of 9 rows (outside:
  asap7 area and power, −0.9% and −1.0% against −0.3% and −0.6%). The direct best-of-10 without
  replacement (`best_10`) is 0.01–0.13 points more negative than the formula, which draws
  with replacement. Best of 40: clock −2.0 / −1.3 / −1.2%,
  area −5.0 / −1.2 / −0.4%, power −5.3 / −1.3 / −0.4% (sky130hd / asap7 / nangate45).

Results of `E2-pool41-{normal,fixed}` (claims near `T_high`, done 2026-11-28): 41-run seed pools
for sky130hd and asap7 `aes` and asap7 `jpeg` in both seeding modes (normal: 90 new runs, fixed:
30 new runs for `jpeg`; all with metrics, so the only failure stays fixed sky130hd `aes` seed 32).
`T_high` = `T_seed` in every row below. `T_high` in % with 95% interval, group from the point
value; 11 runs from `E2-normal-claims.csv` / `E2-claims-ci.csv`:

| Claim | Δ | normal 11 | normal 41 | fixed 11 | fixed 41 |
|---|---|---|---|---|---|
| AuDoPEDA WL asap7 `jpeg` | −1.46% | 1.29 above | 1.55 [1.24–1.84] **within** | 1.35 above | 1.63 [1.28–1.88] **within** |
| AuDoPEDA WL asap7 `aes` | −2.99% | 1.55 above | 2.28 [1.79–2.94] above | 1.41 above | 2.28 [1.79–2.81] above |
| AuDoPEDA WL sky130hd `aes` | −3.92% | 3.55 above | 3.71 [3.12–4.26] above | 3.44 above | 3.78 [3.20–4.28] above |
| ORFS-agent clock sky130hd `aes` | −16.1% | 31.9 between | 22.8 [5.61–31.9] between | 7.02 above | 9.33 [5.78–20.4] above |

- **One claim changes group.** AuDoPEDA's asap7 `jpeg` wirelength moves from above to within
  in both modes: the interval contains |Δ| in both, so it is borderline rather than noise.
- **The others keep their group.** AuDoPEDA's sky130hd `aes` wirelength stays above but only
  just (between at the upper end). ORFS-agent's other claims on these cases stay above by
  1.7× or more (asap7 `aes` clock −6.09% against 3.6 / 3.0%).
- **Reference for the paper** (decided 2026-11-28): the published claims are judged against the
  normal seeding mode (the papers' baselines are default ORFS runs), 11 runs per case, for all
  28 claims: E2-normal for 22, E2-claims / E2-claims-wl for the 6 of P4. Fixed seeding stays as
  a check on the 22. Table and figure: `scripts/claims_figure.py`. Groups above / between /
  within: 20 / 1 / 7 with 11 runs, 19 / 1 / 8 with the 41-run pools (asap7 `jpeg` WL).
- **T grows from 11 to 41 runs**: ×1.05–1.62 for wirelength; the sky130hd `aes` clock goes from
  31.9 to 22.8 (normal, tail event diluted) and from 7.0 to 9.3 (fixed, upper end 20.4).

### Designs of the unmatched claims (P4, decided 2026-11-24, done 2026-11-25)

Six AuDoPEDA claims (nangate45) are on designs E2 does not run: `bp_fe_top`, `ariane136`,
`swerv_wrapper`. `E2-claims.yaml` runs them at the tightened clock targets of the paper's
clock claims (Table 4: 1.53 / 3.0 / 1.7 ns), set with the new group key `clock_period`, with
ORFS's own seeds and global routing in its normal mode. Per case: reference + 10 seeds + 4
clock levels, 45 runs. No RTL variants. A pilot (the three `none` runs) measures run time and
memory first.

- `ariane136` writes its period as a literal (`-period 6 -waveform {0 3}`); the SDC rewrite
  handles that form as well.
- The wirelength claims (Table 2) use the paper's default clock: `E2-claims-wl.yaml` runs the
  same three designs with their own SDC (same perturbations, 45 runs, decided 2026-11-24).
  Clock claims are judged on `E2-claims`, wirelength claims on `E2-claims-wl`.
- `bp_fe_top` (the ORFS design directory; the paper writes `bp_fe`) names its outputs after
  `DESIGN_NICKNAME = bp_fe`; the runner now finds them there. The claims table uses `bp_fe_top`.
- Pilot (one `none` run each, 4 threads): bp_fe_top 22 min, 2.3 GB peak, 0.9 GB on disk;
  swerv_wrapper 66 min, 4.8 GB, 2.5 GB; ariane136 2 h 36 min, 7.1 GB, 4.3 GB. Timing is not
  met at the tightened targets (effective period 1.669 / 2.329 / 3.453 ns), DRC clean.
  `prune` removes about 62% of the disk use of a run.
- Results (11 runs per case, seeds only, so T_low = T_high = T_seed; intervals not computed
  yet). E2-claims 42/42 runs, E2-claims-wl 44/45: bp_fe_top at clock −0.5% (1.612 ns) fails
  in PDN (PDN-0179, unable to repair all channels), a real flow failure under a class-B change.

  | Claim (AuDoPEDA) | Δ | T_seed | Group |
  |---|---|---|---|
  | clock ariane136 (3.0 ns) | −10.0% | 2.83% | above_high |
  | clock bp_fe_top (1.53 ns) | −3.4% | 5.66% | within_low |
  | clock swerv_wrapper (1.7 ns) | −1.4% | 3.26% | within_low |
  | wirelength ariane136 | −5.96% | 1.01% | above_high |
  | wirelength bp_fe_top | +1.94% | 0.95% | above_high |
  | wirelength swerv_wrapper | −1.65% | 7.85% | within_low |

  At the default clock swerv_wrapper's wirelength varies by 7.85% across seeds.

### Review checks (analysis only, 2026-11-30)

- **Intervals of `T` (C1)**, main mode (`E2-noise-ci.csv`, 22 cases per metric): the 95%
  bootstrap interval of `T_high` spans 0.68–1.17 × `T` (medians); relative width (hi − lo) / T
  0.50 for clock and wirelength, 0.55 for area and power. Per case: `scripts/claims_figure.py`
  inputs, table `runs/02-intrinsic-noise/paper/noise-T-ci.csv`. These intervals are too narrow
  (P3: 26–77% coverage of `T_41`).
- **Claims at the ends of the interval**, normal mode, 11 runs, 28 claims (above / between /
  within): point 20 / 1 / 7, lower end of `T` 23 / 0 / 5, upper end 18 / 2 / 8. Five claims change
  group inside the interval (AuDoPEDA WL sky130hd `aes`, nangate45 `jpeg`, asap7 `jpeg`, clock
  `bp_fe_top`; ORFS-agent clock sky130hd `aes`). The figure has a variant with the interval of
  `T_high` as an error bar (`claims_noise_ci.tex`).
- **D1** (approved 2026-11-30): ariane133 at AuDoPEDA's 3.4 ns target, reference + 10 seeds in
  normal mode, as a group of `E2-claims.yaml`.

## Open questions

- Literature to include in the claimed-improvements table beyond AuDoPEDA and ORFS-agent.
