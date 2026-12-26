# Verification of handoff claim 1 (Herglotz family)

> **Archived 2026-12-26.**
> Historical record, not current truth.
> See `docs/INDEX.md` for the current map.

**Verdict: correct**, with two clarifications: (i) `p_j` must be distinct
primes (the first `r` primes for the degree numbers), `m` an integer;
(ii) the sentence "only D(2)=38 remains open" is overbroad if read
literally — minimality for 3<=k<=28 is not settled by this argument
either; what is settled is that the general conjecture is false for
k>=29. There is **no** degree-formula discrepancy: the formula gives
16 and 38, not 17 and 39 (see §5).

Setup: `[n]=1+z+...+z^{n-1}=(z^n-1)/(z-1)`, `Prod=prod_j [p_j]`,
`S0=sum_j (p_j-1)`, `d=3+S0`,
`F(z)=-2/z+2z+sum_j (1+z^{p_j})/(1-z^{p_j})-m(1+z)/(1-z)`,
`T(z)=z(z-1)Prod`, `P=(FT-T)/2`.

## 1. Algebraic form: P*+P=FT, P*-P=T, integrality, degree, trace, constant

Termwise, using `1-z^{p_j}=-(z-1)[p_j]` and `1-z=-(z-1)`:

    FT = (-2+2z^2)(z-1)Prod - sum_j z(1+z^{p_j})Prod_{i!=j} + m z(1+z)Prod,

a polynomial with integer coefficients. Its degree is `S0+3=d`
(first term; the others have degree `S0+2`), leading coefficient 2.
`T` has degree `S0+2=d-1`, leading coefficient 1.

`F(1/z)=-F(z)` (each summand flips sign), so
`(FT)^* = z^d F(1/z)T(1/z) = FT` using `z^{d-1}T(1/z)=-(z-1)Prod=-T/z`;
i.e. `FT` is reciprocal of degree `d`, and `z^d T(1/z)=-T`. Hence for
`P=(FT-T)/2`, `P^*=(FT+T)/2`, so `P^*+P=FT`, `P^*-P=T`, and
`F=(P^*+P)/(P^*-P)` wherever defined. `P` is monic of degree `d`.

Integrality: mod 2, the first term of `FT` vanishes and
`1+z^{p_j} = (1+z)[p_j] (mod 2)` (since `(1+z)[n]=1+2z+...+z^n`), so
each of the `r` summands and the `m`-term is `z(1+z)Prod (mod 2)`:
`FT = (r+m) z(1+z)Prod (mod 2)`, while `T=z(z-1)Prod = z(z+1)Prod (mod 2)`.
Thus `FT=T (mod 2)` iff `r+m` is odd, and then `P in Z[z]`. Parity is
essential, exactly as stated.

Constant term: `FT(0)=2` (only the first term survives), `T(0)=0`, so
`P(0)=1`: a unit (norm `+-1`). The `-2/z+2z` pair is what does this:
it is anti-reciprocal, raises the degree by one over the other terms,
and coefficient 2 makes `P` simultaneously monic and constant term 1.
Without it `P(0)=0` and the leading coefficient would be `(m-r)/2`.

Trace: `FT` reciprocal of degree `d`, so `[z^{d-1}]FT=[z^1]FT`.
With `Prod=1+rz+O(z^2)`: first term contributes `2r-2`, the sum `-r`,
the `m`-term `+m`; total `[z]FT=r+m-2`. Hence
`[z^{d-1}]P=((r+m-2)-1)/2=(r+m-3)/2`, trace `=-(r+m-3)/2`. ✓

## 2. Root location (Pisot property)

No roots on `|z|=1`: if `P(z)=0`, `|z|=1`, then
`P^*(z)=z^d conj(P(z))=0`, so `T(z)=0`: `z=1` or `z` a primitive
`p_j`-th root of unity. But
`P(1)=(prod p_j)(m-sum_j 1/p_j) < 0` under `sum 1/p_j>m`
(from `FT(1)=2(prod p_j)(m-sum 1/p_j)`, `T(1)=0`), and for `zeta`
primitive `p_j`-th root, only the `j`-th summand of `FT` survives:
`P(zeta)=-zeta prod_{i!=j}[p_i](zeta) != 0`, since `[p_i](zeta)=0`
iff `p_j | p_i` iff `i=j` (distinct primes — distinctness is essential
here and below; primality itself is only needed for optimality).

Winding count: for `z=e^{i theta}` not a pole of `F`,
`(1+e^{i phi})/(1-e^{i phi})=i cot(phi/2)`, so `F=i y(theta)` with

    y(theta)=4 sin(theta)+sum_j cot(p_j theta/2)-m cot(theta/2)  (real).

Let `B=P^*/P=(F+1)/(F-1)=(1+iy)/(-1+iy)=e^{i Phi(y)}`, where
`Phi(y)=2 arccot(-y)` increases continuously from 0 (y=-inf) to
`2pi` (y=+inf). Poles of `F` on the circle: `theta=0` and
`theta=2pi a/p_j`, `1<=a<p_j` — total `1+sum(p_j-1)=d-2` distinct
points, at which `T=0`, `B=1`. On each open arc between consecutive
poles, `y` is continuous with limits `+inf` at the left end and
`-inf` at the right end: at a primitive `p_j` pole the dominant
`cot(p_j theta/2)` goes `-inf` (left) to `+inf` (right); at
`theta=0`, `y ~ 2(sum 1/p_j - m)/theta`, same jump direction iff
`sum 1/p_j>m` (other terms bounded near each pole; `-2/z+2z`
contributes the bounded `4i sin theta`, no poles). Hence on each arc
`Delta arg B = Phi(-inf)-Phi(+inf) = -2pi`, regardless of whether
`y(theta)` is monotone, since the argument lift is `Phi(y(theta))`.
Total winding of `B` is `-(d-2)=2-d`.

