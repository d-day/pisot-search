# Porting the depth filter

**Domain.** Ordinary unit trace -2, t auxiliary degree, A[0..j] ascending coefficients of G, A[0]=L. Require a validated lift from the current worker. Mode must match the actual enumeration. For A1B0 supply A1 absent/present then B0 absent/present. Other modes use absent/present. Presence refers to Phi3. All tests require both states of every mode to fail. No nonunit or radial assumptions enter this implementation.

## Worker interface

Use astra_walk.h as a review draft for GCC/Clang with signed 128-bit integers. It has not been compiled here. Keep a kill switch and a deadline outside aw_cut. A timeout, exhausted cap, incomplete data, malformed table or arithmetic fault must retain. The caller must verify tables before use, including the exact flags, order, lengths and equality to independently generated constants. Load them once per (t, mode, L, A1). The header checks ranges but cannot detect a forged in-range bound. Do not use a raw structure dump across platforms.

- Build tables with prepare.table(t, b, L, A1, f) for b in A0/A1/B0/B1 and f=0,1. Each row is [ID,z,w[0..2t-1],s[0..2t-1]]. Drop ID when filling aw_row. Do not cast the text data to a structure. An empty table means nonpositive pole mass. The C draft conservatively retains it. Handle that direct contradiction separately if desired.
- **known** uses all 16 rows with cap 0. **walk48** uses the same rows with cap 48. Each split selects ONE row for recursion by least remaining budget after the known moments, breaking ties by first index. **pivot48** uses only the row minimizing remaining budget after A1, computed once offline by pivot.py. Set count=1 for it. Cap 512 is diagnostic only.
- For batch 1, python prepare.py creates bank.txt and rows.txt. A bank header is ID t mode L A1 f count, followed by count rows. A row group header is task unknowns sample count. Its records are zero-based source line, number of splits, bank IDs, then A. The three timing scripts run in separate fresh PowerShell 7.7 processes. Run python patch.py and python pivot.py after prepare to regenerate the two source variants. Compiled .NET process CPU is measured around warmed repeated calls excluding parsing, offline tables, scoring and logging. A 15.625 ms CPU tick is coarse for short groups. Larger reruns and native profiling are needed. Intermediate errors are counted and retained.
- Pass the correct prefix length, nb and mode. The header supports 2<=t<=19, 1<=j<=t, L<=7 and L^(2t-1)<=2^72. Beyond those limits use the arbitrary precision reference or retain. This includes t=12,13 at L=5..7. The timing code uses checked 64-bit integers for the measured walk, with 128-bit intermediates for interval variants. Do not assume long long suffices on the frontier.

## Integer arithmetic

See Foundations.md and Methods.md section A. For each M in (2t+2,4t), use excesses (0,0),(4,4),(8,4),(8,8),(12,8),(12,12),(16,12),(24,16). The grid indices in prepare.py select them. The weight is rounded down first at 10^15 then at 65536. Round the budget up at both scales. The integral shift s is four times the constant pole contribution including the endpoint and the charged orbits, see independent.constants. The generator uses rational log enclosures only.

With P[k]=L^k, the scaled power sum C[k] is

    v = -sum(A[i]*P[i-1]*C[k-i], i=1..k-1)
    C[k] = v - k*P[k-1]*A[k]
    r = floor(64*abs(4*(-1)^k*C[k]+s[k]*P[k])/P[k])
    h -= floor(w[k]*r*r/65536)

The rounded cost is a lower bound since r is 256 times a moment magnitude rounded down. Reject when h<0 or |C[k]|>2t P[k]. At an unknown k try all integers in [(v-2t P[k])/(kP[k-1]),(v+2t P[k])/(kP[k-1])]. C truncation may include an extra integer at either end. Recheck the moment bound. Each candidate passing both bounds debits the cap before descent. Each split has its own budget. At k=t, reflect the coefficients including the final L. Require G(-1)>0, even for B0, and Q(1)=0 exactly in the present state. Compute Q(1) by weighting each A[i] for i<t by 2 if 3 divides t-i and -1 otherwise, plus A[t]. Continue the recurrence through 2t-1. A surviving completion retains immediately.

**Size proof.** Enforce every |A[i]|<=2^40. With n<=38 and P[n-1]<=2^72, each convolution product is at most 2^40 n P[k-1]. The sum is below 2^124. A trial a before checking its size satisfies |a*k*P[k-1]| <= |v|+nP[k]+kP[k-1]. All sums stay below signed 128-bit limits. For |s|<=128, r<=64(4n+128). With w<=65536 the product fits 45 bits. Budgets start within 2^50. The per-split candidate loop checks at most floor(2nL/k)+3 integers per entered state, at most cap+1 states, and at most cap reflected tails. Cost is bounded, not constant in microseconds.

## Other tests and proof replay

The three-coordinate projection uses x=|Q(0)|, y=Q(1), z=Q(2), with z congruent to x modulo 2. Through K=2j+1 the logarithmic derivative is affine in the unknown tail, since two changes first interact at 2j+2. Project the first t-j-3 coordinates over the reals by positive Schur complements. Restrict x, then y, then z using the integer quadratic formula. The proof implementation obtains columns by exact finite differences and independently eliminates coordinates. For the site extension take every mask of 4,5,7 for each cube state, setting z=0 if 4 is present. The projection needs t<=K and j<=t-3. Short or deficient cases defer to the general walk. The recorded grid is smaller than the historical t17 bank and does not reproduce the user's worker hook.

A2mask separately checks all 64 flags for 3,4,5,7,11,13 on known moments with M=2t+2. Extend the prime formulas in Methods.md by r=p-1, discriminant p^(p-2), c(k)=(-1)^k times (p-1 if p divides k else -1). Ignore extra numerator improvements. A mask exceeding the available degree is impossible. At residual degree zero compare with the unique scaled product. This screen measures the inexpensive known-moment part, not full quotient projection for all masks. Full A2 by itself already needs t>=16.

For predict stages the Toeplitz matrix of the unweighted 2t distinct unit roots is strictly positive definite through size 2t by Vandermonde rank. For previous predictor a with a[0]=1 and energy E, form v=sum a[i] p[k-i]. Positivity requires |v|<E. Update by adding -v/E times the reversed predictor shifted to degree k and set E'=E-v^2/E. This follows by orthogonal projection onto the reverse prediction error. Positive.cs encloses this recursion with centers and absolute errors in units of 2^-32. Uncertain steps disable the predictor. replay.py instead uses exact integers. At order k it stores a[i] times L^i and E times L^(2k) over the same positive denominator. The common factor cancels in every comparison.

The terminal interval variant tests G' by Schur recursion. Simple unit roots imply G' strictly inside the disk by Gauss-Lucas and strict convexity. A stable polynomial v in descending order has |last|<|first| by the product of roots. Subtract last times the reverse polynomial from first times v and divide by z. Rouche on the unit circle preserves stability. Walk.cs tracks a uniform error on this transform, at most 4*max*err+2*err^2 before rescaling. The checker uses exact gcd reduction. This is a replacement for the old one-parameter box test. No claim is made about the timing of that old test.

Coordinates and masks are necessary conditions only. The code can reject an auxiliary Q that a worker would print. Use shadow mode for output-preserving tests.
