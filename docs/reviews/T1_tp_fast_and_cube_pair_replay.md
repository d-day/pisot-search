# Review of `ENUM_Q_TP_FAST=1` and an exact replay of `ENUM_Q_CUBE_PAIR=2`

This note records a review of two research switches in `enum_q.c` by a model other than the one that wrote them.
Both switches stay off by default, and the worker refuses proof work while either is set.

* Reviewer: Claude Opus 5.5 (`hard-opus-5-5`), on 2026-12-27.
* Reviewed: `enum_q.c` at `origin/main` `e837b869`, plus this branch's small changes.
* Authors: Fable wrote the tail penalty (`docs/FABLE_REVIEW.md` item 6) and `ENUM_Q_TP_FAST` (`PR #42`). ASTRA proposed the cube-pair cut (`PR #43`, `PR #107`).

**Verdict, `ENUM_Q_TP_FAST=1`: sound as far as checked.**
The double-precision penalty never exceeded the exact bound in 222,530 checks.
Two separate safety margins each cover its rounding on their own.

**Verdict, `ENUM_Q_CUBE_PAIR=2`: no wrong prune on the slice replayed.**
All 374,730 decisions `enum_q` made on four small `t = 13` windows agree with the exact bound.
That is evidence on a slice, not a proof for whole cells.

## `ENUM_Q_TP_FAST`: what changes

The tail penalty is a lower bound on how much the not-yet-chosen coefficients must add to the energy.
`ENUM_Q_TP_FAST=1` computes the same kind of bound with cheaper, double-precision arithmetic.
The question is whether its rounding can ever make the bound too large, which would cut a branch that should stay.

The bound is a Cauchy–Schwarz (dual) certificate, and it holds for any multiplier vector.
For tail rows $r = b + Xg + Gx$ with $|x_i| \le B_i$, weights $s_k = \sqrt{w_k}$ and any vector $\rho$, put $\lambda = s\rho$; then

$$\sum_k (s_k r_k)^2 \;\ge\; \frac{\bigl(|\lambda\cdot(b+Xg)| - \sum_i |\lambda\cdot G_i|\,B_i\bigr)_+^2}{|\rho|^2}.$$

`enum_q` picks $\rho = r_b + X r_g$ by projecting away the columns $G_i$.
The switch changes three things, and only rounding is at stake in each.

1. **Projection:** `TP_PROJECT` skips its long-double refinement step. Any $\rho$ is allowed, and the terms $|\lambda\cdot G_i|B_i$ are computed from the $\rho$ actually used, so a worse projection only weakens the bound.
2. **Error scale:** `gam` grows from `256 × 2^-63` to `256 × 2^-52`. Every sum in `tp_node_prepare` is still long double, so this only widens the error terms `e0`, `e1`, `e2`.
3. **Evaluation:** `tp_pen` works in double. It adds `pad` to the numerator's error, an absolute and relative `1e-12` term to the denominator, and shrinks the result by `(1 - 1e-9)`.

**Why the evaluation is safe.**
Write the penalty as $(|n(X)| - e(X))_+^2/d(X)$ with $n(X) = n_0 + n_1X + n_2X^2$ and $d(X) = d_0 + 2d_1X + d_2X^2$, where $e$ contains $\gamma\sum_j a_j|X|^j$ and each $a_j \ge |n_j|$ is the sum of absolute values behind $n_j$.

Whenever the penalty is positive, $|n(X)| > e(X) \ge \gamma\sum_j |n_j||X|^j$.
So the double rounding of $n_0, n_1, n_2$ and of the sum, a few units of $2^{-53}$ times $\sum_j |n_j||X|^j$, is far below $\gamma = 2^{-44}$ times the same quantity, and `pad` covers it a second time.

For the denominator, Cauchy–Schwarz gives $|d_1| \le \sqrt{d_0 d_2}$, so $2|d_1||X| \le d_0 + d_2X^2$.
The double rounding of $d(X)$ is then at most a few units of $2^{-53}(d_0 + d_2X^2)$, which the `1e-12` term covers by more than three orders of magnitude.

The final division and square add a few more units of $2^{-53}$, which the `(1 - 1e-9)` shrink covers.

## `ENUM_Q_TP_FAST`: the numerical check

`analysis/tp-fast/check_tp_fast.py` cuts the coefficient block out of `tp_node_prepare` unchanged and runs it with the real `tp_pen`.
It feeds random tail rows whose entries are exact fractions `cst / L^k`, as `tp_build` makes them.
Then it checks every returned penalty against the bound above in exact `Fraction` arithmetic, using that path's own $\rho$.

The random rows include near-dependent columns and rows whose remainder nearly vanishes at an integer $X$ (between `1e-12` and `1e-2` of its size).
Offsets $X$ run over $-40 \ldots 40$, $\pm 1000$ and $\pm 99999$.

