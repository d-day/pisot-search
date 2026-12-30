# The inequality behind the root-coordinate certificates

Status: **computed, unreviewed.** I derived every step below and tested it numerically
(section 12), but no human has reviewed it. Do not call anything here proved.

This file states exactly what `certify2.py` evaluates and why a negative value excludes a node.
It replaces the kernel inequality of `t14-cuts/DERIVATION.md` (sections 3–6 there) by a different
one. Steps are marked **[new]** when they do not appear in `DERIVATION.md`, and **[standing]**
when they are taken from it. Section 15 lists what is not rigorous.

Notation follows `DERIVATION.md`: $P$ is the minimal polynomial of a Pisot unit of degree
$d\ge3$, with one root $\theta>1$ and all other roots in $|z|<1$; $P=z^d+kz^{d-1}+\dots$, so
the trace is $-k$ (the search has $k=2$); $s=P(0)=\pm1$; $P^*(z)=z^dP(1/z)$; and
$y=2+z+1/z$.

## 1. Two polynomials instead of one

Put $D=P^*-sP$ and $S=P^*+sP$. `DERIVATION.md` works with $D$ alone. Everything here comes
from using $S$ as well. **[new]**

Both have integer coefficients, $S-D=2sP$, and
$D^*=-sD$, $S^*=sS$ (where $F^*(z)=z^dF(1/z)$). $D(0)=0$ and $\deg D\le d-1$; $S$ has degree
$d$ and leading coefficient $2s$.

## 2. Theorem 1: roots on the circle, positive weights

Let $g=sP/P^*$ and $\Phi=S/D=(1+g)/(1-g)$.

**Theorem 1.** **[new, except (a), which is the "Roots" fact of `DERIVATION.md`, here with a
proof]**

(a) $D=zH$, where $H$ has degree exactly $d-2$ and $d-2$ simple roots, all on $|z|=1$.

(b) At every root $\zeta$ of $H$, the number $c_\zeta:=\zeta g'(\zeta)$ is real and positive.

(c) $H(0)<0$. Write $L:=-H(0)>0$. Then
$$\Phi(z)=\sum_{\zeta}\frac1{c_\zeta}\,\frac{\zeta+z}{\zeta-z}\;+\;\frac2L\Bigl(z-\frac1z\Bigr).$$

*Proof.* (a) On $|z|=1$, $P^*(z)=z^d\overline{P(z)}$, so $|g|=1$ there; $P$ has no root on
the circle. Inside the disc $g$ has $d-1$ zeros (the conjugates of $\theta$) and one pole
($1/\theta$). By the argument principle $g(e^{i\varphi})=e^{i\psi(\varphi)}$ with $\psi$
continuous and $\psi(2\pi)-\psi(0)=2\pi(d-2)$. So $\psi$ takes at least $d-2$ values in
$2\pi\mathbb Z$ at distinct points of $[0,2\pi)$, and at each of them $g=1$, that is $D=0$.
With the root $z=0$ this gives $d-1$ distinct roots of $D$. $D\not\equiv0$ ($g$ is not constant)
and $\deg D\le d-1$, so these are all the roots and each is simple.

(b) Let $\varphi_1<\dots<\varphi_N$, $N=d-2$, be the points of $[0,2\pi)$ where
$\psi\in2\pi\mathbb Z$, and $n_j=\psi(\varphi_j)/2\pi$. Between consecutive points $\psi$ avoids
$2\pi\mathbb Z$, so going once round the circle each step changes $n_j$ by $-1$, $0$ or $+1$.
The $N$ steps add up to $d-2=N$, so every step is $+1$: $\psi$ increases through every
$\varphi_j$. The roots are simple, so $\psi'(\varphi_j)\ne0$, hence $\psi'(\varphi_j)>0$.
Differentiating $g(e^{i\varphi})=e^{i\psi}$ gives $\zeta g'(\zeta)=\psi'\,g(\zeta)=\psi'$.

(c) Near a root $\zeta$ of $H$, $1-g\approx-g'(\zeta)(z-\zeta)$, so $\Phi$ has a simple pole
with residue $-2/g'(\zeta)=-2\zeta/c_\zeta$. The function $(\zeta+z)/(\zeta-z)$ has residue
$-2\zeta$ there. So
$E(z):=\Phi(z)-\sum_\zeta c_\zeta^{-1}(\zeta+z)/(\zeta-z)$ has poles only at $0$ and $\infty$,
both simple: $E=a/z+b+cz$ with real $a,b,c$ (the roots come in conjugate pairs with equal
$c_\zeta$). On $|z|=1$ both $\Phi$ and each $(\zeta+z)/(\zeta-z)$ are purely imaginary, so
$\mathrm{Re}\,E=(a+c)\cos\varphi+b=0$ for all $\varphi$: $b=0$, $c=-a$. The residue at $0$ is
$a=S(0)/D'(0)=2/H(0)$.

Now evaluate at $z_0=1/\theta\in(0,1)$, a pole of $g$: $\Phi(z_0)=-1$. Each term
$\mathrm{Re}\,(\zeta+z_0)/(\zeta-z_0)=(1-z_0^2)/|\zeta-z_0|^2$ is positive and $c_\zeta>0$, so
$a(\theta-1/\theta)=-1-(\text{positive})<0$. Hence $a<0$, $H(0)<0$ and $a=-2/L$. $\square$

