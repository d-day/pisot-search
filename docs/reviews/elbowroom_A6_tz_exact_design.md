# A.6 track 1 — exact re-check of the Toeplitz rejection

> [!NOTE]
> **TL;DR:** `ENUM_Q_TZ_EXACT=1` (off by default) certifies one decision: the direct power-sum infeasibility test in `vb_levinson`. That test rejects only when an exact integer certificate proves it.\
Without a certificate that test does not reject. Other float tests can still reject the node; this switch does not cover them.\
> The decision rule is proven. The code is tested, not yet independently reviewed.\
> On five small cells all 222,593 float rejections were confirmed, so the tree did not change.

This answers finding 1 ("High — Toeplitz rejection") of [elbowroom_A6_astra_review.md](elbowroom_A6_astra_review.md).\
The code is in `muse-resume/pipeline/enum_q.c`: `tz_exact_infeasible`, `tzx_power_sums`, `tzx_form_negative`, `tzx_addmul3`, and the changed branch in `vb_levinson`.

## The problem

`vb_levinson` rejects a prefix when the float value `om = 1 - alpha^2` is below `-1e-9`.\
Its comment claims `|alpha error| < 1e-10`, but nothing derives that bound.

`alpha` is a quotient of a dot product of `vb_phi_` and `vb_c_` by `vb_beta_`. All three carry rounding errors from earlier Levinson steps, and those errors are not tracked.

## What the switch does

With `ENUM_Q_TZ_EXACT` unset, or set to anything but the exact text `1`, the binary takes the old branch. The only added work is one predicted branch on the rejection path.

With `ENUM_Q_TZ_EXACT=1`, the float test only *proposes* a rejection. The code then:

1. **Recomputes the moments:** the exact power sums `S_0..S_n` from `E_0..E_n`, with every `__int128` step overflow-checked, and compares them with the stored `AZ_` and `SZ_`.
2. **Builds a trial vector:** the float polynomial `Phi_n = z Phi_{n-1} - alpha Phi_{n-1}^*`, scaled by a power of two and rounded to integers `v_0..v_n` below `2^60` in size.
3. **Evaluates one integer:** `F = sum_{i,j} v_i v_j S_|i-j| L^(n-|i-j|)`, exactly, in 448-bit arithmetic.
4. **Decides:** prune only if `F < 0`. Any other outcome keeps the node.

A kept node returns `0` with `tz_ok_[n] = 0`. That is the state the existing near-singular fallback (`om < 1e-3`) already produces, so the subtree continues without the Levinson-based bounds.

The re-check covers **every** proposed rejection, not a band around the threshold. The review warns that a band presupposes the missing error bound.

## Why `F < 0` proves the prefix dead

Suppose a lift exists with this prefix. By the reduction in the review ("Proven — moments and Toeplitz bounds"), `H = z^t Q(2+z+1/z)` has `N = 2t` roots `z_1..z_N` on the unit circle, closed under conjugation, and `c_m = S_m / L^m = sum_j z_j^m` is real with `c_{-m} = c_m`. For any real vector `v`, write `v(z) = sum_i v_i z^i`. Then `sum_j |v(z_j)|^2 = sum_{i,k} v_i v_k sum_j z_j^(i-k) = sum_{i,k} v_i v_k c_|i-k| = v^T T_n v`, where `T_n = (c_|i-k|)` for `0 <= i,k <= n`. The left side is a sum of squares, so `v^T T_n v >= 0`. Multiplying by `L^n > 0` gives `F = L^n v^T T_n v >= 0`. So `F < 0` for even one integer vector `v` contradicts the existence of a lift, and the prefix has none. The argument uses only that the roots lie on the unit circle. It needs neither distinct roots nor `n < N`, and it puts no condition on `v`: the float values that produced `v` are not part of the proof.

The test is strict. `F = 0` proves nothing (a point mass at `1` has `alpha_0 = 1`, as the review notes), so the node is kept.

### The integers are exact

