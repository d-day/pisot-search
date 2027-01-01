# Review of the verifier's C search loop and the FOUND-on-budget rule

* Reviewer: Claude Opus 5.5, an independent model, on 2026-12-22.
* Reviewed: PR #148 (FOUND when the budget runs out, `first_hit`) and PR #150 (`bb_walk.c`), at commit `db2e733`.
* Author of the code: Claude Fable 5.2. No human has reviewed either PR yet.

**Verdict: safe for test runs, not yet for proof work.** The review found one important
issue that the Python loop already had: rounding error in the running sums grew with the
number of nodes walked. It is fixed in both loops since the review (see the next section).

## After the review

The findings below were answered as follows. The review text itself is unchanged.

| Finding | What was done |
|---|---|
| 1. Drift in the running sums | Fixed in both loops: one row of sums per depth, nothing subtracted back. The error no longer depends on the node count. The Python change is its own PR, because it touches the default proof path. |
| 2. FOUND from a cut search | `search_complete` is saved by the searcher, the recheck and the checker run. The certificate generator refuses a FOUND whose search did not finish. |
| 3. Stale binary | The binary's file name carries a hash of the source and the build flags. |
| 4. Header wording | Rewritten. With finding 1 fixed, a handed-over subtree has exactly the sums one thread would have. |
| 5. Test gaps | The empty assertion is replaced. Tests added for broken output, a killed walk, bad input and the binary's name. Sixteen threads added to the parity test. |
| 6. Nits | (a), (b), (c), (d) and (g) fixed. (e) and (f) left as they are: both are harmless and documented. |

Still open, from "What I did not check": the drift rate was never measured on wide ranges.
That question is gone with the fix, because the error is now bounded by the depth. The
other unchecked items stand.

Test-run results made before the fix, at budgets up to 2,000,000,000 nodes, used the
drifting sums. Their EMPTY answers should be repeated with the fixed loop before anyone
relies on them. None of them went into the results ledger.

## Summary

Both PRs do what they say for the cases I could test.

* With one thread the C loop matched an independent Python port of `rec` line for line in all 1,150 random tables: same leaves, same order, same node count at every leaf, same final count and budget flag. The tables included non-dyadic floats at scales 1e-3 to 1e3.
* With 2 to 8 threads (and up to 64 in stress cases), finished walks gave the exact node total and leaf set, with no duplicate or foreign leaves, in about 620 dyadic cases.
* ASan, UBSan and TSan builds found nothing.
* Every failure path I tried in `_bb_walk_c` raises an error instead of reporting a finished search.

The most important finding is older than both PRs, and both engines share it. The running sums `cur` drift through `+=`/`-=`, and the drift **grows linearly with the node count**: about 1e-16 per node at the magnitudes of the test tables.

* That is 2e-9 after 33.5M nodes, so 1e-6 would be reached around 1e10 nodes. A worst-case estimate reaches it near 1e8 nodes.
* At today's 2e7 budget the −1e-6 slack is comfortable.
* The C engine makes much larger budgets cheap. Before such budgets give proof evidence, the drift should be removed or bounded at run time.

The second finding is about meaning. Since PR #148, FOUND no longer means "the full list of solutions for this Q".

* `search_complete` is dropped by q_search.py, recertify.py and the rows check_run writes.
* `cluster/generate_certificates.py` used to raise on a cut-off result and would now accept a cut-off FOUND without a word.

Verdict:
* **Test runs:** safe to use. It is opt-in, the defaults are unchanged, and failures raise.
* **Proof use, after measurement:** reasonable to consider, once the drift is removed or bounded (finding 1) and the build check uses a content hash instead of mtimes (finding 3).

## Claim-by-claim

### Claim 1: FOUND whenever LLL has a verified solution; EMPTY means the whole box; BUDGET_EXCEEDED means cut off with no solution
**Confirmed by reading and by test.**
* `pisot_solver.py:531` sets `status = 'FOUND' if pisot_solutions else ('BUDGET_EXCEEDED' if budget_hit else 'EMPTY')`, and line 536 sets `search_complete = not (budget_hit or stopped)`.
* So EMPTY needs `budget_hit == False` and `stopped == False`. `stopped` is set only after `check_leaf` has appended a solution, so EMPTY can only follow a finished walk.
* BUDGET_EXCEEDED needs an empty solution list.
* `pisot_solutions` is filled only by `check_leaf`, after the exact mpmath simplex check and the root test.
* The early returns (`F0 <= 0`, `box_pts == 0`) have no `search_complete` key; both mean a complete EMPTY (nit 6g).
* `test_found_settles_even_when_the_budget_runs_out` passes.