**Consequences.** Roots of $H$ other than $\pm1$ come in pairs $\zeta,1/\zeta$. Let
$e,\delta\in\{0,1\}$ be the multiplicities of $1$ and $-1$, and $t$ the number of pairs, so
$d=2t+e+\delta+2$. Since $D(1)=(1-s)P(1)$ and $P(1)\ne0$: $e=1$ exactly when $s=+1$.
$H(0)=(-1)^e\cdot(\text{leading coefficient of }H)$, so the leading coefficient of $H$ is $sL$
and
$$D=s\,z\,(z-1)^e(z+1)^\delta\,z^tQ(y),\qquad Q(y)=Ly^t+q_1y^{t-1}+\dots\in\mathbb Z[y],\quad L>0, \tag{1}$$
with $t$ simple roots $0<y_1<\dots<y_t<4$.

> **Sign remark.** `DERIVATION.md` writes $H=(z-1)^e(z+1)^\delta H_0$ with $H_0=Lz^{2t}+\dots$,
> $L>0$. By (1) that is exact in case A; in case B the polynomial with positive leading
> coefficient is $-H/(z+1)^\delta$. `DERIVATION.md` only uses absolute values, so I believe
> nothing there changes, but I did not re-audit it for this. Here $H_0:=z^tQ(y)$ always, and
> $A_1$ is its second coefficient.

## 3. The companion polynomial and interlacing

$S$ is $s$-reciprocal of degree $d$, and $S(1)=(1+s)P(1)$ vanishes exactly in case B. Removing
$(z-1)^{1-e}$ leaves a reciprocal polynomial of degree $2t+2e+\delta+1$; when $\delta=0$ that
degree is odd, so $(z+1)$ divides it. What remains is reciprocal of even degree $2m$,
$m:=t+e+\delta$. So there is a unique $W\in\mathbb Z[y]$ of degree $m$ with
$$S=(z-1)^{1-e}(z+1)^{1-\delta}\,z^mW(y),\qquad \tilde W:=sW=2y^m+w_1y^{m-1}+\dots \tag{2}$$
Put $\tilde Q:=y^\delta(y-4)^eQ$, of degree $m$ with leading coefficient $L$, and roots
$\tilde y_1<\dots<\tilde y_m$ (the roots of $Q$, plus $0$ if $\delta=1$ and $4$ if $e=1$).

**Theorem 2 (interlacing).** **[new]**
$$T(y):=\frac{\tilde W(y)}{\tilde Q(y)}=\frac2L+\sum_{i=1}^m\frac{\rho_i}{\tilde y_i-y},\qquad\rho_i>0 .$$
$\tilde W$ has $m$ simple real roots $v_1<\dots<v_m$, and
$$\tilde y_1<v_1<\tilde y_2<v_2<\dots<\tilde y_m<v_m . \tag{3}$$
In particular $Q$ and $\tilde W$ have no common root, and $v_m$ is the only root that may be
$\ge4$ (in case A it is $>4$).

*Proof.* With $(z-1)^2=z(y-4)$ and $(z+1)^2=zy$, (1) and (2) give in all four cases
$\Phi=S/D=(z-1/z)\,\tilde W(y)/\tilde Q(y)$. Divide Theorem 1(c) by $z-1/z$. For a pair
$\zeta,1/\zeta$ with $y_i=2+\zeta+1/\zeta$,
$$\frac{\zeta+z}{\zeta-z}+\frac{1/\zeta+z}{1/\zeta-z}=\frac{2\zeta(1-z^2)}{\zeta z\,(y-y_i)}
=\frac{2(z-1/z)}{y_i-y},$$
so $\rho_i=2/c_\zeta>0$. For $\zeta=1$: $\frac{1+z}{1-z}\cdot\frac1{z-1/z}=\frac1{4-y}$, and
for $\zeta=-1$: $\frac{z-1}{-1-z}\cdot\frac1{z-1/z}=\frac1{0-y}$, so $\rho=1/c_{\pm1}>0$ at the
poles $4$ and $0$. $T'>0$ between poles; $T\to+\infty$ to the left of each pole, $-\infty$ to
the right, and $T\to2/L>0$ at $\pm\infty$. So $T$ has exactly one zero in each gap
$(\tilde y_i,\tilde y_{i+1})$, one in $(\tilde y_m,\infty)$ and none below $\tilde y_1$: $m$
zeros, which are the roots of $\tilde W$. $\square$

## 4. The two linear equalities

Comparing the coefficients of $z^{d-1}$ in (1) and (2) with $P=z^d+kz^{d-1}+\dots$:

- $H_0=z^tQ(y)=Lz^{2t}+A_1z^{2t-1}+\dots$ gives $q_1=A_1-2tL$, so
  $$\sum_{i=1}^ty_i=2t-\frac{A_1}L. \tag{4}$$
- The coefficient of $z^{d-1}$ in $D$ is $a_{d-1}-sk=sL$; in $S$ it is $a_{d-1}+sk=s(L+2k)$.
  From (2) it is also $s\,(4m+w_1+2(e-\delta))$. So $w_1=L+2k-4m-2(e-\delta)$ and
  $$\sum_{k'=1}^mv_{k'}=2t+3e+\delta-k-\frac L2. \tag{5}$$

(4) is the baseline's $E_1=2tL-A_1$. (5) is **[new]**: the roots of $\tilde W$ have a known
sum, which does not depend on $A_1$. As a check, $\sum_i\rho_i=(2\tilde q_1/L-w_1)/L$
equals the baseline's $F=2(A_1-L(k+e-\delta))/L^2-1$.

## 5. Theorem 3: the parity link

**Theorem 3.** **[new]** In $\mathbb F_2[y]$:
$$\text{A0, B1: }\ \tilde W\equiv Q;\qquad\text{A1: }\ \tilde W\equiv yQ;\qquad\text{B0: }\ Q\equiv y\tilde W .$$
(Equivalently $\tilde Q\equiv y\tilde W \pmod 2$ in all four cases.)

