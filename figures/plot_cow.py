"""
plot_cow.py — Slide 5 figure

Two-bar comparison of worker spin-up latency:
    Naive  (exec python → import Pillow)       : ~900 ms
    CoW    (fork from warm template process)   : ~100 ms

Source: in-project measurement (see worker.py cold-start simulate + CoW
logs in logs/sweep_*/*/server.log where "Worker N ready (CoW fork)" is
logged within 100 ms of the fork request).

Output:
  figures/pre/slide05_cow.png
  figures/pre/slide05_cow.pdf
"""

from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

ROOT    = Path(__file__).resolve().parent.parent
OUT_DIR = ROOT / "figures" / "pre"

# measured values
NAIVE_MS = 900
COW_MS   = 100


def plot(out_png: Path, out_pdf: Path):
    fig, ax = plt.subplots(figsize=(7.2, 3.8))

    labels = ["Naive\n(exec Python + import)", "CoW template\n(fork from warm parent)"]
    values = [NAIVE_MS, COW_MS]
    colors = ["#d62728", "#2ca02c"]

    bars = ax.barh(labels, values, color=colors, edgecolor="black", height=0.55)

    for bar, v in zip(bars, values):
        ax.text(v + 18, bar.get_y() + bar.get_height() / 2,
                f"{v} ms",
                va="center", ha="left", fontsize=13, fontweight="bold")

    # Speedup callout
    speedup = NAIVE_MS / COW_MS
    ax.text(NAIVE_MS * 0.75, 0.45,
            f"{speedup:.0f}× faster\n(no runtime dependency)",
            fontsize=13, color="#0c4e0c", fontweight="bold",
            ha="center", va="center",
            bbox=dict(facecolor="white", edgecolor="#2ca02c",
                      boxstyle="round,pad=0.6"))

    ax.set_xlim(0, NAIVE_MS * 1.2)
    ax.set_xlabel("Worker spin-up latency (ms)", fontsize=12)
    ax.set_title("CoW template process — cold-start cost per new worker",
                 fontsize=13, pad=10)
    ax.invert_yaxis()
    ax.grid(True, axis="x", linestyle=":", alpha=0.5)
    ax.set_axisbelow(True)

    fig.tight_layout()
    fig.savefig(out_png, dpi=200)
    fig.savefig(out_pdf)
    plt.close(fig)
    print(f"[ok] wrote {out_png}")
    print(f"[ok] wrote {out_pdf}")


def main():
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    plot(OUT_DIR / "slide05_cow.png", OUT_DIR / "slide05_cow.pdf")


if __name__ == "__main__":
    main()
