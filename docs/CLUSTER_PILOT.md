# CPU Cluster Pilot & Scalability Guide

## 1. Why a CPU Cluster (and Not a GPU Cluster)?

Your assumption is **100% right**: this pipeline is a textbook **CPU cluster** workload, not a GPU workload.

| Property | `enum_q.c` + `q_search.py` / `pisot_solver.py` | CPU Cluster Fit | GPU Cluster Fit |
| :--- | :--- | :--- | :--- |
| **Control flow** | Deep recursive DFS (`rec`) with 6 early-exit `continue` prunes and variable-length Newton-bisection loops (`0..40` iters) | **Excellent** (high single-thread IPC, branch predictor) | **Poor** (severe warp divergence across threads) |
| **Arithmetic** | Exact `__int128` (`EW_n`, `AU_n`) + IEEE-754 `double` + `log`/`exp` | **Native & fast** | Slow FP64 on consumer GPUs; no native `__int128` |
| **Memory footprint** | **< 5 MB per core** (fits entirely in L1/L2 cache!) | **Zero memory bottleneck** (scales to 64–192 cores/node) | Underutilizes HBM bandwidth |
| **Parallelism** | Embarrassingly parallel across disjoint `(case, t, delta, L)` shards + prefix-split `(E1, E2, E3)` subtasks | **Near-linear scaling** across thousands of CPU cores | Requires full rewrite to BFS/frontier GPU kernel |
| **Post-filtering** | Exact SymPy resultants + LLL (`pisot_solver.py`, `mpmath` 50-digit) | **Native** | Host-CPU bound anyway |

**Bottom line:** High-clock x86-64 / ARM64 CPU nodes (e.g. AMD EPYC, Intel Xeon, AWS `c7a`/`c7i`/`c8g`) give the best nodes/sec per dollar with zero code rewrite.

---

## 2. Quick-Start Pilot Protocol (Single Node → Multi-Node)

### Step 1: Build & Smoke-Test on the Cluster Login / Compute Node

```bash
git clone <repo-url> pisot-trace-minus2
cd pisot-trace-minus2
pip install -r cluster/requirements.txt

# Compile with native CPU flags (use ARCH_FLAGS="-march=x86-64-v3" for heterogeneous clusters)
bash cluster/build_linux.sh
```

This builds `muse-resume/pipeline/enum_q`, verifies `sympy`/`mpmath`, and runs `pisot_solver.py --self-test`.

### Step 2: Run the Automated CPU Scalability Pilot

On an interactive compute node (e.g. `srun --cpus-per-task=16 --mem=8G --pty bash`):

```bash
python3 cluster/pilot_bench.py --cores 1,2,4,8,16 --cluster-cores 256
```

This runs two measurements without touching any trace −2 results or checkpoints:
1. **Pure C weak scaling (`enum_q` on `B8 d1 L4`, `mode=B1`)**: verifies linear throughput (`M nodes/sec/core`) and detects any turbo-boost drop-off or SMT/hyperthreading saturation.
2. **End-to-end `worker.py` strong scaling (isolated trace −1, `D(1)=16`, 222 tasks)**: verifies Python `ThreadPoolExecutor` + subprocess dispatch overhead and confirms exact `420` survivor parity.
3. **Per-$t$ trace −2 clearance & USD cost table (`t = 9..17`)**: combines the measured cluster throughput, $O(t^2)$ per-node scaling, empirical `t = 9` (4.45B nodes) & `t = 10` (~80B nodes) anchors, and geometric growth (`--growth 20.0`) to print estimated billable CPU core-hours, wall time on `--cluster-cores N`, and estimated USD cost (defaults to a Cloud Spot `$0.012/core-hr` .. On-Demand `$0.035/core-hr` range, or pass `--cost-per-core-hour <rate>` for your exact cluster rate).
   - *Note:* Academic/Slurm HPC clusters typically bill in **Service Units / CPU core-hours** rather than dollars (`sacct` / `sbalance`). Cloud clusters (AWS `c7a`/`c7i`, GCP `c3`, Azure) bill per vCPU-hour; because `worker.py` checkpoints atomically every `<= 120s`, **Spot / Preemptible CPU instances** are safe and cut cloud cost by ~65%.

A JSON report is saved to `cluster/pilot_results/pilot_<timestamp>.json` containing all raw timings and the full per-$t$ clearance table.

> **Tip on physical cores vs. SMT/hyperthreads:** `enum_q` is FP64 + branch bound. On most EPYC/Xeon nodes, setting `--workers` to **physical core count** (not 2× SMT threads) maximizes per-core efficiency; `pilot_bench.py` will show the exact knee.

---

## 3. Multi-Node Cluster Execution (Slurm Job Array)

The pipeline is designed for **lock-free horizontal scaling** across nodes on a shared filesystem (NFS / Lustre / GPFS):

- **Deterministic sharding (`--shard I/N`):** Hash-partitions `(case, t, delta, L)` tasks into $N$ disjoint buckets while keeping `A1` and `B0` twins in the **exact same shard** (preserving `qcache` reuse).
- **Zero file collisions:** Each task writes its own `q_search_checkpoint/split_<case>_t<t>_d<delta>_L<L>.json` and `qparts_<key>/*.txt` atomically. Passing `--results-file results_shard_${ID}of${N}.jsonl` gives each array task an isolated output ledger.
- **Preemption / wall-time safety:** Every subtask (`--sub-timeout 120`, typically 1–120 s) is checkpointed atomically on disk. If a Slurm job hits `--time` or gets preempted, resubmitting the exact same shard resumes cleanly with at most ~2 minutes of lost work per core.

### Submitting a Pilot Cluster Run

Edit `cluster/slurm_array.sbatch` (`--array`, `--cpus-per-task`, `NUM_SHARDS`) and submit:

```bash
sbatch cluster/slurm_array.sbatch
```

### Merging & Certifying Results

Once shards finish (or mid-run at any checkpoint):

```bash
cd muse-resume/pipeline

# 1. Atomically merge & deduplicate all shard JSONLs (verifies zero survivor conflicts)
python3 merge_results.py -o q_search_results.jsonl q_search_results.jsonl results_shard_*.jsonl

# 2. Certify any newly discovered AM-GM survivors with exact LLL + interval B&B
python3 pisot_solver.py --check-results

# 3. Print compact progress snapshot
python3 watch_status.py --once
```

---

## 4. Known Cluster Scaling Considerations for $t \ge 10$

1. **Shard granularity vs. stragglers:** At $t = 10$, there are 33 tasks under `caps_mode=certified` (29 remaining: 8 in-progress + 21 not started). A **4- to 8-shard** array (`16–32` cores per shard, `64–256` total cores) balances well without starving shards.
2. **Subtask-level sharding (if scaling past 256 cores on a single $t$):** Currently `--shard` splits at the task `(case, t, delta, L)` level. If you want to throw 500+ cores at a single heavy task (like `A10 d1 L5` or $t = 11$), `enum_q` already accepts exact disjoint prefix ranges `e1lo e1hi e2lo e2hi e3lo e3hi` — a lightweight queue consumer over `split_*.json` subtasks would be the next step.
3. **Algorithmic leverage first:** Because node counts grow ~25–30× per $t$, a **10× pruning improvement** from the Fable optimization pass (`docs/archive/FABLE_OPTIMIZATION_HANDOFF.md`) is worth an entire order of magnitude of cluster bill — run the pilot on $t = 9, 10$ to benchmark hardware throughput, then deploy any verified `v0.4` prunes before scaling to $t \ge 11$.
