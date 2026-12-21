# Derivations and certificate contract

Foundations.md establishes the hypotheses. Throughout, t is auxiliary degree, e indicates A, d is the mode suffix, D=2t+e+d+2 and trace is −2. All ordinary cases are units. The pole polynomial here has magnitude of leading coefficient L. Sign convention for moments is the sum of (−ζ)ᵏ over poles.

## A. Whole rays and norm floors

Use kernel.md for the interpolation proof and Fourier weights. Its original restricted choice of sites is superseded here. Sites in order are Φ₂, Φ₃, Φ₄, Φ₅, Φ₇. Their sizes r are (1,2,2,4,6), absolute discriminants C are (1,3,4,125,16807), and pairwise absolute resultants B are one except B₂₄ = B₄₂ = 2. These follow by evaluation of the cyclotomic polynomials and their derivatives. A shorter flag vector means no use of later sites.

Strip the complete orbits indicated by f from H=T/z, taking f₂=d. Let R denote the residual polynomial of degree N and Δ its squared absolute Vandermonde. Write Xᵢ for the geometric mean of |R| on orbit i. At a stripped orbit, the product of derivative magnitudes is Cᵢ Xᵢ^rᵢ times the product of Bᵢⱼ over other stripped sites. AM–GM therefore reserves mass αᵢ/Xᵢ, where αᵢ is rᵢ times the rᵢ-th root of the numerator norm floor divided by that discriminant and those resultants, with the entire quotient inside the root. Use the gains in Foundations.md.

At residual poles, the product of derivative magnitudes is Lᴺ Δ times Π(Xᵢ/L)^(fᵢrᵢ). The nonzero integer resultant with P* gives a numerator product ≥ L^(−D). Taking the logarithm of the mass AM–GM condition gives
$$0\le\log\Delta+\sum f_i r_i\log(X_i/L)+(D+N)\log L+N\log((W-\sum_{f_i=1}\alpha_i/X_i)/N).$$

At an absent site, Xᵢ ≥ Φᵢ(1)^(e/rᵢ) by extracting (z−1)ᵉ and using integral resultants. At −1 when absent use 2^(1−f₄). At i when absent in B0 use 2 by endpoint parity. For an absent Φ₃, X₃=3^(e/2)|Q(1)|. At an absent Φ₄, X₄=2^(e/2)|Q(2)|. Indeed the other odd-prime factors have unit interaction there and the endpoint has already been stripped.

Choose nonnegative excesses lᵢ. Add lᵢ log(Xᵢ/L) on the energy side and compensate on the other side. For removed orbits maximize the remaining logarithms by weighted AM–GM with weights N and lᵢ on the reserved masses. Use the stated lower bounds on absent sites. Put
$$b_i=(f_i+l_i/r_i)/2,\quad J=N+\sum f_i l_i,\quad U=D+N+\sum l_i-J.$$
Let cᵢ(k) be the orbit moment, qₖ=Σbᵢcᵢ(k), mₖ the residual moment. Applying the charged bound from kernel.md gives
$$\sum w_k(m_k+q_k)^2\le C_0+(U+J)\log L+J\log(W/J).$$
For T₀=N+Σrᵢbᵢ and S=N+Σrᵢbᵢ², the constant C₀ is the kernel constant of section 5 with B=T₀²/M−S, minus Σbᵢ² log Cᵢ and 2b₂b₄ log 2, plus Σ lᵢ log(lᵢ/αᵢ) on stripped sites and minus Σ lᵢ log(floorᵢ) on absent sites. Zero excess contributes zero. A site left entirely unused takes zero charge and may still divide R.

For whole rays apply section 4 of kernel.md with its first-moment constant replaced by 2+Σ(bᵢ−fᵢ)cᵢ(1). A negative upper bound and U/L ≤ w₁h prove the entire ray. The checker uses a positive rational h and downward weights. A larger absent lower bound by a factor Y subtracts exactly lᵢ log Y. In particular the records marked any in floors.csv use only the endpoint and absent cube. If the cube is present Q(1)=0 automatically, so every surviving mode has |Q(1)|<Y without any additional orbit assumption. At shared A1/B0 take the larger Y. Apply such caps as soon as a projection supplies a certified interval for Q(1), and before considering each y in the joint walk.