### Claim 2: first_hit stops at the first Pisot solution and can never turn an unfinished search into EMPTY
**Confirmed by reading and by test.**
* Python engine: `stopped = True` only when `check_leaf(...)` returned True, which means a solution was appended.
* C engine: `stopped = True` only when `on_leaf` (that is `check_leaf`) returned True (`pisot_solver.py:75-77`).
* In both cases `pisot_solutions` is non-empty, so the status is FOUND and never EMPTY.
* The kill after a first hit skips the return-code check (line 97). That is fine, because the answer rests on the verified leaf, not on the walk.

### Claim 3: existing callers unchanged except claim 1; readers of `status`
**Confirmed for the default arguments, with one change in meaning (finding 2).**
* `check_run.solver_kwargs` adds `first_hit` and `bb_engine` only when they are not the default.
* q_search.py:307, recertify.py:101, generate_certificates.py:107 and hunt_counterexample.py:102 pass neither setting.
* The status readers I checked handle a cut-off FOUND safely as far as row certification goes:
  * `cluster/certify_rows.py:122` treats any FOUND as blocking a row.
  * `checks/check_survivors.py:95` flags FOUND without solutions, which cannot happen.
  * `recertify.py` treats FOUND as resolved (UNDECIDED = BUDGET_EXCEEDED, ERROR at line 24).
  * `worker.py:828`, `watch_status.py` and `check_test_run.py` only compare or count EMPTY, FOUND and undecided.
* No reader needs BUDGET_EXCEEDED to carry solutions.

What did change is what FOUND promises about the solution list:
* `generate_certificates.py:174` raised on any status other than EMPTY or FOUND. Its docstring (line 9) promises "exactly 1 unique trace -1 Pisot unit at d = 16".
* A cut-off FOUND now passes through, and `valid_pisot_units_found` counts a list that may be incomplete.
* It makes no difference today: P_1's Q finishes in 1,704 nodes against the default 2,000,000. See finding 2.

### Claim 4: one thread equals the Python `rec` loop exactly
**Confirmed by reading and by test.**
* Line-by-line comparison:
  * Python: `cur[j] + G_flt[j][k] * val + rem_max[j][k + 1] <= -1e-6`, which parses left to right as `(cur + (G*val)) + rem`.
  * C (`bb_walk.c:137-139`): `s = cur[j] + g*v; s = s + r; s <= -1e-6`, with `v = (double)val`.
  * Python's `float * int` converts the int exactly when |val| ≤ 2^53. C rejects ranges beyond 2^52 (line 245).
  * The update `cur += g*v`, the recursion, and the restore `cur -= g*v` are the same in both (lines 143 and 149). In both, the restore is a subtraction, not a copy.
  * The break on the first failing j is the same.
  * Budget rule: return if hit, then count, then set hit and return if count > max_nodes. The final count is max_nodes + 1, as in Python.
  * At a leaf: the budget check comes first, then the leaf.
* Build: `bb_opt`, built with the PR's exact flags, has no FMA instructions (objdump count 0). A `-march=native -ffp-contract=fast` build has 2, so the flag matters on FMA targets such as aarch64 and on `-march` builds.
* Fuzz: `fuzz.py single`, 1,150 random tables, dims 1–9:
  * 20% dyadic, the rest uniform floats scaled 1e-3..1e3.
  * 10% with perturbed `rem`, 5% with an empty range.
  * Budgets 0, 1, 2, 5, 50, 1000, random and 30000; for dim ≤ 4, 3 threads, which falls back to the single walk.
  * Leaf lines are compared one by one: node count at each leaf, the vector, the order, then E.
  * 0 mismatches on the -O2 build and on the ASan+UBSan build.
* The repo unit tests also pass (`python3 test_recertify.py` → `ok`, 41 s). They include `py == c1` on five real tables at budgets 3000 and 60000.

### Claim 5: several threads
**Confirmed by reading and by test, within what testing can show.**
* Hand-over:
  * `push` copies `mv` and `cur` after the parent's `+=`, and the pushing thread does not recurse into that child.
  * The popping thread counts the child's node at the top of `rec`, so every node is counted once.
  * Positions of `mv` at or below the child's depth are written before any leaf reads them.
