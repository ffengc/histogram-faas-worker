# Edge FaaS Cold-Start Mitigation via EWMA + CUSUM Prediction

> **Language:** English | [中文版](README-CN.md)

> [!WARNING]
> Not all source files have been fully polished yet (e.g., comments, code structure, and style). Some cleanup work has been done, but much remains. All code will be brought up to professional engineering quality before the end of the semester. Apologies for the current state.🙏🙏🙏

> Prof: [Ramesh Govindan](https://govindan.usc.edu)

## Proposal

![](./assets/proposal.png)

**Proposal Report:** [Proposal.pdf](https://ffengc.github.io/edge-faas-cpp/reports/proposal.pdf)

## Check #1

![](./assets/check-1.png)

### #1 — What We're Doing

This project builds a **clean-slate, bare-metal FaaS (Function-as-a-Service) worker node** from scratch in C++, targeting the **cold-start problem** in edge serverless environments.

**The core research question:** Can a lightweight, O(1) prediction heuristic (EWMA + CUSUM + Little's Law) reduce cold-start penalties in cyclic workloads — while consuming far less overhead than heavyweight time-series models like ARIMA?

#### Key Design Principles

- **No Kubernetes, no Docker.** OS-level process primitives + Copy-on-Write as a "proxy sandbox." The goal is to *decouple and precisely measure* our prediction algorithm's overhead without KVM/container noise masking the signal. This is a methodological adjustment made after the advisor raised the Firecracker question: we are measuring the control plane, not reinventing data-plane isolation technology.
- **Strict Reactor / DispatchPool separation.** The epoll event loop never blocks; all UDS I/O is offloaded to a 64-thread `DispatchPool`. The predictor runs on the same thread as the event loop with zero contention.
- **Simplicity-first.** EWMA + CUSUM run in O(1) time and O(1) memory. We claim this is sufficient for cyclic IoT workloads and intend to prove it against ARIMA on a Pareto (latency vs. memory) curve.

#### Architecture

---

### #2 — Completion Status

#### Implemented (Core System — All Running)

| Module | File | Status |
|---|---|---|
| C++ Epoll Reactor (ET mode, non-blocking) | `tcp_server.hpp` | ✅ Done |
| 64-thread DispatchPool (all blocking I/O here) | `DispatchPool.hpp` | ✅ Done |
| WorkerPool: fork + scale-down scavenger thread | `WorkerPool.hpp` | ✅ Done |
| Predictor: EWMA + CUSUM + Little's Law | `Predictor.hpp` | ✅ Done |
| Dynamic T feedback (`UpdateServiceTime`) | `web_server.hpp` | ✅ Done |
| Python Worker (simulates T=500ms AI inference) | `worker.py` | ✅ Done |
| Two-cycle comparison test + drain phase | `load_tester.py` | ✅ Done |

#### Not Yet Done (Gap to Paper-Level Evaluation)

| Missing Item | Type | Priority |
|---|---|---|
| **ARIMA baseline** (Python `statsmodels`) | Code + Experiment | 🔴 High — explicitly requested by advisor |
| **Reactive baseline** (predictor disabled, cold fallback only) | Code + Experiment | 🔴 High — needed to show worst case |
| **Static baseline** (fixed N workers, no scaling) | Code + Experiment | 🟡 Medium — needed for Pareto curve |
| **Memory / CPU overhead measurement** | Experiment | 🔴 High — core data for Pareto curve |
| **Predictor inference latency measurement** | Experiment | 🟡 Medium — proves EWMA/CUSUM << ARIMA |
| **CloudLab bare-metal testing** | Environment | 🟡 Medium — loopback has no network noise |
| **Cyclic bursty workload with `wrk`** | Experiment | 🟡 Medium — proposal uses wrk, not Python script |

---

### #3 — Test Journey & Results

#### Phase 1 — V1.0: Trivial Workload (Misleading "Perfect" Results)

**Log: `test_20260303_013519.log`**

In V1.0, the Python worker processed a 1×1 pixel image — service time T ≈ 0.001s. With such a tiny T, Little's Law gives `N = ⌈60 × 0.001⌉ + 1 = 2` workers even at peak 60 RPS. The predictor never needed to scale beyond N=2, so cold starts never occurred. Worse, **scale-down was not yet implemented**: workers forked in Cycle 1 stayed alive forever, so Cycle 2 trivially had zero cold starts — not because of EWMA memory, but because workers were never killed.

**Result:** P50=1.4ms, P95=1.7ms, P99=2.1ms, 0 cold starts. Looks great, means nothing.

> **Root cause of the misleading result:** T was too small → N was always 2 → predictor was irrelevant. No scale-down meant Cycle 1 "pre-warmed" Cycle 2 for free.

---

#### Phase 2 — Threshold Bug: Everything Classified as COLD

**Logs: `test_20260303_022336.log`, `test_20260303_022743.log`**

After adding `time.sleep(0.5)` to the worker (T=500ms), the warm path latency became ~502ms. The cold-start threshold in `load_tester.py` was still set at `rtt > 500` — so every warm request (502ms) was classified as COLD. 100% COLD across all phases. The fix was to set the threshold at **700ms**, the midpoint between the warm path (~502ms) and the cold fallback (~800ms).

---

#### Phase 3 — V2.0: Properly Calibrated Experiment

**Log: `test_20260303_220742.log`**

With T=500ms, threshold=700ms, idle_timeout=6s, and an 8-second drain phase between cycles to force the scavenger to kill all workers:

| Phase | Total | WARM | COLD | P50 | P99 |
|---|---|---|---|---|---|
| C1-Warmup  (2 RPS, 10s) | 20 | 18 | 2 | 503 ms | 806 ms |
| C1-Spike   (30 RPS, 5s) | 150 | 55 | 95 | 801 ms | 806 ms |
| C1-Cooldown (2 RPS, 6s) | 12 | 12 | 0 | 502 ms | 504 ms |
| **[Drain: 8s zero traffic — scavenger kills all workers]** | | | | | |
| C2-Warmup  (2 RPS, 5s) | 10 | 8 | 2 | 515 ms | 812 ms |
| C2-Spike   (30 RPS, 5s) | 150 | **64** | **86** | 801 ms | 804 ms |

**Key comparison — spike phase only:**
- C1-Spike: 55 warm / 95 cold → **37% warm hit rate**
- C2-Spike: 64 warm / 86 cold → **43% warm hit rate**
- **Cold-start reduction: −9.5%**

**What caused the improvement?** After C1's spike, EWMA climbs to ~15 RPS. During cooldown it decays to ~2.9 by C2-Warmup. Little's Law gives `⌈2.9 × 0.5⌉ + 1 = 3` workers — one more than in C1's warmup. That extra pre-warmed worker accounts for the +9 warm hits in C2's spike.

**Why is the improvement modest?** CUSUM is reactive, not predictive: it fires at second 2 of the spike, but new workers need 0.9s to warm up. Most spike improvement comes from EWMA memory during warmup, not CUSUM during the spike itself. The real bottleneck is that 30 RPS × 0.5s = 15 concurrent workers needed, but we only pre-warm ~3. The system simply doesn't have enough workers during a steep spike.

---

### #4 — Next Steps

To reach paper-quality evaluation, three things are needed in order of priority:

1. **Implement baselines** — Reactive (no predictor), Static (fixed N), and ARIMA (Python `statsmodels`). Without these, we have no Pareto curve and no paper claim.
2. **Measure overhead** — CPU and memory footprint of each policy. This is the axis that differentiates us from ARIMA.
3. **CloudLab deployment** — Real bare-metal nodes with real network latency. Loopback measurements are clean but don't represent edge conditions.

---

### Build & Run

```bash
# Dependencies
pip install Pillow

# Build
make clean && make

# Run server (port 8080)
./server

# Run two-cycle comparison test
python3 load_tester.py
```

**Log output:** `logs/test_<TIMESTAMP>.log`

---

## File Index

| File | Role |
|---|---|
| `tcp_server.hpp` | Epoll reactor. ET mode, non-blocking. `__connection_map` mutex-protected. |
| `web_server.hpp` | Business logic. Owns WorkerPool + Predictor + DispatchPool. Counts RPS/s. |
| `WorkerPool.hpp` | Process pool. Fork + scavenger thread (SIGKILL idle > 6s). |
| `Predictor.hpp` | EWMA + CUSUM + Little's Law. Dynamic T via `UpdateServiceTime()`. |
| `DispatchPool.hpp` | 64-thread pool. All blocking UDS connect/send/recv lives here. |
| `worker.py` | Python FaaS worker. Unix socket. Simulates 500ms AI inference. |
| `load_tester.py` | Two-cycle benchmark. Drain phase. Cold threshold = 700ms. |