*Proof.* $S-D=2sP$, so $S\equiv D$ in $\mathbb F_2[z,z^{-1}]$. There $z-1=z+1$ and
$(z+1)^2=zy$, so (1) and (2) read $z^{t+1}(z+1)^{e+\delta}Q=(z+1)^{2-e-\delta}z^mW$. Cancel:
for $e+\delta=1$, $Q=W$; for $e+\delta=2$, $yQ=W$; for $e+\delta=0$, $Q=yW$. $y$ is
transcendental over $\mathbb F_2$, so these are identities of polynomials in $y$. $\square$

Consequences at an integer $j$ (used by `rules()` in the checker):

| | odd $j$ (1, 3) | even $j$ (0, 2, 4) |
|---|---|---|
| A0, B1 | $\tilde W(j)\equiv Q(j)$ | $\tilde W(j)\equiv Q(j)$ |
| A1 | $\tilde W(j)\equiv Q(j)$ | $\tilde W(j)$ even |
| B0 | $\tilde W(j)\equiv Q(j)$ | $Q(j)$ even |

So: (i) at odd integer sites in all four cases, and at even integer sites in A0 and B1,
$Q(j)$ odd implies $\tilde W(j)$ odd, hence $|\tilde W(j)|\ge1$
(not at even sites in A1, where $\tilde W(j)$ is even and, away from the poles, can be $0$); (ii) at a root $j$ of $Q$, $\tilde W(j)$ is a non-zero integer
(Theorem 2) and it is even, hence $|\tilde W(j)|\ge2$ — except in B0 at $j=2$, where only
$|\tilde W(2)|\ge1$ follows; (iii) in B0, $Q(0)$ is even.

(ii) is about roots of $Q$ itself, not about the two extra roots of $\tilde Q$ at the
endpoint poles $0$ (when $\delta=1$) and $4$ (when $e=1$). There $Q(j)\ne0$, and
the table gives: A1, $\tilde W(j)$ even, hence $|\tilde W(j)|\ge2$; A0 (pole $4$) and B1
(pole $0$), $\tilde W(j)\equiv Q(j)\pmod 2$, hence $|\tilde W(j)|\ge1$ if $Q(j)$ is odd and
$\ge2$ if it is even. B0 has no endpoint pole.

**Correction.** An earlier version of (ii) said "at a root $j$ of $\tilde Q$", which includes
the poles, and claimed $|\tilde W(j)|\ge2$ there. That can fail in A0 and B1 when $Q(j)$ is odd.
Example: $P=z^3-2z^2-z+1$ is A0 with $t=0$, $L=1$, $Q=1$ and pole $4$; then
$\tilde W=2y-9$ and $\tilde W(4)=-1$ is odd. `rules()` in `certify2.py` already uses the
weaker bound at the poles (`wmin[4] = 1 if qodd[4] else 2`, and `2` in A1), so no certificate
depends on the false statement. Found in the independent re-implementation review by ASTRA.
The same review found that (i) must not be read at even sites in A1 (there $\tilde W(j)$ is even).
Example: $P=z^4-3z^3+2z^2-2z+1$ (A1) has $Q=1$ and $\tilde W(2)=0$.
`rules()` already omits that site.

## 6. Theorem 4: the integer $n$

