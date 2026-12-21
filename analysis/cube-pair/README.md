# Cube-pair pruning for trace −2 B1 (ASTRA proposal) — evaluation

**Status: experimental, not enabled anywhere.** `enum_q.c` in `muse-resume/pipeline/` is
unchanged; the patch lives here as `cube-pair.patch` and is only applied in a scratch
build by `bench/setup.sh`.

## What it is

ASTRA ([astra/ASTRA-central.md](astra/ASTRA-central.md)) proposes testing both cube-root
factor orders as soon as a coefficient is fixed, and requiring the same two integers
Q(0), Q(1) to work across several energy bounds once four coefficients remain.
`cube-pair.patch` implements this in `enum_q.c` as `cp_prepare` / `cp_cut`:

- active only for `MODE_B1`, trace −2, 13 ≤ t ≤ 17, 4 ≤ L ≤ 7, with the endpoint dual on
  (the B1 default);
- runs before `ed_cut` at depth n < t and at depth 1;
- floating-point, 2×4 charge grid, cut when `value < -1e-5`;
- `ENUM_Q_CUBE_PAIR=1` counts hits only (prints `cube_pair_<depth>=` on stderr),
  `ENUM_Q_CUBE_PAIR=2` prunes; unset = baseline behaviour.

The rest of `astra/` is ASTRA's bundle as delivered (sample, scripts, CSVs, kernel note).

## Results

All runs: B1, trace −2, t = 13, d = 1, `-O3 -fno-math-errno -march=native`, nice 19.

**1. ASTRA's own checks replay exactly.** `check_sample.py` (24,293 checked, 16,073
excluded), `check_positive.py`, `test_tail.py` (140 projection checks), `compare.py`,
`joint.py` all pass; regenerated `exact.csv`, `positive.csv`, `compare.csv`, `joint.csv`
and `survivors.json` are byte-identical to the shipped ones.

**2. Patch applies and builds cleanly** against the pinned `enum_q.c` (d4c81b5; CRLF must
be stripped first), no `-Wall` warnings.

**3. Fixed 60 s on 8 heavy subtasks** (`bench/heavy60.py 60 2 40` →
[results/fixed60s.jsonl](results/fixed60s.jsonl)). B1 t=13 subtasks are bimodal: either
< 10k nodes or > 30 s; the 2 heaviest-looking per L were used. Node throughput is about the
same; cube-pair cuts largely *replace* endpoint-dual cuts (ed prunes drop from ~3–7 M to
~0.6 M while cube-pair fires 1–7 M times), so raw hit counts overstate the net gain.

**4. Run to completion, outputs compared** (`bench/parity.py results/fixed60s.jsonl 40` →
[results/parity.jsonl](results/parity.jsonl)). Window per subtask: e1 fixed, e2 = baseline
cursor, 41 values of e3. Both builds run sequentially; CPU from `os.wait4`.

| L | nodes Δ | CPU Δ |
|---|---|---|
| 4 | −14%, −34% | −13%, −32% |
| 5 | −23%, −28% | −24%, −29% |
| 6 | −35%, −40% | −35%, −38% |
| 7 | −54%, −59% | −54%, −61% |
| **total** | **−37.2%** | **−37.1%** (186 s → 117 s) |

Output sets identical in all 8 windows (0 lost, 0 extra; one window has 76 outputs).
Cost per node is unchanged (~8–14 µs), so the saving is purely from the smaller tree, and
it grows with L.

## Caveats — why this is not switched on

1. **Not certified.** The cut is floating point with a fixed −1e-5 margin (ASTRA says so
   too). The search is a completeness proof; an unsound cut would silently drop a
   polynomial. Identical outputs on these windows are evidence, not proof.
2. **Narrow coverage.** Only t = 13, d = 1, B1, small windows near current resume
   cursors — no whole subtask or task, nothing at t = 14–17.
3. **Checkpoint mixing.** Enabling it changes the tree; a task should run entirely with
   or without it. Shipping it should bump `ENUM_Q_VERSION` so the safe updater holds
   nodes with in-flight tasks.

## Suggested next steps

1. Parity on whole subtasks / a whole t = 13 task (baseline vs `=2`) on a cheap node;
   require identical survivor sets.
2. Make the cut exact (rational or outward-rounded interval arithmetic), or record the
   float margin as an explicit assumption in the proof notes.
3. Then ship behind the env flag, off by default, with an `ENUM_Q_VERSION` bump.

## Reproduce

```bash
cd analysis/cube-pair
bash bench/setup.sh ~/abench                       # scratch build, repo untouched
ABENCH=~/abench python3 bench/heavy60.py 60 2 40 > /tmp/fixed60s.jsonl
ABENCH=~/abench python3 bench/parity.py results/fixed60s.jsonl 40
# ASTRA's checks (python3 + mpmath/sympy), run from a copy of astra/:
for s in check_sample check_positive test_tail compare joint; do python3 $s.py; done
```
