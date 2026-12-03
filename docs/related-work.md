# Related work: noise and reproducibility of EDA results

Literature that documents the problem this study addresses — QoR differences caused by things
that should not matter — or that can be cited as evidence of it. Collected October 2026.

**Verification level** of each entry, since several full texts were not accessible:

- **[full]** — primary source read (paper or source code).
- **[page]** — paper's HTML/abstract page read, numbers taken from it; check against the PDF before
  citing numbers.
- **[abstract]** — only abstract or indexing metadata seen; content must be confirmed before
  citing anything beyond the title.

## 1. Direct evidence of noise in EDA tools

| Work | What it shows | Relevance | Level |
|---|---|---|---|
| A. B. Kahng, S. Mantik, *Measurement of Inherent Noise in EDA Tools*, ISQED 2002 | Identifies sources of "inherent noise" in EDA tools, analyzes their effect on design quality, proposes criteria for tool behavior under noise. | The founding reference for the term and the problem. | [abstract] |
| K. Jeong, A. B. Kahng, *Methodology from Chaos in IC Implementation*, ISQED 2010 | Characterizes the "chaotic" behavior of IC implementation tools experimentally and proposes multi-run / multi-start sampling to exploit it. | Shows noise is large enough to be *exploited* by running several times; implies single-run comparisons are unreliable. | [abstract] |
| T.-B. Chan, A. B. Kahng, M. Woo, *Revisiting Inherent Noise Floors for Interconnect Prediction*, SLIP 2020 | Reordering/renaming instances, nets and masters, and shifting macro blockages, in recent **commercial** P&R tools: routed wirelength noise **up to 7%** from netlist reordering and **up to 11.5%** from shifted blockages. | Closest to our class-A perturbations, at the P&R level. Commercial tools, so not repeatable by others. | [abstract] |
| R. Rubin, A. DeHon, *Timing-Driven Pathfinder Pathology and Remediation: Quantifying and Reducing Delay Noise in VPR-Pathfinder*, FPGA 2011 | Perturbations of the routing-resource graph orders of magnitude smaller than nominal delays make the **critical path vary by 17–110%** in VPR; solutions > 33% slower than necessary are common. A delay-targeted router reduces noise to 13% worst case, < 1% for most designs. | Strong quantitative evidence, open-source tool, with released scripts. FPGA routing, not ASIC. | [page] |
| A. Puggelli, T. Welp, A. Kuehlmann, A. Sangiovanni-Vincentelli, *Are Logic Synthesis Tools Robust?*, DAC 2011 | Random equivalence-preserving transformations of Verilog (checked formally) give inconsistent synthesis results. | Same method as our RTL renaming/reordering (generate variants, check equivalence, synthesize). | [abstract] |
| P. Fišer, J. Schmidt, J. Balcárek, *Sources of Bias in EDA Tools and Its Influence*, DDECS 2014 | Most studied tools are "seriously sensitive" to seemingly unimportant input details, more than previously reported; mechanism: deterministic heuristics break ties by taking the first candidate, and early choices propagate. Questions the notion of a benchmark. | Explains *why* deterministic tools are chaotic; supports class A by construction. | [page] |
| J. Schmidt, P. Fišer, J. Balcárek, *On Robustness of EDA Tools*, DSD 2014 | Reports serious lack of robustness; cites a case where changing only the source-file header (variable order) changes result quality. | As above. | [page] |
| P. Fišer, J. Schmidt, IWSBP 2012 (variable permutation in iterative resynthesis) | Many synthesis processes depend on input variable order; random permutations are used to escape local optima. | Variable order as a perturbation; noise as a resource. | [page] |
| P. Fišer, J. Schmidt, *Structural bias in synthesis of sparsely-specified functions*, it – Information Technology 66(4-5), 2024 | Input structure from two-level minimization biases later multi-level synthesis, sometimes by several times in size. | Recent confirmation that input structure, not just function, drives results. | [abstract] |
| A. B. Kahng, S. Mantik, *On Mismatches Between Incremental Optimizers and Instance Perturbations in Physical Design Tools*, ICCAD 2000 | Quality loss when the strength of incremental optimizers does not match the size of instance changes, across partitioning, placement, routing. | Tangential: small instance changes vs tool response. | [abstract] |

## 2. Benchmarking methodology in CAD

