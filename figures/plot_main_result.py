"""
plot_main_result.py - Slide 8 figure

Four-baseline main result on the Bursty-Ramp 4-cycle workload.
Modes (ordered by total cold starts, best -> worst):
    static_15        pre-allocate 15 workers (upper bound, wasteful)
    ewma_adaptive    EWMA + standardized CUSUM + Little's Law
    ewma             EWMA + fixed-drift CUSUM  + Little's Law
    reactive         scale up only after queue fills
    arima            ARIMA-based Target with EWMA smoothing

Data source:
    logs/exp_<mode>_20260420_*/load_tester_output.txt
    (parsed from the SPIKE COMPARISON ACROSS CYCLES table).

Output:
    figures/pre/slide08_main_result.png
    figures/pre/slide08_main_result.pdf

Note on single-run variance:
    fixed-CUSUM total=47 is higher than the sweep #3 same-config run (=6)
    due to a clock-aliasing event at C3 (RPS window 19 -> 13 -> 27
    delayed first SPIKE by 4s). This is a known failure mode of fixed
    CUSUM, not a bug. Single-trial numbers are presented with a variance
    caveat in the slide script.
"""

import re
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------

ROOT    = Path(__file__).resolve().parent.parent
OUT_DIR = ROOT / "figures" / "pre"

# (mode_key, label_for_bar, exp_log_path)
RUNS = [
    ("static",   "Static-15\n(over-provisioned)",
        ROOT / "logs/exp_static_15_20260420_005220/load_tester_output.txt"),
    ("adaptive", "Adaptive CUSUM\n(EWMSD z-score)",
        ROOT / "logs/exp_ewma_adaptive_20260420_004532/load_tester_output.txt"),
    ("ewma",     "Fixed CUSUM\n(our baseline)",
        ROOT / "logs/exp_ewma_20260420_004207/load_tester_output.txt"),
    ("reactive", "Reactive\n(scale on backlog)",
        ROOT / "logs/exp_reactive_20260420_004856/load_tester_output.txt"),
    ("arima",    "ARIMA\n(smoothed Target)",
        ROOT / "logs/exp_arima_20260420_005544/load_tester_output.txt"),
]

COLORS = {
    "C1": "#4c78a8",
    "C2": "#59a14f",
    "C3": "#e15759",
    "C4": "#b07aa1",
}

# ---------------------------------------------------------------------------
# Parsing
# ---------------------------------------------------------------------------

COLD_RE = re.compile(r"Cold starts\s+(\d+)\s+(\d+)\s+(\d+)\s+(\d+)")

def parse_spike_table(path: Path):
    """Return (c1, c2, c3, c4) cold-start counts from the SPIKE COMPARISON block."""
    text = path.read_text()
    m = COLD_RE.search(text)
    if not m:
        raise RuntimeError(f"Could not parse cold-starts row in {path}")
    return tuple(int(x) for x in m.groups())


# ---------------------------------------------------------------------------
# Plot
# ---------------------------------------------------------------------------

def plot(data, out_png: Path, out_pdf: Path):
    labels  = [d["label"]  for d in data]
    c1vals  = np.array([d["cold"][0] for d in data])
    c2vals  = np.array([d["cold"][1] for d in data])
    c3vals  = np.array([d["cold"][2] for d in data])
    c4vals  = np.array([d["cold"][3] for d in data])
    totals  = c1vals + c2vals + c3vals + c4vals

    x = np.arange(len(labels))

    fig, ax = plt.subplots(figsize=(10.2, 5.2))

    # Stacked bars: one color per cycle
    bot = np.zeros(len(labels))
    for vals, name in [(c1vals, "C1"), (c2vals, "C2"),
                       (c3vals, "C3"), (c4vals, "C4")]:
        ax.bar(x, vals, bottom=bot, color=COLORS[name],
               edgecolor="black", linewidth=0.6,
               label=f"{name}-Spike")
        bot += vals

    # Total labels on top of each bar
    for xi, tot in zip(x, totals):
        ax.text(xi, tot + 2.5, f"{tot}",
                ha="center", va="bottom",
                fontsize=13, fontweight="bold")

    ax.set_xticks(x)
    ax.set_xticklabels(labels, fontsize=10)
    ax.set_ylabel("Total cold starts per run\n(of 600 spike requests across 4 cycles)",
                  fontsize=11)
    ax.set_title("Main result — cold starts by predictor on the Bursty-Ramp workload",
                 fontsize=13, pad=10)
    ax.grid(True, axis="y", linestyle=":", alpha=0.5)
    ax.set_axisbelow(True)
    ax.set_ylim(0, max(totals) * 1.22 + 5)
    ax.legend(loc="upper left", ncol=2, fontsize=10, framealpha=0.92,
              title="Cycle")

    # Annotation: call out that static is "cheating" (overprovisioned).
    static_idx = next(i for i, d in enumerate(data) if d["mode"] == "static")
    ax.annotate(
        "over-provisioned\n(15 workers pinned)",
        xy=(static_idx, 1.5), xytext=(static_idx + 0.4, 18),
        fontsize=9, color="#555",
        arrowprops=dict(arrowstyle="->", color="#555", lw=1.0),
    )

    # Annotation: call out C3 aliasing on fixed-CUSUM bar.
    ewma_idx = next(i for i, d in enumerate(data) if d["mode"] == "ewma")
    ewma_c3  = int(c3vals[ewma_idx])
    if ewma_c3 > 10:
        # Arrow pointing to the C3 segment (middle of it, in stack order).
        c3_mid = c1vals[ewma_idx] + c2vals[ewma_idx] + ewma_c3 * 0.5
        ax.annotate(
            f"clock aliasing in C3\n(SPIKE delayed 4s -> {ewma_c3} cold)",
            xy=(ewma_idx, c3_mid),
            xytext=(ewma_idx - 0.9, c3_mid + 22),
            fontsize=9, color="#7a1d1d",
            ha="left",
            arrowprops=dict(arrowstyle="->", color="#7a1d1d", lw=1.1),
        )

    fig.tight_layout()
    fig.savefig(out_png, dpi=200)
    fig.savefig(out_pdf)
    plt.close(fig)
    print(f"[ok] wrote {out_png}")
    print(f"[ok] wrote {out_pdf}")


# ---------------------------------------------------------------------------

def main():
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    data = []
    for mode, label, path in RUNS:
        cold = parse_spike_table(path)
        data.append(dict(mode=mode, label=label, cold=cold))
        total = sum(cold)
        print(f"  {mode:<10}  C1={cold[0]:3d}  C2={cold[1]:3d}  "
              f"C3={cold[2]:3d}  C4={cold[3]:3d}  total={total}")

    plot(data,
         OUT_DIR / "slide08_main_result.png",
         OUT_DIR / "slide08_main_result.pdf")


if __name__ == "__main__":
    main()