**Theorem 4.** **[new proof; the integer is the $n$ of `DERIVATION.md` section 4]** Let
$t'=t$ in A0, A1, B1 and $t'=t-1$ in B0. Then
$$n:=\frac{|\mathrm{Res}_y(Q,\tilde W)|}{2^{t'}}=2^{[\mathrm{B0}]}\,L^m\prod_{i=1}^t\prod_{k'=1}^m|y_i-v_{k'}|$$
is a positive integer.

*Proof.* $\mathrm{Res}(Q,\tilde W)=L^m2^t\prod(y_i-v_{k'})\ne0$ by Theorem 2. By Theorem 3
there is $R\in\mathbb Z[y]$ with $\tilde W=Q+2R$ (A0, B1), $\tilde W=yQ+2R$ (A1) or
$Q=y\tilde W+2R$ (B0). In the first two, $\deg R=m$ and
$\mathrm{Res}(Q,\tilde W)=L^m\prod_i\tilde W(y_i)=2^tL^m\prod_iR(y_i)=2^t\,\mathrm{Res}(Q,R)$.
In B0, $\deg R=t+1$ and $\mathrm{Res}(\tilde W,Q)=2^t\prod_{k'}Q(v_{k'})=2^{2t}\prod_{k'}R(v_{k'})
=2^{t-1}\mathrm{Res}(\tilde W,R)$. $\square$

That this $n$ equals the $n$ of the baseline's identity
$|\mathrm{Res}(H_0,P^*)|=|P(1)|^{1-e}|P(-1)|^{1-\delta}n^2$ follows from $P^*=S/2$ on the roots
of $H_0$; I checked the equality on 937 units but the certificates do not use it.

## 7. Auxiliary polynomials

Let $q\in\mathbb Z[y]$ be monic and irreducible with all roots real, simple and in $(0,4)$.
(The checker verifies these properties exactly for every $q$ in its table; they are the minimal
polynomials $q_N$ of $2+2\cos(2\pi j/N)$, of degree $\varphi(N)/2$, for
$N=5,7,8,9,10,11,12,13,15,16,20,24,30$ and, in root mode only,
$N=14,17,18,19,21,22,26,28,36,42$. Soundness does not use that they are cyclotomic, and not
that the fields have class number one: the only fact used is that a resultant of two coprime
integer polynomials is a non-zero integer.) **[new]**

Leaf mode (section 11) uses the first thirteen only. The reason is bookkeeping, not
mathematics: a leaf pattern must declare every table polynomial that divides $Q$, and the leaf
certificates were generated against the table of thirteen.

**What a large $q_N$ can do.** `XG` asks for $\sum_i\log|q_N(y_i)|\ge-\deg q_N\cdot\log L$ and
`WG` for $\sum_{k'}\log|q_N(v_{k'})|\ge-\deg q_N\cdot\log2$. The left sides are sums over
$t$ roots of a function whose mean under the arcsine law on $(0,4)$ is $0$, so they stay of
order $1$ per root, while the right sides fall linearly with the degree. A float screen of all
$N\le200$ on the 327 surviving $(\text{cell},\text{class},A_1)$ at $t=14$, $L=4,5,6$
(`gen/aux_screen.py`) agrees for prime $N$: at the best feasible point the margins grow about
linearly in the degree (for $N=43,67,163$ the smallest margins seen were $5.0$, $10.8$,
$47.9$) and no prime $N>30$ was ever violated. The $N>30$ that were violated somewhere are all
composite, hence of small degree for their size: $34,42,66,70,75$, on at most 47 of the 327.
A screen is a float computation at one point and proves nothing either way.

Exactly one of three **states** holds, because $Q$ and $\tilde W$ are coprime:

- **n**: $q$ divides neither. Then $\mathrm{Res}(U,q)$ and $\mathrm{Res}(\tilde W,q)$ are
  non-zero integers.
- **q**: $q\mid Q$. Its roots are roots of $Q$; $\mathrm{Res}(\tilde W,q)$ is a non-zero integer.
- **w**: $q\mid\tilde W$. Its roots are roots of $\tilde W$; $\mathrm{Res}(U,q)$ is a non-zero
  integer.

Here $U:=Q/\bigl(\prod_{j\in J}(y-j)\prod_{q\text{ in state q}}q\bigr)\in\mathbb Z[y]$, with
leading coefficient $L$, and $J\subset\{1,2,3\}$ is the mask. For monic $q$,
$|\mathrm{Res}(U,q)|=L^{\deg q}\prod_i|q(y_i)|$ over the roots of $U$ and
$|\mathrm{Res}(\tilde W,q)|=2^{\deg q}\prod_{k'}|q(v_{k'})|$.

## 8. Root coordinates, patterns, and the constraints

The unknowns are the roots themselves: the roots of $U$ ("free roots of $Q$") and the roots of
$\tilde W$ that are not fixed by a state **w**. A **pattern** fixes the order of everything:

- the mask $J$ and the **parity class** $(\mathrm{par}_E,\mathrm{par}_O)$: the parity of
  $U(j)$ at even and at odd integers;
- the state of each declared auxiliary polynomial;
- a sorted list of **cut points** (integers 1, 2, 3 and roots of declared auxiliary
  polynomials) with the number of free roots of $Q$ in each interval between them;
- for some points $p$, the number of roots of $\tilde W$ below $p$ (by (3) only one root is
  ever in doubt).

A leaf certificate must verify the sign of every difference it uses with a positive log weight.
An initial pattern alone does not always fix those signs. Example (ASTRA's review): $P_b=z^4-z^3+bz^2-2z-1$
for $b=-2,-1$ (both Pisot units of trace $+1$; B0, $t=1$, $L=3$, mask 0, class `01`) have the same
initial pattern, with a root on opposite sides of 1.
Each of the following is $\ge0$ at every
Pisot unit in the pattern, and each is a **concave** function of the coordinates on the convex
set where the signs hold, because $\log|x-c|$ and $\log|x-x'|$ are concave on a half-space:

| name | $f$ | why $f\ge0$ |
|---|---|---|
| `n` | $\log\bigl(2^{[\mathrm{B0}]}L^m\prod_{i,k'}\lvert y_i-v_{k'}\rvert\bigr)$ | Theorem 4 |
| `X`$j$ | $\log\bigl(L\prod_i\lvert y_i-j\rvert\,/\,x_j\bigr)$, $j=0..4$ | $U(j)$ is a non-zero integer; $x_j=1$ if its parity class is odd, $2$ if even |
| `W`$j$ | $\log\bigl(2\prod_{k'}\lvert v_{k'}-j\rvert\,/\,w_j\bigr)$ | section 5; listed only where a bound $w_j\in\{1,2\}$ is forced |
| `XG`$q$ | $\log\bigl(L^{\deg q}\prod_i\lvert q(y_i)\rvert\bigr)$ | section 7, states n and w |
| `WG`$q$ | $\log\bigl(2^{\deg q}\prod_{k'}\lvert q(v_{k'})\rvert\bigr)$ | section 7, states n and q |

Products run over the roots of the relevant polynomial: $U$ for `X` and `XG`, $Q$ for `n`, and the full
companion polynomial for `W` and `WG`. Roots fixed at known points contribute exact rational factors
(values $q(j)$ or resultants of two auxiliary polynomials). The two equalities (4) and (5) are
linear. **No kernel or majorant appears**: the sampled-majorant gap of the baseline's $K_M$
does not arise in this inequality.

`rules(case, mask, states, class)` returns the constants $x_j$, $w_j$ and the available
`XG`/`WG`, or "impossible" for B0 when $Q(0)$ would be odd. In detail, with "Q(j) odd" meaning
that $U(j)$ and all its stripped cofactors at $j$ are odd:

- $w_j=2$ at $j\in J$, except $w_2=1$ in B0;
- at the pole $0$ ($\delta=1$): $w_0=2$ in A1; in B1, $w_0=1$ if $Q(0)$ is odd, else $2$;
- at the pole $4$ ($e=1$): $w_4=2$ in A1; in A0, $w_4=1$ if $Q(4)$ is odd, else $2$;
- $w_j=1$ at $j=1,3$ if $Q(j)$ is odd; and at even $j$ in A0 and B1 if $Q(j)$ is odd;
- otherwise no `W`$j$ (then $\tilde W(j)$ may be zero).

## 9. The certificate inequality

A **leaf certificate** for a pattern and a range $a_{lo}\le A_1\le a_{hi}$ consists of rational
multipliers $\lambda_f\ge0$, $\kappa_c\ge0$, $\nu_y,\nu_v$ and a rational point $x^*$. Put
$$G(x)=\sum_f\lambda_ff(x)+\sum_c\kappa_c\,\mathrm{slack}_c(x)
+\nu_y\Bigl(\sum_iy_i+\frac{A_1}L-b_1\Bigr)+\nu_v\Bigl(\sum_{k'}v_{k'}-c_v\Bigr),$$
where the $\mathrm{slack}_c$ are the pattern's own strict linear inequalities (order of roots,
cut points), $b_1=2t-\sum J-\sum_{\text{state q}}\mathrm{tr}(q)$ and $c_v$ is (5) minus the
traces of the polynomials in state w.

At a Pisot unit in the pattern the two brackets vanish, every $f\ge0$ and every slack $>0$, so
$G\ge0$, and $G>0$ if some $\kappa_c>0$. $G$ is concave on the convex sign domain
$\mathcal D$, and $x^*\in\mathcal D$ (checked exactly), so
$$G(x)\le G(x^*)+\nabla G(x^*)\cdot(x-x^*)\qquad(x\in\mathcal D).$$
The checker bounds the right side from above:

- $G(x^*)$: each $f(x^*)$ is the logarithm of an exact positive rational, enclosed from above
  by an atanh series with a rigorous remainder (192-bit, as in `certify.py`); irrational cut
  points enter only through $q(x^*)$, which is rational, or through rational enclosures of
  width $2^{-90}$ taken on the unfavourable side; a full set of conjugates is replaced by its
  exact trace;
- the linear term: maximised coordinate by coordinate over a rational box that contains the
  pattern (intervals between cut points; for $v_m$ the cap from (5)).

**Mirror images (added with the table check `Table::refl`).** Some auxiliary polynomials are mirror images of
each other under $y\mapsto4-y$: if $c$ and $c'$ have degree $d$, the identity of integer polynomials
$c'(y)=(-1)^d c(4-y)$ means that their roots in increasing order satisfy $s_j=4-r_{d-1-j}$. For example
$c_7(y)=y^3-5y^2+6y-1$ and $c_{14}(y)=y^3-7y^2+14y-7$ ($d=3$) give $c_7(4-y)=-c_{14}(y)$ and $s_j=4-r_{2-j}$;
$c_5$ and $c_{10}$ ($d=2$) give $c_5(4-y)=c_{10}(y)$. The same holds for the pairs $(c_5,c_{10})$, $(c_9,c_{18})$,
$(c_{11},c_{22})$, $(c_{13},c_{26})$, $(c_{15},c_{30})$, $(c_{21},c_{42})$, and each of $c_8,c_{12},c_{16},c_{20},c_{24},c_{28},c_{36}$ is
its own mirror image ($r_j=4-r_{d-1-j}$). The checker finds the pairs by exact comparison of coefficients
and confirms the order of the roots by their enclosures. In the linear term, a polynomial of a pair can then
be eliminated: $\sum_ja_jr_j+\sum_jb_js_j=4\sum_jb_j+\sum_j(a_j-b_{d-1-j})r_j$ (for $d=3$ the index is $2-j$). This is an identity, so it is another upper
bound of the same number; the checker takes the least of the bound without elimination and the two with
elimination, each with the exact trace and the enclosures as before; for a self-mirrored polynomial of even
degree the candidate is instead $\sum_{k<d/2}\bigl[(a_k-a_{d-1-k})r_k+4a_{d-1-k}\bigr]$, with the upper end of the enclosure of $r_k$ where
$a_k-a_{d-1-k}>0$ and the lower end where it is $<0$ (no trace is used there). A form such as $s_0+r_2-4$, whose value is exactly $0$, then has the bound $0$
and no longer a small positive one. Nothing that was accepted before is refused, since the old bound is among the
candidates. The coverage of $A_1$ by empty sums keeps the old bound.

The result is affine in $A_1$, so its maximum over the range is at an end. **If the bound is
negative, or zero with some $\kappa_c>0$, no Pisot unit lies in the pattern for any $A_1$ in
the range.**

A certificate with all $\lambda_f=0$ is a Farkas certificate that the pattern is empty.

## 10. Coverage

A **claim** says: no Pisot unit of trace $-2$ (the search has $k=2$) and $(t,\text{case},L,\text{mask})$
has $A_1$ in a range. The restriction is needed because the checker does not test the trace: it accepts
a claim record for $t=2$, B0, $L=4$, mask 0, $A_1=A_2=4$, although the trace $+2$ unit
$z^6-2(z^5+z^4+z^3+z^2+z)-1$ lies there. The
checker verifies, for every integer $A_1$ in the range and every parity class, that every
initial pattern (all distributions of the free roots over the intervals between the mask's
sites) is **covered**. A pattern is covered if

