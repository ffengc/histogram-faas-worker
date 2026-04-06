"""
plot_results.py
Generates three figures from the 4-cycle baseline experiment results.

Data source: logs/dir_name/
  exp_ewma_*/       test.log + resource.csv
  exp_reactive_*/   test.log + resource.csv
  exp_static_15_*/  test.log + resource.csv
  exp_arima_*/      test.log + resource.csv

Output (written to this directory):
  fig1_spike_cold_starts.png  -- Bar chart: cold starts per spike per method
  fig2_worker_count.png       -- Time-series: worker_count over experiment duration
  fig3_pareto.png             -- Pareto scatter: avg RSS vs avg cold starts

CSCI 599: Network Systems for Cloud Computing
University of Southern California
"""

import os
import re
import csv
from datetime import datetime
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.patches as mpatches
import numpy as np

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------
SCRIPT_DIR  = os.path.dirname(os.path.abspath(__file__))
DATA_ROOT   = os.path.join(os.path.dirname(SCRIPT_DIR), "logs", "test3_success")

EXPERIMENTS = {
    "EWMA+CUSUM": "exp_ewma_20260404_234231",
    "Reactive":   "exp_reactive_20260404_234555",
    "Static-15":  "exp_static_15_20260404_234918",
    "ARIMA":      "exp_arima_20260404_235241",
}

COLORS = {
    "EWMA+CUSUM": "#2196F3",   # blue
    "Reactive":   "#FF9800",   # orange
    "Static-15":  "#4CAF50",   # green
    "ARIMA":      "#9C27B0",   # purple
}

CYCLES   = ["C1", "C2", "C3", "C4"]
N_CYCLES = 4

# ---------------------------------------------------------------------------
# Parsers
# ---------------------------------------------------------------------------

def parse_test_log(path):
    """
    Returns a dict: phase_label -> {"total", "warm", "cold", "timeout", "err",
                                     "p50", "p95", "p99", "pmax"}
    """
    results = {}
    with open(path) as f:
        lines = f.readlines()

    i = 0
    while i < len(lines):
        m = re.match(
            r'^(C\d+-\w+): total=(\d+) warm=(\d+) cold=(\d+) timeout=(\d+) err=(\d+)',
            lines[i].strip()
        )
        if m:
            label = m.group(1)
            entry = {
                "total":   int(m.group(2)),
                "warm":    int(m.group(3)),
                "cold":    int(m.group(4)),
                "timeout": int(m.group(5)),
                "err":     int(m.group(6)),
                "p50": None, "p95": None, "p99": None, "pmax": None,
            }
            # next line may have percentiles
            if i + 1 < len(lines):
                pm = re.search(
                    r'P50=([\d.]+)ms.*P95=([\d.]+)ms.*P99=([\d.]+)ms.*max=([\d.]+)ms',
                    lines[i + 1]
                )
                if pm:
                    entry["p50"]  = float(pm.group(1))
                    entry["p95"]  = float(pm.group(2))
                    entry["p99"]  = float(pm.group(3))
                    entry["pmax"] = float(pm.group(4))
            results[label] = entry
        i += 1
    return results


def parse_resource_csv(path):
    """
    Returns a dict:
      "elapsed_s"    -> list[float]   (seconds from first sample)
      "rss_total_mb" -> list[float]
      "worker_count" -> list[int]
      "cpu_pct"      -> list[float]
    """
    rows = []
    with open(path, newline="") as f:
        reader = csv.DictReader(f)
        for row in reader:
            rows.append(row)

    if not rows:
        return {}

    fmt = "%H:%M:%S"
    t0 = datetime.strptime(rows[0]["timestamp"], fmt)

    elapsed, rss, workers, cpu = [], [], [], []
    for row in rows:
        t  = datetime.strptime(row["timestamp"], fmt)
        dt = (t - t0).total_seconds()
        if dt < 0:
            dt += 86400          # midnight rollover guard
        elapsed.append(dt)
        rss.append(float(row["rss_total_mb"]))
        workers.append(int(row["worker_count"]))
        cpu.append(float(row["cpu_gateway_pct"]))

    return {"elapsed_s": elapsed, "rss_total_mb": rss,
            "worker_count": workers, "cpu_pct": cpu}


# ---------------------------------------------------------------------------
# Load all data
# ---------------------------------------------------------------------------

test_data     = {}   # method -> phase_dict
resource_data = {}   # method -> resource_dict

for method, exp_dir in EXPERIMENTS.items():
    base = os.path.join(DATA_ROOT, exp_dir)
    test_data[method]     = parse_test_log(os.path.join(base, "test.log"))
    resource_data[method] = parse_resource_csv(os.path.join(base, "resource.csv"))


# ---------------------------------------------------------------------------
# Figure 1 — Spike Cold Starts: grouped bar chart
# ---------------------------------------------------------------------------

fig1, ax1 = plt.subplots(figsize=(10, 5))

