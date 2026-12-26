# Claim 4 verification: L=1 cyclotomic scan (trace −2)

> **Archived 2026-12-26.**
> Historical record, not current truth.
> See `docs/INDEX.md` for the current map.

**Verdict: reproduced exactly**, conditional on the handoff's factorization,
residue budget F0, and AM–GM bound (those inputs were taken as given, not
re-derived here). No extra survivors from composite cyclotomics or Phi_1.

## Precise scan definition

- c0=+1: T=P*−P=z(z−1)A, deg A=d−3≤35 (d≤38), L=1.
  c0=−1: S=P*+P=−zA, deg A=d−2≤35 (d≤37), L=1.
- A reciprocal, monic integer, A(0)=1, all roots simple on |z|=1
  ⇒ (Kronecker) A=∏_{n∈D} Phi_n with **distinct** n. Repeated factors are
  excluded by simplicity (they would make A′, hence D′, vanish at the root).
- **n≥2**: Phi_1=z−1 is anti-reciprocal while every Phi_n, n≥2, is reciprocal,
  so Phi_1 cannot divide reciprocal A; in the c0=+1 case it would also double
  the root z=1 of T. (Variant scan with Phi_1 allowed: see below — no change.)
  A(1)=∏Phi_n(1)≥1≠0; A(−1)=0 iff 2∈D (root −1 then included as Phi_2 factor;
  otherwise no separate term is needed beyond the factor bounds).
- deg A=Σ_{n∈D} phi(n)≤35. phi(n)≤35 forces prime factors p≤31
  ((p−1)|phi(n)) and n≤35·∏_{p≤31}p/(p−1)≤228.9; the actual list is
  **63 values** n∈{2,…,36,38,39,40,42,44,45,46,48,50,51,52,54,56,58,60,62,64,
  66,68,70,72,78,80,84,90,96,102,120} — all composites (Phi_4, Phi_6, Phi_8, …)
  included, not just prime [p]=Phi_p factors.
- **126,464 subsets** D with deg A≤35 (incl. empty), enumerated by backtracking.
- a1=A′(0)=−Σ_{n∈D} mu(n) (reciprocity + sum of primitive n-th roots = mu(n)).
  F0=2a1−7 (c0=+1), F0=2a1−5 (c0=−1).
- LB per irreducible factor g=Phi_n, e=phi(n): e/(∏_{g(ζ)=0}|D′(ζ)|)^{1/e},
  D=T or S, plus r1≥1/|A(1)| for c0=+1 (no r1 for c0=−1).
  At A(ζ)=0: |T′(ζ)|=|ζ−1||A′(ζ)|, |S′(ζ)|=|A′(ζ)|, and
  ∏|A′(ζ)|=|disc Phi_n|·∏_{m∈D,m≠n}|Res(Phi_n,Phi_m)|,
  ∏|ζ−1|=|Phi_n(1)|.
  Exact ingredients: |disc Phi_n|=n^{phi(n)}/∏_{p|n}p^{phi(n)/(p−1)};
  Res(Phi_n,Phi_m)=p^{phi(min)} if max/min is a prime power p^k (k≥1), else 1;
  Phi_n(1)=p if n=p^k, else 1. **All verified against sympy** for the 63
  cyclotomics and all 1,953 pairs (also degree, monic, A(0)=1, reciprocity,
  root-sum=mu(n)). Scan in float log-domain; top candidates recomputed with
  exact big-integer ∏|D′| and 80-digit mpmath, and A2/A1 checked directly via
  sympy Res(Phi_p, D′). Margins (≥0.06) dwarf float error (~1e-12), and
  strict vs non-strict survivor inequality is immaterial (no slack near 0).

## Results

### c0=+1, L=1 — exactly 1 survivor, at d=38
A2=[2][3][5][7][11][13]=Phi_2·Phi_3·Phi_5·Phi_7·Phi_11·Phi_13,
deg A=1+2+4+6+10+12=35, a1=6, **F0=5, LB=4.6560106560…, slack=+0.3439893440**.
Per-factor terms are (p−1)/p: 1/2+2/3+4/5+6/7+10/11+12/13, plus r1≥1/A(1)=1/30030.
Zero survivors for deg A≤34 (d≤37); best slack there is −0.114677
(D={2,3,5,7,11,30}, F0=5, LB=5.114677). Runner-up at deg A=35:
D={2,3,5,7,11,42}, slack −0.102235.

### c0=−1, L=1 — exactly 1 survivor, at d=37
Same A2, deg A=35, a1=6, **F0=7, LB=6.8349743781…, slack=+0.1650256219**
(terms: 1 + 2/3^{1/2} + 4/5^{3/4} + 6/7^{5/6} + 10/11^{9/10} + 12/13^{11/12}).
Zero survivors for deg A≤34 (d≤36); best slack there is −0.060881
(D={2,3,5,7,13,30}, F0=7, LB=7.060881). Runner-up at deg A=35:
D={2,3,5,7,11,42}, slack −0.060823.

Both match the handoff's LB=4.656 / 6.835 and slack 0.165.

### Phi_1 variant
c0=+1: impossible (double root z=1, D′(1)=0). c0=−1: 105,037 subsets with
1∈D, deg A≤35, **zero survivors** (best slack −0.114677, D={1,2,3,5,7,11,30}).
So even if the handoff scan had omitted Phi_1 or composite n, no survivor is
missing; note the nearest misses do use composites (30, 42), so a prime-only
scan would have overstated the margins.

### Sanity: degree-16 trace−1
A1=[2][3][5][7], deg A=13, a1=4, A(1)=210. With the inferred trace−1 budget
F0=2a1−5=3 (c0=+1; pattern F0=2a1−(2k+3), not stated in handoff),
LB=1/2+2/3+4/5+6/7+1/210=2.828571, slack +0.171429, and it is the **unique**
survivor among 514 subsets with deg A≤13 (best non-survivor slack −1.0).
(The c0=−1 analogue F0=2a1−3, deg A≤14, has 2 survivors: A1 and
D={2,3,4,5,12} with slack +0.019264 — the AM–GM bound alone does not prune
that branch at trace −1.)

## Gaps / assumptions inherited, not checked here
1. The unit-circle factorization, simplicity, residue positivity, and budget
   identity Σr=F0 (including r1, excluding the z=0 root) are taken from the
   handoff. This scan verifies only: *given* those, L=1 forces the stated
   survivor lists.
2. AM–GM step needs Res(P,Phi_n)≠0 integer (P has no unit-circle root) and,
   for r1, P(1)≠0 integer. Standard for a Pisot P, but assumed.
3. "Survivor" = LB≤F0 only; it does not assert an integer point/Pisot
   polynomial exists (the d=37 c0=−1 survivor still needs Stage-1 certification).

## Files / runtime
- `scan.py` (single thread, nice'd; ~13–18 s wall incl. sympy verification,
  under load from the racers), `scan_output.txt`, `results.json`.
