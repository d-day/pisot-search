# Stage-2 optimization results (`enum_q.c` v0.4): moment and energy bounds on the unit circle

> **Archived 2026-12-26.**
> Historical record, not current truth.
> See `docs/INDEX.md` for the current map.

> **Cleanup note.**\
> Files this record names that no longer exist (for example `cluster/control/`, `docs/control-mockup.html`, `cluster/all_shards_watchdog.sh`, `muse-resume/old_racer/`, `docs/archive/`, `analysis/test_patches.py`) were removed in the dead-code cleanup.\
> The last copy of each is in git tag `archive-2026-12`.\
> The text below is unchanged.

Response to `FABLE_OPTIMIZATION_HANDOFF.md` (in the archive tag).\
Date: 2026-12-20.

## 1. Summary

Three sound in-tree prunes were added to `muse-resume/pipeline/enum_q.c`.\
All of them come from
one change of viewpoint: instead of the roots $y_j\in(0,4)$ of $Q$, use the $N=2t$ roots
$z_j^{\pm1}$ of $A_0(z)=z^tQ((z+1)^2/z)$ on the unit circle and their power sums
$c_k=\sum_j (z_j^k+z_j^{-k})$.\
The prefix $E_1,\dots,E_n$ determines $c_1,\dots,c_n$ exactly.

| Prune | What it uses | Status |
| :--- | :--- | :--- |
| Toeplitz feasibility + Verblunsky product | $c_1..c_n$ are moments of a positive measure; $\Delta_z=N^N\prod(1-\alpha_j^2)^{N-1-j}$ | proved here (§3.1), implemented |
| Energy-LP bound (Cohn–Kumar majorants) | $\log D\le N\log N-\sum_{k\le n}\lvert\kappa_k\rvert\,c_k^2+\dots$ | proved here (§3.2), implemented |
| Leaf factored AM-GM | cyclotomic factors of $Q$ (degree $\le 3$) split off exactly at the leaf | implemented (§3.4) |

Measured effect (same machine, same binary with the new prunes switched off as the v0.3 reference):

| Task (trace $-2$) | v0.3 nodes | v0.4 nodes | v0.3 time | v0.4 time | Q emitted v0.3 → v0.4 |
| :--- | ---: | ---: | ---: | ---: | :--- |
| `B8 d1 L4` | 8,008,124 | 570,908 | 9.0 s | 1.6 s | 526 → 0 |
| `B9 d1 L4` | 313,087,733 | 8,428,532 | 380 s | 21 s | 5,191 → 19 |
| `B9 d1 L3` | 163,218,409 (ledger) | 2,416,347 | 1,020 s (ledger) | 6.3 s | 19,983 → 13 |
| `B10 d1 L2` | > 713,490,253 (checkpoint, 124/172 subtasks) | 1,145,427 | > 3,900 s | 3.8 s | > 7,696 → 5 |
| `A10 d0 L4` | > 915,379,456 (checkpoint, 120/251 subtasks) | 7,312,785 | > 5,603 s | 17 s | > 3,996 → 0 |
| `B10 d1 L3` | > 617,081,261 (checkpoint, 71/292 subtasks) | 22,503,994 | > 8,968 s | 60 s | n/a → 112 |
| `B11 d1 L2` | not attempted | 6,673,703 | | 26 s | n/a → 25 |
| `B11 d1 L3` | not attempted | 200,202,004 | | 699 s | n/a → 857 |
| `A11 d0 L4` | not attempted | 101,553,053 | | 314 s | n/a → 0 |
| `B12 d1 L2` | not attempted | 37,428,793 | | 154 s | n/a → 136 |

Single core each; the $t\ge10$ runs shared the machine with each other and with the gate runs.\
`B11 d1 L4`
was started and stopped unfinished after about 45 minutes.\
The 29 recorded $t=9$ AM-GM survivors of `B9 d1 L3` / `B9 d1 L4` and the 2 recorded `B10 d1 L2`
survivors are all still emitted.\
Growth per unit of $t$ drops from about $39\times$ to about
$6\times$ ($L=2$), $9\times$ ($L=3$) and $14\times$ ($L=4$).