1. `rules` says the class is impossible, or
2. a verified leaf certificate for exactly this pattern contains $A_1$, or
3. the pattern is empty by exact interval sums (the box cannot meet (4) and (5)), or
4. it has a declared **split** all of whose children are covered. The checker enumerates the
   children itself:
   - `cut` at a point $p$: all ways to distribute the free roots of the interval. Complete
     because $U(p)\ne0$, where $U$ is the polynomial of the free roots in the current state:
     for an integer by the mask, for a root of an auxiliary polynomial by its state.
     A root already fixed by a declaration in state q is a root of $Q$ but not of $U$, and no
     count of free roots includes it (so $Q(p)\ne0$ would be false there; 688 cuts in the
     `t=14` `A0` `L=8` sample are of this kind).
   - `w` at a point $p$: the doubtful root of $\tilde W$ is below or above $p$. Accepted only
     where $\tilde W(p)\ne0$ is forced (`W`$j$ available, or $p$ a root of a polynomial not in
     state w).
   - `g` for an undeclared auxiliary polynomial: its three states.

**The class of a child. [corrected 2026-12-23]** The parity class of a pattern is the class of
that pattern's own $U$. Cuts, `w` splits and the states n and w leave $U$ unchanged, so the
child keeps the class. In state q, $U$ becomes $U/q$ and $U(j)=(U/q)(j)\cdot q(j)$; the parity
of an integer polynomial at $j$ depends only on $j\bmod 2$. Where $q(j)$ is odd the parity is
unchanged. Where $q(j)$ is even, $U(j)$ is even: a parent class that says "odd" there makes the
child impossible, and otherwise the parity of $(U/q)(j)$ is not determined and the child must be
covered under **both** parities (`qlabels`). In the table this concerns exactly four
polynomials: $q_8$ and $q_{16}$ (even at $j=0,2,4$), $q_{12}$ and $q_{24}$ (even at $j=1,3$);
every other $q_N$ of the table is odd at $j=0,\dots,4$ (the checker computes this from the
coefficients, it is not assumed).

With this rule a Pisot unit of the cell follows a path from one of the initial patterns to a
leaf on which the class of every pattern is the true class of that pattern's $U$ at the unit:
true at the start because all four classes are checked, and preserved by every split. So
`rules` is applied with true premises at every `w` split and at the leaf, which is what
sections 8 and 9 need.

The first version of the checker gave the child in state q the class of its parent. That is
wrong for the four polynomials above and right for all others. Section 15 says what was
affected.

## 11. Leaf mode: $Q$ known

For a complete $Q$ the roots $y_i$ are fixed. The checker isolates them exactly (Sturm
sequences, rational enclosures) and rejects $Q$ unless all $t$ roots are real, simple and in
$(0,4)$. Only the roots of $\tilde W$ are unknown, one in each gap of (3). The constraints are
`n` $=\log\bigl(2^{[\mathrm{B0}]}\prod_{k'}|Q(v_{k'})|\bigr)$ (concave on each gap, since $Q$
has no root inside a gap), `W`$j$ and `WG`$q$, with the equality (5). The mask, the parity
class and the polynomials dividing $Q$ are read off $Q$. Certificates, splits (`w`, `g` with
states n and w) and claims work as in sections 9–10. A leaf claim says: no Pisot unit of this
$(t,\text{case})$ and trace has this $Q$.

## 12. Tests on real Pisot units

The original unit files (278 and 786 units) are not in the folder I was given. I regenerated a
set of **937** real Pisot units of all four cases, all masks and traces $-3\le-k\le3$,
including the tight unit $z^8-z^7-z^6+z^2-1$ and the extremal units of degree 16 and 38.

- Structure: (1), (2), Theorems 2–4, (4), (5) hold at all 937 (exact integer arithmetic for
  the integer statements; `gen/qw_check.py`).
- Every bound of `rules` holds at all 937, in exact integers (`gen/unit_test.py`).
- The certificate search, run at each unit's own $(t,\text{case},L,\text{mask},\text{class},A_1)$
  with its own trace, excluded **no** unit: 710 units searched, with no auxiliary polynomial,
  with $q_5$, and with $q_5,q_7$.
- The leaf search at each unit's own $Q$ killed **no** unit (937 units; with no auxiliary
  polynomial and with $q_5,q_7$). For up to 8 units of degree $\le9$ the search stopped with an
  error instead of an answer; an error is counted as "not killed".

- Level 2 (section 13, `gen/unit_test2.py`): for the 509 units with $t\ge2$ the identity
  $c_2(A_1,A_2)=\sum y_i^2$ holds in exact rationals and $A_2$ lies in `a2_range`; the level-2
  search at each unit's own $(A_1,A_2)$ excluded **no** unit (480 searched, with no auxiliary
  polynomial and with $q_5,q_7$).
- Larger polynomials (`gen/unit_test_aux.py`), two parts.
  1. Own configuration: for each of the 23 polynomials of the table and each unit, the unit's
     own point in the pattern that declares the polynomial (in the state the unit is in) was
     built, and the value of every constraint compared with the exact integer it stands for.
     Roots were polished to 60 digits first; a first run with double-precision roots showed
     46 deviations up to $2.3\cdot10^{-3}$ on the degree-38 unit, all rounding. Result: 10,432
     configurations, **0 failures** (rules, pattern, sign, value, equality, emptiness, class
     label of the child), largest deviation $3.1\cdot10^{-24}$.
  2. Search at each unit's own data with the corrected generator, at most 4,000 nodes per unit.
     Sets $q_8$; $q_{12}$; $q_{16}$; $q_{24}$; $q_5,q_7,q_8,q_{12}$; $q_5,q_7,q_9$;
     $q_5,q_7,q_{11}$; $q_5,q_7,q_{14},q_{18}$: 710 units each, **0 excluded**. Sets $q_9$;
     $q_{11}$; $q_{14}$; $q_{18}$; $q_{17}$; $q_{19}$; $q_5,q_7,q_8,q_9,q_{10},q_{12}$: 622 of
     the 710 (one of eight slices did not finish), **0 excluded**. A unit not decided within
     the node limit counts as not excluded (at most 6 per set).