| Run | Checks | Violations |
|---|---|---|
| seed 1, `-march=native` | 74,120 | 0 |
| seed 2, `-march=native` | 75,310 | 0 |
| seed 3, `-march=x86-64 -O3` | 73,100 | 0 |

* **Margin used:** every positive penalty stayed below the exact bound by at least `1.003e-9` of it (fast) and `1.00006e-12` (default), which are the two final shrink factors.
* **Fast vs default:** the fast penalty is at most the default one in 98.8% of positive cases. It is larger in the rest, by a factor up to `1.00004`, and in a few cases positive where the default is 0. That is allowed: the two paths use different $\rho$, and each was checked against its own exact bound.

**Controls.**
Copies of `enum_q.c` with parts changed show what the check can see, on 200 instances (seed 1) each.

| Copy | Violations |
|---|---|
| fast result times `1 + 1e-6` | 20,109 |
| fast denominator pad removed | 0 |
| fast pads and shrink removed | 0 |
| fast `gam` at long-double size | 0 |
| both of the last two | 2 |

So the check does catch an overstated penalty.
Either the wide `gam` or the pads alone keep the fast path below the exact bound here; with both removed, double rounding shows up at `3e-16` of the value.

## `ENUM_Q_CUBE_PAIR=2`: exact replay of `enum_q`'s own decisions

The earlier check, `astra/check_sample.py`, tests ASTRA's own sampler, not what the C code decides.
This replay reads the decisions straight from `enum_q` and decides each one again in exact arithmetic.

* **Trace:** with `ENUM_Q_CUBE_PAIR` on, `ENUM_Q_CUBE_PAIR_TRACE=<file>` makes `cp_cut` write one line per call: the coefficients, the masks before and after, `cur_F0` and the eight floating values. It writes to that file only.
* **Replay:** `analysis/cube-pair/replay_c.py` rebuilds the coefficients of $G$ from the enumerated integers and checks them against the trace. It then recomputes the two-case mask at every depth with ASTRA's exact rational bound from `check_sample.py`, extended from depth `t - 4` to any depth below `t`.
* **Rule:** a wrong prune is a case bit that `enum_q` cleared while the exact bound keeps it, at that depth or earlier. Each bit cleared at a call must also be cleared by the exact bound at that depth.

| Window | Calls | Cuts |
|---|---|---|
| `t=13 L=7` | 234,666 | 157,008 |
| `t=13 L=4` | 57,767 | 22,011 |
| `t=13 L=6` | 52,241 | 33,643 |
| `t=13 L=5` | 30,056 | 16,002 |

* **Result:** 374,730 calls, 295,254 case bits cleared, 228,664 prunes, **0 wrong prunes**, 0 coefficient mismatches.
* **Closest call:** the kill nearest the boundary has exact value `-6.5e-5`, against the code's cut at `-1e-5`.
* **Agreement:** after allowing for the code's `F × (1 + 1e-6)` pad, the floating values match the exact ones to `1.7e-7`. The gap grows with depth, from `5.5e-9` at depth 1.
* **Looser in four calls:** the exact bound clears a bit the code keeps. That is safe.
* **Same results:** the four windows have no survivors with the switch on or off, so this says little. With the switch off, and with it on, this branch's build gave the same output and counters as `origin/main`. The trace changed neither.
* **Control:** a copy that cuts at `value < 5` instead of `-1e-5` gave 6,544 flagged wrong prunes.

## What I did not check

These are open, and each would need its own work.

* **Whole cells:** both checks cover samples, not whole cells or `t = 14 … 17`. The cube-pair cut is still floating point with a fixed `-1e-5` margin.
* **The kernel:** I took ASTRA's kernel derivation (`astra/kernel.md`) and the default tail-penalty mathematics (item 6) as given, and checked only rounding and agreement with them.
* **Shared inputs:** the inputs both tail-penalty paths share, such as `ck_offt_` and `sqrtl` of the double kernel weights, were not checked.
* **Rounding of the data:** the default path relies on `gam` to cover the long-double rounding of `cst / L^k`. The check includes that rounding, but only for the random rows above.

## Reproduce

These run in seconds to minutes on one Linux or WSL machine and touch nothing else.

```bash
python3 analysis/tp-fast/check_tp_fast.py --instances 300 --seed 1
gcc -O3 -fno-math-errno -march=native -o /tmp/enum_q muse-resume/pipeline/enum_q.c -lm
ENUM_Q_MODE=B1 ENUM_Q_TRACE=2 ENUM_Q_CUBE_PAIR=2 ENUM_Q_CUBE_PAIR_TRACE=/tmp/cp_L7.txt \
  /tmp/enum_q 13 7 43 2 140 140 1204 1204 5840 5842 > /dev/null
python3 analysis/cube-pair/replay_c.py /tmp/cp_L7.txt
```

The other windows are `13 4 46 2 88 88 842 842 4597 4598`, `13 6 44 2 124 124 1104 1104 5551 5552` and `13 5 45 2 107 107 991 991 5209 5209`.