What this does **not** do: it does not make $t=17$ reachable for every $L$.\
Extrapolating the
measured growth, $L=2$ reaches $t=17$ at roughly $2\times10^{11}$ nodes, but $L=4$ is near
$10^{16}$. §5 explains why prefix-only bounds cannot close that gap and what would.

## 2. Setting and notation

$f=Q/L=\prod_{j=1}^t(y-y_j)$, $y_j=\lvert 1+z_j\rvert^2$, $u_j=y_j-2=z_j+z_j^{-1}$.\
$\sigma=\sum_{j}(\delta_{z_j}+\delta_{\bar z_j})$ is the root-counting measure of $A_0$ (mass $N=2t$).

- $c_k=\int z^k\,d\sigma=S_k/L^k$, where $S_k\in\mathbb Z$ follows from Newton's identities on the
  integer palindromic $A_0$: $S_k=-\bigl(\sum_{i=1}^{k-1}A_iL^{i-1}S_{k-i}+kA_kL^{k-1}\bigr)$ and
  $A_k=\sum_{i\le k}(-1)^iE_i\binom{2(t-i)}{k-i}$.\
  `enum_q.c` keeps $S_k$ in `__int128`.
- $\Delta_z=\prod_{i<j}\lvert z_i-z_j\rvert^2$ over the $N$ atoms.\
  Then
  $\Delta_z=\operatorname{disc}(f)^2\,f(0)\,\lvert f(4)\rvert$, $f(0)=\prod_{\text{atoms}}\lvert 1+z\rvert$,
  $\lvert f(4)\rvert=\prod_{\text{atoms}}\lvert 1-z\rvert$.
- The Stage-2 quantity is $D=\operatorname{disc}(f)^2f(0)^{1+\delta}\lvert f(4)\rvert^{1+\mathbf 1_A}
  =\Delta_z\,f(0)^{\delta}\lvert f(4)\rvert^{\mathbf 1_A}$, and `whole_lb` reads
  $$\mathrm{LB}=N\bigl(L^{-(d+N)}/D\bigr)^{1/N}+\text{extra}\le F_0
  \iff \log D\ \ge\ N\log N-(d+N)\log L-N\log(F_0-\text{extra}).$$

So Stage 2 asks for a **large** $D$, and every prune below is an upper bound on $\log D$ given the prefix.\
v0.3 bounded $\operatorname{disc}$, $Q(0)$, $Q(4)$ separately and used only $c_1,c_2$ (through the variance).

## 3. The bounds

### 3.1 Toeplitz feasibility and the Verblunsky product

$\sigma$ is a positive measure with real moments, so the Toeplitz matrices $T_n=(c_{\lvert i-j\rvert})_{0\le i,j\le n}$
are positive definite for $n<N$.\
With real Verblunsky coefficients $\alpha_0,\alpha_1,\dots$ (Levinson/Szegő
recursion, $O(n)$ per level), $\beta_0=N$, $\beta_{k+1}=\beta_k(1-\alpha_k^2)$:

$$\Delta_z=\det T_{N-1}=N^N\prod_{j=0}^{N-2}(1-\alpha_j^2)^{N-1-j},\qquad
\lvert f(4)\rvert=\prod_{j=0}^{N-1}(1-\alpha_j),\qquad f(0)=\prod_{j=0}^{N-1}\bigl(1+(-1)^j\alpha_j\bigr),$$

with $\lvert\alpha_j\rvert<1$ for $j\le N-2$ and $\alpha_{N-1}=-1$.\
(First identity: $\det T_{N-1}=\prod\beta_k$
and $T_{N-1}=V^*V$ for the Vandermonde matrix of the atoms.\
The other two: evaluate the Szegő recursion
$\Phi_{k+1}(z)=z\Phi_k(z)-\alpha_k\Phi_k^*(z)$ at $z=\pm1$ and use $\Phi_N=\prod(z-z_j)$.)

