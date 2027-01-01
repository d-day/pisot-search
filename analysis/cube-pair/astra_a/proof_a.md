# Why the cube-pair bound has positive mass

Each possible Pisot unit contributes positive weights at distinct points on the unit circle.\
Their sum is exactly the mass in [`kernel_a.md`](kernel_a.md) §1, including the point at $+1$ in case A.\
The same proof covers `B1` and leaves non-units open.\
An independent check by `math-fable` is in [`review_poles/NOTES.txt`](review_poles/NOTES.txt).

## 1. Setting and claims

A prefix fixes some coefficients of an auxiliary polynomial.\
We ask what must hold if a genuine solution completes that prefix.\
The prefix itself need not have any roots with the required properties.

Let $P$ be a monic integer polynomial of degree $D>2$ and trace $-2$, with one simple root $\theta>1$ and every other root strictly inside the unit circle. Write

$$
P=z^D+2z^{D-1}+\cdots+c_1^{\,P}z+s,\qquad
s=P(0)=\pm1,\qquad P^*(z)=z^DP(1/z).
$$

Here $c_1^{\,P}$ denotes the linear coefficient of $P$, distinct from the Newton sum $c_1$ below. Use the positive leading sign for $H$ in [`kernel_a.md`](kernel_a.md). Write

$$
\mathcal D=P^*-sP=szH,\qquad L=s c_1^{\,P}-2.
$$

The rational function with the relevant poles is $P^*/\mathcal D$ as in [`ASTRA-Round-2.md`](../../../docs/ASTRA-Round-2.md) §2, before doubling and subtracting one. The trigonometric kernel $K_M$ used later to bound distances has no such poles.

**(1) Location and factorization.** The leading coefficient $L$ is positive.\
Apart from zero, the poles are exactly the $D-2$ simple roots of $H$, all on the unit circle.

With $\epsilon=1$ for A ($s=1$) and $\epsilon=0$ for B ($s=-1$), the final digit $\delta$ records the root at $-1$.

$$
\begin{aligned}
D&=2t+\epsilon+\delta+2,\qquad r=M=2t,\\
H&=(z-1)^\epsilon(z+1)^\delta G,\\
G&=z^tQ(2+z+1/z)=\sum_{i=0}^{2t} A_i z^i,\\
A_0&=L,\qquad A_1=2tL-E_1 .
\end{aligned}
$$

Here $Q$ is the full integer polynomial with leading terms $Ly^t-E_1y^{t-1}$ and simple roots in $(0,4)$. We use $t\ge2$ as in the search.

**(2) Positive weights.** For every root $\zeta$ of $H$, the positive “residue” in the bound is the normalized weight

