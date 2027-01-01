# Review of item A.11: the endpoint-first integer cut and the parity rule for B1

*Reviewer: Fable, 2026-12-25.
Reviewed: `docs/ASTRA-tree.md`, `docs/ASTRA-Round-2.md` §4, `docs/FABLE_REVIEW.md` item 11,
and in `muse-resume/pipeline/enum_q.c` (at `origin/main`) the `ep_cf_` block of
`tp_node_prepare` and the "endpoint-first 1D integer" block of `rec`.*

**Verdict: reviewed, no gap found in the argument or in the C code; the floating-point margins are measured, not proved.**
The parity rule is true, the change of coordinates is correct, and the code computes the documented inequality with every margin pointing the safe way.
The cut rests on three things I did not re-derive (total mass F, the AM–GM step, the tail-penalty bound), which belong to items 1, 3 and 6.
To reproduce: build `enum_q.c` with `gcc -O2 -lm` and run the cells listed under "What I checked" with `ENUM_Q_EP_CUT=1` and `=0`.

## The claim

In case B with δ = 1, at depth n with u = t − n in {2, 3, 4} coefficients unknown, write m = H(−1) = (−1)^t Q(0).
Every valid completion satisfies, for its own m and p (p = 2 if m is even, else 1):

    (z + r·b0)² − N·log(1 − p/(mF)) ≤ S,   m ≥ 1,   mF > p

Here b0 is the integer that fixes Q(0), r and z come from a projection of the tail rows, and S is the energy slack left after the real residual.
The node is rejected when no integer b0 passes.

## What I checked

### Premises

| Premise | Result |
|---|---|
| Parity | True |
| Mass at −1 | True |
| Sign of m | True |
| Coordinates | Correct |
| Rows affine | Correct |
| No double charge | Correct |

- **Parity.** P(1) − P(−1) is twice the sum of the odd coefficients, D(1) = 2P(1) = −2Q(4), and Q(4) ≡ Q(0) mod 2.
  This holds for every integer P in odd case B; it does not use the trace or t.
- **Mass at −1.** It is |P(−1)|/|Q(0)| because |D′(−1)| = |Q(0)|, and P(−1) is a nonzero integer of the parity of Q(0).
  Q(0) ≠ 0 is needed; the code skips `m128 < 1`, so Q(0) = 0 is never given a mass bound.
- **Sign of m.** Q has leading coefficient L > 0 and all t roots in (0, 4), so (−1)^t Q(0) > 0.
- **Coordinates.** `U[i] = C[i] + sgn*C[u-1]` moves `A_{n+1+i}` by 1 and `A_t` by ∓2 so that H(−1) is unchanged; I checked the sign.
  The map (A_{n+1}, …, A_t) → (a_i, b0) is integer and unimodular, and A ↔ Q coefficients is unit triangular.
- **Rows affine.** `tp_build` keeps rows k ≤ 2n − 1 (not the 2n + 1 of the document), so no square of an unknown enters.
- **No double charge.** `reqA` uses the full F, with no mass at −1 removed, so replacing F by F − p/m is a new charge.
  The slack S already has the real residual `tp_p[q][0]` removed, which is sound because `qend` lies in the column span and the residual is orthogonal to it.

### Scope in the code

The cut runs only when `ep_on && mode==MODE_B1 && u>=2 && u<=4`, inside `tp_ready_[n]` (needs `2*n-1 > t`, `n <= t-2`, not `smode`).
It is **not** restricted to trace −2 or to t = 12..17; nothing in the argument needs that.

### The C code against the formula

| Formula | Code |
|---|---|
| m | `href + (t&1 ? -b0 : b0)` |
| p | `(m128 & 1) ? 1.0 : 2.0` |
| Endpoint cost | `-N*log1p(-pv/(mv*F))` |
| Row cost | `(fabs(y + r*b0) - err)^2`, floored at 0 |
| S | `bnd - tp_req[0] + 1e-5*(1+fabs(bnd))` |
| Interval | `ceil((-h-y)/r)` to `floor((h-y)/r)` |

- `ep_href0_[n]` is 2·Σ_{j≤n} (−1)^j A_j with exact `__int128`, and each step of E adds 2; both checked by hand.
- F is raised by `1 + 1e-6`, which lowers the endpoint cost: safe direction.
- `err` is subtracted from the row cost and added to the interval half-width: safe direction.
- An interval wider than 512 integers is not cut: safe.
- An empty interval is cut: correct, given the margins.
- **Reuse across nodes.** `tp_node_prepare` clears `ep_ready_[n]` and all four `ep_cf_[n][q].ok` first, and `rec` reads them only after a call at this node.
  `tp_nm` is 1, and `vb_on = 0` when `2*t >= 62`, so indices stay inside 64 × 4.

### Tests run

All with `gcc -O2`, WSL Ubuntu, one CPU, the `origin/main` file.

**On against off, trace −2, B1.** `ENUM_Q_MODE=B1 ENUM_Q_TRACE=2 ./enum_q t L (4t−2−L) 2`.

