# ruff: noqa: E501, UP031  (emits pgfplots lines with printf-style formatting)
"""pgfplots figure of the null tuner: apparent improvement G(N) of the best of N equivalent runs.

Two stacked panels (effective clock period, routed wirelength) read two data files,
E2-gN-clk.dat and E2-gN-wl.dat (one column per series, G in %, positive = apparent improvement).
The data files are written from E2-null-tuner-curve.csv (columns G_<N>, fractions) when that
file is in the data dir; otherwise only the .tex is written and the .dat files are left as they
are. The .tex references them as figures/data/E2-gN-*.dat.

Input: E2-null-tuner-curve.csv (optional). Outputs: null_tuner.tex, data/E2-gN-clk.dat,
data/E2-gN-wl.dat.

Usage: python scripts/figures/null_tuner.py <dir with the CSVs> <output dir>
"""

import csv
import sys
from pathlib import Path

NS = [1, 2, 3, 5, 10, 20, 50, 100, 600]
METRICS = {"clk": "effective_clock_period", "wl": "wirelength"}
# (column, (flow, technology, design, kind), plot style, legend, in the wirelength panel)
SERIES = [
    (
        "llSkyAesRename",
        ("librelane", "sky130", "aes", "rename"),
        "Small!80!black, dashed, mark=o",
        "LibreLane, SKY130, \\texttt{aes}, names",
        True,
    ),
    (
        "ihpJpegSeed",
        ("orfs", "ihp-sg13g2", "jpeg", "seed"),
        "Thr!80!black, mark=square",
        "IHP SG13G2, \\texttt{jpeg}, seeds",
        True,
    ),
    (
        "ihpAesSeed",
        ("orfs", "ihp-sg13g2", "aes", "seed"),
        "Etwo, mark=triangle",
        "IHP SG13G2, \\texttt{aes}, seeds",
        True,
    ),
    (
        "skyGcdSeed",
        ("orfs", "sky130", "gcd", "seed"),
        "Meas!80!black, mark=diamond",
        "SKY130, \\texttt{gcd}, seeds",
        False,
    ),
    (
        "skyAesRename",
        ("orfs", "sky130", "aes", "rename"),
        "Eone, dashed, mark=o",
        "SKY130, \\texttt{aes}, names",
        True,
    ),
    (
        "skyAesSeed",
        ("orfs", "sky130", "aes", "seed"),
        "Eone, mark=*",
        "SKY130, \\texttt{aes}, seeds",
        True,
    ),
    (
        "asapAesSeed",
        ("orfs", "asap7", "aes", "seed"),
        "Flow!60, mark=x",
        "ASAP7, \\texttt{aes}, seeds",
        True,
    ),
]

HEADER = r"""% Apparent improvement G(N) of the null tuner (best of N equivalent runs vs. the median), for the
% effective clock period (top) and the routed wirelength (bottom). Single column.
% Data: figures/data/E2-gN-clk.dat and E2-gN-wl.dat, copied from the development repository
% (runs/02-intrinsic-noise, 2026-10-28). G in %, positive = apparent improvement.
% Solid lines: seeds; dashed lines: new signal names. The axis stops at N = 50: from there on the
% curves are flat (pools of 11 runs), and the values are lower bounds.
% Requires: \usepackage{pgfplots} \pgfplotsset{compat=1.18} \usepgfplotslibrary{groupplots}.
\begin{tikzpicture}
\begin{groupplot}[
  group style={group size=1 by 2, vertical sep=0.9cm},
  width=8.4cm, height=3.9cm,
  xmode=log, log basis x=10, xmin=1, xmax=50,
  xtick={1,2,5,10,20,50}, xticklabels={1,2,5,10,20,50},
  ymin=-1.5,
  grid=major, grid style={black!10},
  tick label style={font=\scriptsize}, label style={font=\scriptsize},
  title style={font=\scriptsize\bfseries, yshift=-1ex},
  every axis plot/.append style={thick, mark size=1.3pt},
  clip=true,
]
\nextgroupplot[ylabel={$G(N)$ (\%)}, title={Effective clock period}, ymax=6.5,
  legend to name=gnlegend, legend columns=2,
  legend style={font=\scriptsize, draw=none, column sep=6pt}]"""

WL_PANEL = r"""
% Wirelength: SKY130 gcd (seeds) is left out, it reaches 8.7% at N = 10 and 9.5% at N = 50.
\nextgroupplot[ylabel={$G(N)$ (\%)}, xlabel={Number of equivalent runs $N$},
  title={Routed wirelength}, ymax=3.5]"""

FOOTER = r"""\end{groupplot}
\node[anchor=north] at ($(group c1r2.outer south)+(0,-0.1cm)$) {\pgfplotslegendfromname{gnlegend}};
\end{tikzpicture}"""


def write_dat(curve, out):
    with open(curve, newline="") as f:
        rows = {
            (r["flow"], r["technology"], r["design"], r["kind"], r["metric"]): r
            for r in csv.DictReader(f)
        }
    out.mkdir(parents=True, exist_ok=True)
    for tag, metric in METRICS.items():
        cols = [(name, rows[key + (metric,)]) for name, key, *_ in SERIES]
        lines = ["N " + " ".join(name for name, _ in cols)]
        for n in NS:
            vals = " ".join("%.3f" % (float(r[f"G_{n}"]) * 100) for _, r in cols)
            lines.append(f"{n} {vals}")
        (out / f"E2-gN-{tag}.dat").write_text("\n".join(lines) + "\n")


def render():
    L = [HEADER]
    for name, _, style, legend, _ in SERIES:
        L.append(r"\addplot[%s] table[x=N, y=%s] {figures/data/E2-gN-clk.dat};" % (style, name))
        L.append(r"\addlegendentry{%s}" % legend)
    L.append(WL_PANEL)
    for name, _, style, _, in_wl in SERIES:
        if in_wl:
            L.append(r"\addplot[%s] table[x=N, y=%s] {figures/data/E2-gN-wl.dat};" % (style, name))
    L.append(FOOTER)
    return "\n".join(L) + "\n"


def main():
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    src, out = Path(sys.argv[1]), Path(sys.argv[2])
    out.mkdir(parents=True, exist_ok=True)
    (out / "null_tuner.tex").write_text(render())
    curve = src / "E2-null-tuner-curve.csv"
    if curve.exists():
        write_dat(curve, out / "data")
    else:
        print(f"{curve} not found: E2-gN-*.dat not written", file=sys.stderr)


if __name__ == "__main__":
    main()