$$
r_\zeta=-\frac{P^*(\zeta)}{\zeta\mathcal D'(\zeta)}
=\frac{|P^*(\zeta)|}{|H'(\zeta)|}>0 .
$$

The ordinary complex residue of $P^*/\mathcal D$ is $-\zeta r_\zeta$. Equivalently, $r_\zeta$ is the ordinary residue of $-P^*/(z\mathcal D)$ there. The origin is excluded from the mass.

**(3) Total mass.** With the sum over all roots of $H$,

$$
W=\sum_\zeta r_\zeta>0,\qquad
-\sum_\zeta\zeta=A_1/L-\epsilon+\delta=2+L(1+W)/2 .
$$

**(4) Removed sites.** Write $\omega=e^{2\pi i/3}$, $\Phi_3=z^2+z+1$ and $f=\mathbf1_{Q(1)=0}$. Remove only the factors shown below, keeping $+1$ whenever present.

$$
R_0=\frac{H}{(z+1)^\delta\Phi_3^f},\qquad
N=\deg R_0=r+\epsilon-2f,\qquad
X=|R_0(-1)|,\quad Y=|R_0(\omega)|.
$$

The removed mass is at least $\delta/X+2f/(\sqrt3 Y)$. If $\delta=0$ then $X\ge2$. If $f=0$ then $Y\ge3^{\epsilon/2}$.

Let $c_k$ sum the powers $\zeta^k$ over roots of $G$. Use the signed powers of the remaining roots and the charges of [`kernel_a.md`](kernel_a.md) §2, with $\lambda,\mu\ge0$.

$$
\begin{aligned}
s_k&=(-1)^k,\quad h_k=\cos(k\pi/3),\quad a=\delta+\lambda,\quad b=2f+\mu,\\
m_k&=\sum_{R_0(\zeta)=0}(-\zeta)^k,\qquad q_k=(a+b h_k)/2,\\
m_k+q_k&=s_kc_k+\epsilon s_k+a/2+(\mu/2-f)h_k.
\end{aligned}
$$

## 2. Proof for `A1`, `B0` and `A0`

The key count comes from following the angle of $P^*/P$ once around the circle.\
There are just enough roots available to account for the net change in angle.

### Count the distinct crossings first

No root of $P$ or $P^*$ lies on the circle. On it $P^*(z)=z^D\overline{P(z)}$, so $P^*/P$ has modulus one. The argument of $P$ increases by $2\pi(D-1)$ in one positive circuit.

Indeed, each inside root $\alpha$ contributes $2\pi$ because $z-\alpha=z(1-\alpha/z)$ and the parenthesis stays in the right half-plane. The outside factor $-\theta(1-z/\theta)$ contributes zero by the same half-plane argument.

Thus a continuous angle $\psi$ of $P^*/P$ decreases **in total** by $2\pi(D-2)$. Begin away from the value $s$, possible since this change is nonzero, which needs $D>2$. By continuity the angle hits at least $D-2$ distinct levels congruent to $\arg s$ modulo $2\pi$.

The nonzero angle change also shows that $\mathcal D$ is not the zero polynomial.

These are distinct points of the circle. But the constant and degree-$D$ terms of $\mathcal D$ vanish, leaving at most $D-2$ nonzero roots counted with multiplicity. Thus $\mathcal D$ has degree $D-1$, a simple zero at zero and exactly those simple nonzero roots.

At a crossing the derivative of the angle cannot vanish, since $\mathcal D/P$ has a simple zero. Each intervening level is hit just once, from above to below, so $\psi'<0$ there. No monotonicity away from the crossings was assumed.

### Fix the sign and the endpoints

The leading coefficient of $H$ is $L$ and its constant is $-sL$. To determine the sign, the interior moduli have product $1/\theta$ since $P$ is a unit. Each exceeds $1/\theta$ because there are at least two, all strictly below one.

Hence $P(1/\theta)$ has sign $s$, as $P$ has no zero between zero and $1/\theta$. Now $s\theta H(\theta)=P^*(\theta)=\theta^DP(1/\theta)$, so $H(\theta)>0$. With no roots above one, $H$ has positive leading coefficient.

At $+1$ the ratio $P^*/P$ is $1$, and at $-1$ it is $(-1)^D$. This gives both endpoint factors exactly once when present. All other roots come in conjugate pairs, each contributing a monic reciprocal quadratic.

After division by the monic endpoint factors, $G$ has integer coefficients and is reciprocal. Thus $z^{-t}G$ is an integer linear combination of $1$ and $z^j+z^{-j}$ for $1\le j\le t$. These sums are integer polynomials in $z+z^{-1}$ by the recurrence

$$
u_0=2,\quad u_1=z+z^{-1},\quad u_{j+1}=u_1u_j-u_{j-1}.
$$

This gives the stated $Q$ after translating by two. Each nonreal pair gives a distinct $y=2+2\Re\zeta$ strictly between zero and four. Expanding the two leading terms gives $A_1$ in (1).

### Weigh the poles and sum them

Differentiating $P^*/P=e^{i\psi}$ along $z=e^{i\varphi}$ at $z=\zeta$ gives

$$
i\zeta\,\frac{\mathcal D'(\zeta)}{P(\zeta)}
=i s\psi'(\varphi),\qquad
\frac{\zeta\mathcal D'(\zeta)}{P^*(\zeta)}=\psi'(\varphi).
$$

Thus $r_\zeta=-1/\psi'(\varphi)>0$. Taking absolute values and using $\mathcal D'(\zeta)=s\zeta H'(\zeta)$ proves (2), including the real endpoints. Division by the linear term of $\mathcal D$ at the pole gives the stated ordinary residue.

Put $h=-\sum_\zeta\zeta=A_1/L-\epsilon+\delta$ by the coefficient of $z^{D-3}$ in $H$. Inversion of the roots permutes them, so the ratio of linear to constant coefficients of $H$ is also $h$. At zero and infinity, respectively, division gives

$$
\begin{aligned}
P^*/\mathcal D&=-1/(Lz)+(h-2)/L+O(z),\\
P^*/\mathcal D&=z/L+(2+L-h)/L+O(1/z).
\end{aligned}
$$

In the second line the leading two coefficients of $P^*$ are $s,c_1^{\,P}$. Subtract the polynomial part at infinity and all the simple pole terms. The difference has no finite poles and vanishes at infinity, so is the zero polynomial.

$$
\frac{P^*}{\mathcal D}=\frac zL+\frac{2+L-h}L-\frac1{Lz}
+\sum_\zeta\frac{r_\zeta}{1-z/\zeta}.
$$

Comparing constant terms at zero proves (3). In particular the following table uses **all** poles, before either removal.

| Case | $(\epsilon,\delta)$ | $W$ |
|---|---|---|
| `A1` | $(1,1)$ | $2A_1/L^2-4/L-1$ |
| `B0` | $(0,0)$ | $2A_1/L^2-4/L-1$ |
| `A0` | $(1,0)$ | $2A_1/L^2-6/L-1$ |

### Retain the positive endpoint

At $-1$ in `A1`, $|H'(-1)|=X$ since $\Phi_3(-1)=1$. The numerator has nonzero integer absolute value at least one, giving weight at least $1/X$. In `A0` the retained factor $z-1$ gives $X\ge2$.

In `B0` the degree is even and $\mathcal D=P^*+P=-zG$. Evaluation gives $G(-1)=2P(-1)\ne0$, so $X\ge2$ even after removing the cube pair. In both A cases $+1$ remains a simple pole in $R_0$ and contributes $s_k$ to $m_k$.

For $f=0$ neither cube root occurs since $G(\omega)=\omega^tQ(1)\ne0$. Consequently $Y=3^{\epsilon/2}|Q(1)|\ge3^{\epsilon/2}$. For $f=1$ both occur simply and are removed, with $|\omega+1|=1$ and $|\Phi_3'(\omega)|=\sqrt3$.

At either cube root $|H'|=\sqrt3Y$. Writing $P^*(\omega)=u+v\omega$ with integers $u,v$ gives squared modulus $u^2-uv+v^2\ge1$ by nonvanishing. This proves the two mass floors and leaves positive mass on the $N>0$ remaining roots.

Removing the pair subtracts $2h_k$ because $-\omega$ and $-\bar\omega$ have angles $\mp\pi/3$. Removing $-1$ leaves no contribution from it. Adding $q_k$ proves (4) for both choices of $f$.

In particular $s_1c_1=A_1/L$ and $h_1=1/2$. Substitution of (3) gives the first-moment constant of [`kernel_a.md`](kernel_a.md).

$$
C=2-\delta-f+a/2+b/4,\qquad m_1+q_1=C+L(1+W)/2.
$$

| Case | $N$, $f=0$ | $N$, $f=1$ |
|---|---|---|
| `A1` | $r+1$ | $r-1$ |
| `B0` | $r$ | $r-2$ |
| `A0` | $r+1$ | $r-1$ |

Fourth roots ($Q(2)=0$), primitive sixth roots ($Q(3)=0$) and all other unremoved roots of unity stay in $R_0$. Nothing divides by their site values. They are distinct from both removed sites and have the same strict derivative sign.

In particular there is no vanishing numerator in the remaining product. By the Sylvester determinant formula for the resultant, $L^D\prod_{R_0(\zeta)=0}P^*(\zeta)$ is the determinant up to sign of the integer Sylvester matrix of $R_0,P^*$. Its absolute value is therefore at least one.

### Separate the two kernels

The pole proof used no parity of $M$. The bound in [`kernel_a.md`](kernel_a.md) uses **even** $M=2t$, including when $N$ is odd. It never sets $M=N$ merely because $N$ points remain.

For even $M$ the interpolation in [`kernel.md`](../astra/kernel.md) §5 has one simple node at $-1$ in the cosine variable and double interior nodes. For odd $M$ all nodes are double. Neither case changes (1)–(4), and no odd order is needed for this application.

A pair whose angle difference lands on a nonzero interpolation node has equality in the distance bound. Coincident points are absent from the off-diagonal sum because charged sites were removed or absent, and zero charges are omitted. The diagonal uses $K_M(0)$ separately.

## 3. The production `B1` case

The same crossings and weights work in odd degree with constant term $-1$.\
Here $-1$ is removed, $+1$ is absent and the cube pair has the same two possibilities.

$$
\begin{aligned}
(\epsilon,\delta)&=(0,1),\qquad \mathcal D=-z(z+1)G,\qquad D=r+3,\\
W&=2A_1/L^2-2/L-1,\qquad N=r-2f,\\
m_k+q_k&=s_kc_k+(1+\lambda)/2+(\mu/2-f)h_k .
\end{aligned}
$$

For $f=0$ we have $Y\ge1$. For $f=1$ the removed cube pair costs at least $2/(\sqrt3Y)$. In both cases $-1$ costs at least $1/X$ by the same evaluation as in `A1`.

The [earlier verifier review](../../../docs/reviews/deadlift_A2_astra_exact_verifier.md) already gives a short winding and partial fraction argument. In [`enum_q.c`](../../../muse-resume/pipeline/enum_q.c), inside `cp_prepare`, the C locals `a` and `b` equal the mathematical $a/2$ and $b/2$.

$$
\begin{aligned}
J&=N+\lambda+f\mu,\qquad U=D+(1-f)\mu,\\
T&=N+(a+b)/2,\qquad S=a^2/4+b^2/8,\qquad I=b^2\log(3)/16,\\
E&=\lambda\log\lambda+f\mu\log(\mu\sqrt3/2).
\end{aligned}
$$

Use $0\log0=0$. These follow from [`kernel.md`](../astra/kernel.md) §§1–3 with no fourth-root charge. Collecting the $\log L$ terms in `cp_prepare` gives $D+N+\lambda+\mu=U+J$, with `F` equal to $W$ before padding.

Write $x=s_kc_k$ and $o=a/2+(\mu/2-f)h_k$. In `ck_level` the plain and half-charged squares are $x^2$ and $(x+1/2)^2$ after multiplying the inputs by $s_k$. The difference of squares is $x+1/4$.

After cancellation of the initial bank constants by `cp_bias`, the contribution in `cp_cut` from `b0`, `diff`, `cross` and the running bias is

$$
w_k\left[-x^2-a(x+1/4)-(\mu-2f)xh_k+a/4-o^2\right]
=-w_k(x+o)^2 .
$$

Thus the two forms agree in exact arithmetic for both bits, using the same mass pad. This calculation does not bound floating-point error.

The opening of [the cube-pair `README.md`](../README.md) and the older queue entry in [`FABLE_REVIEW.md`](../../../docs/FABLE_REVIEW.md) still say off by default.\
`cp_prepare` defaults to `2`, as does `RESEARCH_DEFAULTS` in [`q_search.py`](../../../muse-resume/pipeline/q_search.py).

The [cut register](../../../docs/CUTS_AND_EXCLUSIONS.md) and the dated approval row in `FABLE_REVIEW.md` record approval at `ENUM_Q_VERSION = 2`.\
The inspected checkout uses `ENUM_Q_VERSION = 3`.

## 4. Where the premises come from

The theorem concerns a possible solution.\
The search can reject a prefix if every such solution would contradict a necessary condition.\
It need not first prove that a prefix represents a Pisot number.

| Premise | Source | Scope |
|---|---|---|
| Monic integer | `README.md` | Minimal polynomial |
| $\theta>1$ | `README.md` | Target definition |
| Other moduli $<1$ | `README.md` | Target definition |
| No circle root | `README.md` | Target definition |
| $D>2$ | `cpa_prepare`, `cp_prepare` | Follows from $t\ge13$ |
| Unit | `check`, `_lll_certify` | Trees claim only units |
| Trace $-2$ | `cpa_prepare`, `cp_prepare` | `trace_k!=2` returns |
| $13\le t\le17$ | `cpa_prepare`, `cp_prepare` | Explicit range |
| $4\le L\le7$ | `cp_prepare` | `B1` only |
| Even $M$ | `cpa_prepare`, `ed_init` | $M=2t$ |
| Ordinary $Q$ | `main` | `smode` bypass |
| Positive outside root | `_mp_pisot` alone | not guaranteed |

The unit row is a scope statement. In `check` and `_lll_certify` the constant term is fixed to $\pm1$, so the four trees only ever claim results about units.

The [project definition](../../../README.md) requires “an algebraic integer above 1 whose other conjugates all lie inside the unit circle.” Minimal polynomials over the rationals are separable, so the distinguished root is simple. The reconstruction evidence is in §5.

In [`pisot_solver.py`](../../../muse-resume/pipeline/pisot_solver.py), `_mp_pisot` and the numerical leaf of `_lll_certify` compare **moduli**. `roots_outside_unit_circle` counts exterior roots without checking their sign. The definition supplies positivity for the exclusion argument, and a reported hit still needs its sign checked.

In both exact walks `resultant(P,P[::-1])` must be nonzero for a retained candidate. A circle root of a real polynomial is also a root of its reciprocal, so this rules out circle roots there. The prefix proof uses the target definition independently of that later test.

In `enum_q.c`, `main` sets `N` to `2*t` when building the kernel bank. This local differs from the remaining count $N$ in (4). `ed_init` runs only for `M==N` in the first bank slot outside `smode`, and `cp_prepare` is called inside `ed_mode`.

`cpa_prepare` explicitly checks `ck_M_[0]!=2*t` and returns on mismatch. Both preparation calls are bypassed in `smode`, where the enumerator uses a quotient. The `A1B0` and `A0` probe is count-only in the ordinary build.

The array `AZ_` describes $G$. [`reconstruct_A_coeffs`](../../../muse-resume/pipeline/q_search.py) instead builds $(1+z)^\delta G$, whose next coefficient is $A_1+\delta L$. The `a1` used for `cur_F0` includes this shift, with `A1` representing the shared tree since `B0` has the same $W$.

## 5. Why non-units are separate

The global problem allows non-units.\
These four trees cover units by construction.\
There is no earlier exclusion of every non-unit in the degree range of interest here.

The [project `README.md`](../../../README.md) says non-units “are a separate branch (`branch_b.py`).”\
The header of [`pisot_solver.py`](../../../muse-resume/pipeline/pisot_solver.py) says “Handles all four unit cases (`A0`, `A1`, `B0`, `B1`)”.\
The [root-cap derivation](../../root_caps/DERIVATION.md) §1 also starts with “the minimal polynomial of a Pisot unit”.

In `check` in [`verify.py`](../../astra/verify.py) and [`verify_fast.py`](../../astra/verify_fast.py), `D` is the ascending array for $\mathcal D$. It starts with $0,-L$. The series begins with $-1/L$ at power $-1$, so `half` starts with $1$.

The descending candidate `P` is completed by `P[j]=sign*(P[d-j]-D[d-j])`. At `j=d` this fixes the constant to `sign`, which is $+1$ in A and $-1$ in B.

In `_lll_certify` the ascending array `Dc` vanishes at both ends. The fixed entries of `Uc` have constant $2$ in both cases and leading coefficient $2s$. The free indices start at two and cannot change those entries.

The reconstruction is `(Uc[i] - Dc[i]) // 2` in A and `(Dc[i] - Uc[i]) // 2` in B. This again forces a monic polynomial with constant $s$. Neither reconstruction can produce a non-unit, even if a different search uses the same numerical $t,L$.

The [non-unit pilot](../../../muse-resume/pipeline/branch_b.py) labels its bounds “CONDITIONAL” and `tasks` produces `Q_S` or `Q_T` records with `conditional=True`.\
[`FABLE_REVIEW.md`](../../../docs/FABLE_REVIEW.md) lists the “Non-unit branch” separately under `#295`.\
The B in `B0` and `B1` means constant $-1$.

### Why the same mass argument fails

The change in constant term removes both cancellations used in §2.\
There is a sign contradiction for either natural choice of reciprocal difference.

Suppose $P(0)=\sigma m$ with $\sigma=\pm1$ and $m\ge2$. For $\tau=\pm\sigma$ put $\mathcal D_\tau=P^*-\tau P$. Its constant is $1-\tau\sigma m$ and its leading coefficient is $\sigma m-\tau$, both nonzero.

If all its zeros were simple and on the circle, none could cancel for a Pisot polynomial. With the normalization (2), the sum of weights would be the value of $P^*/\mathcal D_\tau$ at zero minus its value at infinity, by the same partial fraction subtraction.

$$
\sum r_\zeta
=\frac{1}{1-\tau\sigma m}-\frac{\sigma m}{\sigma m-\tau}
=\begin{cases}
-(m+1)/(m-1)&\tau=\sigma,\\
-(m-1)/(m+1)&\tau=-\sigma .
\end{cases}
$$

Thus the required location, simplicity and positivity cannot hold together, regardless of trace. Taking $\tau=P(0)$ instead cancels the leading term only and makes a circle crossing impossible since $|P^*/P|=1$ there.

For example, take $P=z^3-4z^2-2$. On the circle $|-4z^2|=4>|z^3-2|$, so Rouché's theorem gives two roots inside, the same count as for the dominating term. Since $P(1)<0$ and $P(5)>0$, the third is positive and outside.

$$
P^*+P=-(z+1)(z^2+3z+1).
$$

The quadratic has two negative reciprocal roots off the circle, neither a root of $P$. This example has trace $4$, and illustrates the failure of the pole identity only. It makes no claim of a trace $-2$ counterexample.

Keep this bound restricted to unit reconstructions.\
Any future caller mixing units and non-units must gate it by branch or supply a different proof.\
No extra test of the constant term is needed within the present unit trees.

## 6. Limits and review priorities

This proves the pole inputs for a possible completion.\
It does not certify rounding, the implementation of the trigonometric bound, coverage of the search, the existing shared mask or any non-unit exclusion.\
No search setting changes here.

Please check these steps first.

1. **Crossings.** Count distinct angle levels before inferring simplicity or using a derivative sign.
2. **Signs.** Check $\mathcal D=szH$, the factor $-\zeta$ in the ordinary residue and the constant terms at both ends.
3. **Removal.** Keep $+1$ in $R_0$ and use the full $W$ before subtracting any mass floors.
4. **Implementation.** Check the shift by $\delta L$ and the cancellation of the quarter term in `B1`.

### Exact examples

The [checker](proof_checks_poles.py) uses integers and `fractions.Fraction`.\
Run it from the repository root.

```text
python -I analysis/cube-pair/astra_a/proof_checks_poles.py
```

It passed on 246 constructed units of degrees 8 through 38 covering all eight bits.\
It also passed on the two recurrence examples from `verify.py`, both `A1f1`.

| Example | Trace | $W$ |
|---|---|---|
| `P_1` | $-1$ | $3$ |
| `P_2` | $-2$ | $5$ |

For the constructed examples, the term $-a z^{D-1}$ with $a$ in $\{6,8,10\}$ strictly dominates the rest on the circle, so Rouché's theorem gives $D-1$ inside roots. Since $P(1)<0$, the remaining root exceeds one. Here $a$ is just a coefficient in `examples`.

For trace $-k$ the checker uses $h=k+L(1+W)/2$. This follows by the same two series divisions with $L=s c_1^{\,P}-k$ and $P^*=1+kz+O(z^2)$ at zero. It checks the endpoint and cube factors and compares signed Newton sums through order $D$.

For an independent check of the weights let $n=D-2$. Reduce Laurent polynomials modulo $H$, possible since $H(0)\ne0$. Write $[z^{n-1}]$ for coefficient extraction from the remainder of degree less than $n$ and compute

$$
u_k=\frac1L[z^{n-1}]\left((-sP^* z^{k-2})\bmod H\right),
\qquad -n\le k\le n .
$$

The script checks $u_0=W$, symmetry $u_{-k}=u_k$, the recurrence from $H$ and positive pivots of the matrix $(u_{i-j})_{0\le i,j<n}$ by exact elimination. Here is why that checks simplicity, location and positivity without approximating any roots.

This matrix gives a positive inner product on the basis $1,z,\ldots,z^{n-1}$ of the complex quotient by $H$. Extend it linearly in the first input and conjugate-linearly in the second. The checked recurrence makes the same formula valid up to index $n$ in either input.

Multiplication by $z$ preserves the inner product since shifting both indices leaves their difference unchanged. By the finite-dimensional spectral theorem for unitary operators it is diagonalizable with eigenvalues on the circle. Its minimal polynomial is $H/L$ since any annihilator applied to $1$ must be divisible by $H$.

Thus $H$ has simple circle roots. Lagrange interpolation of the remainder uses basis polynomials $H(z)/((z-\zeta)H'(\zeta))$, with leading coefficients $L/H'(\zeta)$. This gives

$$
u_k=\sum_\zeta\frac{-sP^*(\zeta)\zeta^{k-2}}{H'(\zeta)}
=\sum_\zeta r_\zeta\zeta^k .
$$

The squared norm of any polynomial of degree below $n$ is therefore the sum of its squared absolute values on these roots weighted by $r_\zeta$. Taking each Lagrange basis polynomial in turn proves each computed weight positive.

These finite checks exercise the identities only.\
They do not run the enumerator, test the search grid or independently establish the Pisot property of the two recurrence examples.
