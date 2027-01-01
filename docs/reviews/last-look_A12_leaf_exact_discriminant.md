# Item A.12: a certified discriminant for the leaf test

*Design: Fable, 2026-12-23. Fixes the gap found in
[elbowroom_A5_integer_lattice_tail.md](elbowroom_A5_integer_lattice_tail.md). Fable found the gap and wrote
this fix, so a review by Fable is not independent. A second reviewer (Opus or ASTRA) is
wanted.*

## The gap

At a complete Q the search rejects when a lower bound `lb` on the total mass exceeds F0:

    lb > F0 (1 + 1e-7)

`lb` falls as log|disc Q| rises. The code takes log|disc Q| from the values of Q at the
roots of Q′ in double precision. The error of that number grows about sixfold per step in
t and passes the margin at t = 14. Six real Pisot unit polynomials at t = 15 to 17 are
rejected.

## What is sound

A rejection is sound if the number used for log|disc Q| is **at least** the true value,
and the rest of the arithmetic has an error far below the margin. Keeping a leaf is
always sound. So only rejections need a certified number.

## The fix

**Rule.** The double-precision test stays as a filter. Whenever it would reject a leaf,
in step 4 of `rec` or in `lf_reject`, the decision is made again with a certified upper
bound `ld_x ≥ log|disc Q|`. The leaf is rejected only if the second decision also rejects.
If no certified bound is available, the leaf value is not used at all (step 4 falls back
to `cur_log_disc_max`, as it does today for a degenerate leaf, and `lf_reject` is skipped).

**The certified bound.** Q has integer coefficients Q_0 = L, Q_i = (−1)^i E_i. Let

    D = Res(Q, Q′) / L,

an integer with |D| = |disc Q|. This is the same quantity the code uses now
((2t−2) log L + t log t + Σ log|f(r_i)| with f = Q/L).

1. **Size.** With S = Σ|Q_i|, Hadamard's bound on the Sylvester matrix gives
   |Res(Q, Q′)| ≤ ‖Q‖^(t−1) ‖Q′‖^t ≤ S^(2t−1) t^t. Let B = (2t−1) log₂S + t log₂t.
2. **Primes.** Take the first k primes below 2⁶², with k the least number such that
   61k ≥ B + 8. Every prime exceeds 2⁶¹, so their product M exceeds 4|D| with 7 bits to
   spare for the rounding of B. The primes are found at start-up by a deterministic
   Miller–Rabin test (bases 2, 3, 5, 7, 11, 13, 17, 19, 23, 29, 31, 37, which is proved
   exact below 3.3·10²⁴).
3. **Residues.** For each prime p, compute Res(Q, Q′) mod p by Euclid's algorithm on
   polynomials over the field of p elements, then multiply by L⁻¹. Both leading
   coefficients, L and tL, are nonzero mod p because p > tL. So the degrees are kept and
   the result is the residue of the integer D.
4. **Mixed radix.** Garner's algorithm gives digits 0 ≤ v_i < p_i with
   X = v_0 + v_1 p_0 + v_2 p_0 p_1 + …, X ≡ D mod M, 0 ≤ X < M. It uses arithmetic mod
   p_i only; no big integers.
5. **Sign.** Since |D| < M/4: if D > 0 the top digit is below p/4, and if D < 0 it is at
   least 3p/4 − 1. Take D negative when the top digit is at least p/2, and then replace
   each digit by p_i − 1 − v_i, which gives the digits of |D| − 1. A top digit in
   [p/4, 3p/4 − 1) cannot occur; if it does, no bound is returned. If every residue is
   zero, D = 0 and no bound is returned.
6. **Logarithm.** Let j be the highest nonzero digit. If j ≤ 1 the value fits in
   `__int128` and is used directly (plus 1 if digits were complemented). Otherwise the
   digits below j−2 contribute less than one unit of digit j−2, even after the +1 of the
   complemented case, so

       log|D| ≤ Σ_{i<j} log p_i + log( v_j + (v_{j−1} + (v_{j−2} + 1)/p_{j−2}) / p_{j−1} ).

   This is evaluated in `long double`, with prefix sums of log p_i computed once. With a 64-bit
   mantissa (x86) its rounding error is below 10⁻¹⁵, and rounding the result to a double
   loses at most 2.3·10⁻¹³. The code returns that value plus 10⁻¹², as a double. Where
   `long double` has a shorter mantissa the sums could lose more than the pad, so there
   the function returns no bound and no leaf is rejected on its discriminant. Nothing here can overflow.

