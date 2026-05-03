#!/usr/bin/env python3
"""
plot_sweep_n5.py — Figure 6: Warmup-Sweep (Fixed vs Adaptive CUSUM, n=5 with 95% CI)

Reads:
    <sweep_campaign>/summary.csv  (sweep rows: warmup_s, mode, total_*, etc.)

Output:
    figures/pre_final/fig6_sweep_n5.{png,pdf}

Layout:
    X axis: inter-burst warmup interval W (log scale: 5, 10, 20, 35, 60, 120)
    Y axis: total cold starts per run (n=5, 95% CI as error bars)
    Two lines: Fixed CUSUM (blue) and Adaptive CUSUM (red)
    Sweet-spot region (W=20..60) shaded green to indicate where both
    predictors converge to ~0 cold starts.

Usage:
    python3 figures/plot_sweep_n5.py logs/sweep_<TIMESTAMP>/

CSCI 599: Network Systems for Cloud Computing
University of Southern California
"""

import csv
import os
import sys


def read_sweep_summary(path):
    """Return {(W:int, mode:str): row_dict} for sweep rows in summary.csv."""
    out = {}
    with open(path) as f:
        for row in csv.DictReader(f):
            w_str = row.get("warmup_s", "")
            mode = row.get("mode", "")
            if not w_str or not mode:
                continue
            try:
                W = int(float(w_str))
            except (ValueError, TypeError):
                continue
            out[(W, mode)] = row
    return out


MODE_COLOR  = {"ewma": "#1E88E5", "ewma_adaptive": "#E53935"}
MODE_LABEL  = {"ewma": "Fixed CUSUM",
               "ewma_adaptive": "Adaptive CUSUM (EWMSD $z$-score)"}
MODE_MARKER = {"ewma": "o", "ewma_adaptive": "s"}


def main():
    if len(sys.argv) != 2:
        print(__doc__); sys.exit(1)
    root = sys.argv[1].rstrip("/")
    summary = read_sweep_summary(os.path.join(root, "summary.csv"))
    if not summary:
        print(f"No sweep rows found in {root}/summary.csv", file=sys.stderr)
        sys.exit(2)

    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, ax = plt.subplots(figsize=(7.8, 4.7))

    Ws = sorted({W for (W, _) in summary.keys()})

    # Sweet-spot shading: W where both predictors empirically converge.
    # Bounds chosen by inspecting the data; not hard-coded thresholds.
    ax.axvspan(20, 60, color="#E8F5E9", alpha=0.55, zorder=0)
    ax.text(34.6, 165, "sweet spot",
            fontsize=10, color="#2E7D32", style="italic",
            ha="center", fontweight="bold")

    # Plot each mode as a line with error bars
    for mode in ["ewma", "ewma_adaptive"]:
        means, cis = [], []
        for W in Ws:
            row = summary.get((W, mode), {})
            means.append(float(row.get("total_mean", 0)))
            cis.append(float(row.get("total_ci95", 0)))
        ax.errorbar(Ws, means, yerr=cis,
                    fmt=f"-{MODE_MARKER[mode]}",
                    markersize=9, linewidth=1.7,
                    color=MODE_COLOR[mode],
                    ecolor=MODE_COLOR[mode],
                    capsize=5, capthick=1.3,
                    markeredgecolor="black", markeredgewidth=0.7,
                    label=MODE_LABEL[mode])

    # Annotate the τ_σ cliff at the left end (Adaptive's catastrophic regime).
    # Keep the inline label terse; the caption gives the mechanism.
    adapt_5 = float(summary.get((5, "ewma_adaptive"), {}).get("total_mean", 0))
    if adapt_5 > 100:
        ax.annotate(r"$\tau_\sigma$ cliff",
                    xy=(5.3, adapt_5 - 5), xytext=(7.5, adapt_5 - 55),
                    fontsize=11, color="#B71C1C", style="italic",
                    fontweight="bold",
                    ha="left", va="top",
                    arrowprops=dict(arrowstyle="->",
                                    color="#B71C1C", lw=1.3,
                                    connectionstyle="arc3,rad=-0.2"))

    # Numeric labels next to each point.
    # Adaptive: place labels above; Fixed: above as well, slightly higher
    # if the two modes' points overlap (e.g. at W=20, 60, 120 they collapse to ~0).
    for W in Ws:
        m_e  = float(summary.get((W, "ewma"), {}).get("total_mean", 0))
        ci_e = float(summary.get((W, "ewma"), {}).get("total_ci95", 0))
        m_a  = float(summary.get((W, "ewma_adaptive"), {}).get("total_mean", 0))
        ci_a = float(summary.get((W, "ewma_adaptive"), {}).get("total_ci95", 0))

        # Decide vertical offsets so labels don't collide with each other or
        # with the upper CI whisker.
        # When both points are tiny (< 15) they sit on top of each other —
        # stack labels vertically so they don't overlap.
        small = (m_e + ci_e) < 25 and (m_a + ci_a) < 25
        if small:
            ax.text(W, max(m_e + ci_e, m_a + ci_a) + 14,
                    f"{m_e:.0f}", ha="center", fontsize=8.5,
                    color=MODE_COLOR["ewma"], fontweight="bold")
            ax.text(W, max(m_e + ci_e, m_a + ci_a) + 24,
                    f"{m_a:.0f}", ha="center", fontsize=8.5,
                    color=MODE_COLOR["ewma_adaptive"], fontweight="bold")
        else:
            # Big-value points: label above each error bar
            ax.text(W, m_e + ci_e + 8, f"{m_e:.0f}",
                    ha="center", fontsize=8.5,
                    color=MODE_COLOR["ewma"], fontweight="bold")
            ax.text(W, m_a + ci_a + 8, f"{m_a:.0f}",
                    ha="center", fontsize=8.5,
                    color=MODE_COLOR["ewma_adaptive"], fontweight="bold")

    ax.set_xscale("log")
    ax.set_xticks(Ws)
    ax.set_xticklabels([str(w) for w in Ws])
    ax.set_xlabel("Inter-burst warmup interval $W$ (s, log scale)",
                  fontsize=10)
    ax.set_ylabel("Total cold starts per run\n(mean $\\pm$ 95\\% CI, $n=5$)",
                  fontsize=10)
    ax.set_title("Warmup sweep --- Fixed vs Adaptive CUSUM across "
                 "inter-burst intervals",
                 fontsize=11)
    ax.set_ylim(-15, 230)
    ax.grid(linestyle=":", alpha=0.4)
    ax.legend(loc="upper right", fontsize=10, framealpha=0.95)

    plt.tight_layout()
    out_dir = "figures/pre_final"
    os.makedirs(out_dir, exist_ok=True)
    for ext in ("png", "pdf"):
        out = os.path.join(out_dir, f"fig6_sweep_n5.{ext}")
        plt.savefig(out, dpi=150 if ext == "png" else None,
                    bbox_inches="tight")
        print(f"Wrote {out}")
    plt.close()


if __name__ == "__main__":
    main()