Consequences used in the tree, with $\alpha_0..\alpha_{n-1}$ known at level $n$:

1. **Feasibility.**\
   $\alpha_j^2\ge1$ for some $j<n$ means no positive measure has these moments
   (this is the truncated Hausdorff moment condition on $[0,4]$ in circle coordinates).\
   The prefix is dead.\
   This is the prune the handoff asked for in Angle A.1, and it is independent of AM-GM.
2. **Joint bound.**\
   $\log D=N\log N+\sum_j g_j(\alpha_j)$ with
   $g_j(\alpha)=(N-1-j)\log(1-\alpha^2)+\delta\log(1+(-1)^j\alpha)+\mathbf 1_A\log(1-\alpha)$.\
   Unknown terms are
   replaced by $\max_\alpha g_j$, which is closed-form.\
   This couples $\operatorname{disc}$, $Q(0)$, $Q(4)$ (Angle B.2)
   and, at $n=0$ with $\delta=\mathbf 1_A=0$, is Schur's $N^N$.

This relaxation ignores that the atoms have equal mass, and it is weak: it charges $c_1^2/N$ for $c_1$,
where the next bound charges $(1-2/N)\,c_1^2$.

### 3.2 Energy-LP bound with moment side information

Write $\mathcal L(\varphi)=\log\lvert 2\sin(\varphi/2)\rvert$, so $\log\Delta_z=\sum_{i\ne j}\mathcal L(\theta_i-\theta_j)$.

**Majorant.**\
For $M\ge2$ let $K_M(\varphi)=\kappa_0+\sum_{k=1}^{M-1}\kappa_k\cos k\varphi$ be the Hermite interpolant
of $\mathcal L$ at $\varphi_m=2\pi m/M$, $m=1..M-1$ (value and derivative), of degree $\le M-2$.\
In closed form, with
$G_k=\sum_{m=1}^{M-1}\cos(2\pi km/M)\log(2\sin(\pi m/M))$:

$$v:=K_M(0)=1-\tfrac M2-G_1,\qquad \kappa_0=\frac{v+\log M}{M},\qquad
\kappa_k=\frac{2}{M^2}\Bigl[(M-k)(G_k+v)+k-\tfrac M2\Bigr].$$

- $K_M\ge\mathcal L$ on $(0,2\pi)$: in $x=\cos\varphi$, $K_M$ is the Hermite interpolant of
  $\tfrac12\log(2-2x)$, all of whose derivatives are negative, and the node polynomial is $\ge0$ on $[-1,1]$.
- $\kappa_k\le0$ for $k\ge1$, $\kappa_{M-1}=0$, $\kappa_1=-(1-2/M)$, $\kappa_k\approx-(1/k-2/M)$ for $k\ll M$.\
  This is the Cohn–Kumar positive-definiteness for roots of unity; `enum_q` re-checks the signs numerically
  at start-up and drops any bank member that fails.

**Theorem.**\
Let $z_1..z_N$ be any $N$ points on the unit circle with power sums $c_k$, and let $q_w\ge0$ be
charges at fixed points $w$ (closed under conjugation).\
For every $M$ and every $n\ge0$:

