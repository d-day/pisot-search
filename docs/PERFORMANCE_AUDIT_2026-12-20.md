# Performance audit — 2026-12-20

Scope: `muse-resume/pipeline/enum_q.c` (1,907 lines), `q_search.py`, `worker.py`,
`pisot_solver.py`, `cluster/s3_queue.py`, `watch_status.py`, `cluster/build_linux.sh`,
at `main` `91f629e`. This extends, and where noted supersedes estimates in,
[OPTIMIZATION_REVIEW_2.md](/C:/Users/Drew/pisot-trace-minus2/docs/OPTIMIZATION_REVIEW_2.md).
Items already fixed since that review (frontier suspend/resume, O(1) survivor
sidecar, mode-keyed qcache) are not re-listed.

Method: `gprof` on `-pg` builds of the shipped source running
`ENUM_Q_MODE=B1 ./enum_q 12 6 20 1` under `ENUM_Q_MAX_SEC`; wall timings of
complete runs on `t=10 B1 L5`; Python batch timings via `q_search` on WSL2.
Two planned measurements were stopped early at the owner's request (tail-off
complete run, full Q-density scan), so no claim that depends only on them is
made below; they are marked *unverified* where relevant.

## Measured baseline

| Measurement | Result |
|---|---|
| `gprof`, `-O3 -pg`, t=12 B1 L6, 12 s | `tp_node_prepare` 49.4% self (5.18 s / 2.82M calls); rest of `rec` 47.4% |
| `gprof`, `-O2 -fno-inline -pg`, t=12 B1 L6, 10 s | `tp_node_prepare` 34.9% + `tp_build` 7.8%; `rec` self 37.8%; `ck_level` 5.1% (5.83M calls); `tp_pen` 2.7% (12.5M calls); `i128_ld` 2.3% (48.9M calls); `vb_prepare` 1.9%; `ck_c_interval` 1.2%; `vb_levinson` 1.1% (830k calls) |
| Complete run t=10 B1 L5, tail on | 62.6 s, 11,115,786 nodes, `tail Prunes` 53.8M, `ep_prunes` 39.4M, 2 solutions |
| Astra A/B t=10 B1 L5 | off 71.9 s / 11,115,786 nodes; `ENUM_Q_ASTRA=1` 74.8 s / 11,044,563 nodes, 66,656 Astra prunes, identical output MD5 |
| Python `filter_lines`, 50 Q lines (t=10 B1 L3) | 2.06 s vs 8.4 s enumeration (24%); 45/50 reached exact filter + inline LLL, ≈41 ms per survivor |
| Python `disc_Q` (t≈10 Bareiss) | 0.38 ms per call; `whole_lb` 0.38 ms per call |
| `enum_q` startup, empty spec, t=9/t=13 | 20–24 ms wall (bank construction) |
| Initial split queue, t=13 B1 L4 | 232 specs; split-state JSON 8.2 KB (t=11: ≈150 specs, 5–8 KB) |
| Empty first spec end-to-end | 24 ms total, of which ≈20 ms is `enum_q` startup |

Fleet context from earlier live runs: ≈2.5M nodes/s over 128 vCPUs at
t=12–13, i.e. ≈20k nodes/s/core, so per-node work in `enum_q` dominates total
cost; Python and cluster overhead only matter on survivor-dense or
tiny-spec workloads.

## Ranked findings

### 1. Tail-penalty preparation dominates the C hot loop — make it cheaper, do not remove it

`tp_node_prepare` + `tp_build` are 43–49% of CPU on the measured t=12 B1
workload ([enum_q.c:744](/C:/Users/Drew/pisot-trace-minus2/muse-resume/pipeline/enum_q.c:744),
[enum_q.c:700](/C:/Users/Drew/pisot-trace-minus2/muse-resume/pipeline/enum_q.c:700)).
It runs once per node with `2n-1 > t`, regardless of how many candidates the
node will actually test, and it rebuilds the truncated power sums `CN[k]`
(`k = p+1..2p+1`) from scratch in `__int128`, then runs a two-pass
Gram–Schmidt plus a long-double refinement per member/variant, plus the
endpoint (EP) projection for B1. The 48.9M `i128_ld` calls (2.3%) come
mostly from these loops re-converting values whose magnitudes are already
tracked in double (`hzm_`, `azlm_`, `szm_`).

