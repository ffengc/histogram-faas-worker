# figures/pre/ — provenance manifest

All figures used in the 2026-04 CSCI-599 class presentation.
Each figure is regenerated from raw project data by the script listed below
(scripts live one directory up, in `figures/`). Old pre-sweep-#3 figures are
archived in `figures/legacy/`.

| Slide | File (.png / .pdf) | Script | Data source | Kind |
|------:|---|---|---|---|
|   5  | `slide05_cow.{png,pdf}`       | `figures/plot_cow.py`        | Hand-measured CoW cold-start latency (900 ms naive vs 100 ms CoW fork) — see `worker.py` simulated cold start + `server.log` "Worker N ready (CoW fork)" lines | illustrative bar chart |
|   6  | `slide06_rps_cusum.{png,pdf}` | `figures/plot_rps_cusum.py`  | `logs/sweep_20260418_233945/warmup_35s_ewma/server.log` — 90 predictor ticks, 11 SPIKE DETECTED events; CUSUM trajectory reconstructed (drift=5, threshold=8) and verified against logged alarm values (all within 0.01) | real-data trace |
|   7  | `slide07_workload.{png,pdf}`  | `figures/plot_workload.py`   | Design-parameter visualisation of the Bursty-Ramp 4-cycle workload (see `load_tester.py` phase definitions) | conceptual diagram |
|   8  | `slide08_main_result.{png,pdf}` | `figures/plot_main_result.py` | 5 re-runs on 2026-04-20: `logs/exp_{static_15,ewma_adaptive,ewma,reactive,arima}_20260420_*/` — cold counts parsed from each `load_tester_output.txt` SPIKE COMPARISON table | real-data stacked bars |
|  10  | `slide10_sweep.{png,pdf}`     | `figures/plot_sweep.py`      | sweep #1 (`logs/sweep_20260418_205707/`) for endpoints W=5 s, W=120 s + sweep #3 (`logs/sweep_20260418_233945/`) for interior W=10, 20, 35, 60 s (post adaptive C1 init-bug fix) | real-data line plot |

## Regeneration

```bash
# From project root
python3 figures/plot_cow.py
python3 figures/plot_rps_cusum.py
python3 figures/plot_workload.py
python3 figures/plot_sweep.py
python3 figures/plot_main_result.py
```

## Slide 8 result (2026-04-20 re-run)

| Mode | C1 | C2 | C3 | C4 | Total |
|------|---:|---:|---:|---:|------:|
| Static-15 (over-provisioned) | 0 | 0 | 0 | 0 | **0** |
| Adaptive CUSUM (EWMSD z)     | 0 | 0 | 0 | 0 | **0** |
| Fixed CUSUM (our baseline)   | 0 | 14 | **33** | 0 | **47** |
| Reactive (scale on backlog)  | 20 | 15 | 20 | 12 | **67** |
| ARIMA (smoothed Target)      | 20 | 18 | 31 | 16 | **85** |

**Caveat — single-trial variance**: the Fixed-CUSUM total of 47 is noticeably
higher than the sweep #3 same-config run (total=6). Root cause is a **C3
clock-aliasing event** in this run: the 2 s measurement window sampled
RPS=19 -> 13 -> 27 during the ramp, breaking CUSUM accumulation and
delaying the first SPIKE DETECTED by ~4 s (`server.log` at t=1776671064,
CUSUM=18.24 instead of the expected ~8-10). This is a known failure mode
of fixed-drift CUSUM (same mechanism as the W=120 s aliasing miss in the
sweep), not a bug. The slide script acknowledges single-trial noise.

## Archive

`../legacy/` holds the 2026-04-05 figures (`fig1_spike_cold_starts.png`,
`fig2_worker_count.png`, `fig3_pareto.png`). These are kept only for
historical reference and should not appear in the slides.
