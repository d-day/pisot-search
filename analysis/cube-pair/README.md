# Cube-pair pruning for trace −2 `B1` (ASTRA proposal) — evaluation

This folder holds the evaluation and test-run harness for ASTRA's cube-pair pruning cut in `enum_q.c`.\
Status: **experimental, for test runs only.**

The cut stays off unless `ENUM_Q_CUBE_PAIR` is set, and `worker.py` refuses proof work while it is active.\
With it unset, `enum_q` gives byte-identical output to the prior build; `cube-pair.patch` and `bench/` remain as originally delivered.

## Terms

These short names appear in the cut settings and benchmark results below.

| Term | Meaning |
| :--- | :--- |
| Cube-pair cut | Pruning check (`cp_prepare` / `cp_cut`) testing cube-root factor orders and joint `Q(0), Q(1)` bounds. |
| `MODE_B1` | Case `B` with $\delta = 1$ (forced root at $z = -1$, no forced root at $z = 1$). |
| Endpoint dual (`ed_cut`) | Existing B1 pruning cut that runs right after `cp_cut`. |
| Shadow ledger | Per-run `shadow_ledger.jsonl` recording subtask attempts, node counts, and `enum_sec`. |

## What it is

ASTRA ([`astra/ASTRA-central.md`](astra/ASTRA-central.md)) proposes testing both cube-root factor orders as soon as a coefficient is fixed and requiring one integer pair `Q(0), Q(1)` to satisfy multiple energy bounds once four coefficients remain.\
The rest of `astra/` is ASTRA's original bundle (sample, scripts, CSVs, kernel note).

| Property | Value |
| :--- | :--- |
| Implementation | `cube-pair.patch` adds `cp_prepare` and `cp_cut` to `enum_q.c`. |
| Scope | Active only for `MODE_B1`, trace −2, $13 \le t \le 17$, $4 \le L \le 7$, with endpoint dual on (the `B1` default), never in S-mode. |
| Placement | Runs before `ed_cut` at depth $n < t$ and at depth `1`. |
| Arithmetic | Floating-point `2×4` charge grid; prunes when `value < -1e-5`. |
| `ENUM_Q_CUBE_PAIR=1` | Counts hits only (prints `cube_pair_<depth>=` on `stderr`). |
| `ENUM_Q_CUBE_PAIR=2` | Prunes matching subtrees; unset restores baseline behaviour. |

## Results

All benchmarks ran on `B1`, trace −2, $t = 13$, $\delta = 1$, compiled with `-O3 -fno-math-errno -march=native` at `nice 19`.

| Check | Command / scope | Outcome |
| :--- | :--- | :--- |
| 1. ASTRA replay | `check_sample.py` (24,293 checked, 16,073 excluded), `check_positive.py`, `test_tail.py` (140 projections), `compare.py`, `joint.py` | All pass; regenerated `exact.csv`, `positive.csv`, `compare.csv`, `joint.csv`, and `survivors.json` are byte-identical to shipped copies. |
| 2. Patch & build | Pinned `enum_q.c` (`d4c81b5`, after stripping CRLF) | Applies and compiles cleanly with zero `-Wall` warnings. |
| 3. Fixed 60 s (8 heavy subtasks) | `bench/heavy60.py 60 2 40` → [`results/fixed60s.jsonl`](results/fixed60s.jsonl) (2 heaviest-looking per `L`; `B1` `t=13` subtasks are bimodal: `< 10k` nodes or `> 30 s`) | Node throughput unchanged; cube-pair largely replaces `ed_cut` (endpoint-dual drops from ~3–7 M to ~0.6 M while cube-pair fires 1–7 M times), so raw hit counts overstate net gain. |
| 4. Parity windows | `bench/parity.py results/fixed60s.jsonl 40` → [`results/parity.jsonl`](results/parity.jsonl) (`e1` fixed, `e2` = cursor, 41 `e3` values; sequential; CPU via `os.wait4`) | Identical output sets on all 8 windows (0 lost, 0 extra; one window has 76 outputs); ~8–14 µs/node unchanged, so all savings come from smaller trees. |

### Parity benchmark by `L`

Savings grow steadily with `L`, reaching over 54% at `L = 7`.