- Residue states (section 14): at every unit and every applicable pair of sites the identity,
  the raised bounds, and that the unit's state is one of the children: 2,811 states,
  **0 failures**. Search with the residue splits switched on (6,000 nodes): no polynomial;
  $q_5,q_7$; $q_5,q_7,q_8,q_{12}$; $q_5,q_7,q_{11}$: 710 units each, **0 excluded**.
- Not done: $q_7$ alone was never run as its own search set (the retry pass uses it; its
  constraints are a subset of those of $q_5,q_7$). The table polynomials other than
  $q_5,q_7,q_8,q_9,q_{11},q_{12},q_{14},q_{18}$ appear in no certificate of the root runs.

A real unit that satisfies every constraint cannot be excluded by a valid certificate, so these
tests check the search and the shared pattern code, not only the mathematics.

## 13. Level 2: the second coefficient **[new]**

Write $H_0(z)=z^tQ(2+z+1/z)=Lz^{2t}+A_1z^{2t-1}+A_2z^{2t-2}+\dots$ and
$Q=Ly^t+q_1y^{t-1}+q_2y^{t-2}+\dots$. Since $2+z+1/z=(z+1)^2/z$,
$$H_0(z)=\sum_{k=0}^{t}q_k\,z^k(z+1)^{2(t-k)},\qquad
A_1=2tL+q_1,\qquad A_2=L\binom{2t}{2}+(2t-2)\,q_1+q_2 .$$
By Newton's identities $\sum_iy_i=-q_1/L$ and
$$\sum_{i=1}^{t}y_i^2=\Bigl(\frac{q_1}{L}\Bigr)^2-\frac{2q_2}{L}=:c_2(A_1,A_2),$$
a number that is affine and decreasing in $A_2$, with step $2/L$ (`c2_of`).

**Admissible range.** All roots lie in $(0,4)$, so with $p_1=\sum y_i$:
$p_1^2/t\le c_2<4p_1$ (Cauchy–Schwarz, and $y^2<4y$). `a2_range` returns the integers $A_2$
that satisfy this; every other $A_2$ is impossible for the given $A_1$.

**Two inequalities.** Fix a pattern. Let $F_2$ be the exact sum of the squares of the roots of
$Q$ that are not free (the sites of the mask; the roots of each polynomial in state q, whose
power sum is $c_1^2-2c_2$ for $y^g+c_1y^{g-1}+c_2y^{g-2}+\dots$), and let $[lo_i,hi_i]$ be the
rational box of the free root $y_i$ (the interval between its two cut points, with enclosures
taken outward). At a Pisot unit with these $A_1,A_2$ in the pattern:

- (S−) $\;c_2-F_2-\sum_iy_i^2\;\ge0$ (it is $=0$). This is a **concave** function of the
  coordinates.
- (S+) $\;\sum_i\bigl((lo_i+hi_i)\,y_i-lo_i\,hi_i\bigr)+F_2-c_2\;\ge0$, a **linear** function,
  because $y^2\le(lo+hi)\,y-lo\cdot hi$ for $lo\le y\le hi$ (the chord lies above the parabola).

A **level-2 certificate** (`leaf2`) is a certificate of section 9 for one $A_1$ and a range of
$A_2$, with two more multipliers $\mu_2,\sigma_2\ge0$:
$G_2=G+\mu_2\cdot(\text{S−})+\sigma_2\cdot(\text{S+})$. $G_2$ is still concave and $\ge0$ at a
unit, so the tangent bound of section 9 applies unchanged. The bound contains
$(\mu_2-\sigma_2)\,c_2(A_1,A_2)$ and nothing else that depends on $A_2$; it is affine in $A_2$,
so the checker evaluates it at the two ends of the range.

**Rational cuts.** (S+) loses $\sum_i(y_i-lo_i)(hi_i-y_i)$, which is small only when the boxes
are small. The patterns are therefore refined by cuts at rational points $N/D$ (lowest terms,
$D\ge2$). Such a cut is a complete case distinction as soon as $D\nmid L$: by the rational root
theorem a root $N/D$ of $Q$ forces $D\mid L$. The checker requires $L\bmod D\ne0$ for every
rational cut and uses rational cuts for nothing else (no constraint is attached to them; a `w`
split at a rational point is refused).

**Coverage.** A `claim2` says: no Pisot unit of trace $-2$ and $(t,\text{case},L,\text{mask})$ has this $A_1$
and $A_2$ in a range. For every parity class and every initial pattern the checker computes the
set of $A_2$ on which the pattern is excluded: everything, if a level-1 certificate of section 9
contains $A_1$, if `rules` forbids the class, or if the pattern is empty; otherwise the union of
its `leaf2` ranges and, for each declared split, the intersection over all children. The claim
holds if that set is the whole range for every initial pattern. The checker then reports, per
$(\text{cell},\text{mask},A_1)$, the admissible $A_2$, how many are excluded by checked claims,
and which remain open. $(\text{mask},A_1)$ is closed at level 2 when none remain.

**Not used.** The second coefficient of $\tilde W$ is not determined by $A_1,A_2$ (it involves
the next coefficient of $P$), so level 2 constrains the roots of $Q$ only.

## 14. Residues modulo 3 and 4 at the integer sites **[new, suggested by ASTRA]**