The penalty itself earns its keep — 53.8M tail prunes + 39.4M EP prunes on
the t=10 complete run — so the win is preparation cost, not removal:

- Gate preparation on E-interval width: nodes whose interval has 1–3
  candidates can never repay an O(R·u²) preparation. Needs an empirical
  threshold; gate on `tp_nodes`/`tp_prunes` counters. Expected 5–15%.
- Cache `tp_build`'s `CN` convolution along the DFS path the way `HZ_` is
  already maintained incrementally by `hz_extend`
  ([enum_q.c:682](/C:/Users/Drew/pisot-trace-minus2/muse-resume/pipeline/enum_q.c:682));
  sibling nodes currently redo an O(p²) convolution that differs only in
  the last prefix coefficient.
- Reuse cached double magnitudes instead of `i128_ld`/`i128_absd` inside
  `tp_build`'s inner loops; keep exact `__int128` only for the row values
  themselves.
- Try single-pass modified Gram–Schmidt with reorthogonalisation only when
  the norm drops (the certificate admits any vector, so this changes bound
  strength, not validity).

Risk: medium — any change must keep the dual-certificate error terms
(`gam` padding) valid. Verification: identical stdout MD5, `solutions`,
`nodes`, and `tail_prunes`/`ep_prunes` within a stated tolerance on
t=10 B1 L5 (62.6 s baseline) and t=12 B1 L6 fixed-frontier runs.
Note `ENUM_Q_TAIL=0` also disables EP (`ep_ready_` is only set inside
`tp_node_prepare`), so tail A/Bs measure tail+EP together. The planned
tail-off complete-run A/B was stopped early and is *unverified*; the
12-second frontier comparison was inconclusive because the tree shape
changes.

### 2. Fuse the three whole-bound evaluations in the candidate loop

A candidate that survives the energy-LP prune pays for up to three
`exp()`-based whole-polynomial bounds in sequence: `vb_ck_mode_lb`
([enum_q.c:1321](/C:/Users/Drew/pisot-trace-minus2/muse-resume/pipeline/enum_q.c:1321)),
`vb_toep_mode_lb` ([enum_q.c:1341](/C:/Users/Drew/pisot-trace-minus2/muse-resume/pipeline/enum_q.c:1341)),
then `mode_whole_lb` with the Schur/exact discriminant cap
([enum_q.c:1400](/C:/Users/Drew/pisot-trace-minus2/muse-resume/pipeline/enum_q.c:1400)).
Each recomputes `vb_whole_lb`'s `exp` from a slightly smaller `logD`.
Computing `logD_min = min(ck, toep, schur)` first and evaluating one bound
removes two `exp` calls and the duplicated variant dispatch per surviving
candidate. Separately, gate `vb_toep_mode_lb` on `lb_ck` being within
~10% of `F0` (already proposed in OPTIMIZATION_REVIEW_2 §1, still open):
when the CK bound is far below `F0`, the Toeplitz bound almost never
crosses it.

Smaller items in the same loop: several divisions per candidate
(`(double)E/L`, `En`, `Ewn`, `abs_au`) can be updated incrementally as `E`
steps by 1, and `pow_int` is called twice per candidate for `Q0_max` /
`Q4_max` ([enum_q.c:1272](/C:/Users/Drew/pisot-trace-minus2/muse-resume/pipeline/enum_q.c:1272)).

Expected: 2–6% total. Risk: low (pure restructuring; margins unchanged).
Verification: identical node/prune counters on the t=10 baseline.

### 3. Levinson is not the bottleneck it was estimated to be

OPTIMIZATION_REVIEW_2 §1 estimated 10–30% from converting `vb_levinson`
([enum_q.c:251](/C:/Users/Drew/pisot-trace-minus2/muse-resume/pipeline/enum_q.c:251))
to double. The profile contradicts that on t=12 B1: `vb_levinson` is 1.1%
(830k calls ≈ once per accepted node, not per candidate; its 3× `logl`
only runs for candidates that already passed the CK prune). Converting to
double is still safe with widened margins and worth doing opportunistically,
but expected gain is ~1%, so it should not be prioritised over finding 1.
`ck_level` (5.1%, 5.83M calls over nb≈24 bank members) is the larger
moment-side cost; the previously prototyped `ENUM_Q_CK_SUBSET` measured
~1% wall for +0.02% nodes and is not worth enabling as-is.