| Work | What it shows | Relevance | Level |
|---|---|---|---|
| J. E. Harlow, F. Brglez, *Design of experiments and evaluation of BDD ordering heuristics*, STTT 2001 | Reported improvements on benchmark circuits may be due to chance; proposes design of experiments over **equivalence classes** of related circuits instead of a few unrelated benchmarks. | Earliest explicit statement of our question ("real or chance?") and of the equivalence-class method. | [page] |
| D. Ghosh, N. Kapur, J. Harlow, F. Brglez, *Synthesis of wiring signature-invariant equivalence class circuit mutants and applications to benchmarking*, DATE 1998 | Generates large classes of circuit mutants with the same wiring signature for unbiased benchmarking. | Precursor of netlist-level perturbations. | [page] |
| A. B. Kahng, S. Reda, *Evaluation of placer suboptimality via zero-change netlist transformations*, ISPD 2005; TCAD 2006 | Netlist transformations that keep the optimal solution's cost unchanged, used to bound placer suboptimality. | Related technique (transformations with known effect); measures suboptimality, not noise. | [abstract] |
| J. Schmidt, P. Fišer, *A Prudent Approach to Benchmark Collection* (and related CTU papers) | Benchmarks whose original structure was lost are not valid for evaluating synthesis. | Benchmark choice as a source of bias. | [page] |

## 3. Contested claims in ML for EDA (case study)

| Work | What it shows | Relevance | Level |
|---|---|---|---|
| C.-K. Cheng, A. B. Kahng, S. Kundu, Y. Wang, Z. Wang, *Assessment of Reinforcement Learning for Macro Placement*, ISPD 2023 (updated arXiv 2302.11014) | Open re-implementation and evaluation of Google's RL macro placement; differences between the code and the Nature paper; stronger baselines; ablation and **stability** studies. | Shows how a headline claim changes under independent, careful evaluation. | [page] |
| I. L. Markov, *Reevaluating Google's Reinforcement Learning for IC Macro Placement*, CACM (arXiv 2306.09633, "The False Dawn") | Meta-analysis: RL trails simulated annealing, commercial tools and human designers; criticizes conduct, analysis and reporting of the 2021 Nature paper. | Motivation: weak evaluation practice in EDA can sustain contested claims. Not specifically about noise. | [page] |

## 4. Evidence from open flows (OpenROAD / ORFS)

| Source | What it shows | Relevance | Level |
|---|---|---|---|
| ORFS CI rules, `flow/util/genRuleFile.py` at release 26Q1 (`528ad3d8`) | The CI accepted new runs within **+15%** standard-cell area / instance count, setup WNS within **5% of the clock period**, TNS within 20%, before flagging a regression. In the pinned 26Q4 these rules moved to an external dashboard ("Rule tolerances live in the dashboard, not in this repository"). | The ORFS project itself treats QoR as noisy and uses tolerance bands much larger than typical claimed improvements. Tolerances are no longer public. | [full] |
| H. Jung, A. B. Kahng, S. Kim, R. Varadarajan, *METRICS2.1 and Flow Tuning in the IEEE CEDA Robust Design Flow and OpenROAD*, ICCAD 2021 | AutoTuner: derivative-free search over ORFS parameters, dealing with non-differentiability and many local minima. | Flow tuning compares many runs of tuned configurations against one default run. | [abstract] |
| R. Ghose, A. B. Kahng, S. Kundu, Z. Wang, *ORFS-agent: Tool-Using Agents for Chip Design Optimization*, arXiv 2506.08332 | LLM agent tuning ORFS parameters: **> 13%** average improvement in routed wirelength / effective clock period (aes, ibex, jpeg; SKY130HD, ASAP7). Main tables are single runs; one case (ASAP7 ibex) repeated 10 or 20 times (text and caption disagree), reported as order statistics, no variance; no seeds or tool nondeterminism discussed. | Candidate claims to test. Best of 600 iterations vs one default run. | [page] |
| R. Ghose, ..., A. B. Kahng, ..., *Automated QoR improvement in OpenROAD with coding agents* (AuDoPEDA), arXiv 2601.06268 | Coding agent modifying OpenROAD: routed wirelength changes from **−0.09% to −5.96%** (and +0.52%, +1.94% on some designs), effective clock period up to **−10%**; aes/ibex/jpeg on ASAP7, SKY130HD, NanGate45 plus larger NanGate45 designs. **Single run per design**, no variance, seeds or noise discussion ("builds are containerized for reproducibility" refers to artifacts, not QoR repeatability). | Ideal candidate claims: same designs and PDKs as our core set, deltas of the size our noise thresholds will measure. | [page] |
| A. B. Kahng, *Looking Into the Mirror of Open Source*, invited paper | Open-source tools make reproducibility and comparison with prior work easier. | Motivates using open flows for this study. | [abstract] |
| *Toward an ML EDA Commons: Establishing Standards, Accessibility, and Reproducibility in ML-driven EDA Research*, invited paper (ACM DL 10.1145/3698364.3709131); ICCAD 2024 special session on reproducible AI for EDA; IEEE DATC RDF-2025 | Community calls for standard benchmarks, metrics and reproducible flows in ML for EDA. | Position statements; none quantifies run-to-run noise. | [abstract] |