methods  = list(EXPERIMENTS.keys())
n_m      = len(methods)
bar_w    = 0.18
x        = np.arange(N_CYCLES)

for idx, method in enumerate(methods):
    cold_vals = [
        test_data[method].get(f"{c}-Spike", {}).get("cold", 0)
        for c in CYCLES
    ]
    offset = (idx - (n_m - 1) / 2) * bar_w
    bars = ax1.bar(x + offset, cold_vals, bar_w,
                   label=method, color=COLORS[method], edgecolor="white", linewidth=0.5)
    # value labels on bars
    for bar, v in zip(bars, cold_vals):
        if v > 0:
            ax1.text(bar.get_x() + bar.get_width() / 2, bar.get_height() + 0.5,
                     str(v), ha="center", va="bottom", fontsize=8)

ax1.set_xlabel("Cycle", fontsize=12)
ax1.set_ylabel("Cold Starts during Spike Phase", fontsize=12)
ax1.set_title("Cold Starts per Spike Phase — 4 Baselines × 4 Cycles\n"
              "(lower is better; cold = RTT > 700 ms)", fontsize=12)
ax1.set_xticks(x)
ax1.set_xticklabels([f"C{i+1}-Spike\n(150 req)" for i in range(N_CYCLES)])
ax1.set_ylim(0, 48)
ax1.legend(loc="upper right", fontsize=10)
ax1.grid(axis="y", linestyle="--", alpha=0.4)
ax1.spines[["top", "right"]].set_visible(False)

fig1.tight_layout()
out1 = os.path.join(SCRIPT_DIR, "fig1_spike_cold_starts.png")
fig1.savefig(out1, dpi=150)
print(f"Saved: {out1}")
plt.close(fig1)


# ---------------------------------------------------------------------------
# Figure 2 — Worker Count Time Series
# ---------------------------------------------------------------------------

fig2, ax2 = plt.subplots(figsize=(12, 4))

for method in methods:
    rd = resource_data[method]
    if not rd:
        continue
    ax2.plot(rd["elapsed_s"], rd["worker_count"],
             label=method, color=COLORS[method], linewidth=1.5, alpha=0.9)

ax2.set_xlabel("Elapsed Time (s)", fontsize=12)
ax2.set_ylabel("Live Worker Count", fontsize=12)
ax2.set_title("Worker Count over Experiment Duration — 4 Baselines\n"
              "(sampled every 1 s by resource_monitor.py)", fontsize=12)
ax2.legend(loc="upper right", fontsize=10)
ax2.grid(linestyle="--", alpha=0.3)
ax2.spines[["top", "right"]].set_visible(False)

fig2.tight_layout()
out2 = os.path.join(SCRIPT_DIR, "fig2_worker_count.png")
fig2.savefig(out2, dpi=150)
print(f"Saved: {out2}")
plt.close(fig2)


# ---------------------------------------------------------------------------
# Figure 3 — Pareto Scatter: avg RSS vs avg cold starts per spike
# ---------------------------------------------------------------------------

fig3, ax3 = plt.subplots(figsize=(7, 5))

pareto_data = {}
for method in methods:
    rd = resource_data[method]
    avg_rss = np.mean(rd["rss_total_mb"]) if rd else 0

    spike_colds = [
        test_data[method].get(f"{c}-Spike", {}).get("cold", 0)
        for c in CYCLES
    ]
    avg_cold = np.mean(spike_colds)

    pareto_data[method] = (avg_rss, avg_cold)

for method, (x_rss, y_cold) in pareto_data.items():
    ax3.scatter(x_rss, y_cold, s=180, color=COLORS[method],
                zorder=5, edgecolors="white", linewidth=1.5)
    offsets = {
        "EWMA+CUSUM": (-120, -6),
        "Reactive":   (15,   4),
        "Static-15":  (-60, -8),
        "ARIMA":      (15,   4),
    }
    dx, dy = offsets.get(method, (15, 4))
    ax3.annotate(method, (x_rss, y_cold),
                 xytext=(x_rss + dx, y_cold + dy),
                 fontsize=10, color=COLORS[method], fontweight="bold",
                 arrowprops=dict(arrowstyle="-", color=COLORS[method], lw=0.8))

ax3.set_xlabel("Average Total RSS (MB)", fontsize=12)
ax3.set_ylabel("Avg Cold Starts per Spike Phase", fontsize=12)
ax3.set_title("Pareto Trade-off: Memory vs Cold-Start Rate\n"
              "(closer to bottom-left is better)", fontsize=12)
ax3.grid(linestyle="--", alpha=0.3)
ax3.spines[["top", "right"]].set_visible(False)

fig3.tight_layout()
out3 = os.path.join(SCRIPT_DIR, "fig3_pareto.png")
fig3.savefig(out3, dpi=150)
print(f"Saved: {out3}")
plt.close(fig3)

print("\nAll figures generated successfully.")