### 4. Python survivor path costs ≈41 ms per survivor when survivors are dense

On the measured dense batch, `filter_lines` took 2.06 s against 8.4 s of
enumeration. Almost every emitted Q passes the fast prefilter and falls
into `amgm_filter` (SymPy `factor_list` + `resultant` per factor,
[q_search.py:115](/C:/Users/Drew/pisot-trace-minus2/muse-resume/pipeline/q_search.py:115))
and then the inline LLL certifier (default on,
[q_search.py:270](/C:/Users/Drew/pisot-trace-minus2/muse-resume/pipeline/q_search.py:270)).
Inside that certifier, `lll_reduce`
([pisot_solver.py:38](/C:/Users/Drew/pisot-trace-minus2/muse-resume/pipeline/pisot_solver.py:38))
recomputes the full Gram–Schmidt from scratch after every size-reduction
and every swap (lines 73 and 79) — an O(n) factor over an incremental-GSO
LLL. It also runs at `mp.mp.dps = 60` global precision
([pisot_solver.py:130](/C:/Users/Drew/pisot-trace-minus2/muse-resume/pipeline/pisot_solver.py:130))
and `reconstruct_A_coeffs` is computed twice per survivor (once inside
`amgm_filter`, once for the record).

Options, in order of safety:

- Emit the exact leaf discriminant (or its log plus Q0/Q4) from `enum_q`,
  which already computes it at `n == t`, and skip the Python Bareiss
  `disc_Q` (0.38 ms/Q, (2t−1)³ Python big-int work,
  [q_search.py:161](/C:/Users/Drew/pisot-trace-minus2/muse-resume/pipeline/q_search.py:161))
  outside the 1e-9 margin zone. For single-mode (non-shared) specs the
  in-tree leaf bound already passed, so the Python prefilter is nearly
  redundant there; keep it for `A1B0` shared mode and the margin zone.
- Give `lll_reduce` incremental GSO updates, or call a library LLL
  (e.g. `sympy`/`fplll` if available) behind the same interface.
- Reuse the `A` coefficients from `amgm_filter` instead of recomputing.
- Consider deferring inline LLL (`STAGE2_INLINE_LLL=0`) on dense low-t
  tasks and certifying survivors offline; this changes when `lll_status`
  is known, not correctness.

Expected: up to ~20% on survivor-dense (mostly low-t / low-L) tasks;
negligible on the t=12–13 frontier where most specs emit zero Q lines.
Risk: low–medium. Verification: identical survivor lists and stats on the
t=10 B1 L3 batch (50 lines, 45 survivors).

### 5. Per-subtask fixed costs dominate tiny/empty specs

Each spec pays: Python subprocess spawn, ≈20 ms `enum_q` startup (bank
construction at [enum_q.c:1723](/C:/Users/Drew/pisot-trace-minus2/muse-resume/pipeline/enum_q.c:1723)
is O(ΣM²) `logl`/`cosl` per member), one atomic qparts write and one
atomic split-state write (each with file + directory `fsync`,
[q_search.py:294](/C:/Users/Drew/pisot-trace-minus2/muse-resume/pipeline/q_search.py:294)),
and a `ProcessPoolExecutor` round-trip. Measured: an empty first spec
completes in 24 ms end-to-end, so these costs are ~100% of tiny specs but
<0.1% of a 120 s subtask. The initial queue intentionally contains many
near-empty E2 chunks (232 specs at t=13).

Fix: adaptive spec sizing — if a spec finishes in <1 s, merge the next
sibling chunks before dispatching more (or double the initial E2 width
for parameters whose chunks repeatedly come back empty). Do not batch the
checkpoint writes themselves: the split state must be on disk before a
spec is considered done, or a crash re-appends duplicate survivors from
the JSONL sidecar. `write_progress` is also rewritten non-atomically on
every completion round in `worker.py`; throttling it to ~1 Hz is safe
and trivial.

Expected: a few percent on task startup phases and low-t sweeps; ~0 on
heavy t. Risk: low (partition must stay disjoint and complete).

### 6. `emit_solution` flushes per Q line