## 5. Analogues in other fields

| Work | What it shows | Relevance | Level |
|---|---|---|---|
| T. Mytkowicz, A. Diwan, M. Hauswirth, P. F. Sweeney, *Producing Wrong Data Without Doing Anything Obviously Wrong!*, ASPLOS 2009 | Innocuous setup changes (e.g. link order, environment size) cause **measurement bias** large enough to reverse conclusions; none of 133 surveyed papers addressed it. Remedies: setup randomization, causal analysis. | Direct analogue of class-A perturbations; supports randomizing irrelevant factors. | [page] |
| A. Georges, D. Buytaert, L. Eeckhout, *Statistically Rigorous Java Performance Evaluation*, OOPSLA 2007 | Run-to-run nondeterminism makes single measurements misleading; proposes statistically rigorous methodology. | Methodological precedent for multiple runs and confidence intervals. | [page] |
| P. Henderson et al., *Deep Reinforcement Learning That Matters*, AAAI 2018 | Random seeds and environment nondeterminism make reported gains hard to interpret without significance testing. | Precedent for seed variance and significance testing. | [page] |
| X. Bouthillier et al., *Accounting for Variance in Machine Learning Benchmarks*, MLSys 2021 | Variance from data sampling, initialization and hyperparameters markedly affects benchmarks; an estimator that randomizes **more sources of variation** is closer to the ideal one, at 51× lower cost. | Supports pooling several class-A perturbation types and paired designs. | [page] |

## 6. Gap addressed by this study

From the works found (the search is not exhaustive):

- Noise has been documented for **single stages** (logic synthesis, FPGA routing) or for
  **commercial** P&R tools whose results others cannot repeat, mostly with tool versions from
  2000–2020.
- No work found measures noise systematically on **open, full RTL-to-GDS flows** (ORFS,
  LibreLane) with **pinned, publicly available tool versions**, across **several PDKs**, nor
  separates execution nondeterminism (E1, reproducibility ladder) from input noise (E2), nor
  version drift and transfer across PDKs (deferred campaigns).
- No work found **maps published QoR claims onto measured noise thresholds** for the same designs
  and PDKs. Recent ORFS-based papers report single-run deltas of 0.1–13% with no variance, on the
  same designs and PDKs as our core set.
- ORFS's own CI tolerances (15% area, 5% of clock period on WNS at 26Q1) suggest that the project
  expects run-to-run differences larger than many claimed improvements, but this has not been
  quantified publicly.

## 7. Consequences for the study design (to discuss)

1. **Netlist-level perturbations.** Chan et al. perturb the netlist (instance/net/master order
   and names) rather than the RTL. Adding post-synthesis netlist reordering/renaming as a class-A
   type would isolate P&R noise from synthesis noise. Not in the plan yet.
2. **Selection on noise ("best of N").** Jeong & Kahng show noise can be exploited by multi-run
   sampling. Tuning and agent papers compare the best of hundreds of runs against **one** default
   run, so part of the reported gain can come from selection alone. E2 data allow estimating the
   expected best-of-N improvement with **no** real change, which is the fair baseline for such
   claims.
3. **Claims table.** AuDoPEDA and ORFS-agent are the first entries for
   `experiments/02-intrinsic-noise/claimed-improvements.csv`, after checking their numbers
   against the PDFs.

## 8. To do

- Obtain full texts of Kahng & Mantik 2002, Jeong & Kahng 2010, Puggelli et al. 2011, Chan et
  al. 2020 (UCSD server unreachable during the search) and confirm their methods and numbers.