* Termination:
  * `q_idle` changes only under `q_mu`. A thread is counted idle only while it is inside the wait loop, never while it walks.
  * `q_idle == threads` with `q_n == 0` means nobody can push any more, so `q_done` is correct.
  * Spurious and stolen wake-ups are handled by the `while`.
  * A push that happens while nobody waits is picked up by the pusher itself when its walk ends, because it re-checks `q_n` before going idle.
* Races: shared counters and flags are atomics, the queue is under `q_mu`, output is under `out_mu`, and the tables are written before the threads start. TSan was clean on 110 multi and 80 stress cases.
* Totals:
  * Each worker flushes its leftover count at exit (line 182).
  * `hit = budget_hit || total > max_nodes` (line 275). `budget_hit` is set only by a flush whose total passed max_nodes, so a walk aborted by the budget always reports hit.
  * A walk that finished above max_nodes also reports hit. That is conservative and matches Python, which would have stopped.
* Overshoot: about ≤ max_nodes + threads·batch + threads, because each thread notices the flag within one node.
* Fuzz:
  * `fuzz.py multi`: 620 dyadic cases, dims 5–9, 2–8 threads. A finished walk gives the exact total and leaf set; a cut walk reports hit with overshoot within the stated bound. The largest observed overshoot was 0.72 of threads·batch.
  * `fuzz.py stress`: 480 tiny or degenerate trees, dims 5–12, ranges of 1–4 values, budgets 0, 1, 2, 3, 7 and 1e9, 2–64 threads, a 20 s timeout. No hang and no mismatch.
  * A push-counting build showed 13–232 hand-overs per walk, so the hand-over path is really exercised.
* Not formally guaranteed: with relaxed loads, C11 does not promise *when* another thread sees `budget_hit`. On x86 that is immediate in practice. The overshoot bound depends on it, but soundness does not.

### Claim 6: thread hand-over rounding and the −1e-6 slack
**The argument is the same one the Python loop already relies on. It holds at today's budgets but is not a bound. The header's wording is also inaccurate (finding 4).**
* A handed-over subtree does not "start from one addition". `push` copies the pusher's `cur`, which carries the pusher's whole `+=`/`-=` history, and the receiving thread continues that history. The histories differ between engines, but their drift has the same nature and roughly the same size.
* Soundness depends on the total float error at a pruning test staying below 1e-6. For a true simplex point the exact bound is > 0, so only an error above 1e-6 can prune it.
* Measured (`drift.c`, single walk, recomputing the driftless sums in long double at every node). Unit-test tables at their 60,000-node budget:

  | table | dim | max\|cur\| | nodes | max drift | closest test to the line |
  |---|---|---|---|---|---|
  | Q1 | 7 | 3.3 | 1,704 | 6.3e-15 | 1.0e-6 |
  | Qb10 | 10 | 9.4 | 8,664 | 3.6e-13 | 6.4e-7 |
  | Q | 13 | 14 | 44,314 | 5.0e-13 | 5.9e-7 |
  | QHARD | 13 | 27 | 60,001 (cut) | 4.6e-12 | 1.6e-9 |

* Long synthetic walks:
  * QHARD's table with G perturbed by ±1e-3: drift 7.6e-11 at 1M nodes, 1.4e-10 at 2M, 2.4e-10 at 4M, 5.1e-10 at 8M, 1.1e-9 at 16.8M and 2.1e-9 at 33.5M.
  * A random dim-13 table: 1.1e-10, 2.2e-10, 4.6e-10 and 9.0e-10 at 1, 2, 4 and 8.4M nodes.
  * **The growth is linear**, so the drift is a bias, not a random walk: about 6e-17 to 1e-16 per node at |cur| ≈ 30.
* Extrapolation:
  * At the measured rate, drift reaches 1e-6 near 1e10 nodes.
  * A worst-case estimate (≤ 2u·M per add/subtract pair, M ≈ 40, u = 1.1e-16, so about 9e-15 per node) reaches 1e-6 near 1.1e8 nodes.
  * The other error terms are tiny next to these: rounding of c, G and rem is ≲ dim·u·Σ|G·range| ≈ 1e-13.
  * At 2e7 nodes: measured ≈ 2e-9, worst case ≈ 2e-7. Both are inside the slack.
  * The wide-range regime (ranges ~1e3, |G| ~1e-3) could not be measured in the time limit; error grows with M.
* My answer to the question: the slack is not exceeded at current budgets in either engine. But "rounding is far smaller" is true only while N·M stays small, and both engines share the same limit. That is a finding about the existing verifier (finding 1).

