# ruff: noqa: E501, UP031  (emits LaTeX lines with printf-style formatting)
"""LaTeX table of the noise thresholds, null tuner and pass/fail flips of E2 (tab:noise).

Per case: T_design and T_seed for clock, area, power and wirelength; G(10) of the null tuner
for the clock (design = the type of RTL variant with more noise, seed), as a positive
improvement; and the runs whose timing result at mu = 1% differs from the reference run.
"--": no equivalent input of this type.

The paper has this table inline in main.tex (\label{tab:noise}); this script writes the same
table* environment to noise_table.tex.

Input: E2-noise.csv. Output: noise_table.tex.

Usage: python scripts/figures/noise_table.py <dir with the CSVs> <output dir>
"""

import csv
import sys
from pathlib import Path

PDKS = ["sky130", "nangate45", "asap7", "gf180mcu", "ihp-sg13g2"]
PDK = {
    "ihp-sg13g2": "IHP SG13G2",
    "sky130": "SKY130",
    "gf180mcu": "GF180MCU",
    "asap7": "ASAP7",
    "nangate45": "NanGate45",
}
DESIGNS = ["gcd", "aes", "ibex", "jpeg", "ariane133"]
FLOWS = {"orfs": "ORFS", "librelane": "LibreLane"}
METRICS = ["effective_clock_period", "stdcell_area", "total_power", "wirelength"]
CLOCK = "effective_clock_period"

HEADER = r"""\begin{table*}[t]
\centering
\caption{Noise thresholds, null tuner, and pass/fail changes under equivalent inputs (E2; main runs: randomized global routing with fixed seeds, Section~\ref{sec:setup-equiv}). Values in \%. $T$: 95th percentile of the relative difference between two equivalent runs. $G(10)$: expected gain of the best of 10 runs over the median. Flips: runs whose timing result at $\mu = 1\%$ differs from the reference run. Clock: effective clock period; WL: routed wirelength. --: no input of this type.}
\label{tab:noise}
\footnotesize
\setlength{\tabcolsep}{3.2pt}
\begin{tabular}{@{}lll rrrr rrrr rr rr@{}}
\toprule
 & & & \multicolumn{4}{c}{$T^{\mathrm{design}}$} & \multicolumn{4}{c}{$T^{\mathrm{seed}}$} & \multicolumn{2}{c}{$G(10)$, clock} & \multicolumn{2}{c}{Flips} \\
\cmidrule(lr){4-7}\cmidrule(lr){8-11}\cmidrule(lr){12-13}\cmidrule(l){14-15}
Flow & PDK & Design & clock & area & power & WL & clock & area & power & WL & design & seed & design & seed \\
\midrule"""


def pct(x, sign=1):
    """Percentage with two decimals, "--" if empty; sign=-1 turns a gain into an improvement."""
    if x in ("", None):
        return "--"
    s = "%.2f" % (sign * float(x) * 100)
    return "0.00" if s == "-0.00" else s


def flips(r, kind):
    n = int(r[f"n_{kind}"] or 0)
    return "%s/%d" % (r[f"R4_flips_{kind}_1%"], n) if n else "--"


def load(src):
    d = {}
    with open(src / "E2-noise.csv", newline="") as f:
        for r in csv.DictReader(f):
            d.setdefault((r["flow"], r["technology"], r["design"]), {})[r["metric"]] = r
    return d


def render(d):
    keys = sorted(d, key=lambda k: (list(FLOWS).index(k[0]), PDKS.index(k[1]), DESIGNS.index(k[2])))
    L = [HEADER]
    prev = None
    for k in keys:
        flow, tech, design = k
        first_flow = prev is None or prev[0] != flow
        first_pdk = first_flow or prev[1] != tech
        if prev is not None:
            if first_flow:
                L.append(r"\midrule")
            elif first_pdk:
                L.append(r"\addlinespace")
        prev = k
        m = d[k]
        c = m[CLOCK]
        row = [
            FLOWS[flow] if first_flow else "",
            PDK[tech] if first_pdk else "",
            "\\texttt{%s}" % design,
        ]
        row += [pct(m[x]["T_design"]) for x in METRICS]
        row += [pct(m[x]["T_seed"]) for x in METRICS]
        row += [pct(c["null_tuner_design_10"], -1), pct(c["null_tuner_seed_10"], -1)]
        row += [flips(c, "design"), flips(c, "seed")]
        L.append(" & ".join(row).replace("&  &", "& &") + r" \\")
    L += [r"\bottomrule", r"\end{tabular}", r"\end{table*}"]
    return "\n".join(L) + "\n"


def main():
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    src, out = Path(sys.argv[1]), Path(sys.argv[2])
    out.mkdir(parents=True, exist_ok=True)
    (out / "noise_table.tex").write_text(render(load(src)))


if __name__ == "__main__":
    main()