Φ₈, Φ₉ and Φ₁₂ were tested as additional absent sites by taking one-sided charge derivatives at the computed 0000 duals. Sizes are 4,6,4. Their respective interactions with old charges in the derivative are (b₂+2b₄)log 2, 2b₃ log 3 and 2b₃ log 2+2b₄ log 3, divided by orbit size. The linear Fourier terms are in grad.cjs. All three derivatives were positive in the 24 trials. This local numerical diagnostic does not settle the utility of splitting on their presence, or certify an exclusion.

## B. Rank and integer walks

For j known lift coefficients after L, the tail begins at z^(j+1). In −zG′/G, terms quadratic in tail changes start at 2j+2. The first K=min(2j+1,t) moments have a triangular Jacobian on A_{j+1} through A_K with diagonal −k/L up to sign. Later unknowns have zero columns. The true rank deficit is r=t−K. A change of coordinates cannot repair it.

**Fix r independent linear values.** A difference in the kernel of these moments has ΔQ of degree <r. Evaluations at r distinct integers therefore determine this difference by interpolation. Equivalently, fix a remainder modulo any monic integer polynomial of degree r. A sum of squared moment rows augmented with those r evaluation rows has full rank. The evaluation targets must be fixed, or have proved bounds with their cost paid. Adding arbitrary positive squares to a necessary inequality is invalid.

At t=17,j=7 the deficit is two. Q(0),Q(1) already suffice once fixed. At t=12,j=4 it is three and at t=13,j=5 it is two. The signed Q(2) or Q(3) can supply another row. For consecutive integer sites starting at zero, subtract a particular integral completion and require the h-th forward difference at 0 to be divisible by h!. This is necessary and sufficient for an integral interpolant by the falling-factorial basis. The lattice index is Π h! for h=0 through r−1. Thus Q(2) ≡ Q(0) mod 2, then Q(3)−3Q(2)+3Q(1)−Q(0) ≡ 0 mod 6 and the fourth difference is 0 mod 24. Q(3) corresponds to the sixth roots, Q(4) to +1. A norm alone is nonlinear and does not supply those independent rows. For more than five rows use monic remainders, preserving the integral image rather than assuming independent residues. boxes.py supplies rank and consecutive-site tests.

**What was actually scored.** The measured walk instead uses successive integer lift coefficients to avoid the rank deficiency. It does not claim a speedup from the interpolation idea. In a partially known tail the next unscaled Newton sum has slope −k/L in Aₖ. Intersect the next coefficient's integer interval across weighted energy budgets. After choosing it, update the Newton recurrence exactly and continue. This makes even nonlinear later moments available. When the central coefficient is reached, the reflected tail is known. The walk can evaluate terminal lift coefficients and is not a pure quadratic projection.

For verification, use M=2t+2 and 4t and the 16 excess pairs in independent.py. Split on Φ₃. Up to the prefix use all rows, dropping every unknown square. For the walk take four tightest rows ordered by initial slack. At stage k, cₖ=Lᵏ times the unsigned lift moment. The scaled charged moment is
$$4(-1)^k c_k+L^k[4e(-1)^k+2(d+l)+(u-2f_3)c_3(k)].$$
Use the lower weight times its square divided by 16 L²ᵏ, floored. Each budget is rounded up. The interval intersection enforces the exact same integer test. At the last variable enforce endpoint sign and cube status. With x=|Q(0)| reserve (1 or 2)/(2ᵉx) when d=1, using 2 only for B1 with even x. Reoptimize the remaining weights and substitute the actual endpoint logarithm, avoiding double charging. Otherwise subtract l log(2ᵉx/2). For absent cube subtract u log |Q(1)|. Use exact moments up to 2t−1. Every cap hit retains. The projection-only variant stops after the known squares.

