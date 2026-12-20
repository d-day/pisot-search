# ASTRA • Branch on the endpoint before finishing Q

**Target** — trace −2, odd Case B only, four coefficients left. This is a search experiment against the mathematical bounds in d-day/pisot-search at bf6ca78, with no production change.

## The cut

Write $H(x)=x^tQ(2+x+x^{-1})=\sum A_jx^j$, $A_0=L$, $A_{2t-j}=A_j$. Fix through $A_n$ and put $u=t-n$. Choose an integral reference continuation by rounding each next coefficient to make its Newton sum near zero.

Any remaining change in Q is an integer polynomial of degree below u. For u = 4 use

$$\Delta Q=b_0+b_1y+b_2y(y-1)+b_3y(y-1)(y-2).$$

These monic polynomials have successive degrees, so the change of integer coordinates is bijective. In the circle coefficients the corresponding columns, starting with the cubic, are $(1,3,5,6),(0,1,3,4),(0,0,1,2),(0,0,0,1)$. Reverse triangular enumeration chooses $b_0$ first. Thus **one decision fixes $Q(0)$**.

Let $N=2t$, $d=N+3$, $F=2(A_1+L)/L^2-4/L-1$. For CK member $M=2N$ use the repo's half charge at −1 and its constant C before the log terms. Set $B=C+(N+d)\log L+N\log(F/N)$. The script folds $-N\log N$ into C.

Keep moments through $K=2n+1$. In $\log(H/H_{\rm ref})$ the squared perturbation starts at degree $2n+2$, so every retained moment is affine. With $h=L/H_{\rm ref}$ and negative indices zero, the derivative of moment k in coordinate $A_j$ is

$$-k(h_{k-j}+\mathbf1_{j<t}h_{k-N+j})/L.$$

Subtract known weighted squared charged moments from B. QR on the remaining weighted rows gives the real residual cost and a last row $(z+r b_0)^2$. Denote remaining slack after the real residual by S.

For each integer $b_0$ inside that row's interval, put $m=(-1)^t(Q_{\rm ref}(0)+b_0)$. Require $m>0$. Put $p=1$ for odd m and 2 otherwise, since the nonzero integer $P(-1)$ has the parity of $P(1)=-Q(4)\equiv Q(0)$ modulo two. The endpoint consumes at least $p/m$ of F.

**Discard the entire prefix** if no integer passes both $mF>p$ and

$$(z+r b_0)^2-N\log(1-p/(mF))\le S.$$

This follows by replacing F by $F-p/m$ in the CK budget and dropping nonnegative costs. For survivors, debit the penalty once and continue triangular enumeration. In a shared search eliminate only the affected variant.

## Experiment

Run **node cut.cjs** beside seeds.json. Node 22.24.0, no dependencies. The script asserts identical sorted completions per input in original coordinates. Both traversals use the same frozen CK window and parity penalty. The reference visits coefficients in prefix order and charges the endpoint when determined. Partial counts exclude the starting prefix and complete vectors.

| t | Real bound passed | Cut on first decision | Partial before → after | Matching completions | Median ms before → after |
|---|---:|---:|---:|---:|---:|
|11|1433|555|257518 → 10254|9269|26.11 → 4.36|
|12|1039|274|45909 → 5768|3881|7.06 → 4.11|
|14|832|311|35886 → 2984|793|5.90 → 5.01|
|17|832|170|55847 → 6582|2460|7.45 → 5.13|

Each row starts with 3,100 probes. Take the first 100 every 36th distinct through-degree-seven prefix from the saved stage-one B1 t=11, L≥4 rows, keeping the last Q per key in insertion order. For t above 11 multiply H by $1+x^{2(t-11)}$ as synthetic stress input. Vary $A_n$ by −15 through 15. These probes may repeat or fail other sieves. They do not estimate the frequency of live production nodes.

Times include basis change, QR and traversal, excluding common input and moment preparation. Each is the median of 11 batches averaged over five runs after three warmups. See cut-results.txt for u=3, which slowed down at t=14 and 17.

## Integration decision

Trial the first-decision test at u=4 on captured live B1 prefixes after the existing cuts. Compare incremental rejections and total CPU against the existing C bank and moving tail window. To share QR across siblings varying $A_n$, truncate to $2n-1$ so the quadratic term from that coefficient cannot enter. Recompute the shifted right side for each candidate.

This pilot uses doubles with a small slack and has no certified rounding bound. Before enabling exclusions use outward bounds on the projected residual and interval endpoints, retaining ambiguous branches. Agreement here checks traversal equivalence only. No production speedup or degree exclusion follows.