| `L` | Nodes Δ | CPU Δ |
| :--- | :--- | :--- |
| `4` | −14%, −34% | −13%, −32% |
| `5` | −23%, −28% | −24%, −29% |
| `6` | −35%, −40% | −35%, −38% |
| `7` | −54%, −59% | −54%, −61% |
| **Total** | **−37.2%** | **−37.1%** (186 s → 117 s) |

## Caveats — why this is not switched on

Three gaps block enabling the cut on proof nodes today.

| # | Caveat | Why it matters |
| :--- | :--- | :--- |
| 1 | Not certified | Uses floating point with a fixed `-1e-5` margin (noted by ASTRA); an unsound cut would silently drop a polynomial, and window parity is evidence rather than proof. |
| 2 | Narrow coverage | Tested only on `t=13`, `d=1`, `B1` windows near resume cursors — no whole task and nothing at `t=14..17`. |
| 3 | Checkpoint mixing | Enabling changes the search tree, so a task must run uniformly with or without it; shipping requires bumping `ENUM_Q_VERSION` so `update.sh` holds in-flight tasks. |

## Suggested next steps

Follow this order before proposing the cut for proof work.

1. **Whole-task parity:** run baseline vs `ENUM_Q_CUBE_PAIR=2` on whole `t=13` subtasks/tasks on a cheap node and require identical survivor sets.
2. **Certify or document:** convert the cut to exact rational/interval arithmetic, or document the float margin explicitly in the proof assumptions.
3. **Ship off by default:** bump `ENUM_Q_VERSION`, keep it behind the env flag, and get Drew's approval before enabling on proof nodes.

## Measuring it in a test run

Run two test runs on the same cells (`ENUM_Q_CUBE_PAIR` unset vs `=2`), both with `--caps-mode certified` so the cell filter applies.

| Guardrail | Behaviour |
| :--- | :--- |
| Switch | `ENUM_Q_CUBE_PAIR=1` counts; `=2` prunes (only `B1`, trace −2, `13 <= t <= 17`, `4 <= L <= 7`, non-S-mode). |
| Proof lock | `worker.py` refuses to start without `--test-run` while set, and refuses to resume a test run with mismatched `ENUM_Q_*` settings. |
| Telemetry | Every `ENUM_Q_*` flag is saved in `run.json` and `run_start`; each `subtask_attempt` records `cube_pair: {mode, cuts}`. |
| Cell filter | `analysis/only_cells.py` builds a `PISOT_EXCLUSIONS` file restricting work to named cells. |
| Multi-node runs | Give every node in a run identical `ENUM_Q_CUBE_PAIR` in `node.env` (never on proof nodes); first node pins settings in the queue; sum `enum_sec` and `nodes` per cell from `shadow_ledger.jsonl` rather than wall time. |

Single-machine comparison commands:

```bash
python3 analysis/only_cells.py --t-min 13 --t-max 13 B13.1.5 > /tmp/only.json
for run in cp-off cp-on; do
  D=$HOME/pisot-data/speculative/$run; mkdir -p $D
  env PISOT_EXCLUSIONS=/tmp/only.json PISOT_MODE=speculative \
      $( [ $run = cp-on ] && echo ENUM_Q_CUBE_PAIR=2 ) \
    python3 muse-resume/pipeline/worker.py --test-run $run --t-min 13 --t-max 13 \
      --caps-mode certified --results-file $D/results.jsonl --ckpt-dir $D/ckpt
done
python3 analysis/check_test_run.py --run-dir $HOME/pisot-data/speculative/cp-on \
    --ledger $HOME/pisot-data/speculative/cp-off/results.jsonl --strict
```

The check must report identical survivors.\
Compare total `enum_sec` and `nodes` summed over `subtask_attempt` events in each run's `shadow_ledger.jsonl`.

## Reproduce

Run these commands from `analysis/cube-pair/` to replay the original evaluation without touching tracked files.

```bash
cd analysis/cube-pair
bash bench/setup.sh ~/abench                       # scratch build, repo untouched
ABENCH=~/abench python3 bench/heavy60.py 60 2 40 > /tmp/fixed60s.jsonl
ABENCH=~/abench python3 bench/parity.py results/fixed60s.jsonl 40
# ASTRA's checks (python3 + mpmath/sympy), run from a copy of astra/:
for s in check_sample check_positive test_tail compare joint; do python3 $s.py; done
```