**The rest of the test.** With `ld_x` in hand, `lb` is a short chain of double operations
on numbers below a few thousand: logs of integers below 2⁵³, one `exp`, a handful of sums
and products. With `log` and `exp` correct to 1 ulp (glibc), the relative error of `lb` is
below 10⁻¹¹, ten thousand times under the margin. F0 is a difference of terms of size at
most a few hundred, so its absolute error is below 10⁻¹³; the second decision therefore
uses

    lb > F0 (1 + 1e-7) + 1e-10.

## What the fix does not cover

* **Leaves already rejected.** Leaf rejections are not logged. Cells with t ≥ 14 that were
  run with the old test have to be run again. At t = 13 the largest error measured was 78%
  of the margin; that is a measurement, not a proof.
* **Other double-precision steps at the leaf.** The sign check on `hv[i] + c`, the range of
  the last coefficient, and `cur_log_disc_max` all come from the same double-precision
  values. They are part of the base search and are not changed or reviewed here.
* **`smode`.** Its own leaf test (`sm_leaf_rej`) is not changed. Production does not use it.

## Tests the build must pass

1. **The bound itself.** On random integer polynomials of degree 2 to 31, including
   negative and zero discriminants and coefficients up to 10¹⁵:
   0 ≤ ld_x − log|D| ≤ 2·10⁻¹² against exact integers, and "no bound" exactly when D = 0.
2. **Real polynomials.** `analysis/astra/leaf_check.py`, updated: the same inequality on
   every leaf of the 2,566 real polynomials and 1,193 survivors, and all six lost
   polynomials printed. Exit 0.
3. **No change where the old test was right.** On the small cells of `lat_check.py`
   (t = 6 to 11) the printed survivors are identical before and after.
4. **Cost.** Nodes per second on one t = 12 and one t = 13 benchmark cell, before and
   after, and how often the certified bound is called and how often it overturns the
   double test.

## Results

*Implementation by Claude Sonnet 5.5 from the design above, 2026-12-23. The design was not
changed. Timings come from a laptop that was running other jobs, so they are rough.*

The code is in `muse-resume/pipeline/enum_q.c` (v0.9): `leaf_ld_certified`, the second
decision in step 4 of `rec` and in `lf_reject`, and three counters on the stderr summary line.
Build with `-DLEAF_DISC_SELFTEST` for a driver that reads polynomials from stdin and calls the
same function.

**1. The bound itself.** `python3 analysis/astra/leaf_disc_check.py bound` (seed 1). 26,153
random integer polynomials of degree 2 to 31, compared with the exact integer |D| at 60 digits.

| Kind | Number | D = 0 | Largest k | Smallest ld_x − log\|D\| | Largest ld_x − log\|D\| |
|---|---:|---:|---:|---:|---:|
| Small coefficients | 9,600 | 26 | 11 | 9.8·10⁻¹³ | 1.02·10⁻¹² |
| Coefficients up to 10⁹ | 4,800 | 0 | 37 | 8.9·10⁻¹³ | 1.11·10⁻¹² |
| Coefficients up to 10¹⁵ | 3,600 | 0 | 57 | 7.7·10⁻¹³ | 1.23·10⁻¹² |
| Repeated factor | 2,400 | 2,400 | 22 | | |
| Real-rooted, distinct roots | 2,400 | 0 | 56 | 8.9·10⁻¹³ | 1.11·10⁻¹² |
| One complex pair (disc < 0) | 2,400 | 0 | 56 | 8.9·10⁻¹³ | 1.11·10⁻¹² |
| Degree 28 to 31, built to need many primes | 600 | 0 | 57 | 7.7·10⁻¹³ | 1.23·10⁻¹² |
| Cyclotomic, x^n − x − 1, x^n − 2, the t = 15 to 17 family | 336 | 0 | 8 | 9.9·10⁻¹³ | 1.01·10⁻¹² |
| Roots 0 to d−1 (d ≤ 18) | 17 | 0 | 32 | 9.8·10⁻¹³ | 1.02·10⁻¹² |

