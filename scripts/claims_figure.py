# ruff: noqa: E501, UP031  (emits LaTeX lines with printf-style coordinates)
"""Table and TikZ figure of the published claims against the noise of the same case.

Thresholds come from the normal seeding mode with 11 runs per case: E2-normal for the 22
claims on E2 cases, E2-claims (clock) and E2-claims-wl (wirelength) for the 6 claims of P4.
Optional columns: the 41-run pools of E2-pool41-normal, and the fixed-seeding group of the 22
claims from E2-claims-ci.

Usage: python scripts/claims_figure.py <dir with the CSVs> <output dir>
"""

import csv
import sys
from pathlib import Path

PDK = {"asap7": "ASAP7", "sky130hd": "SKY130", "nangate45": "Nangate45"}
PDK_ORDER = ["sky130hd", "nangate45", "asap7"]
SHOWN = {"bp_fe_top": "bp_fe"}  # name used in the AuDoPEDA paper
# Claims at a tighter clock target than our case. None since D1: AuDoPEDA's clock claims (P4 and
# ariane133) are judged on E2-claims, run at the paper's targets.
TIGHTER: set[tuple[str, str]] = set()
GROUPS = ("above_high", "between", "within_low")


def read(path):
    with open(path, newline="") as f:
        return list(csv.DictReader(f))


def key(r):
    return (r["paper"], r["design"], r["pdk"], r["metric"])


def pct(x):
    return f"{float(x) * 100:.2f}" if x not in ("", None) else ""


def load(src):
    normal = [r for r in read(src / "E2-normal-claims.csv") if r["T_high"]]
    for r in normal:
        r["source"] = "E2-normal"
    p4 = []
    for name, metric in (
        ("E2-claims-claims-ci.csv", "effective_clock_period"),
        ("E2-claims-wl-claims-ci.csv", "routed_wirelength"),
    ):
        for r in read(src / name):
            if r["T_high"] and r["metric"] == metric:
                r["source"] = name.removesuffix("-claims-ci.csv")
                p4.append(r)
    # E2-claims (the paper's clock targets) replaces E2-normal for the same claim (ariane133).
    replaced = {key(r) for r in p4}
    rows = [r for r in normal if key(r) not in replaced] + p4
    fixed = {key(r): r for r in read(src / "E2-claims-ci.csv") if r["T_high"]}
    pool = {key(r): r for r in read(src / "E2-pool41-normal-claims.csv") if r["T_high"]}
    for r in rows:
        f = fixed.get(key(r)) if r["source"] == "E2-normal" else None
        r["group_fixed"] = f["group"] if f else ""
        p = pool.get(key(r))
        r["T_high_41"] = p["T_high"] if p else ""
        r["T_high_41_lo"] = p["T_high_lo"] if p else ""
        r["T_high_41_hi"] = p["T_high_hi"] if p else ""
        r["group_41"] = p["group"] if p else ""
        g = [abs(float(r[k])) for k in ("null_tuner_design_N", "null_tuner_seed_N") if r[k]]
        r["null_tuner"] = max(g) if g else None

    def order(r):
        return (
            0 if r["paper"].startswith("AuDoPEDA") else 1,
            0 if r["metric"] == "routed_wirelength" else 1,
            PDK_ORDER.index(r["pdk"]),
            r["design"],
        )

    rows.sort(key=order)
    return rows


