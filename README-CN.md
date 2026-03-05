# Edge FaaS 冷启动缓解 —— 基于 EWMA + CUSUM 的预测调度

> **语言：** [English](README.md) | 中文版

> [!WARNING]
> 目前并非所有代码文件都已完成整理（例如注释完善、代码结构调整、风格统一等）。部分工作已经进行，但仍有许多尚未完成。所有代码将在学期结束、项目收尾之前整理为一份专业的工程代码。现阶段还有些凌乱，敬请谅解。🙏🙏🙏

> Prof: [Ramesh Govindan](https://govindan.usc.edu)

## Proposal

![](./assets/proposal.png)

**Proposal Report:** [Proposal.pdf](https://ffengc.github.io/edge-faas-cpp/reports/proposal.pdf)

## Check #1

![](./assets/check-1.png)

### #1 — 我们在干嘛

本项目用 C++ 从零构建了一个**裸机 FaaS（函数即服务）工作节点**，专门针对边缘无服务器环境中的**冷启动问题**。

**核心研究问题：** 一个轻量级、O(1) 复杂度的预测启发式算法（EWMA + CUSUM + Little's Law）能否在周期性流量下显著降低冷启动惩罚——同时比 ARIMA 这类重量级时序模型消耗少得多的资源开销？

#### 核心设计原则

- **不用 Kubernetes，不用 Docker。** 采用 OS 级进程原语 + 写时复制（CoW）作为"代理沙盒"。目的是**解耦并精确测量**预测算法本身的开销，避免 KVM/容器层的噪声掩盖真实数据。这是导师指出 Firecracker 问题后的方法论调整：我们测的是控制面，不是数据面隔离技术。
- **Reactor 与 DispatchPool 严格分离。** epoll 事件循环永不阻塞；所有 UDS I/O 全部下沉到 64 线程的 `DispatchPool`。预测器与事件循环同线程运行，零竞争。
- **简单优先。** EWMA + CUSUM 均为 O(1) 时间和空间复杂度。我们主张这对周期性 IoT 流量已经足够，并计划用 Pareto 曲线（延迟 vs. 内存开销）与 ARIMA 正面交锋来证明这一点。

#### 系统架构



---

### #2 — 目前完成了什么

#### 已完成（系统核心，全部跑通）

| 模块 | 文件 | 状态 |
|---|---|---|
| C++ Epoll Reactor（ET 模式，非阻塞） | `tcp_server.hpp` | ✅ 完成 |
| 64 线程 DispatchPool（所有阻塞 I/O 在此） | `DispatchPool.hpp` | ✅ 完成 |
| WorkerPool：fork + 缩容清道夫线程 | `WorkerPool.hpp` | ✅ 完成 |
| Predictor：EWMA + CUSUM + Little's Law | `Predictor.hpp` | ✅ 完成 |
| 动态 T 反馈（`UpdateServiceTime`） | `web_server.hpp` | ✅ 完成 |
| Python Worker（模拟 T=500ms AI 推理） | `worker.py` | ✅ 完成 |
| 两轮对比测试 + Drain 阶段 | `load_tester.py` | ✅ 完成 |

#### 还没做的（距离论文级评估的差距）

| 缺项 | 类型 | 优先级 |
|---|---|---|
| **ARIMA 基线**（Python `statsmodels`） | 代码 + 实验 | 🔴 高——导师明确要求 |
| **Reactive 基线**（关掉预测器，只走冷启动兜底） | 代码 + 实验 | 🔴 高——最坏情况对比，必须有 |
| **Static 基线**（固定 N 个 worker，不扩缩容） | 代码 + 实验 | 🟡 中——Pareto 曲线需要 |
| **内存 / CPU 开销测量** | 实验 | 🔴 高——Pareto 曲线的核心数据 |
| **预测器推理延迟测量** | 实验 | 🟡 中——证明 EWMA/CUSUM 远快于 ARIMA |
| **CloudLab 裸机测试** | 环境 | 🟡 中——本机 loopback 没有真实网络噪声 |
| **周期性突发流量 workload（wrk）** | 实验 | 🟡 中——Proposal 中承诺用 wrk |

---

### #3 — 测试结果与心路历程

#### 第一阶段 — V1.0：压力不够，结果无意义

**日志：`test_20260303_013519.log`**

V1.0 时 Python worker 处理的是 1×1 像素的图片，服务时间 T ≈ 0.001s。T 这么小，Little's Law 算出来的结果是 `N = ⌈60 × 0.001⌉ + 1 = 2`，哪怕流量到了 60 RPS，2 个 worker 就够用了。预测器根本没有扩容的必要，冷启动从来不会发生。

更关键的问题是：**当时还没做缩容（Scale-Down）**。Cycle 1 期间 fork 出来的 worker 一直活着，Cycle 2 开始时进程池已经是满的，当然没有冷启动——这和 EWMA 预测没有任何关系，是因为 worker 从来没死过。

**结果：** P50=1.4ms，P95=1.7ms，P99=2.1ms，0 次冷启动。看起来很完美，实际上毫无意义。

> **根因：** T 太小 → N 永远是 2 → 预测器无效。没有缩容 → Cycle 1 给 Cycle 2 免费"预热"了。

---

#### 第二阶段 — 阈值 Bug：全部被标为 COLD

**日志：`test_20260303_022336.log`、`test_20260303_022743.log`**

在 `worker.py` 里加了 `time.sleep(0.5)` 之后（T=500ms），热路径延迟变成了约 502ms。但 `load_tester.py` 里的冷热判断阈值还是 `rtt > 500`——每个热请求（502ms）都被判为 COLD，结果 100% COLD，0 次温热。

修复方案：把阈值改为 **700ms**（热路径 ~502ms 和冷路径 ~800ms 的中点）。

---

#### 第三阶段 — V2.0：参数校准，真实结果

**日志：`test_20260303_220742.log`**

修复阈值（700ms）、添加缩容（idle_timeout=6s）、在两轮之间加入 8 秒 drain 阶段（确保清道夫线程把所有 worker 都杀掉）后，得到了有意义的实验数据：

| 阶段 | 总计 | WARM | COLD | P50 | P99 |
|---|---|---|---|---|---|
| C1-Warmup（2 RPS，10s） | 20 | 18 | 2 | 503 ms | 806 ms |
| C1-Spike（30 RPS，5s） | 150 | 55 | 95 | 801 ms | 806 ms |
| C1-Cooldown（2 RPS，6s） | 12 | 12 | 0 | 502 ms | 504 ms |
| **[Drain：8s 零流量——清道夫杀掉所有 worker]** | | | | | |
| C2-Warmup（2 RPS，5s） | 10 | 8 | 2 | 515 ms | 812 ms |
| C2-Spike（30 RPS，5s） | 150 | **64** | **86** | 801 ms | 804 ms |

**核心对比——仅看 Spike 阶段：**
- C1-Spike：55 热 / 95 冷 → **热命中率 37%**
- C2-Spike：64 热 / 86 冷 → **热命中率 43%**
- **冷启动减少：−9.5%**

**为什么 Cycle 2 会好一点？** C1 Spike 结束后，EWMA 爬升到约 15 RPS，经过 Cooldown 和 Drain 衰减到约 2.9。Little's Law 给出 `⌈2.9 × 0.5⌉ + 1 = 3` 个 worker——比 C1 Warmup 时多 1 个。这个多出来的预热 worker 贡献了 C2 Spike 的那额外 +9 次热命中。

**为什么提升幅度不大？** CUSUM 是**反应式的，不是预测式的**：它在 Spike 第 2 秒才触发，而新 worker 需要 0.9s 冷启动，所以 CUSUM 的扩容对 Spike 阶段几乎来不及生效。Spike 阶段的改善主要来自 EWMA 记忆在 Warmup 阶段多预热了 1 个 worker，而不是 CUSUM 预见了流量峰值。根本上，30 RPS × 0.5s = 需要 15 个并发 worker，我们只预热了约 3 个，差距太大。

---

### #4 — 接下来要完成的事

要达到论文级别的评估，按优先级顺序需要：

1. **实现基线策略** —— Reactive（无预测器）、Static（固定 N）、ARIMA（Python `statsmodels`）。没有这三条基线，就没有 Pareto 曲线，也就没有论文 Claim 的落脚点。
2. **测量开销** —— 各策略的 CPU 利用率和内存占用。这是与 ARIMA 区分的那条坐标轴。
3. **CloudLab 裸机部署** —— 真实的裸机节点 + 真实网络延迟。本机 loopback 结果干净，但不能代表边缘场景。

---

### 构建与运行

```bash
# 依赖
pip install Pillow

# 编译
make clean && make

# 运行服务（端口 8080）
./server

# 运行两轮对比测试
python3 load_tester.py
```

**日志输出：** `logs/test_<时间戳>.log`

---

## 文件索引

| 文件 | 作用 |
|---|---|
| `tcp_server.hpp` | Epoll 反应器。ET 模式，非阻塞。`__connection_map` 互斥锁保护。 |
| `web_server.hpp` | 业务逻辑层。持有 WorkerPool + Predictor + DispatchPool。每秒统计 RPS。 |
| `WorkerPool.hpp` | 进程池。fork + 清道夫线程（闲置 > 6s 发送 SIGKILL）。 |
| `Predictor.hpp` | EWMA + CUSUM + Little's Law。通过 `UpdateServiceTime()` 动态更新 T。 |
| `DispatchPool.hpp` | 64 线程池。所有阻塞式 UDS connect/send/recv 都在这里。 |
| `worker.py` | Python FaaS worker。Unix socket。模拟 500ms AI 推理延迟。 |
| `load_tester.py` | 两轮对比测试。含 Drain 阶段。冷热阈值 = 700ms。 |