No failure. The bound was never below log|D| and never more than 1.23·10⁻¹² above it (limit
2·10⁻¹²). "No bound" came back for exactly the 2,426 polynomials with D = 0. The Hadamard
size k was at most 57, and |D| < M/4 held in every case. Ten more polynomials of degree 30 or
31 with coefficients near 2⁶² need k > 64, and all ten return "no bound". The inputs keep
1 ≤ L < 2³¹ (L is an `int` in `enum_q.c`) and every |coefficient| < 2⁶². The real-rooted
cases use distinct rational roots, and the degree is drawn again until the coefficients fit.
Run time 930 s. Exit 0.

**2. Real polynomials.** `python3 analysis/astra/leaf_check.py`, now with the certified bound
printed at each leaf. The columns of the old table are unchanged. All 2,566 real polynomials
and 1,193 production survivors reach the leaf and satisfy 0 ≤ ld_x − log|D| ≤ 2·10⁻¹²: the
smallest value is 9.93·10⁻¹³ and the largest 1.007·10⁻¹². A bound came back at every leaf.
The six real polynomials that were not printed (t = 15, 16, 17) are now printed: the double
test rejects them (1, 2 and 3 at t = 15, 16, 17), and the certified bound keeps them. "Not
printed" is 0 at every t. Run time 486 s. Exit 0. Output: `analysis/astra/leaf_check_run.txt`.

**3. No change where the old test was right.** `python3 analysis/astra/leaf_disc_check.py
parity --old <origin/main enum_q.c>`: the 150 small-cell runs of `lat_check.py` (t = 6 to 11,
modes A0 A1 B0 B1 A1B0, the pins and node cap of its `run_cells`). The old and new binaries
print identical solutions (335 in each) and report identical node counts in all 150 runs. The
certified bound was asked for 80,058 times, returned no bound 0 times, and overturned the
double test 0 times. Exit 0.

`python3 analysis/astra/lat_check.py prunes` gives the same counts as before the change (only
the run time differs), exit 0. `broken --stride 12`: 0 of 4 broken versions unnoticed, exit 0.
`planted`: all 3,745 pinned and 3,745 window runs print their polynomial. The 16 "LOST with and
without the lattice step" lines of the old run are gone. Exit 0 (it was 1). Output:
`analysis/astra/lat_check_run.txt`.

**4. Cost.** Old and new binaries built with `gcc -O3 -march=native -fno-math-errno`, each run
twice, trace −2, with the node cap per level shown. Printed solutions and node counts are
identical in all runs.

| Cell | Cap | Nodes | Old wall | New wall | Certified calls | No bound | Overturned |
|---|---:|---:|---:|---:|---:|---:|---:|
| B1 t=12 L=3 | 10⁶ | 7,462,051 | 28.2, 29.2 s | 27.7, 27.7 s | 37 | 0 | 0 |
| A1B0 t=12 L=2 | 2·10⁶ | 2,844,005 | 24.1, 24.1 s | 25.2, 25.9 s | 4,184 | 0 | 0 |
| B1 t=13 L=4 | 10⁶ | 21,386,707 | 62.1, 60.9 s | 59.4, 60.2 s | 0 | 0 | 0 |
| A1B0 t=13 L=2 | 10⁶ | 4,922,093 | 30.2, 30.7 s | 29.9, 30.2 s | 9 | 0 | 0 |

The certified bound is asked for only when the double test rejects a leaf, and few leaves are
reached, so the cost is small. The most leaf-heavy cell (A1B0 t = 12 L = 2) was 5% to 7% slower
in two runs; the others are within the noise of the laptop. Measured alone on random
polynomials, the function takes about 64 µs per call at t = 12 and 90 µs at t = 13 (coefficients
up to 10⁵ and 10⁶), and the start-up (primes and inverse table) takes 8 ms. The three counters
show that in these cells the certified decision never differed from the double one. The
overturned count is not a measure of the t ≥ 14 loss, which needs leaves the double test gets
wrong.