## C. Direct interval tests

With F=W, let K(x,y)=(1−x²)/((1+x)²−xy) for y=2+2 Re ζ. At b=1/β the mass sum equals 2(β−1/β)/L−1. At positive interior α it equals 1+2(1/α−α)/L. Both use the same positive weights. Every mass sum lies between W times the extremal kernels. Restrict y by any proved enclosure of the Q roots, adjoining 0 or 4 for fixed poles. The ratio K(α,y)/K(b,y) increases with y since α>b by the unit product. Its endpoint ratios give the joint check. Also Δ₂ ≤ 2(β²−β⁻²) by the product of all interior radii.

In particular **β−1/β > L/2** even without α. Thus at L≥4, β>1+√2, and β<1.52 would already be impossible. A lower bound on β or α moves 1/(βα) in the wrong direction for the Pacman argument. An upper bound B on β follows by solving 2(β−1/β)/L−1 ≤ W(β+1)/(β−1), using monotonicity. With α≤a, test p₀=1/(Ba). If p₀≥1 reject. Otherwise for L≥1/p₀−p₀ reject when W<(1+p₀)/(1−p₀)−2(1+p₀)²/(Lp₀). The proof is in Pacman.md, also included.

For a negative root −x one has 1−2(1/x−x)/L=Σr K(−x,y)>0. In B1 put v=(1+x)/(1−x) and h=v−1/v>0. Then
$$1\ge 8/(Lh)+r_{-1}h+W/v> 2\sqrt{8r_{-1}/L}.$$
Hence r₋₁<L/32 is necessary. Since r₋₁≥1/|Q(0)|, even the weak bound |Q(0)|≤32/L excludes every negative interior root. For the t=19 input the even endpoint gives r₋₁≥1. No negative root is forced in B1, so this fact alone does not empty its simplex. T19.md gives the successful independent route.

## D. Version 1 certificate stream

Each line of proofs.jsonl is a JSON object with v=1 and kind. Trace is fixed at −2. The claim is defined by the record's input, never by external labels. check.py dispatches all kinds without calling the search generator. The checker is for this bundle and enforces its manifest counts. It does not parse all previous native bundle formats.

- conditional carries a 3457 bit string and witness w. Inside w, n=2t+e, d is the suffix, k=2, f starts with d, M is the kernel order, L the first excluded integer, h the tangent and v the nonnegative excesses followed by the squared-polynomial coefficients. Only the excesses must be nonnegative. h and v use millionths. Shorter f permits either value of omitted bits. Floating discovery fields are ignored.
- whole names t and mode. Verify every matching prior conditional and take the maximum threshold over all 16 masks. For A1B0 cover both modes for each mask before maximizing. Upper bounds in patterns.csv are evaluated at the individual witness thresholds, not averaged.
- floor uses the same w with either Y for the absolute cube value or three extra base-two exponents on the default absent-site floors at 2,3,4. The latter require mask 0000. A zero minimum in floors.csv means no additional condition.
- projection, walk identify a task, unknown count, visit cap and zero-based physical JSONL line numbers inside pack.zip. The checker pins the pack digest, reconstructs A from E and verifies both cube states in each required mode. A zero cap denotes the projection-only test. ancestor lists the actual earlier A prefixes and verifies their coverage in the descendant dump.
- interval specifies mode, t, L, A1 and rational bounds as pairs of integers or fraction strings for beta and optionally alpha, negative (magnitude), poles (Q-root support) or Q0max (a scalar). It excludes only the indicated intersection. No supplied α box asserts existence of such a root.
- simplex supplies the original Q and the transcript regenerated by simplex.py. nonunit supplies D and a rational β ceiling. The coefficient windows are derived, not trusted.
- Treat missing, malformed, interrupted, unsupported or over-budget checks as retained. Require normal exit and the final full PASS before consuming the aggregate. The quick run skips production records. Traces of a successful run are convenient for audit and never substitute for the proof.