def write_table(rows, out):
    cols = [
        "paper",
        "design",
        "pdk",
        "metric",
        "claimed_delta_pct",
        "runs_reported",
        "n_iterations",
        "source",
        "T_low_pct",
        "T_low_lo_pct",
        "T_low_hi_pct",
        "T_high_pct",
        "T_high_lo_pct",
        "T_high_hi_pct",
        "group",
        "group_lo",
        "group_hi",
        "null_tuner_G_N_pct",
        "T_high_41_pct",
        "T_high_41_lo_pct",
        "T_high_41_hi_pct",
        "group_41",
        "group_fixed_11",
    ]
    with open(out, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(cols)
        for r in rows:
            w.writerow(
                [
                    r["paper"].split(" (")[0],
                    SHOWN.get(r["design"], r["design"]),
                    r["pdk"],
                    r["metric"],
                    pct(r["claimed_delta"]),
                    r["runs_reported"],
                    r["n_iterations"],
                    r["source"],
                    pct(r["T_low"]),
                    pct(r["T_low_lo"]),
                    pct(r["T_low_hi"]),
                    pct(r["T_high"]),
                    pct(r["T_high_lo"]),
                    pct(r["T_high_hi"]),
                    r["group"],
                    r["group_lo"],
                    r["group_hi"],
                    f"{r['null_tuner'] * 100:.2f}" if r["null_tuner"] is not None else "",
                    pct(r["T_high_41"]),
                    pct(r["T_high_41_lo"]),
                    pct(r["T_high_41_hi"]),
                    r["group_41"],
                    r["group_fixed"],
                ]
            )


def write_figure(rows, out, ci=False):
    n = len(rows)
    labels, bands, nulls, bars = [], [], [], []
    marks = {g: [] for g in GROUPS}
    for i, r in enumerate(rows):
        y = n - i
        met = "WL" if r["metric"] == "routed_wirelength" else "clock"
        design = SHOWN.get(r["design"], r["design"]).replace("_", r"\_")
        lab = f"{PDK[r['pdk']]}, \\texttt{{{design}}}, {met}"
        sup = []
        if (r["design"], r["metric"]) in TIGHTER:
            sup.append("*")
        if r["group_41"] and r["group_41"] != r["group"]:
            sup.append(r"\dagger")
        if sup:
            lab += "$^{" + ",".join(sup) + "}$"
        labels.append((y, lab, r["paper"].startswith("AuDoPEDA")))
        bands.append((y, float(r["T_low"]) * 100, float(r["T_high"]) * 100))
        if r["T_high_lo"] and r["T_high_hi"]:
            bars.append((y, float(r["T_high_lo"]) * 100, float(r["T_high_hi"]) * 100))
        assert r["group"] in GROUPS, r["group"]
        marks[r["group"]].append((abs(float(r["claimed_delta"])) * 100, y))
        if r["null_tuner"] is not None:
            nulls.append((r["null_tuner"] * 100, y))
    n_a = sum(1 for *_, a in labels if a)
    sep = n - n_a + 0.5
    ticks = ",".join(str(y) for y, *_ in labels)
    ticklabels = ",".join("{" + lab + "}" for _, lab, _ in labels)
    coords = lambda pts: " ".join("(%.4f,%d)" % p for p in pts)  # noqa: E731
    L = [
        r"% Published improvements vs. the noise of the same case (Section~\ref{sec:res-nulltuner}).",
        r"% Generated by scripts/claims_figure.py (development repository) from the normal seeding",
        r"% mode, 11 runs per case: E2-normal-claims.csv (21 claims) and E2-claims / E2-claims-wl",
        r"% (6 claims of P4 and ariane133's clock claim; clock claims at the paper's targets), 2026-11-30.",
        r"% x: |improvement| in % (log). Dark bar: up to T_low; light bar: from T_low to T_high.",
        r"% Filled dot: above T_high; half-filled: between; open: within T_low. Cross: null tuner",
        r"% (best of the N runs of the paper, max over the types of equivalent inputs; ORFS-agent only).",
        r"% The +0.52% (ASAP7 ibex) and +1.94% (bp_fe) claims are shown as |delta| (both are worse).",
        r"% Clock claims of AuDoPEDA (ariane133 3.4 ns, ariane136, bp_fe, swerv_wrapper): at the",
        r"% paper's clock targets (E2-claims).",
        r"% \dagger: group changes with the 41-run pool (asap7 jpeg WL: within T_low).",
        r"\begin{tikzpicture}",
        r"\begin{axis}[",
        r"  width=6.2cm, height=9.6cm,",
        r"  xmode=log, xmin=0.05, xmax=40,",
        r"  xtick={0.1,0.3,1,3,10,30}, xticklabels={0.1,0.3,1,3,10,30},",
        r"  xlabel={Improvement or noise (\%, log scale)},",
        f"  ymin=0.3, ymax={n + 0.7},",
        f"  ytick={{{ticks}}}, yticklabels={{{ticklabels}}},",
        r"  tick label style={font=\scriptsize}, label style={font=\scriptsize},",
        r"  xmajorgrids, grid style={black!10},",
        r"  clip=false,",
        r"  legend style={font=\scriptsize, draw=none, at={(0.4,1.02)}, anchor=south, legend columns=2, column sep=4pt},",
        r"]",
        r"\addlegendimage{area legend, draw=none, fill=Thr!40}\addlegendentry{noise up to $T^{\mathrm{low}}$}",
        r"\addlegendimage{area legend, draw=none, fill=Thr!12}\addlegendentry{$T^{\mathrm{low}}$ to $T^{\mathrm{high}}$}",
    ]
    for y, tl, th in bands:
        L.append(
            r"\fill[Thr!40] (axis cs:0.05,%.2f) rectangle (axis cs:%.4f,%.2f);"
            % (y - 0.28, tl, y + 0.28)
        )
        if th > tl + 1e-9:
            L.append(
                r"\fill[Thr!12] (axis cs:%.4f,%.2f) rectangle (axis cs:%.4f,%.2f);"
                % (tl, y - 0.28, th, y + 0.28)
            )
    if ci:
        for y, lo, hi in bars:
            L.append(
                r"\draw[Thr!70!black, line width=0.5pt, |-|] (axis cs:%.4f,%d) -- (axis cs:%.4f,%d);"
                % (lo, y, hi, y)
            )
        L.append(
            r"\addlegendimage{Thr!70!black, line width=0.5pt, |-|}"
            r"\addlegendentry{95\% interval of $T^{\mathrm{high}}$}"
        )
    style = {
        "above_high": (r"mark=*, mark size=1.8pt, Flow", r"claim above $T^{\mathrm{high}}$"),
        "between": (
            r"mark=*, mark size=1.8pt, Flow, thick, mark options={fill=Flow!30}",
            r"claim between",
        ),
        "within_low": (r"mark=o, mark size=1.8pt, Flow, thick", r"claim within $T^{\mathrm{low}}$"),
    }
    for g in GROUPS:
        if marks[g]:
            L.append(
                r"\addplot[only marks, %s] coordinates {%s};" % (style[g][0], coords(marks[g]))
            )
            L.append(r"\addlegendentry{%s}" % style[g][1])
    L.append(
        r"\addplot[only marks, mark=x, mark size=2.4pt, Etwo, thick] coordinates {%s};"
        % coords(nulls)
    )
    L.append(r"\addlegendentry{null tuner, $N$ of the paper}")
    L.append(r"\draw[black!50, dashed] (axis cs:0.05,%.1f) -- (axis cs:40,%.1f);" % (sep, sep))
    L.append(
        r"\node[rotate=-90, anchor=south, font=\scriptsize\itshape] at (axis cs:40,%.2f) {AuDoPEDA};"
        % ((n + sep) / 2)
    )
    L.append(
        r"\node[rotate=-90, anchor=south, font=\scriptsize\itshape] at (axis cs:40,%.2f) {ORFS-agent};"
        % ((sep + 0.5) / 2)
    )
    L += [r"\end{axis}", r"\end{tikzpicture}"]
    Path(out).write_text("\n".join(L) + "\n")
    return {g: len(v) for g, v in marks.items()}


def main():
    src, dst = Path(sys.argv[1]), Path(sys.argv[2])
    dst.mkdir(parents=True, exist_ok=True)
    rows = load(src)
    write_table(rows, dst / "claims-normal.csv")
    print(len(rows), "claims", write_figure(rows, dst / "claims_noise.tex"))
    write_figure(rows, dst / "claims_noise_ci.tex", ci=True)


if __name__ == "__main__":
    main()