- Check numbers taken from paper pages ([page]) against the PDFs before citing them.
- Extend the search: placement noise in academic placers (RePlAce/DREAMPlace seeds), CTS and
  routing determinism in OpenROAD, other ORFS-based papers with QoR claims (ICCAD/DAC/ISPD/MLCAD
  2023–2026).

## Sources

- ISQED 2002 program (Kahng & Mantik): https://isqed.org/English/Archives/2002/finalprogram/2C.htm
- Jeong & Kahng, ISQED 2010: https://isqed.org/English/Archives/2010/Technical_Sessions/225.html — https://vlsicad.ucsd.edu/Publications/Conferences/267/c267.pdf
- Chan, Kahng, Woo, SLIP 2020: https://vlsicad.ucsd.edu/Publications/Conferences/380/c380.pdf — DOI 10.1145/3414622.3431907
- Rubin & DeHon, FPGA 2011: https://ic.ese.upenn.edu/abstracts/pathfinder_noise_fpga2011.html — https://ic.ese.upenn.edu/pdf/pathfinder_noise_fpga2011.pdf
- Puggelli et al., DAC 2011: https://www.researchgate.net/publication/221062563_Are_logic_synthesis_tools_robust — DOI 10.1145/2024724.2024869
- Fišer, Schmidt, Balcárek, DDECS 2014: https://users.fit.cvut.cz/~fiserp/papers/ddecs14.pdf
- Schmidt, Fišer, Balcárek, DSD 2014: https://ddd.fit.cvut.cz/ddd/publ/2014/Schmidt_DSD.pdf
- Fišer & Schmidt, IWSBP 2012: https://ddd.fit.cvut.cz/ddd/publ/2012/Fiser_IWSBP_permute.pdf
- Fišer & Schmidt, it – Information Technology 2024: https://www.degruyterbrill.com/document/doi/10.1515/itit-2024-0071/html
- Kahng & Mantik, ICCAD 2000: https://vlsicad.ucsd.edu/Publications/Conferences/113/c113.pdf
- Harlow & Brglez, STTT 2001: https://www.inf.ed.ac.uk/teaching/courses/propm/papers/2001-STTT-Harlow.pdf
- Ghosh et al., DATE 1998: https://past.date-conference.com/date19/files/proceedings/1998/pdffiles/09a_1.pdf
- Kahng & Reda, TCAD 2006: https://vlsicad.ucsd.edu/Publications/Journals/j78.pdf
- Cheng et al., ISPD 2023: https://arxiv.org/abs/2302.11014 — https://vlsicad.ucsd.edu/Publications/Conferences/396/c396.pdf
- Markov, CACM: https://cacm.acm.org/research/reevaluating-googles-reinforcement-learning-for-ic-macro-placement — https://arxiv.org/abs/2306.09633v8
- ORFS `genRuleFile.py` at 26Q1: https://github.com/The-OpenROAD-Project/OpenROAD-flow-scripts/blob/528ad3d8ad11cd703c99fc5c223da17b204d0ffe/flow/util/genRuleFile.py
- ORFS metrics documentation: https://openroad-flow-scripts.readthedocs.io/en/latest/contrib/Metrics.html
- Jung et al., ICCAD 2021: https://vlsicad.ucsd.edu/Publications/Conferences/388/c388.pdf
- ORFS-agent: https://arxiv.org/html/2506.08332v1
- AuDoPEDA: https://arxiv.org/html/2601.06268v1
- Kahng, Looking Into the Mirror of Open Source: https://vlsicad.ucsd.edu/Publications/Conferences/374/c374.pdf
- ML EDA Commons: https://dl.acm.org/doi/10.1145/3698364.3709131 — ICCAD 2024 special session: https://2024.iccad.com/ss7/ — DATC RDF-2025: https://vlsicad.ucsd.edu/Publications/Conferences/419/c419.pdf
- Mytkowicz et al., ASPLOS 2009: https://sape.inf.usi.ch/publications/asplos09
- Georges et al., OOPSLA 2007: https://dri.es/files/oopsla07-georges.pdf
- Henderson et al., AAAI 2018: https://arxiv.org/abs/1709.06560v3
- Bouthillier et al., MLSys 2021: https://arxiv.org/abs/2103.03098
