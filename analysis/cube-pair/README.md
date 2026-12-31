# Cube-pair pruning for trace −2 B1 (ASTRA proposal) — evaluation

**Status: on by default on the proof path since `ENUM_Q_VERSION = 2`** (`ENUM_Q_CUBE_PAIR=2` in
`RESEARCH_DEFAULTS`, `muse-resume/pipeline/q_search.py`). The `A1B0` form of the cut has been on since
v5 (see below). The text below is the original evaluation, written when the cut was still experimental.

- With it unset, `enum_q` gives byte-identical output to the build before it.
- [Measuring it in a test run](#measuring-it-in-a-test-run) says how to compare runs.
- `cube-pair.patch` and `bench/` are the original evaluation, kept as they were.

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

**5. `enum_q`'s own decisions replay exactly.**

The checks in item 1 test ASTRA's sampler, not the C code.
`replay_c.py` reads every `cp_cut` call from `enum_q` and decides it again with ASTRA's exact rational bound.
The details are in [docs/reviews/T1_tp_fast_and_cube_pair_replay.md](../../docs/reviews/T1_tp_fast_and_cube_pair_replay.md).

- **Trace:** `ENUM_Q_CUBE_PAIR_TRACE=<file>`, read only while `ENUM_Q_CUBE_PAIR` is on, writes one line per call to that file. Output and counters stay the same.
- **Result:** 374,730 calls on four small `t = 13` windows (`L = 4…7`), 228,664 prunes, 0 wrong prunes.
- **Margin:** the kill closest to the boundary has exact value `-6.5e-5`; floating and exact values agree to `1.7e-7` after the code's `F` pad.
- **Control:** a build that cuts at `value < 5` gets 6,544 flagged wrong prunes.

```bash
ENUM_Q_MODE=B1 ENUM_Q_TRACE=2 ENUM_Q_CUBE_PAIR=2 ENUM_Q_CUBE_PAIR_TRACE=/tmp/cp.txt \
  ./enum_q 13 7 43 2 140 140 1204 1204 5840 5842 > /dev/null
python3 replay_c.py /tmp/cp.txt
```

## Caveats — why this is not switched on

1. **Not certified.** The cut is floating point with a fixed −1e-5 margin (ASTRA says so
   too). The search is a completeness proof; an unsound cut would silently drop a
   polynomial. Identical outputs on these windows and the exact replay (item 5) are
   evidence, not proof.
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

## The count-only probe

The probe measures what a wider cube-pair cut would save, without cutting anything.
It answers two questions before any change to what the search excludes: does the cut pay off at `L` of 8 and more, and do more charge pairs or a second kernel order add much.

- **Switch:** `ENUM_Q_CUBE_PAIR_PROBE=1`, off by default. It is a research switch, so proof work refuses it.
- **Scope:** `B1`, trace −2, `t` = 13–17, every `L` ≥ 4. The cut itself stays at `L` = 4–7.
- **Never prunes:** answers and every other counter are the same with it on or off (`analysis/test_cube_pair_probe.py`).
- **Cost:** it evaluates up to 416 bounds per tested node (2 factor cases × 208 picks); on small windows the search took 0–15% longer.

It runs three nested tiers, each a cut that would sit where `cp_cut` sits:

| Tier | Charge pairs | Kernel order |
|---|---|---|
| `0` | the shipped 2 × 4 | `M = 2t` |
| `1` | adds the 10 × 10 grid | `M = 2t` |
| `2` | tier 1's pairs, both orders | adds `M ≈ 4t` |

- **Grid:** `λ, μ` in `{0, 4, 8, 12, 16, 20, 24, 28, 32, 40}`, the list in [astra/ASTRA-central.md](astra/ASTRA-central.md) stage 2.
- **Order:** tier 2 uses the bank member nearest `4t`; `cp_probe_m2` prints its `M`.
- **Counters:** `cp_probe_hits<T>` and `cp_probe_shadow<T>`, explained in [docs/PIECE_QUEUE.md](../../docs/PIECE_QUEUE.md) under "Research counters".
- **Reading them:** `cp_probe_shadow<T>` is the nodes that tier would have saved. Where the cut prunes (`L` = 4–7), tier 0 repeats it, so `cp_probe_shadow0` is `0` and tiers 1 and 2 show only the extra saving.
- **Any charges are sound:** every `λ, μ ≥ 0` and every kernel order gives a valid bound, so the wider tiers need no new mathematics; turning one into a cut still needs an exact replay and Drew's approval (`PROOF-PATH`).

## The count-only probe for `A1B0` and `A0`

This second probe measures what a cube-pair cut in the shared `A1B0` tree and in the `A0` tree would save, without cutting anything.
Those two trees hold most of the `t = 13` search nodes ([`A1B0_PLAN.md`](A1B0_PLAN.md)).
The bound is ASTRA's [`astra_a/kernel_a.md`](astra_a/kernel_a.md) §2, reviewed in [`astra_a/REVIEW.md`](astra_a/REVIEW.md).

- **Switch:** `ENUM_Q_CUBE_PAIR_PROBE_A=1`, off by default. Only the exact value `1` turns it on. It is a research switch, so proof work refuses it.
- **Scope:** `MODE_A1B0` and `MODE_A0`, trace −2, `t` = 13–17, every `L`, ordinary `Q` only (never in S-mode).
- **Never prunes:** answers and every other counter are the same with it on or off, with `ENUM_Q_A1B0_ALIVE` off or on (`analysis/test_cube_pair_probe_a.py`).
- **Cost:** on four small `t = 13` windows the search took 1–6% longer.

A bit stands for one polynomial with one factor case: `f1` means `Q(1) = 0`, `f0` means `Q(1) ≠ 0`.
A prefix is killed when every bit of its tree is clear.

| Tree | Bits |
|---|---|
| `A1B0` | `a1f0`, `a1f1`, `b0f0`, `b0f1` |
| `A0` | `a0f0`, `a0f1` |

- **Test:** each bit has the four charge pairs of `kernel_a.md` §5 at kernel order `M = 2t`. A bit is cleared when one pair's score is below `−1e-5`, the rule `cp_cut` uses in `B1`.
- **One tier:** only those pairs; there is no wider grid or second kernel order yet.
- **Score:** `kernel_a.md`'s `B_j` as a direct sum of squares, the form its §7 rounding budget covers. It uses the Newton sums `vb_c_` of `G` and `W = cur_F0`.
- **Inherited:** cleared bits stay clear below a prefix, so every node below a killed prefix is one the cut would save.
- **Alive mask:** the probe starts with all bits set even when `ENUM_Q_A1B0_ALIVE=1`, and never reads or changes that mask.
- **Counters:** `cpa_*`, explained in [`docs/PIECE_QUEUE.md`](../../docs/PIECE_QUEUE.md) under "Research counters".

These checks tie the counts to the mathematics:

- **Cut equivalence:** a test-only build (`-DCPA_TEST_CUT=1`) prunes where the probe kills. Its node counts are the probe run's minus `cpa_shadow`, depth by depth.
- **Fixtures:** along the four archived paths in `astra_a/check_a.py`, the probe's masks equal `EXPECTED` at every depth.
- **Exact replay:** `ENUM_Q_CUBE_PAIR_PROBE_A_TRACE=<file>` writes one line per tested prefix. `replay_a.py` re-decides every line in exact rational arithmetic with `check_a.py`, and fails on any kill it cannot confirm.

```bash
ENUM_Q_MODE=A1B0 ENUM_Q_TRACE=2 ENUM_Q_CUBE_PAIR_PROBE_A=1 ENUM_Q_CUBE_PAIR_PROBE_A_TRACE=/tmp/cpa.txt \
  ./enum_q 13 5 43 2 102 102 908 908 4640 4640 15073 15073 32590 32590 47790 47790 47625 47625
python3 analysis/cube-pair/replay_a.py /tmp/cpa.txt
```

- **Not a cut:** a cut needs the steps under "Before any cut" in `astra_a/REVIEW.md`, an independent review and Drew's approval (`PROOF-PATH`).

### Exact replay on real cells

`replay_job.py` runs that exact replay on slices of real cells, as a program job ([`docs/JOBS.md`](../../docs/JOBS.md), "Program jobs").
It never prunes and proves nothing by itself; it produces the evidence for step 1 of "Before any cut".

- **Start:** `job.py start ID --code runs/ID --workdir analysis/cube-pair --program "replay_job.py {out} {workers} --cells A13.1.4 A13.0.5 --lines 200000" --cell-feed yes`, with the usual `--what`, `--learn` and `--series`.
- **Dashboard:** each cell shows as active while its windows run and as done when its replay ends ([`AGENTS.md`](../../AGENTS.md), `CELL-VISIBLE`). Only windows of a cell are replayed, so the page draws the cells as sampled (dots), never as searched coverage. A cell whose replay fails is drawn red, and its row in `results.jsonl` says `"ok": false` and names the bad windows. The files are described in [`docs/JOBS.md`](../../docs/JOBS.md), "The cell feed".
- **Build:** `enum_q` is built once with the flags the nodes use, `-O3 -fno-math-errno -march=native`, and runs with the settings of `RESEARCH_DEFAULTS`.
- **Windows:** each window fixes `E_1` and gives `E_2` one of 64 ranges, in a fixed order that spreads over the cell. The trace goes through a named pipe, and the window stops after `--window-lines` lines.
- **Replay:** every window's trace goes through `replay_a.py`, `{workers}` at a time. Per-bit and per-pick kill counts are added up in `summary.json`.
- **Seeds:** `--seeds FILE` (one `{"cell": "A14.1.5", "E": [e1, ..., eK]}` per line) makes a cell's windows fix `E_1..E_K` to each seed in turn, so the walk starts deep. `enum_q` still traces the fixed ancestors, so pair it with `--min-depth K+1`. Any prefix is a valid window, so the file is input only, and a window's name and `ranges` say which prefix it was.
- **Second evaluator:** on `A1B0` cells every trace also goes through [`second_eval.py`](#second-evaluator). `--no-second-eval` turns it off, and `A0` cells never run it because it refuses `A0` lines.
- **Restart:** `windows.jsonl` records finished windows, so a restarted job skips them, and a window that has a replay but no second evaluation gets one.
- **Deep lines:** `--min-depth N` keeps and replays only lines for prefixes of depth `N` or more. They are rare early in a window (about 1% at depth 9 or more in `replay-a-1`), so use it with a long `--max-sec` on a node.
- **Result:** `ok` is true only when no window has an unconfirmed kill, a wrong mask, a bad line or a full-check difference. On `A1B0` cells the second evaluator must also confirm every kill and mask and find no float score off by `1e-6` or more.
- **Report:** `summary.json` holds the second evaluator's totals under `second_eval`, and `report.txt` has one extra line per `A1B0` cell.

Measured on a laptop:

- **Cost:** about 10 ms of CPU per replayed line, `enum_q` and replay together, so 200,000 lines take about 35 CPU-minutes.
- **Yield:** a window gives about 60 lines on average, so a cell may stop on `--max-windows` before it reaches `--lines`. `summary.json` says which, under `stopped_by`.
- **Limit:** `--max-minutes` stops new windows after that long.
- **Test:** `analysis/test_cube_pair_replay_job.py`, about 80 s.

What it does not do:

- **A0:** the second evaluator reads `A1B0` lines only, so `A0` cells have one evaluator, `replay_a.py`, which builds on `check_a.py`.
- **Order bias:** a window is the first lines of a depth-first walk below its prefix, so it favours small `E_2` values below each range start.

### Second evaluator

`second_eval.py` checks the probe's trace a second way, so that one mistake in `check_a.py` cannot hide a wrong kill.
It shares no code with `check_a.py` or `replay_a.py`; only the formulas of `kernel_a.md` are common.
It reads `A1B0` lines only.

```bash
python3 analysis/cube-pair/second_eval.py /tmp/cpa.txt [--max-lines N]
```

- **Arithmetic:** 50-digit `mpmath` in a private context; Newton sums are exact fractions.
- **Masks:** both alive masks are rebuilt from the integer prefix, not read from the line. A bit is cleared only when a score is below `-1e-5` by more than `1e-20`.
- **Checked:** every kill confirmed, every mask equal to the rebuilt one, every float score within `1e-6`, and `enum_q`'s own rule (cleared when a score is below `-1e-5`).
- **Refused:** malformed lines, `NaN` or infinite values, `A0` records, other modes, `t` outside 13–17, `L` outside 2–8, and a filled slot for a dead bit.
- **Result:** one JSON line. The exit status is 1 on any failure or an empty trace.
- **Measured:** on all 2,099 lines of the example command above, all 338 kills are confirmed and the largest gap is `1.2e-13`. That took 7 s on a laptop.

The test is `analysis/test_cube_pair_second_eval.py`, about 3 s.
It runs on a 33-line real trace in `testdata/` and needs 17 mutations of the trace and 4 of the evaluator to fail.
It also checks that the module imports nothing from `check_a.py`.

### Kernel constants against exact values

The probe's score uses kernel constants that `enum_q.c` computes in floating point.
`analysis/test_cube_pair_consts_a.py` checks them against exact rational enclosures from `astra_a/check_a.py`, for every `t` from 13 to 17 in both trees.

- **Read:** a test-only build (`-DCK_DUMP_A=1`) prints the constants as hex floats and exits. A default build is unchanged.
- **Build:** the dump build is compiled at `-O2` and at the node flags `-O3 -fno-math-errno` with `-march=native` and `-march=x86-64-v3` (x86-64 only).
- **Slices:** one `E_1` slice is dumped per `t` and tree, the first the probe reaches: `L = 5` for `A1B0`, `L = 6` for `A0`.
- **Checked:** the weights `-ck_kap_T_[k][0]` for `k = 1…t-1` within `1e-11`, and the whole constant `cpa_acc[0]` within `1e-7`, at `M = ck_M_[0] = 2t`.
- **Margin:** the printed figures (up to `6.5e-14` for weights, `5.4e-9` for constants) are mostly the width of the exact enclosures. The true agreement is far better: weights within about `5e-17`, `cpa_acc[0]` within about `1.2e-13`.
- **Controls:** a `1e-9` change to one weight or to `kappa_0`, the wrong `t`, the wrong `M` and two swapped weights each fail.
- **Resolution:** moving any one weight by `2e-11` fails and by `5e-12` passes. Moving any one `cpa_acc[0]` by `2e-7` fails and by `5e-8` passes.

## Real Pisot units against the `A1B0` and `A0` bound

This test checks that the `A1B0` and `A0` bound never rules out a polynomial that really is a Pisot unit.
A Pisot unit is a monic integer polynomial with constant term ±1 and exactly one root outside the unit circle.

The bound is only a necessary condition, so every prefix of such a unit must keep a score `B_j ≥ 0` for its own bit.

- **Test:** `analysis/test_cube_pair_real_units_a.py`, in `make test`, about 20 s, standard library only.
- **Units:** 208 fixed units in `astra_a/real_units_a.txt`, 157 of them with `t ≥ 13` and `L ≥ 4`.
- **Helpers:** `astra_a/real_units.py`, which imports the pinned `check_a.py` read-only.

What it checks for each unit:

- **Pisot unit:** an exact Schur–Cohn count of the roots inside and outside the circle.
- **Poles:** an exact Sturm count puts all of them on the unit circle.
- **Mass:** the residues are positive and sum to `W` within `1e-6`, the tolerance `review/sound.py` uses.
- **Table:** `kernel_a.md`'s `N` and `D` equal the unit's own pole count and degree.
- **Score:** every exact lower bound is `≥ 0`, at the §5 picks, `M = 2t` and depths 1 to `t − 1`.
- **Same formula:** at trace −2 the score equals `check_a.scores`, bound for bound.

Mutation controls break one part on purpose, and the test fails if one goes unnoticed.

| Control | Caught by |
|---|---|
| Wrong mass | identities |
| `N` off by one | identity |
| Odd `M` | guard |
| Flipped residue | positivity |
| Not Pisot | Schur–Cohn |
| Not a unit | refused |

The score alone catches only a mass cut to half or less, and only on a few units.
It never catches `N` off by one or an odd `M`.
The test pins these counts.

What it does not cover:

- **No exact match:** no known Pisot unit has trace −2 with `t ≥ 13` and `L ≥ 4`, so it uses traces 3 to 10 whose `t` and `L` fall in that range.
- **Weak on constants:** the lowest score in that range is about 63, so small errors in the constants would pass.
- **Not the C code:** it checks the formulas, not `enum_q`'s floating-point path.
- **Reviewer's caveats:** the open items in `astra_a/REVIEW.md` stay open.

To rebuild the data file, which has no randomness and takes about 2 s:

```sh
python3 analysis/cube-pair/astra_a/real_units_gen.py            # rewrite
python3 analysis/cube-pair/astra_a/real_units_gen.py --check    # fail if it would change
```

## The real cut in `A1B0` (on by default since v5)

This is the probe above turned into a real cut: where the probe only counts a killed prefix, the cut skips it.
It is on by default since `ENUM_Q_VERSION = 5` (#782, `PROOF-PATH` approved 2026-12-29).
#786 (v6) widened the gate. v7 lets it run on AVX512-FP16 CPUs (#804, `PROOF-PATH` approved 2026-12-30).
`ENUM_Q_CUBE_PAIR_A=0` rolls it back, and proof work refuses that.

- **Switch:** `ENUM_Q_CUBE_PAIR_A` unset, empty or exactly `1` turns it on; `0`, `01`, ` 1`, `1 ` and `yes` leave it off.
- **Strict default:** it is in `RESEARCH_DEFAULTS` as `1` and in `RESEARCH_STRICT_DEFAULT`, so proof work refuses any other non-empty value.
- **Same test:** it runs the probe's own code (`cpa_prepare`, `cpa_step`) and prunes where all four `A1B0` bits are clear (`cpa_cut`).
- **Alive mask:** like the probe, it never reads or writes the `ALIVE_*` masks of `ENUM_Q_A1B0_ALIVE`.

The cut acts only where every row of this gate holds (`cpc_gate` in `enum_q.c`).
The probe's wider scope (`t` = 13–17, every `L`, both trees) never widens it.

| Row | Allowed |
|---|---|
| Trace | −2 |
| Tree | `MODE_A1B0` only |
| Search | ordinary `Q`, never S-mode |
| Tier | 0 (`M = 2t`) |
| `t`, `L` | `t = 13`, `L` = 4–8 |
| | `t = 14`, `L` = 4–7 |
| | `t = 15`, `L` = 4–7 |
| | `t = 16`, `L` = 4–8 |
| Build | x86-64, no fast-math |
| Check | start-up check passed |

- **Tier 0:** the four charge pairs per bit of `kernel_a.md` §5 at bank member 0, `M = 2t` (`ck_M_[0] == 2*t`).
- **Table:** the `t`, `L` rows are `cpc_allow` in `enum_q.c`, one line per entry. `t = 13` with `L = 8` and `t = 14` with `L` = 4–7 were added after the two independent reviews of 2026-12-29, and `t = 15`, `t = 16` by #786; `t = 17` and `A0` stay out. Another entry is added only after review.
- **Build:** `CPC_FP_OK` in `enum_q.c` (x86-64, 64-bit `long double`, doubles evaluated as doubles). Fast-math builds do not compile at all.
- **Check:** `cpc_cert` re-derives the cut's constants on each `E_1` slice and switches the cut off for that slice if they disagree ([`ERROR_BUDGET_A.md`](ERROR_BUDGET_A.md)).
- **Test builds:** `-DCPC_TEST_ALLOW_T=15 -DCPC_TEST_ALLOW_LMIN=5 -DCPC_TEST_ALLOW_LMAX=5` adds one entry, so tests can try other windows. Every test macro also needs `-DENUM_Q_TEST_BUILD`, or `enum_q.c` stops with `#error`.
- **S-mode:** `enum_q` never runs `A1B0` in S-mode, so that row is a second guard.

### Fail closed

The cut relies on two things a node must check for itself: its floating-point constants and its integer moments.
It checks both while it runs and switches itself off where either check fails; the search then goes on uncut.

[`ERROR_BUDGET_A.md`](ERROR_BUDGET_A.md) gives the error budget, every assumption and what enforces it.

- **Constants:** on every `E_1` slice where the gate holds, `cpc_cert` recomputes the weights, `kappa_0`, `K_M(0)`, the exact mass and the 16 padded constants by a second route (no trig, `long double`, exact integers), after checking the floating-point setup (`cpc_fpenv_ok`). The constants and offsets repeat the production formula, so this catches typos and miscompiles, not a wrong formula. A failure counts `cpc_cert_fail`.
- **Moments:** once `cpc_cert` passes, `vb_prepare` runs its `__int128` arithmetic overflow-checked (`vb_prepare_checked`) for the rest of the slice. An overflow switches the cut off for the rest of the slice and counts `cpc_ovf`; checking goes on after that.
- **Cost:** about `0.1`–`0.25 ms` once per run and `3`–`15 µs` per slice, measured on the laptop.
- **Builds:** `-ffast-math`, `-Ofast`, `-funsafe-math-optimizations` and the test macros are refused by `enum_q.c`, `cluster/build_linux.sh` and `replay_job.py`; `checks/test_enum_q_build_flags.py` scans the build scripts.

### Counters and the probe together

The cut prints `cpc_*` counters on stderr, only when its gate held for some `E_1` slice.
They are explained in [`docs/PIECE_QUEUE.md`](../../docs/PIECE_QUEUE.md) under "Research counters".

- **`cpc_mode`:** `1` when the gate held for some slice.
- **`cpc_cuts`, `cpc_cuts_<n>`:** prefixes pruned, in all and at depth `n`. Each is also one node skipped at that depth.
- **`cpc_cert_fail`:** slices where the start-up check failed, so the cut stayed off there. It should always be `0`.
- **`cpc_ovf`:** slices where the overflow-checked moments found an overflow and switched the cut off. It should always be `0`.
- **`cpc_ovf_nodes`:** nodes where the checked moments found an overflow, the first one included. Above zero it is a fault too, even without `cpc_ovf`.
- **`cpc_fp_unsupported`:** the `cpc_cert_fail` slices where the build itself was the reason: the compiler or its floating-point setup is not supported (`CPC_FP_OK` is `0`). `enum_q` then prints one `CPC_FP_UNSUPPORTED` line per process with the compiler version and formats. It should always be `0`.
- **Faults:** any of these four counters above zero is a failure to investigate in any parity check or proof review (`q_search.cube_pair_cut_faults`). Node counts then differ, and a resumed run can switch the cut back on.
- **Default rows:** a default (proof) row keeps the fault counters when they are above zero, but not `cpc_mode` or `cpc_cuts`. So a clean default row cannot by itself show that the cut was used.
- **Per attempt:** each `enum_q` run counts the kills it meets. A piece that enters a killed prefix again, at or above the level where it was split, counts that kill again. So sums over pieces can exceed a whole run's count at those depths, and add up exactly below them.
- **Below a cut:** a cut run cannot count the nodes it never visits. A run with only the probe on counts them as `cpa_shadow`.
- **Probe on too:** with `ENUM_Q_CUBE_PAIR_PROBE_A=1` also set, the probe counts as before. Inside the gate, on slices where the cut was on, its `cpa_kill_<n>` equals `cpc_cuts_<n>` and its `cpa_shadow` is `0`.

### What the tests show

`analysis/test_cube_pair_cut_a.py` checks the cut on small `t = 13` windows, mostly those of the probe's test, and on `t = 14` windows with `L` = 4–7, plus one `t = 15`, `L = 5` window and one `t = 16`, `L = 8` window.

- **Answers:** the same with the cut on and off, with `ENUM_Q_A1B0_ALIVE` not set at all, empty, `0` and `1` (`t = 14`, `t = 15` and `t = 13`, `L = 8`: not set and `0`). Every counter but `cpc_*` equals the test-only cut build's (`-DCPA_TEST_CUT=1`).
- **Nodes:** at each depth, the cut-off count minus the probe's `cpa_shadow_<n>`; `cpc_cuts_<n>` equals the probe's `cpa_kill_<n>`.
- **Gate:** no change at all for `A0`, `t = 12`, `t = 14` with `L = 8`, `t = 13` with `L = 9`, `B1`, `B0`, S-mode, trace −1 or any other switch value. Test builds that add `t = 13` with `L = 9` or `t = 14` with `L = 8` do cut those windows.
- **Resume:** a run stopped again and again and resumed from `RESUME_CURSOR` gives the uninterrupted answers, nodes and counters, at `t = 13` (`L` = 6 and 8) and `t = 14` (`L = 7`). The test build stops on the `SIGUSR2` path after a fixed number of candidates (`CPC_TEST_STOP_AT`), so the stops do not depend on timing.
- **Pieces:** splitting a window by `E_2` ranges, as `q_search._split_spec` does, gives the same answers, and the same counts below depth 1, at `t = 13` (`L` = 4, 5 and 8) and `t = 14` (`L = 6`).
- **Repeated counts:** `WA4` has one kill, at depth 3. Each of its four pieces split at `E_4` reports `cpc_cuts_3=1`, so the sum is 4 where the whole run says 1.
- **Stopped pieces:** pieces from `_continue_specs` (resumed and plain), one of them split again, give the whole run's answers and `cpc_cuts_<n>`. They re-enter only live prefixes on a cursor path.
- **Rollback:** with `ENUM_Q_CUBE_PAIR_A=0`, the output equals that of the commit before the cut (`0c96ebf9`). CI checks out one commit, so it skips this part.
- **Fail closed:** a test build (`-DCPC_TEST_HOOKS=1`) that perturbs a weight, `kappa_0`, a constant, an offset or the mass fails `cpc_cert` on every slice and gives the cut-off output; a `1e-14` change does not. So does a changed rounding, flush or precision setting (`CPC_TEST_FPENV`). A forced overflow (`CPC_TEST_OVF_DEPTH`, `CPC_TEST_OVF_EST`) counts `cpc_ovf`, keeps checking and leaves the answers unchanged.
- **Controls:** twelve broken copies of the cut each fail a check, for example one that kills every prefix, ignores `cpc_allow`, skips `cpc_cert` or the floating-point check, or mishandles an overflow.

```bash
ENUM_Q_MODE=A1B0 ENUM_Q_TRACE=2 ENUM_Q_CUBE_PAIR_A=1 \
  ./enum_q 13 6 42 2 120 120 1046 1046 5233 5233 16662 16662 35412 35412
python3 -m unittest analysis.test_cube_pair_cut_a
```

### FP16 evidence runs (2026-12-30)

These runs check that the cut behaves the same on CPUs with AVX512-FP16 (a CPU feature that makes GCC report floating-point evaluation method `16`).
All are test runs, and none counts toward the proof.

- **Background:** with `-march=native` on those CPUs, the old `CPC_FP_OK` accepted only method `0`, so the cut was silently off.\
  [PR #804](https://github.com/d-day/pisot-search/pull/804) accepts `0` or `16` and set `ENUM_Q_VERSION = 7`.
- **Reviews of `#804`:**\
  Fable: approve with conditions.\
  ASTRA: relax with conditions.
- **Native cell runs:** pin `cfc15396`, cut on, cell `A13.1.4`.\
  `cpa-fp16-gcs-1` on `gcs-cent1` (Xeon 8581C): `2,322,465,002` nodes.\
  `cpa-fp16-aws-1` on `aws-west2` (Xeon 8488C): `2,322,465,153` nodes.
- **Native cell result:** both pass `check_test_run.py --strict`, with `757` survivors matching the ledger.\
  The cut-off reference `cp-a-off-2` has `6,555,110,420` nodes, so the cut saves about `64.6%`.
- **Constants:** `fp16v7-consts-1` on `aws-east2` (Xeon 8488C, method `16`).\
  Code `787e2764`: `main` at `967adce3` plus two wrapper scripts, from the branch `runs/fp16-consts-1` (deleted after these runs).\
  `analysis/test_cube_pair_consts_a`: `21` tests pass.\
  The native build passed `1000/1000` start-up certifications for every `t` = 13–17, with constants within `1.2e-13` of exact.
- **Exact replay, both evaluators:** exact rational and independent 50-digit, on cells `A13.1.4`, `A13.1.5` and `A13.1.6`, `100,000` lines each.\
  `fp16v7-replay-fp16-1` on `aws-east2` (method `16`): `306,649` lines, `0` failures.\
  `fp16v7-replay-nofp16-1` on `oci-e5-ad1` (AMD EPYC 9J14, no FP16, method `0`): `302,641` lines, `0` failures.
- **Window by window:** all `2,960` windows that both runs tried have identical line counts, exit statuses and kill counts.\
  The FP16 run tried `16` extra windows, because parallel workers stopped at the line cap in a different order.
- **Not done, real counters:** the real cut's own `cpc_*` counters were not compared between FP16 and non-FP16, because clean runs do not keep them.\
  The replays compare the probe's kills.
- **Not done, resume across versions:** `fp16v7-boundary-a-1` and `fp16v7-boundary-b-1` kept their pins (`v6` and `v7` checkpoints).\
  Each job has its own checkpoint folder and `--same-node-as` only picks the machine, so job B started fresh.\
  Drew chose to rely on the unit test `analysis/test_quickfix.py` instead.

## Measuring it in a test run

Two test runs on the same cells, one with the cut and one without, give whole-task timings
and survivor sets. Both need `--caps-mode certified` so the cell file applies.

**Run it as a test job:**

```bash
python3 cluster/ops/evaluate.py run cut-NAME --searcher COMMIT --enum-q ENUM_Q_CUBE_PAIR=2 \
    --what TEXT --learn TEXT --series TEXT
python3 cluster/ops/evaluate.py report cut-NAME
```

- **`run`:** adds a test job for the reference cells, with its description on the dashboard.
- **`report`:** compares the answers with the ledger.
- **The steps below:** they ran by hand, with the harness's checks skipped, and stay so the results above can be followed.

**What is in place:**

- **The switch:** `ENUM_Q_CUBE_PAIR=1` counts, `=2` prunes. It only acts on B1, trace −2,
  13 ≤ t ≤ 17, 4 ≤ L ≤ 7, and never in S-mode.
- **The lock:** `worker.py` refuses to start without `--test-run` while it is set. It also
  refuses to resume a test run with other `ENUM_Q_*` settings than it began with.
- **The record:** every `ENUM_Q_*` setting goes into `run.json` and the shadow ledger's
  `run_start`. Each subtask's `subtask_attempt` carries `cube_pair: {mode, cuts}`.
- **One cell:** `analysis/only_cells.py` writes a `PISOT_EXCLUSIONS` file that leaves only
  the cells named.

**Steps on one machine, by hand (how the 2026-12 runs were done; not for a new run):**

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

The check must report identical survivors. Each run's `shadow_ledger.jsonl` sits next to its
`results.jsonl`; compare `enum_sec` and `nodes` summed over its `subtask_attempt` events.

**On a fleet:**

- Give every node of a run the same `ENUM_Q_CUBE_PAIR` in `node.env`. Never set it on a proof node.
- Nodes can join a run partway. The first node stores the run's settings in its queue folder,
  and a node with other settings refuses to start.
- Timing still adds up across nodes, because it is recorded per subtask. Sum it per cell
  rather than using wall time.

Making the cut part of the proof still needs the steps above: exact arithmetic or a
written assumption, an `ENUM_Q_VERSION` bump, and Drew's approval.

## Reproduce

These commands reproduce the stored results by hand, on whatever machine you are on, and nothing about them shows on the dashboard.
A new run of the cut goes through `cluster/ops/evaluate.py` (see "Measuring it in a test run").

```bash
cd analysis/cube-pair
bash bench/setup.sh ~/abench                       # scratch build, repo untouched
ABENCH=~/abench python3 bench/heavy60.py 60 2 40 > /tmp/fixed60s.jsonl
ABENCH=~/abench python3 bench/parity.py results/fixed60s.jsonl 40
# ASTRA's checks (python3 + mpmath/sympy), run from a copy of astra/:
for s in check_sample check_positive test_tail compare joint; do python3 $s.py; done
```