| Cells | Result | Cuts |
|---|---|---:|
| 11 cells | Identical output | 8,046,555 |
| (10, 4) | Undecided | — |

- The 11 cells: t = 8 and 9 with L = 2..5; t = 10 with L = 2, 3; t = 11 with L = 2.
- (10, 4): the run with the cut off hit my 45 s timeout. That is undecided, not a pass.
- This test is weak: no real polynomial is expected at trace −2, so equal output only shows the cut removed nothing printable.

**On against off, other traces, B1.** `ENUM_Q_TRACE=1` and `=0`, t = 6..9, L = 1..3, ceiling (4t + 2 − 2k − L)/2.

| Cells | Result | Cuts |
|---|---|---:|
| 16 cells | Identical output | 1,667,993 |

- 107,091 printed lines, the same with the cut on and off.
- So no printed candidate at these traces was removed by the cut.
- **Inferred:** that real Pisot units are among those lines (item A.3 reports 1,403 in B1 at other traces). I did not certify any line myself.

**Instrumented copy** (`enum_q_zz.c`, counters only, decisions unchanged), eight trace −2 cells, 25 s each:
(9,4), (10,3), (12,3), (13,4), (14,5), (15,5), (16,6), (17,7).

| Quantity | Worst seen |
|---|---:|
| Nodes prepared | 5,180,593 |
| Column dropped (`nq < u`) | 0 |
| Residual · `qend` | 1.5·10⁻¹⁷ |
| `qend` norm − 1 | 3.8·10⁻¹⁹ |
| `qend·C[u-1]` against `r` | 9.6·10⁻¹⁹ |
| `r` / column norm, smallest | 0.075 |
| `e_orth`, largest | 3.8·10⁻⁷ |
| \|y\|, largest | 6.1·10⁶ |
| \|b0\|, largest | 8.3·10⁴ |
| S, largest | 40.3 |
| Closest cut, (cost − S)/(1 + S) | 3.2·10⁻⁷ |

At (17,7) the cut never ran in 25 s, so t = 17 is not measured.

## Gaps and what is only measured

No step of the argument failed. These allowances are fixed numbers with no proof behind them:

1. **`1e-9` in `err`.** It must cover the rounding of `d0`, `d1`, `y` and `r*b0` in double.
   With |y| up to 6·10⁶ that rounding is about 10⁻⁹, the same size as the allowance.
2. **`1e-5*(1+fabs(bnd))` in S.** This is the margin that really protects the decision.
   My estimate of the cost error is 2·√S·10⁻⁸ ≈ 10⁻⁷, about 100 times smaller; estimated, not proved.
3. **Residual orthogonal to `qend`.** Charging both the real residual and the `b0` row needs this.
   It is not tested in the code and would fail if the double QR dropped a column; that never happened in 5.2 million nodes.
4. **`qend·C[u-1] = r` and |`qend`| = 1.** Not in `err`; measured error 10⁻¹⁸ times |b0| ≤ 10⁵.
5. **`ceil`/`floor` and the cast to `long long`.** Rounded to nearest, and the cast overflows above 9·10¹⁸; |b0| seen is 8·10⁴.
6. **`1e-6` on F** and the `log1p` rounding: safe direction, size not proved.

### Mismatches between documents and code

- `docs/ASTRA-tree.md` says "no production change" and asks for outward-rounded bounds before use; the code is in production with fixed margins.
- `docs/FABLE_REVIEW.md` says "certified interval"; the interval is floating point with margins, not certified.
- The document targets u = 4 and moments to 2n + 1; the code uses u = 2..4 and rows to 2n − 1 (the document's own integration note).
- The document targets trace −2; the code applies the cut at any `ENUM_Q_TRACE`.

None of these looks like a bug. **Question for the owner:** should items 1 to 5 get a proved bound (as item 12 did), or is a measured margin accepted here?

## What I did not check

- **F, the AM–GM product bound and the energy inequality** (items 1 and 3), and **the tail rows and weights** (item 6: `ck_const_`, `ck_kap_T_`, `tp_pen`, dropping rows with `tp_sw_ = 0`). The cut is conditional on them.
- **The two t = 11 survivors.** `docs/reviews/elbowroom_A5_integer_lattice_tail.md` does not name them, and my only t = 11 cell, L = 2, printed the same 9 lines on and off. Not reproduced.
- **An exact replay** of single decisions in rational arithmetic (the method of `ed_check.py`); no `mpmath` here.
- **ASTRA's `cut.cjs`**; not run.
- **t = 17, and any full production-size cell.**
- **Other compilers, flags or CPUs** (`-O3`, `-march=native`, no x87 `long double`).

## Second reviewer

One reviewer, small budget.
A second reviewer should replay a sample of cut decisions exactly from the integer prefix, including t = 16 and 17, and should look for a node where the double QR drops a column.

Effort: 9 files read in part (about 700 lines of `enum_q.c`), 13 shell commands, three WSL runs of about 2, 4 and 4 minutes.
The review was run at medium effort on a small budget.