By the argument principle, winding `= N_out - N_in = 2 N_out - d`
(zeros of `P^*` inside are reciprocals of zeros of `P` outside;
`P(0)=1`). So `N_out=1`, `N_in=d-1`, counting multiplicity. Since
`P(1)<0` and `P->+inf`, the unique outside root `beta>1` is real and
simple; all other roots lie strictly inside. `P` is a Pisot
polynomial. (Sharpness: `sum=m` gives `P(1)=0`; `sum<m` reverses the
jump at `theta=0`, giving winding `4-d`, i.e. `N_out=2`.)

Irreducibility: factor `P=GH` in `Z[z]` with `G,H` monic (Gauss),
constant terms nonzero integers with product 1. `beta` is a simple
root, so lies in exactly one factor; the other factor would have all
roots of modulus `<1`, forcing `|constant|=prod|roots|<1`,
contradiction. Hence `P` is irreducible, `beta` is a Pisot unit, and
its conjugates are the inside roots. ✓ (Equivalently
`gcd(P,P^*)=1`: a common root would be a root of `T` at which `P`
was shown nonzero, or 0.)

Beta equation: for `x>1`, `T(x)>0`, so `P(x)=0 iff F(x)=1`, i.e.

    2x-2/x-r+m - sum_j 2/(x^{p_j}-1) + 2m/(x-1) = 1.

## 3. Numbers: prime sums, degrees, beta at k=29

Exact (Python `Fraction`, see verify.py / verify.out):
`p58=271, p59=277, p60=281`;
`sum_{j<=58} 1/p_j = 1.998740043147 < 2`,
`sum_{j<=59} 1/p_j = 2.002350151450 > 2` — first exceeds 2 at r=59 ✓,
handoff's `~2.00235` ✓.
`3+sum_{j<=59}(p_j-1)=7362`, `3+sum_{j<=60}(p_j-1)=7642`,
margin `280=p60-1` ✓. Beta for r=59,m=2 from `F(x)=1`:
`beta=28.964240045...` (float bisection on the stable form above;
`F(28.96424)-1=-9.1e-8`), so `~28.96424` ✓.

## 4. Small cases (exact integer construction)

- r=4,m=1 (2,3,5,7): degree 16, trace -1, c0=1, c1=2,
  P high->low `[1,1,-1,-4,-6,-7,-7,-7,-6,-4,-2,-1,0,1,2,2,1]`;
  numeric beta=2.015560585586, largest other |root|=0.990889211049.
- r=6,m=1 (2,3,5,7,11,13): degree 38, trace -2, c0=1, c1=3,
  coefficients exactly the known list
  `[1,2,-1,-13,...,-8,1,4,3,1]` (full match checked);
  numeric beta=3.001386942833, largest other |root|=0.998633123845.
  Both satisfy sum 1/p_j > m=1 (1.176190, 1.344023). ✓
  Also verified `P^*+P=FT`, `P^*-P=T` coefficientwise.

## 5. The alleged discrepancy, and the exact range of refutation

`D(k)=3+sum_{j=1}^{2k+2}(p_j-1)` is the `m=1, r=2k+2` case
(trace `-(2k+3-3)/2=-k`). It gives
k=1: 3+(1+2+4+6)=16; k=2: 3+35=38; k=1..8: 16,38,72,122,188,270,368,486
— exactly Drew's table. The values 17/39 in the task statement are an
arithmetic slip; the handoff formula needs no correction, and
`d_29` under it is 7642, margin 280 survives intact.

General k: trace `-k` iff `r+m=2k+3`. `m=1` gives degree `D(k)`;
`m>=2` gives `r<=2k+1` and strictly smaller degree (with first primes,
degree `D(k)-sum_{j=r+1}^{2k+2}(p_j-1)`), valid iff `sum_{j<=r}1/p_j>m`.
Taking `m=2, r=2k+1` for every `k>=29`: `r>=59`, so
`sum_{j<=r}1/p_j >= sum_{j<=59}1/p_j > 2=m`, parity ok, degree
`D(k)-(p_{2k+2}-1) < D(k)`. So the conjecture is refuted for **all
k>=29**, margin `p_{2k+2}-1` (280 at k=29). ✓

Threshold is exact for this family: beating `D(k)` needs `m>=2`
(m<=1 forces r>=2k+2, degree >= D(k) since first primes minimize
`sum(p_j-1)` at given r), and `sum 1/p_j>m>=2` with distinct primes
forces `r>=59` (any r<=58 distinct primes have reciprocal sum
`<=sum_{j<=58}1/p_j<2`), hence `k=(r+m-3)/2>=29`, equality only at
r=59,m=2. So no k<29 is refuted by this family (other constructions
not excluded; minimality of D(k), k<=28, remains open in general,
including but not only k=2).