- **Inputs:** `E_h` (`long long`), `L` (`int`), `ibinom_` (Pascal's rule, at most `C(60,30) < 2^57`) and `ipowL_[k] = L^k` (built only while below `1e34`, else `0`, which the code treats as undecided).
- **Moments:** `A_i = sum_{h<=i} (-1)^h E_h C(2(t-h), i-h)` and `S_m = -m A_m L^(m-1) - sum_{i=1}^{m-1} A_i L^(i-1) S_(m-i)`, the identities the review proves. Each multiply, add and subtract uses `__builtin_*_overflow`; any overflow means undecided.
- **Form:** `F = sum_d q_d S_d L^(n-d)` with `q_0 = sum_i v_i^2` and `q_d = 2 sum_i v_i v_(i+d)`. With `|v_i| < 2^60` and at most 32 terms, `|q_d| < 2^126`. Each product `|q_d| |S_d| L^(n-d)` is below `2^381`. Positive and negative terms go into two unsigned 448-bit sums, each below `2^386`, and the two are compared.

The stored `AZ_`/`SZ_` come from `vb_prepare`, whose default path does signed arithmetic before its size test (review finding 5). The certificate does not rest on them: it uses its own checked values and counts any difference as `tz_exact_mismatch`.

### Why the float `Phi_n` is a good trial vector

This is about how often a certificate is found, not about soundness.

For the exact monic orthogonal polynomial, `T_n Phi_n = beta_n e_n`, so `F = L^n beta_n = L^n beta_{n-1} (1 - alpha^2)`. A perturbation `d` with `d_n = 0` changes `v^T T_n v` only at second order, by `d^T T_n d`. If the float state were exact, a proposed rejection would have a margin near `2e-12 t`, far above this second-order term.

The float state is not certified, so that margin is not guaranteed. When it fails, the form can come out with either sign. A non-negative form does not reject, and a negative form is still a valid certificate, because any trial vector with a negative form proves infeasibility.

## Claim levels

| Claim | Level | Basis |
|---|---|---|
| `F < 0` implies no lift | Proven | Argument above |
| Code computes `F` exactly | Tested | `analysis/test_tz_exact.py` |
| Every float rejection confirmed | Measured | 5 cells, `t <= 9` |

- **Not reviewed:** I wrote both the proof and the code. Under `MATH-ROLE` an independent reviewer (`math-fable` or ASTRA) must judge it before any proof use.
- **Not covered:** the later Toeplitz *product* bounds (`vb_sD_`, `vb_s0_`, `vb_s4_`, `vb_toep_logD`) still use uncertified logs. That is the second half of the review's item 1 and stays open.
- **What a keep means:** only that the direct test in `vb_levinson` did not reject. Later float tests on the same node can still reject it: the Toeplitz product bounds, the energy and tail bounds, the lattice test and the moment search in `astra_dfs`. This switch certifies none of them; [A6_fix_first_design.md](A6_fix_first_design.md) adds separate switches for them.
- **Not changed:** with the switch on, float still decides when *not* to propose. A missed proposal loses pruning, never a polynomial.

## Diagnostics

With the switch on, the stderr stats line adds these after `bank=`:

| Counter | Meaning |
|---|---|
| `tz_exact_calls` | Float rejections proposed |
| `tz_exact_confirm` | Proven and pruned |
| `tz_exact_keep` | Kept (sum of the three below) |
| `tz_exact_nonneg` | Kept: `F >= 0` |
| `tz_exact_guard` | Kept: overflow, range or non-finite |
| `tz_exact_mismatch` | Kept: stored moments differ |

`vb_infeasible` counts only confirmed prunes, so it equals `tz_exact_confirm`.\
`tz_exact_nonneg > 0` on a real cell would be a float rejection the certificate could not prove: either a real float error or a weak trial vector. `tz_exact_mismatch > 0` would be evidence for review finding 5.

`muse-resume/pipeline/q_search.py` lists `ENUM_Q_TZ_EXACT` in `RESEARCH_ENV` (active on exact `1`). So proof work refuses the switch, checkpoints stay separate, and test runs keep the counters.

## Cost on the hot path

- **Switch off:** one extra predicted branch, reached only when the float test rejects. Output is byte-identical to the previous commit on the cells below.
- **Switch on, per call:** about `3 n^2 / 2` checked 128-bit multiplies for the moments, `n^2 / 2` for `q_d`, and `n + 1` wide products. No allocation, no library call.
- **How often:** float rejections were 2 % to 16 % of nodes on the measured cells.
- **Measured time:** on `B0 9 4 30 2` (35,606 calls, 395,704 nodes), three alternating runs gave 2.8–3.7 s off and 2.7–4.6 s on. The laptop's noise is larger than the difference, so the cost is **not resolved**. A node run must measure it.

## What was measured

Local runs in WSL, `gcc 15.2`, `-O2`, trace 2, on 2026-12-31.

| Cell | Calls | Kept |
|---|---|---|
| `A0 7 3 23 2` | 126 | 0 |
| `B1 8 3 27 2` | 449 | 0 |
| `A1B0 8 3 27 2` | 2,005 | 0 |
| `B0 9 4 30 2` | 35,606 | 0 |
| `A1 9 5 30 2` | 184,407 | 0 |

On each cell: stdout and stderr (minus `elapsed`) of the new binary with the switch off equal the previous commit's. With the switch on, stdout is equal and stderr is equal after removing the `tz_exact*` fields.

`analysis/test_tz_exact.py` (8 tests, about 9.5 s, most of it compiling) checks:

- **Exact arithmetic:** power sums and form signs against Python integers and `Fraction`s on random prefixes, full-width limbs and nearly cancelling vectors; power sums against the roots of a real lift.
- **Threshold:** a synthetic level-1 prefix (`t = 30`, `L = 2*10^9`, above the command line's `L <= 100000`) with `1 - alpha^2 = -1.7e-11`. Float keeps it; the exact form proves it dead. `alpha = 1` and `alpha < 1` are never proven.
- **Fail open:** NaN, infinity, zero vector, overflow and a corrupted stored moment all keep the node and count why.
- **Disagreement:** a patched test copy turns float values of `1 - alpha^2` in `[1e-6, 1e-3)` into rejections. On `A1 8 4 27 2` the float decision alone then loses 5 nodes. With the switch on, all 5 are refused, 7,634 true rejections are confirmed, and the run equals the unpatched one.
- **Pipeline:** `q_search` treats the switch as a research switch and keeps the counters.

Five deliberately broken copies (flipped sign, always confirm, missing factor 2, ignored mismatch, non-strict test) each fail the test file. Those were run by hand and are not part of the file.

> [!WARNING]
> No real cell showed float and exact disagreeing. The "float rejects, exact refuses" case is shown only with an injected error. Whether real float errors ever reach `1e-9` at `t = 13..17` is still unknown.

## Not checked

- **Depth:** no cell with `t > 9`, and none of the reference cells. Confirmation rate and cost at `t = 13..17` are unmeasured.
- **Other compilers and CPUs:** only `gcc 15.2` on one x86-64 laptop. The integer path does not depend on float settings, but this was not run elsewhere.
- **Full suites:** only `analysis.test_tz_exact`, `analysis.test_lat_u4_default` and `analysis.test_cube_pair_a_default` were run. The other files that read `RESEARCH_ENV` (for example `test_a1b0_alive`, `test_cube_pair_cut_a`, `test_classic_research_counters`, `cluster/test_ckpt_sync`) need CI.
- **`make check`:** only the docs lint was run locally.

## Proposal for a node run (not started)

This is a proposal for the main session to cost and put to Drew. I ran nothing on a node.

- **What:** each reference cell of `analysis/reference_cells.json` twice through the harness (`cluster/ops/test.sh` or `job.py`), once with the switch unset and once with `ENUM_Q_TZ_EXACT=1`, same pinned commit, same node, cell feed on.
- **What we learn:** whether solutions and node counts are identical at real depths, the confirmation rate (`tz_exact_keep` should be 0; any `tz_exact_nonneg` or `tz_exact_mismatch` is a finding to read by hand), and the core-seconds cost of the switch.
- **Before it:** nodes must be updated to a commit that contains the switch, or they refuse the new setting.
- **Placement, time, cost:** not estimated here. Take them from `job.py start ... --pick-only`.
- **Abandon rule:** stop if any cell's solution list differs between the two runs, and keep both outputs.

Turning the switch on for proof work is a `PROOF-PATH` decision and needs the independent review first.