$$\log\Delta_z+\sum_w2q_w\sum_j\log\lvert z_j-w\rvert\ \le\
\kappa_0\Bigl(N+\sum q\Bigr)^2-\Bigl(N+\sum q^2\Bigr)K_M(0)-\sum_{w\ne w'}q_wq_{w'}K_M(\theta_w-\theta_{w'})
+\sum_{k=1}^{n}\kappa_k\Bigl(c_k+\sum_wq_ww^k\Bigr)^2.$$

*Proof.*\
Put $\tau=\sum_j\delta_{z_j}+\sum_wq_w\delta_w$.\
Expanding $\iint K_M\,d\tau\,d\tau$ in Fourier modes gives
$\kappa_0(N+\sum q)^2+\sum_{k\ge1}\kappa_k\lvert\hat\tau_k\rvert^2$ with $\hat\tau_k=c_k+\sum q_ww^k$.\
Remove the
diagonal terms, use $K_M\ge\mathcal L$ on the off-diagonal atom–atom and atom–charge terms, and drop the modes
$k>n$, which are $\le0$.\
$\square$

Special cases:

- $q=0$, $M=N$, $n=0$: $\Delta_z\le N^N$ (roots of unity).
- $q_{-1}=\delta/2$, $q_{+1}=\mathbf 1_A/2$: the left side is exactly $\log D$.\
  For case B, $\delta=0$:
  $$\log D\ \le\ N\log N-\sum_{k=1}^{n}\lvert\kappa^{(N)}_k\rvert\,c_k^2 .$$
- Every $M$ gives a valid bound; larger $M$ has heavier penalties and a larger constant
  ($\approx N[\log M+N/M-1]$).\
  The code takes the minimum over the bank $M=N,\dots,3N+2$.

On 40 sampled $t=8$ nodes at $n=2,4,6,8$, a numerical LP over all admissible majorants (sign constraint
on the unknown modes only) improved on the bank by at most $0.024$ in $\log D$, so the bank is essentially
LP-optimal.\
The Poisson-kernel family $\tfrac12\log(1-2r\cos\varphi+r^2)-\tfrac12\log r$ is also valid but
is weaker by about $0.3N$.

**Why it matters.**\
Combined with §2, every Stage-2 survivor satisfies an ellipsoid constraint on its
power sums,
$$\sum_{k\ge1}\lvert\kappa_k\rvert\,c_k^2\ \lesssim\ (d+N)\log L+N\log F_0,$$
and each new coefficient $E_n$ moves $c_n$ affinely with slope $\pm n/L$.\
This is also the answer to Angle A.3:
"far from the discriminant locus" is quantified as "close to the roots of unity in weighted $\ell^2$ of the
power sums".

### 3.3 How the tree uses it

At a level-$n$ node, before the loop over $E_n$:

- exact base values of $A_n$, $S_n$ with $E_n=0$ (one $O(n)$ `__int128` pass per node; guarded against overflow,
  the prune switches itself off for the subtree if a product could exceed $10^{36}$);
- **E-interval**: for each bank member the bound is a concave quadratic in $c_n$, so the admissible
  $c_n$ is an interval; the loop bounds `Emin..Emax` are intersected with it (`ck_range_cut` counts the
  candidates never visited).\
  For `A1B0` the hull of the A1 and B0 intervals is used.

Per candidate: one Levinson step, one pass over the bank per charge variant, then
`lb = N·exp((-(d+N) log L - logD_max)/N) + extra_min` with
`logD_max = min(energy(mode charges), energy(plain) + δ log f0_max + 1_A log f4_max, Toeplitz joint, Toeplitz split)`.

Numerical policy: moments are exact integers; the Levinson recursion and the bank are evaluated in
`long double` / `double`; the prune threshold has relative margin $10^{-6}$; the Toeplitz terms are dropped
for a subtree as soon as $1-\alpha^2<10^{-3}$ or $\beta_n<10^{-3}N$.\
This matches the "exploration-grade
double" standard of v0.3 and is not ball arithmetic.

### 3.4 Leaf-level factored AM-GM

At $t=9$, `B9 d1 L4`, 5,163 of the 5,191 whole-AM-GM leaves were multiples of $y-1$ ($\Phi_3$), and the
exact filter in `stage2.py` then rejected them one by one in SymPy.\
The leaf now does this itself for the
cyclotomic $h_m$ of degree $\le3$ ($m\in\{3,4,5,6,7,8,9,10,12,14,18\}$): exact divisibility by `__int128`
remainders, then
$$\mathrm{LB}_{\text{fac}}=\sum_{h_m\mid Q}\varphi(m)\Bigl(\prod_{w\mid\Phi_m}\lvert D'(w)\rvert\Bigr)^{-1/\varphi(m)}
+\text{extra}+N_r\Bigl(L^{-d}\Big/\prod_{\text{rem}}\lvert D'\rvert\Bigr)^{1/N_r},$$
$\lvert D'(w)\rvert=(4-y_w)^{(1+\mathbf 1_A)/2}y_w^{(1+\delta)/2}\lvert Q'(y_w)\rvert$.\
This is
`stage2.amgm_filter` for a coarser factorisation, so it never exceeds the exact factored bound: anything
rejected here is rejected by `stage2` too.\
It does not change the node count; it removes most of the
Python/SymPy cost, which was 97 % of the OPT wall time on the trace $-1$ suite (98.5 s → 8.4 s).

## 4. Verification

All gates were run on the final binary (`gcc 13.2`, `-O3 -march=native`, Windows/MinGW).

| Gate | Result |
| :--- | :--- |
| `bench_trace1.py` ($d\le15$, 222 tasks) | 420/420 survivors, 0 mismatches.<br>OPT nodes 518,036 → 192,520; emitted Q 5,170 → 474; OPT total wall 101 s → 11.4 s |
| `bench_trace1.py --d-max 16` (266 tasks) | 804/804 survivors, 0 mismatches |
| `stage1_lll.py --self-test` | passed (d16A found, B9/B10 controls empty) |
| `analysis/test_patches.py` tests 1–4 | passed.<br>Test 5 needs the git-ignored `old_racer/ledger.jsonl`, which is not in this checkout, so it was not run |
| `analysis/parity_slices.py` (new) | 68 trace $-2$ / trace $-1$ tasks and $t=8$ slices, RAW vs v0.4 survivor sets identical, v0.4 output ⊆ v0.3 output ⊆ RAW output |
| `analysis/test_v04_bounds.py` (new) | majorant closed form at 40 digits ($M\le72$), 1,500 random configurations for the charged energy bound, Toeplitz identities, P1 / P2 / `Sub2` controls never pruned, leaf formula vs `stage2.amgm_filter` |
| Recorded trace $-2$ survivors | 11/11 (`B9 d1 L3`), 18/18 (`B9 d1 L4`), 2/2 (`B10 d1 L2`) present in v0.4 output |

`bench_trace1.py` step 4 (old racer) was skipped: `enum_r2`/`enum_u2` are not built on this machine and are
not touched by this change.\
`analysis/test_patches.py` had a hard-coded `C:\Users\Drew\...` repo path; it now
derives the root from its own location (`PISOT_REPO` overrides).

Epistemic status: the two theorems of §3 are proved in this note and checked numerically, but unrefereed.\
The implementation is floating point with margins, like the rest of `enum_q.c`.\
Results produced with it
inherit the "exploration-grade" label until the leaf set is re-certified with interval arithmetic.

## 5. What did not work, and why $t=17$ is still far for $L\ge3$

**Fixed-factor branching (Angle C).**\
`enum_q` has an experimental S-mode (`ENUM_Q_F`, `ENUM_Q_S`,
driver `factor_branch2.py`): $Q=h_SQ_{\text{rem}}$, the roots of $h_S$ become fixed charges with their own
residue terms, $Q_{\text{rem}}$ is enumerated one or more degrees lower with the factored AM-GM in the tree,
and coprimality to $h_3,h_4,h_5,h_7$ is pruned through the energy bound with test charges.\
It passes parity
on 290 tasks ($t\le5$, both traces) and on `B7`/`B9 d1 L4`.\
It does **not** reduce nodes:

| `B9 d1 L4` | nodes |
| :--- | ---: |
| unfactored v0.4 | 8,428,532 |
| S-mode, all 16 branches | 11,138,628 |
| of which $S=\varnothing$ | 6,003,098 |
| of which $S=\{3\}$ ($t_{\text{rem}}=8$) | 2,945,957 |

It is not wired into `worker.py` and should stay off.

**Why.**\
Compare, per level, the prefixes that have at least one emitted leaf below them with the nodes
visited (`B9 d1 L4`, before the leaf-factored test):

| level | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| live prefixes | 8 | 89 | 486 | 1,869 | 3,996 | 5,040 | 5,190 | 5,191 | 5,191 |
| nodes | 21 | 534 | 9,128 | 99,941 | 701,618 | 2,787,586 | 4,077,526 | 752,159 | 5,191 |

The feasible body is thin in directions that involve the **last** coefficients: among the leaves,
$Q(1)\in\{-1,0\}$, $-15\le Q(0)\le-2$, $-21\le Q(2)\le4$.\
In prefix coordinates $Q(1)=\sum(-1)^kE_k$ is
undetermined until the last level, so the projection of a thin body onto $(E_1..E_n)$ is fat, and no bound
that is a function of the prefix alone can see it.\
The same holds for $\lvert Q_{\text{rem}}(1)\rvert$ inside
the $S=\{3\}$ branch.\
Any derivative-chain enumeration pays for the projection.

Two directions that are not prefix-only:

1. Enumerate in a basis where the thin functionals ($Q(0),Q(1),Q(2)$, i.e. $A_0$ at roots of unity of
   order 2, 3, 4) come first, and keep the moment/energy constraints as the pruning body.\
   This is a
   lattice-reduction problem on a curved body (the ellipsoid of §3.2 is in $c$-coordinates, which are
   polynomial in $E$) and needs design work.
2. A constant factor of roughly 2 is still available in the current code: most bank members never bind
   (an active subset would do), and the Levinson step could be skipped when the energy test already decides.

## 6. Remarks on general $k$

For $L=1$ (cyclotomic $A$, Stage 1) the theorem with $n=1$ and the AM-GM requirement give, for case A,
$\delta=1$, where $-c_1=k+(F_0+1)/2$:

$$\Bigl(1-\tfrac2N\Bigr)\Bigl(k+\tfrac{F_0+1}{2}\Bigr)^2\ \le\ N\log F_0+O(\log N).$$

So a trace $-k$ unit candidate with $L=1$ needs $N\gtrsim c\,k^2/\log k$: the weighted $\ell^2$ norm of the
power sums is the obstruction, and its first term already has the right order of magnitude up to
logarithms ($d_k\sim 2k^2\log k$).\
I have **not** turned this into a degree bound with explicit constants,
and for $k=1,2$ it is far below 16 and 38.\
For cyclotomic products $c_k$ is a sum of Ramanujan sums, so the
full inequality $\sum_k\lvert\kappa_k\rvert c_k^2\le N\log F_0+\dots$ is a statement about multisets of
cyclotomic indices; whether it singles out $\{2,3,5,7,\dots,p_{2k+2}\}$ at minimal degree is open and is
the natural next question for a uniform-in-$k$ argument.\
Both witnesses satisfy it with room
(P2: $23.5\le54.7$ for the first term).

## 7. Files

- `muse-resume/pipeline/enum_q.c`: v0.4 prunes, leaf factored test, experimental S-mode.\
  New env flags
  `ENUM_Q_VB=0`, `ENUM_Q_LEAF_FACTORED=0` reproduce the v0.3 tree and leaf set.
- `muse-resume/pipeline/factor_branch2.py`: S-mode driver and parity checker (experimental).
- `analysis/test_v04_bounds.py`, `analysis/parity_slices.py`: new gates.
- `analysis/test_patches.py`: repo path only.

Existing split checkpoints stay valid: prefix specs are unchanged and v0.4 emits a subset of the v0.3 Q
lines that still contains every Stage-2 survivor, for both members of a shared `A1B0` cache.

## 8. Production runs with v0.4

Run on a 12-thread desktop (Windows, MinGW gcc 13.2) through the unchanged `worker.py`
(`--caps-mode certified --workers 10 --window 12 --sub-timeout 120`), then
`cluster/generate_certificates.py --only trace2`.\
`bench_trace1.py` was re-run first against the
upstream `stage2.py` fast filter: 420/420.

### $t=10$ ($d=22..24$): complete

- 33/33 tasks.\
  The 29 that were open (8 resumed from v0.3 split checkpoints, 21 from scratch) took
  1,162 s wall.
- 220 AM-GM survivors: 2 (`B10 d1 L2`), 103 (`B10 d1 L3`), 113 (`B10 d1 L4`), 2 (`B10 d1 L5`).\
  All
  certified empty by `stage1_lll.py` (0.26 s each on average).\
  No trace $-2$ Pisot unit with $d\le24$.
- Node counts of tasks run entirely with v0.4: `B10 d1 L4` 112.1M, `B10 d1 L6` 258.6M, `B10 d1 L7` 130.7M,
  `A10 d1 L7` 80.6M, `A10 d1 L8` 27.1M, `B10 d1 L8` 25.5M, `A10 d0 L6` 18.7M, `A10 d0 L5` 16.2M.\
  Ledger rows of resumed tasks mix v0.3 and v0.4 nodes and CPU time.
- Leaf count is now close to the survivor count: `B10 d1 L4` emitted 116 Q for 113 survivors.

## 9. v0.5: tail penalty (the unknown coefficients cannot zero the next power sums)

The energy bound of §3.2 drops the modes $k>n$ because their sign is known but their size is not.\
At late levels that is wasteful: only $u=t-n$ coefficients are still free, and they control the
next power sums linearly.

**Lemma.**\
Let $\hat A(x)=\sum_{i=0}^{2t}a_ix^i$, $a_i=A_i/L$ (palindromic, $a_0=1$), and let
$a_0..a_p$ be known.\
Write $1/\hat A_p(x)=\sum_m h_mx^m$ for the truncation $\hat A_p=\sum_{i\le p}a_ix^i$
and $c^{(p)}_k$ for its power sums.\
Then for $p<k\le 2p+1$
$$c_k=c^{(p)}_k-k\sum_{j=p+1}^{k}a_j\,h_{k-j},\qquad a_j=a_{2t-j}\ \text{for}\ j>t,$$
so $c_k$ is an affine function of the unknown $a_{p+1},\dots,a_t$.

*Proof.*\
$-\sum_kc_kx^k/k=\log\hat A=\log\hat A_p+\log(1+U/\hat A_p)$ with $U=\sum_{j>p}a_jx^j=O(x^{p+1})$,
and $\log(1+U/\hat A_p)=U/\hat A_p+O(x^{2p+2})$.\
$\square$

**Use.**\
At a level-$n$ node ($p=n-1$ known, $A_n$ the candidate) the rows $k=n+1,\dots,2n-1$ are
affine in $A_n$ and in the $u$ later unknowns $x$.\
Since the theorem of §3.2 holds for every truncation
order,
$$\log D\ \le\ \text{const}+\sum_{k\le n}\kappa_k(c_k+\text{off}_k)^2-\min_{x}\sum_{k=n+1}^{2n-1}\lvert\kappa_k\rvert\,(c_k(A_n,x)+\text{off}_k)^2 .$$
The minimum is positive as soon as there are more rows than unknowns, $n-1>t-n$, and it is a convex
quadratic in $A_n$.\
The rows are computed once per node; each candidate then costs $O(1)$ and is tested
before any other per-candidate work.\
It is applied for $(t+1)/2<n\le t-2$ with the bank member $M\approx2N$
(using two or three members, or also $n=t-1$, removed a few more nodes but cost more time than it saved).

**Rigor.**\
The rows are exact: `__int128` integers scaled by $L^k$, with a magnitude check before
every product; a row that could overflow ends the list, which only weakens the bound.\
The minimum is
not taken from the floating-point least-squares solution.\
For any vector $\lambda$,
$$\sum_kw_kr_k^2\ \ge\ \frac{\bigl(\lambda\cdot b+(G^{\mathsf T}\lambda)\cdot x\bigr)^2}{\sum_k\lambda_k^2/w_k},\qquad \lvert x_j\rvert=\lvert A_j\rvert\le L\tbinom{2t}{j},$$
by Cauchy–Schwarz, where $r=b+Gx$ are the exact residual rows.\
$\lambda$ is the projection residual from
a Gram–Schmidt pass; whatever it is, the bound holds, and its imperfect orthogonality only enters through
the explicitly subtracted term $\sum_j\lvert(G^{\mathsf T}\lambda)_j\rvert\,L\binom{2t}{j}$ plus a rounding
allowance of $256\,\varepsilon_{\text{long double}}$ times the absolute sums.

**Measured** (`analysis/parity_tail.py`, with 10–11 worker processes running on the same 12 threads, so
absolute times are inflated; ratios are from back-to-back runs):

| Task | v0.4 nodes | v0.5 nodes | nodes | time |
| :--- | ---: | ---: | ---: | ---: |
| `B9 d1 L4` | 8,433,704 | 4,015,526 | 2.1× | 1.6× |
| `B10 d1 L2` | 1,146,388 | 462,057 | 2.5× | 1.8× |
| `B10 d1 L3` | 22,522,023 | 8,451,326 | 2.7× | 1.9× |
| `B10 d1 L4` | 112,174,514 | 40,093,757 | 2.8× | 2.0× |
| `B11 d1 L2` | 6,677,237 | 2,110,389 | 3.2× | 2.2× |
| whole suite (63 tasks) | 184,681,486 | 71,178,260 | 2.6× | 1.9× |

(Node counts here are with `ENUM_Q_LEAF_FACTORED=0`, see below.) The factor grows by roughly 0.4 per
unit of $t$ in this range.\
It is a constant-factor gain on top of v0.4, not a change of growth rate.

**Verification.**

- `analysis/parity_tail.py` (new): the penalty only removes prefixes all of whose completions violate
  the whole-polynomial AM-GM bound, and every emitted leaf has passed that same bound with its exact
  discriminant, so the output must not change at all.\
  With the leaf factored test off (large leaf
  sets), 63 tasks at $t=7..11$ give **100,145 identical Q lines** with and without the penalty,
  including all 247 recorded survivors of the tasks in the suite (`B9 d1 L3/L4`, `B10 d1 L2/L3/L4`).
- `bench_trace1.py --d-max 16`: 804/804.\
  `analysis/parity_slices.py`: 68/68.
- `analysis/test_v04_bounds.py` test 6: the affine rows agree with the true power sums to 40 digits,
  and the penalised bound stays above the true $\log D$ on 120 random configurations.
- End-to-end controls (also in `parity_tail.py`), default configuration:
  the trace $-1$ witness task (`A`, $t=6$, $\delta=1$, $L=1$) emits exactly one Q, the witness (45 nodes);
  the trace $-2$ witness $P_2$ ($d=38$, $t=17$, $L=1$) is emitted from its $(E_1,E_2,E_3)$ slice, which has
  3,762 nodes and that single Q; the $L=2$, $d=36$ AM-GM survivor used in `test_patches.py` ($t=16$) is
  emitted from its slice (3,539,573 nodes, 47 Q).\
  These exercise the exact rows and the certificate at
  $t=16,17$.

**Limits.**\
No effect below $n\approx t/2$.\
The exact rows need $L^k\cdot\binom{2t}{t}$-sized integers to
fit in 128 bits and the certificate's allowance grows with $\binom{2t}{t}^2$; both degrade silently
(rows dropped, penalty reduced to zero) rather than unsoundly, but I have not measured the effect
beyond $t=11$.\
`ENUM_Q_TAIL=0` restores the v0.4 tree.
