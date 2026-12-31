# Theorem 4 and mirror roots

**Theorem 4 passes in all four cases.**\
**Mirror images pass with one correction to the cubic index in section 9.**\
Both Rust copies use the correct general index.

I reviewed [`DERIVATION2.md` on `origin/main`](https://github.com/d-day/pisot-search/blob/12ab4e8d6b89c3b3d31eb53a6c1be9d01af5fad5/analysis/root_coordinate_cuts/DERIVATION2.md) at `12ab4e8d` on 2026-12-29 as `gpt-6.3-astra`.\
I wrote down both derivations before opening the two proof passages this time.\
This was not blind.

- **Prior knowledge.** The brief gave the claims, and the earlier reviews and independent checker cover related arguments.
- **Order.** I used sections 1–5 for the resultant and the start of section 9 for the linear bound.
- **Exposure.** While locating the linear form, I saw the Rust tests naming the expected pairs and the zero example.

## Theorem 4

The power of two comes from even columns in a determinant.\
Write $V=\widetilde W$, with degree $m=t+e+\delta$ and leading coefficient two.\
The polynomial $Q$ has degree $t$ and positive integer leading coefficient $L$.

The resultant is, up to sign, the determinant of the square matrix whose columns are the coefficients of these shifted polynomials in degrees zero through $m+t-1$.

$$
y^j Q\quad(0\le j<m),\qquad y^j V\quad(0\le j<t).
$$

Subtracting one column from another leaves the determinant unchanged. By section 5 each replacement below gives an even column. The last column counts how many factors of two this guarantees.

| Case $(e,\delta)$ | Replacement | Factors |
|---|---|---|
| `A0` $(1,0)$ | $y^j(V-Q)$ | $t$ |
| `A1` $(1,1)$ | $y^j(V-yQ)$ | $t$ |
| `B0` $(0,0)$ | $y^j(Q-yV)$ | $t-1$ |
| `B1` $(0,1)$ | $y^j(V-Q)$ | $t$ |

In `A0`, `A1` and `B1` replace all $t$ columns of $V$. Even the shift $j+1=t$ of $Q$ in `A1` exists since $m=t+2$. In `B0` replace the first $t-1$ columns of $Q$, since the last available shift of $V$ is $t-1$.

Call the count $t'$. Factoring two from each replaced column proves divisibility over the integers, even if the leading coefficients are even. By section 3 strict interlacing separates every root of $Q$ from every root of $V$, so the determinant is nonzero.

$$
|\operatorname{Res}(Q,V)|
=L^m\prod_i |V(y_i)|
=L^m 2^t\prod_{i,k}|y_i-v_k|.
$$

$$
n=\frac{|\operatorname{Res}(Q,V)|}{2^{t'}}
=2^{[\mathrm{B0}]}L^m\prod_{i,k}|y_i-v_k|
\in\mathbb Z_{>0}.
$$

### Check of the printed proof

I found no missing degree factor or unjustified step in the proof of Theorem 4.\
The polynomial called $R$ there is integral by section 5.

In `A0` and `B1` the degree of $Q$ is $m-1$. In `A1` the degree of $yQ$ is also $m-1$. Hence “$\deg R=m$” holds with leading coefficient one, and evaluation at the $t$ roots of $Q$ gives the claimed $2^t$.

In `B0` the term $-yV$ forces “$\deg R=t+1$” with leading coefficient $-1$. Evaluating $Q=2R$ at the $t$ roots of $V$ gives $2^{2t}$ including the leading coefficient of $V$. The resultant with $R$ already includes $2^{t+1}$, leaving $2^{t-1}$.

Reversing the resultant can change its sign by $(-1)^{tm}$, harmless inside absolute values. The separate comparison with the baseline integer after the proof is unnecessary for these certificates and was outside this review.

### Edge cases

Neither a small degree nor an integer root weakens the argument.

- **Empty product.** At $t=0$ the allowed cases are `A0`, `B1` and `A1`. The constant $Q=L$ gives $n=L^m$, including $L=1$.
- **Smallest `B0`.** The degree condition $d\ge3$ forces $t\ge1$ here. At $t=1$ no factor of two is required.
- **Sharp example.** The `B0` unit $P=z^4-z^3-1$ gives $Q=y-2$ and $V=2y-5$. Thus $V(2)=-1$ and $n=1$.
- **Repeated roots.** Section 2 excludes them. Even with repetitions the determinant argument works with multiplicities provided $Q$ and $V$ have no common root.
- **Shared roots.** Parity alone allows $Q=V=2(y-2)$ in `B0`. Their resultant vanishes, violating interlacing and explaining why section 3 matters.
- **Endpoints.** The extra poles at zero and four belong to $\widetilde Q$. They contribute no extra factors to the product for $Q$.

### Where the integer matters

The section 8 term `n` uses $\log n\ge0$ with **all** roots, including fixed ones.\
For known $Q$, section 11 uses the same number by substitution.

$$
n=2^{[\mathrm{B0}]}\prod_{k=1}^m |Q(v_k)|.
$$

[`witness.py`](../../analysis/root_coordinate_cuts/indep/witness.py) uses the same factor in `Tangent.logterm`.\
If the inequality failed, root and known-$Q$ leaves with positive `n` weight would need rechecking, as would exclusions relying on them.\
Agreement between checkers sharing this premise cannot validate it.

## Mirror images

The map $y\mapsto4-y$ keeps the open interval $(0,4)$ and reverses its order.\
For a monic polynomial $p$ of degree $d$, the following polynomial is monic with precisely the reflected roots.

$$
p^\#(y)=(-1)^d p(4-y),\qquad s_j=4-r_{d-1-j}\quad(0\le j<d).
$$

Here the lists $r$ and $s$ are increasing and start at index zero. The leading sign restores monicity. Direct expansion gives the cubic example.

$$
c_7(4-y)=(4-y)^3-5(4-y)^2+6(4-y)-1
=-y^3+7y^2-14y+7=-c_{14}(y).
$$

### Exact inventory

All stated partners match in the full table.\
The two unmatched reflections have no entry, so they cannot be eliminated against another table polynomial.

| Polynomial | Mirror | Degree |
|---|---|---|
| `c5` | `c10` | 2 |
| `c7` | `c14` | 3 |
| `c9` | `c18` | 3 |
| `c11` | `c22` | 5 |
| `c13` | `c26` | 6 |
| `c15` | `c30` | 4 |
| `c21` | `c42` | 6 |
| `c8` | itself | 2 |
| `c12` | itself | 2 |
| `c16` | itself | 4 |
| `c20` | itself | 4 |
| `c24` | itself | 4 |
| `c28` | itself | 6 |
| `c36` | itself | 6 |
| `c17` | absent | 8 |
| `c19` | absent | 9 |

Reflection twice returns the original polynomial, so each distinct pair works in both directions. The list concerns the full table, even when a certificate declares only a subset.

### Correction to section 9

The printed coefficient “$a_j-b_{2-j}$” assumes degree three.\
For any degree the correct elimination is

$$
\sum_j a_jr_j+\sum_j b_js_j
=4\sum_j b_j+\sum_j(a_j-b_{d-1-j})r_j.
$$

For `c15` and `c30` take only $b_0=-1$ nonzero. The exact form is $-s_0=r_3-4$. Even reading missing indices as zeros, the printed expression gives $r_2-4$, strictly too small.

The exact sign changes put $128r_2$ between 427 and 428 and $128r_3$ between 489 and 490. Even the upper endpoint for the wrong root falls below the true value. The general identity follows by substituting for $s_j$ and changing the summation index.

### Why the bounds work

Only fixed algebraic numbers in the linear bound are rewritten.\
There is no assumption that a reflected Pisot candidate is feasible, or that the last companion root lies below four.

If $l\le r\le u$ then $4-u\le4-r\le4-l$. Strict comparisons remain strict with the direction reversed, and equality stays equality. A difference of reflected points changes sign, so the proof uses the transformed coefficient, never an unchanged sign assumption.

For coefficients $a_j$, let $T$ be the exact sum of the roots, given by minus the second coefficient of the monic polynomial. Subtract the smallest coefficient $h$ from all coefficients. Each remaining multiplier is nonnegative, so upper endpoints $u_j$ give a valid bound even when $h<0$.

$$
\sum_j a_jr_j=hT+\sum_j(a_j-h)r_j
\le hT+\sum_j(a_j-h)u_j .
$$

Apply this separately before elimination, or after eliminating either member of a pair, keeping the constant term. A missing member has zero coefficients. For a self-mirror, the full reversed list is another exact representation, and all seven such degrees are even, allowing the shorter form

$$
\sum_{j<d/2}\left[4a_{d-1-j}+(a_j-a_{d-1-j})r_j\right].
$$

Use the upper endpoint for a positive difference and the lower endpoint for a negative one. A zero coefficient contributes zero. Taking the minimum within each disjoint group and summing preserves the upper bound, without any independence assumption on the roots.

The old bound is a candidate, so the new one is no larger for the same inputs. This preserves both strict and weak threshold tests with the same strictness flag. The argument concerns this bound alone.

### Exactly zero

For `c7` and `c14`, eliminating $s_0$ in $s_0+r_2-4$ cancels every term.\
Separate upper endpoints overshoot zero, while the rewritten expression has upper bound exactly zero.

At a feasible point section 9 gives $0\le G\le U$, where $U$ bounds the entire tangent expression. If some $\kappa_c>0$ multiplies a genuinely strict slack, then $G>0$ and $U=0$ excludes the point. Otherwise one needs $U<0$ for this test.

A zero algebraic term alone says nothing about the other terms. With all multipliers zero, for example, $G=U=0$ is compatible with feasibility.

### Scope and impact

I compared the mirror formulas with `Table::refl` and `LinForm::upper` in both copies.\
The coefficient identity proves the pairing.\
Overlap of reflected enclosures alone would not prove equality.

- **[`certcheck`](../../rust/certcheck/src/table.rs) and [`certcheck-fast`](../../rust/certcheck-fast/src/table.rs).** Both reverse by the actual degree and retain `upper_plain`. The printed index error does not occur there.
- **[`numbers_exact.py`](../../analysis/root_coordinate_cuts/indep/numbers_exact.py).** The independent checker also uses the reflection identity. Python's `~i` indexes from the end at $d-1-i$.
- **If elimination failed.** A minimum could select an underestimate. Recheck leaves relying on it, especially exact zeros, and any dependent exclusions. A leaf already justified by the old bound retains that justification.

## Reproduction

Run the [local algebra tests](../../analysis/root_coordinate_cuts/indep/test_theorem4_mirror.py) from the repository root.\
These finite checks support the proofs but do not establish the general theorem.

```text
python analysis/root_coordinate_cuts/indep/test_theorem4_mirror.py -v
```

### Small units

I enumerated all 39,050 monic polynomials of degrees 3 through 7 with constant term $\pm1$ and each intermediate coefficient in $[-2,2]\cap\mathbb Z$.\
I reused the exact disk count and coordinate conversion from [`test_circle.py`](../../analysis/root_coordinate_cuts/indep/test_circle.py).

I required $P(1)<0$ and $d-1$ roots in the open unit disk. The sign forces a real root above one, and any remaining monic integer factor would have nonzero constant term of magnitude below one. This checks units across traces.

| Case | Units | Odd $n$ |
|---|---|---|
| `A0` | 105 | 66 |
| `A1` | 71 | 40 |
| `B0` | 90 | 57 |
| `B1` | 327 | 188 |

Every case reached $L=1,2,3,4$.\
The observed $t$ ranges were 0–2 in `A0` and `B1`, 0–1 in `A1` and 1–2 in `B0`.\
Of 593 units, 186 had an integer root of $Q$.

For each unit I compared the integer determinant with the product from reducing $V$ modulo $Q$ and using the sum and product of the roots for $t\le2$. All quotients were positive integers. Odd examples in each case rule out any extra universal factor of two there.

### Constructed pairs

I also tested parity without assuming interlacing, to separate divisibility from positivity.

- **Degree.** All four cases through $t=3$, starting at one for `B0` and zero otherwise.
- **First polynomial.** Every root multiset from $\{1,2,3\}$ with $L=1,2,3,4$.
- **Companion.** Leading coefficient two and every lower coefficient in $\{-1,0,1\}$, retaining exactly the section 5 parity matches.

All 946 determinants matched direct evaluation and had the required divisibility.\
There were 824 coprime pairs and 122 with a shared root, exactly the zero determinants.\
Across both groups 688 had repeated roots of $Q$.

### Table checks

The two coefficient tables agree.\
For each polynomial I tested the reflected identity against every same-degree entry at the integers zero through $d$.\
Agreement at $d+1$ points proves equality because a nonzero difference has degree at most $d$.

On the grid of spacing $1/128$ from zero to four, each degree-$d$ polynomial had $d$ distinct sign-changing intervals. This proves all 103 roots are simple and interior. The intervals also matched in reverse order under reflection.

### Limits

I did not run Rust or replay certificates in this review.\
The impact on dependent exclusions is inferred from the formulas.

- **Outside scope.** Rust beyond the mirror code.
- **Outside scope.** `certify2.py`.
- **Outside scope.** Section 10 coverage, reviewed separately.
- **Outside scope.** Claims-build tooling.