For an integer polynomial $U$ and integers $a\equiv b\pmod 3$, $U(a)\equiv U(b)\pmod 3$. With the
five sites $0,\dots,4$ this gives two relations,
$$U(3)\equiv U(0),\qquad U(4)\equiv U(1)\pmod 3 .$$
(They are the modulo 3 part of the finite-difference congruences $\Delta^kU(0)\equiv0\pmod{k!}$;
the parity classes of section 8 are the modulo 2 part. Of the modulo 4 and 8 parts only
$U(4)\equiv U(0)\pmod 4$ is used, below.)

Take the pair $(a,b)=(0,3)$ or $(1,4)$ and a pattern with a cut at the site 3, respectively 1,
so that the number $n_{ab}$ of free roots between $a$ and $b$ is known. Then
$U(a)\,U(b)=L^2\prod_i(a-y_i)(b-y_i)$ has the sign $(-1)^{n_{ab}}$, and both values are non-zero
integers. Writing $i=|U(a)|\bmod 3$ and $j=|U(b)|\bmod 3$:
$$j=i\ \text{ if } n_{ab}\text{ is even},\qquad j\equiv-i\ \text{ if } n_{ab}\text{ is odd}.$$
So exactly three **residue states** $(i,j)$ are possible, and they are a complete case
distinction (`children`, split `g` with the name `m3a` for $(0,3)$ and `m3b` for $(1,4)$).

In the state $(i,j)$, $|U(a)|$ is a positive integer with the parity of its class and residue
$i$, so $|U(a)|\ge$ the least such integer, and the same for $b$ (`rules`):

| parity of the class | residue 0 | residue 1 | residue 2 |
|---|---|---|---|
| odd | 3 | 1 | 5 |
| even | 6 | 4 | 2 |

This replaces the constant $x_a\in\{1,2\}$ of the constraint `X`$a$ and changes nothing else.
If the two sites have the same parity class and $n_{ab}$ is even, one of the three states has
the old constants and the split gains nothing; if $n_{ab}$ is odd, every state raises at least
one of the two constants, to $(3,3)$, $(1,5)$ or $(5,1)$ for two odd classes and to $(6,6)$,
$(4,2)$ or $(2,4)$ for two even ones. If the two sites have different parity classes it is the
other way round: the gain is at even $n_{ab}$. The search uses a split only when no state keeps
the old constants; the checker does not care, since the split is complete in every case.

**The pair $(0,4)$ modulo 4.** In the same way $U(4)\equiv U(0)\pmod 4$, the sign of
$U(0)U(4)$ is $(-1)^{n}$ with $n$ the number of all free roots (no cut is needed), and the four
states are $j=i$ or $j\equiv-i\pmod 4$ for $i=0,\dots,3$ (name `m4`). A state whose residue
has the wrong parity for the class cannot occur, and `rules` says so. For an odd class and odd
$n$ the two values are odd with opposite signs, so the states are $(1,3)$ and $(3,1)$: one of
$|U(0)|,|U(4)|$ is at least 3. For an even class nothing is gained. When several residue states
speak about the same site, `rules` takes the least positive integer that satisfies all of them
together with the parity.

**When $U$ changes.** A residue state is a statement about the pattern's own $U$. The only split
that changes $U$ is "$q$ divides $Q$" (section 10); the child in state q drops every residue
state (`children`). All other splits keep it, and they keep $n_{ab}$, because a later cut only
subdivides the intervals.

**Not done.** The same relations hold for $\tilde W$ at the sites where $\tilde W(j)\ne0$ is
forced, and for pairs of auxiliary polynomials that are congruent modulo a small prime. Neither
is implemented.

**What it bought.** Nothing at the root level in the one place it was tried (the 25 surviving
$(\text{cell},\text{class},A_1)$ at $t=14$, $L=6$): see the README, hypothesis (b). The
relations are sound and cost nothing to keep; they are off unless `T14CUTS_M3=1`. The full
lattice of admissible value vectors (all of $\Delta^kU(0)\equiv0\pmod{k!}$ at once) is
strictly stronger than the three pair relations and is also not implemented. It cannot help
where all four interval counts are even: there the constant polynomial has the pattern's signs,
so the vector $(1,1,1,1,1)$ passes every congruence.

## 15. What is not rigorous

- **Nothing here is reviewed.** Theorems 1–4 are new to this project as far as I know and have
  only my derivation and the numerical checks behind them.
- **Checker and generator share code.** `gen/rootgen.py` builds its float model from the same
  `Pat.constraint` that the checker uses. A wrong constraint there would be wrong in both. The
  real-unit tests are the independent evidence; an independent re-implementation of sections
  8–10 would be the proper review.
- **Float search.** The witness search is floating point and proves nothing; "survives" means
  only that it found no certificate.
- **Sign remark** in section 2: I did not re-audit `DERIVATION.md` for the case-B sign.
- **A coverage error found and corrected on 2026-12-23** (section 10, "the class of a child").
  I found it myself while writing the real-unit test for the larger polynomials; no test had
  caught it. It could only matter for certificate trees that declare $q_8$, $q_{12}$,
  $q_{16}$ or $q_{24}$. The main runs, level 2 and the leaf test declare only $q_5,q_7$ and
  are not affected; the retry pass with the set $q_5,q_7,q_8,q_{12}$ was. Those retry results
  were deleted (`gen/invalidate_even.py`) and redone with the corrected generator, and every
  number in the README comes from the corrected checker. It is one more reason to want an
  independent re-implementation of section 10.
- The auxiliary polynomials other than $q_5,q_7$ went through fewer real-unit tests than
  $q_5,q_7$ (section 12 lists exactly which).