[enum_q.c:1016](/C:/Users/Drew/pisot-trace-minus2/muse-resume/pipeline/enum_q.c:1016)
does a `printf` per coefficient plus `fflush(stdout)` per solution. On
Q-dense specs this is a pipe write syscall per line. Set a large
`setvbuf` once and drop the per-line flush: the soft-timeout path exits
normally (flushing on exit), and the hard-timeout path in Python discards
partial stdout anyway. Expected: <1% except on dense low-t specs.
Risk: low. Verification: identical captured stdout on dense batches.

### 7. Do not enable Astra below L=7

Measured on t=10 B1 L5 with identical output: Astra on costs +4% wall
(74.8 s vs 71.9 s) for −0.6% nodes (66,656 prunes over 11.1M calls,
[enum_q.c:530](/C:/Users/Drew/pisot-trace-minus2/muse-resume/pipeline/enum_q.c:530)).
The mass-moment DFS costs more per candidate than the prunes save at
L=5. This settles the "Astra below L=7" open item from OPTIMIZATION_REVIEW_2
for B1 at L=5; other cases/L values remain *unverified*. Astra at L≥7
(the current default) was not measured in this audit.

### 8. Build flags: small, safe experiments remain

`cluster/build_linux.sh` already uses `-O3 -march=native`. Worth an A/B,
in this order: profile-guided optimisation trained on a t=10–12 B1 run
(branch-heavy DFS, expected 3–10%); `-fno-math-errno` (expected <2%);
clang vs gcc. Do not use `-ffast-math`: the prunes rely on 1e-6/1e-9
margins and `isfinite` checks, as noted in OPTIMIZATION_REVIEW_2 §6.
Gate every flag change on identical solutions and node counters.

### 9. Cluster, S3, and status layers have no material win

`S3WorkQueue.try_claim` runs once per task (one `head` + conditional
`put`); the heartbeat renews each owned lease every `lease_ttl/3` = 600 s
with one get + conditional put ([s3_queue.py:191](/C:/Users/Drew/pisot-trace-minus2/cluster/s3_queue.py:191));
`list_done` is a single paginated list at startup. All negligible against
multi-hour tasks. `watch_status.collect_state` re-reads the full results
file and every split-state JSON per tick (default 300 s), which is
dashboard-side only and does not touch worker throughput.
`worker._pick_next_spec` rescans the queue and recomputes a `Fraction`
ceiling plus a `stat` per dispatch, but dispatches are per-subtask
(seconds to minutes apart), so this is noise.

## Node-reduction (algorithmic) opportunities — highest ceiling, need proof work

These change node counts rather than per-node cost and are carried over
from OPTIMIZATION_REVIEW_2 §4 and "still open", restated with priority:

1. Joint Q(0)·Q(4) cap: the independent `Q0_max`/`Q4_max` power caps
   cannot both be tight; an exact joint cap on the product feeds every
   `ext` term (CK, Toeplitz, whole-bound) at once.
2. Multi-site charged CK beyond depth-1 B1 (y=2,3 sites; other cases),
   with in-tree force-or-branch on `Q(y0)=0`.
3. Gate `hz_extend` to the window where `tp_build` actually consumes it
   (OPTIMIZATION_REVIEW_2 §2; `hz_extend` measured only 0.3% here, so
   this drops in priority), and secant-start root finding (§3, root
   work is inside `rec`'s 37.8% but is not separately measurable without
   finer profiling).

Each needs its own correctness proof and identical-survivor gate before
landing; none should be bundled with the mechanical fixes above.

## Suggested order

1. Width-gate + `CN` caching in tail preparation (finding 1) — largest
   measured C win.
2. Fuse whole-bound evaluations and gate the Toeplitz bound (finding 2).
3. `setvbuf` and adaptive spec sizing (findings 5–6) — small, safe.
4. Python survivor path: C-emitted discriminant, LLL GSO (finding 4) —
   matters for dense low-t work.
5. PGO A/B (finding 8).
6. Proof-first node reductions (joint cap, multi-site CK).

Every item's gate is the same: byte-identical solution output and
unchanged (or explicitly justified) node/prune counters on the t=10 B1 L5
baseline (62.6 s, 11,115,786 nodes, 2 solutions) plus one t=12 frontier
comparison.