### Claim 7: `_bb_walk_c` raises when the process died, was killed, or its output was cut
**Confirmed by test** (`test_kill.py`, with fake binaries and the real one):

| case | result |
|---|---|
| leaf line, no E, exit 0 | RuntimeError |
| E then exit 1 | RuntimeError |
| `E 5` cut short | IndexError |
| E then SIGKILL itself | RuntimeError (exit -9) |
| empty line | IndexError |
| exits without reading stdin (small input) | RuntimeError |
| exits without reading stdin (300-dim input) | BrokenPipeError |
| dies with a stderr message, exit 2 | RuntimeError with the message |
| leaf line cut mid-number, then EOF | RuntimeError |
| real binary, first_hit at the 3rd leaf, 1 and 4 threads | returns `(15, False, True, 3)`, no leftover process |
| exception raised in `on_leaf` | propagates; process killed; no leftover |
| intermediate parent SIGKILLed while bb_walk runs, 1 and 4 threads | bb_walk gone within 0.5 s (PDEATHSIG) |

* Pipes cannot deadlock. C reads all of stdin before writing anything, Python closes stdin before reading, and stderr is written only by `die()` (one short line).
* Gaps that only matter with a broken binary (nit 6b): two E lines are accepted (the last one wins), a leaf after E is accepted, a hit field other than `1` counts as "not hit", and the number of fields in a leaf line is not checked.

### Claim 8: C input handling
**Confirmed by reading and by test, with small hardening gaps (nit 6a).**
* `float.hex` → `strtod` round trip: 0 mismatches on 99,974 values. They were random 64-bit patterns, plus ±0, the smallest subnormal, the subnormal/normal edge, DBL_MAX, ±inf, 1e-6, 0.1 and 1/3.
* NaN is rejected; inf is accepted, which matches Python's IEEE behaviour.
* Validation tested on the ASan build: dim 0, max_nodes −1, 0 threads, 2000 threads, `hi = 2^52+1`, a NaN token and early end of input all exit 2 with a message.
* `(double)val` is exact because |lo|, |hi| ≤ 2^52, and `val++` cannot overflow.
* An oversized lo or hi saturates in `strtoll` but is then caught by the 2^52 check.
* Gaps:
  * A max_nodes above 2^63 saturates to LLONG_MAX without an error.
  * Tokens after the last expected number are ignored, so a shape mismatch between Python and C would go unnoticed. Python's shapes are fixed by construction today.
* UBSan found nothing in 360 fuzz cases. No undefined behaviour was found by reading.

### Claim 9: `bb_binary()` build-on-demand
**Concurrent builds: confirmed safe by test. Staleness: refuted (finding 3).**
* Concurrent builds use `mkstemp`, then `gcc -o tmp`, then an atomic `os.replace`. Four processes building into an empty directory at once all ran the result correctly, and no temp files were left (`test_build.py`).
* Staleness test: I changed `bb_walk.c` (the E line now always prints hit=0) and gave the source an mtime older than the binary, as `tar`, `rsync -t` or `cp -p` would. `bb_binary()` did **not** rebuild (`rebuilt? False`), so the stale binary was used.
* A second gap is a race: a build that read the old source and finishes after an edit gets a newer mtime than the edited source.

### Claim 10: tests
**They test what they claim, with gaps (finding 5).**
* `test_found_settles_even_when_the_budget_runs_out` is good. It brackets the budget exactly at the first hit (FOUND) and one below it (BUDGET_EXCEEDED), and checks that first_hit with max_nodes=1 cannot give EMPTY.
* `test_c_loop_matches_python`:
  * `py == c1` compares counts and the sorted solution list, not the leaf order; my fuzz covers the order.
  * `assert set(ct[1]) >= set()` (test_recertify.py:148) is always true and checks nothing.
  * The threaded `ct == py` on non-dyadic real tables relies on no test landing near the line. The header itself says that can differ, so it could become flaky; it is fine on these five tables.
* The two setting tests check parsing and the keyword arguments only.
* Missing tests:
  * The failure paths of `_bb_walk_c`.
  * Staleness of the binary.
  * Thread termination under stress, and the sanitizer builds.
  * Any reader of a cut-off FOUND (finding 2).

## Findings, most severe first

