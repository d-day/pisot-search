# Review of the degree-9 conditions for item C.1

I found no gap in the five degree-9 conditions, but the conclusion sentence in `docs/FABLE_REVIEW.md` is worded wrongly.  
The quoted run counts are for one root sum only.  
The lists were checked as sound for the cases I could rerun, not as complete for every sum.

Reviewed by `Fable` (the `math-fable` agent) on 2026-12-26 for item `C.1`.  
This reviewer is in the same model family as the author, so it is not the non-Claude review the item asks for.

## 1. Independence

I wrote my own derivation of the conditions before opening the claims in `C.1`.  
At that point I had read only the paper PDF.

I then compared the two, read `README.md` and the code, and ran my own checks.  
My checks used my own exact Sturm and Schur–Cohn tests, not a copy of `pairsN.py`.

## 2. My derivation

Let $P$ be the minimal polynomial of a Pisot number of degree $d$ with $3\le d\le 17$ and trace $-k$, $k\ge1$. Put $F=x^{19-d}P$ and $F^*=x^{19}F(1/x)=x^dP(1/x)$, so $\deg F^*=d$ exactly.

Both $A=F-F^*$ and $B=F+F^*$ start $x^{19}+kx^{18}$ exactly when $d\le17$. At $d=18$ the root sums would depend on $P(0)$. At $d=19$ the leading coefficient of $A$ is $1-P(0)$, which can vanish.

Since $19$ is odd, $A(1)=0$ and $B(-1)=0$. Hence $A=(x-1)x^9a(t)$ and $B=(x+1)x^9b(t)$ with $t=2+x+1/x$ and $a,b$ monic integer polynomials of degree $9$.

Comparing the coefficients of $x^{17}$ gives the root sums $S_a=17-k$ and $S_b=19-k$. Since $A-B=-2F^*$ and $x-1\equiv x+1$ modulo two, $a\equiv b$ modulo two. A common root of $a$ and $b$ would make $P$ and $P^*$ share a root, which the root counts forbid, so $\gcd(a,b)=1$.

The signs are $b(4)=F(1)=P(1)<0$ and $a(0)=F(-1)<0$. The second differs from the degree-8 case, where $a(0)>0$.

A winding-number count on the unit circle puts the sixteen nonextreme levels at the roots of $a$ and $b$ in alternation, so $0<a_1<b_1<\dots<a_8<b_8<4$.

A multiplicity of $3$ would need degree $10$, so the eight selected roots of each are simple. The ninth root of $b$ exceeds $4$, and the ninth root of $a$ exceeds $b_8$.

Since $a(0)$ is a nonzero integer, the AM–GM inequality gives $S_a\ge 9$, so $1\le k\le 8$. The sharper form (equality needs equal roots) gives $S_a\ge10$ and $k\le7$, which is not needed.

## 3. Comparison with the claims

My derivation agrees with all five conditions in `C.1`, claim by claim.

- **Root sums:** agree (`S_a = 17 − k`, `S_b = 19 − k`).
- **Parity, gcd:** agree (`a ≡ b` mod 2, coprime).
- **Signs:** agree (`b(4) = P(1) < 0`, `a(0) = F(−1) < 0`).
- **Root order:** agree (`a₉ > b₈`).
- **Range:** agree (`9 ≤ S_a ≤ 16`).

Minor omissions that do not change the result:

- **Degree bound:** `d ≥ 3` is used but not stated.
- **Ninth root:** `a₉ ≠ bᵢ` is implicit in the gcd condition.
- **Range:** AM–GM already gives `S_a ≥ 10`, so `k ≤ 7`.

## 4. Data checks

I checked the committed data in `analysis/degree16-extension/` as follows.

- **List hashes and sizes:** all four lists match their recorded hashes and have sizes 36, 850, 12,147 and 124,365.
- **Membership:** 0 entries fail my own exact Sturm membership test.
- **Factor-swap closure:** 152,077 implied memberships, 0 missing.
- **Witnesses:** the `P₁` pair matches the document, and the `P17` pair is in the lists. An exact Schur–Cohn test gives each exactly one root outside the unit circle.
- **Pair counts:** the pairs split as 6,167 at `S_a = 15` and 826,030 at `S_a = 16`, which add to 832,197.
- **`S_a = 15`, all 6,167 pairs:** 6,159 have a common factor and 8 have a bad root order (with 11, 9 and 7 roots outside in 3, 2 and 3 cases). This matches the summary exactly.
- **`S_a = 16`, 40,000 random pairs (seed 20261226):** 37,654 have a common factor, and the other 2,346 are coprime with a bad order and at least 3 roots outside.
- **Survivors:** both pass the order test and have exactly one root outside.

An independent enumeration with a wide float margin (`1e-3`) of the `a` lists for `S_a = 9..15` found 0 members for `S_a ≤ 14`.  
At `S_a = 15` it found 36 members, the same set as the committed list.

## 5. Wording gaps

These two statements in `C.1` are wrong or misleading as written.

- **Consequence:** "`P₁` is the only Pisot number of negative trace with degree ≤ 17" is false. The run's second survivor `P17` is a real degree-17 trace −1 Pisot unit. The correct conclusion is exactly `P₁` (degree 16) and `P17` (degree 17), both trace −1, with none of degree ≤ 15 and none of trace ≤ −2.
- **Run done:** the counts 779,073 and 46,955 are for `S_a = 16` only. The totals over `S_a = 15` and `16` are 785,232 with a common factor and 46,963 with a bad order.

## 6. Not checked

The following parts of the item remain unverified by me.

- **Lists for `S_a ≥ 16`:** I did not re-enumerate them. Scaling suggests about 8 minutes of one core for `S = 16` and much more for `17` and `18`.
- **`B` lists:** I did not re-enumerate them.
- **Float margins:** `enumN.c` takes `if (L >= U) return;` before the `1e-6` widening. Completeness depends on `long double` margins that are measured, not proved, and there is no exact Method I at degree 9.
- **Full pair rerun:** I did not run the full 826,030-pair test with my own code, because the brief forbade it.

## 7. Mismatches in the sources

The following mismatches between the sources do not change the mathematics.

- **Citation:** `C.1` cites "Lemma 1 and Proposition 1", but the paper has Lemma 2 and Proposition 3.
- **Test names:** `README.md` calls the root order "Test 2" and the circle count "Test 3". In the paper, Test 2 is Schur–Cohn and Test 3 is certified roots.
- **Root sorting:** `pairsN.py` orders the roots by `float(r.mid())` after the certified root computation. I did not test whether this can change a result.