1. **Running-sum drift grows linearly with the node count; the −1e-6 slack has no bound** (important for proof use at large budgets; pre-existing, shared by both engines).
   * Where: `pisot_solver.py:512-521` and `bb_walk.c:143,149`.
   * Scenario: a hard survivor at |cur| ≈ 30 walked for about 1e10 nodes, which the C engine with threads makes practical, gathers about 1e-6 of drift. A node holding a true simplex point could then be pruned, and the result would read EMPTY. The worst-case estimate puts this near 1e8 nodes.
   * Fix: keep one `cur` row per depth and compute `cur[k+1] = cur[k] + g*v` with no subtraction, in both engines (Python stays the reference, and bit-identity still holds). The error is then ≤ about dim·u·M whatever the node count. Alternatively, before reporting EMPTY, check at run time that `N · 2u · M_max` is well below 1e-6, with M_max computed from c, G and the ranges.
2. **FOUND no longer promises the complete list of solutions, and `search_complete` is lost downstream** (moderate; PR #148).
   * Where: q_search.py:307-316 and recertify.py:101-110 do not store it, and check_run's row (line 265) does not either. generate_certificates.py:164-174 accepts any FOUND.
   * Scenario: a Q whose box holds two Pisot polynomials, with the budget running out after the first. The record says FOUND with one solution and is never rechecked. The trace −1 certificate would count 1 where its docstring claims a complete "exactly 1 unique".
   * Fix: store `search_complete` in every record. In generate_certificates, raise on `search_complete is False`. Say in the docs that solution lists from cut-off runs are partial.
3. **A stale `bb_walk` binary can be used after `bb_walk.c` changes** (moderate for proof use, low for test runs; PR #150).
   * Where: `pisot_solver.py:47` decides by comparing mtimes.
   * Scenario: deploy a newer checkout with preserved mtimes (`tar`, `rsync -t`) onto a node that still has an old gitignored binary. The old loop runs and nothing reports it.
   * Fix: name the binary after a hash of the source and flags (for example `bb_walk.<sha256[:12]>`), or have the binary print the hash it was built from and check that.
4. **The header's thread argument is worded inaccurately** (low; PR #150).
   * Where: `bb_walk.c:20-24`.
   * Problem: handed-over sums are copies of the pusher's drifted sums, not "one addition", and "rounding is far smaller" is not quantified.
   * Fix: describe the copy, and point to the per-node drift numbers or to the fix in finding 1.
5. **Test gaps** (low).
   * The assertion at test_recertify.py:148 is always true; check `set(ct[1]) <= set(full solutions)` instead.
   * Add the `_bb_walk_c` failure-path tests and a staleness test.
   * Consider a dyadic synthetic table for the threaded equality test, or a check that no decision falls within 1e-9 of the line, so it cannot become flaky.
6. **Nits.**
   * (a) C: reject trailing tokens; reject a max_nodes that `strtoll` saturates; add `#if FLT_EVAL_METHOD != 0 #error` so an x87 build cannot quietly lose bit-identity.
   * (b) Python: accept exactly one E line, with no output after it; require `len(parts) == dim + 2` for leaf lines; require the hit field to be `0` or `1`.
   * (c) dim = 0 is rejected by C ("bad first line") but handled by Python. It raises, which is safe, but the engines differ.
   * (d) If a process is killed during a build, a `muse-resume/pipeline/bb_walk.XXXX` temp file is left behind, and `.gitignore` does not cover it.
   * (e) A threaded walk that finished above max_nodes reports `search_complete False`. This is conservative and documented.
   * (f) bb_walk inherits check_run's ignored SIGTERM and SIGINT. It still dies by SIGKILL, `kill()` and PDEATHSIG, so this is harmless.
   * (g) The early returns in `_lll_certify` have no `search_complete` key, so check_run records None.

## What I did not check

* Real cells or survivors beyond the unit tests: per the repo rule, I did no benchmark or speed claims and ran no `enum_q`. Drift was measured only on the unit-test tables (≤ 60,000 nodes, the tests' own budget) and on synthetic tables.
* The drift rate for wide ranges (~1e3 and up) or dims 15–20: the run did not finish in the time limit. Error grows with M, so it needs measuring before large budgets.
* Builds on native Linux filesystems (only /mnt/c drvfs), on aarch64, or with clang.
* Native Windows Python: no `.exe` handling, and no `prctl`.
* Memory-order timing of `budget_hit` on non-x86 CPUs.
* The correctness of the exact leaf check, the LLL table construction, `ranges` widening and `rem_max`, beyond seeing that the C engine receives the same tables. These are unchanged by both PRs.
* The dashboard and test-run display of the new `first_hit`, `bb`, `leaves` and `search_complete` fields.

The review's scripts (fuzzing, drift measurement, kill and build tests) were scratch files and are not kept in the repository.
