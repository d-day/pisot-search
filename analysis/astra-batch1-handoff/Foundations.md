# Unit poles, endpoints and the separate nonunit problem

## Disk map

Let P be the monic irreducible integer polynomial of a Pisot number β with trace −k, k ≥ 1. Write D for its degree, cᵢ for its coefficient of zⁱ, P* = zᴰP(1/z), m = |c₀|, σ = sign(c₀), b = 1/β. Necessarily D ≥ 3, since β plus at most one interior conjugate is positive. Also m < β by the product formula. There is no common root of P and P*. Otherwise irreducibility makes them proportional and inversion would preserve the roots, impossible with D−1 > 1 inside and one outside.

The function f = σ(P/P*) (b−z)/(1−bz) is analytic on the closed disk after cancellation at b. It has modulus one on the circle and is a product of D−1 disk factors up to a constant. In particular |f| ≤ 1. Put q = σc₁ − km. Then

$$f(0)=mb,\qquad f'(0)=bq-m(1-b^2).$$

Apply Schwarz's lemma to (f−mb)/(1−mbf). This gives

$$(m-1)(\beta+m/\beta)\le q\le(m+1)(\beta-m/\beta).$$

For m=1 the lower bound is strict since equality would make f a disk automorphism. In the unit case L = q is a positive integer.

## Winding and simple poles for units

Set T = P* − σP. Its constant and leading coefficients vanish and its coefficient at z is −L. Since zᴰT(1/z) = −σT(z), the degree is exactly D−1. The circle map P*/P has winding 1−(D−1) = 2−D by the argument principle. A continuous argument on one turn must pass through at least D−2 distinct preimages of σ. Start the turn off those preimages and count the distinct intermediate levels differing by 2π. Each is a zero of T, and the zero at 0 already consumes one degree. Consequently all D−2 crossings are simple and all have negative argument derivative. A positive crossing would force more crossings to attain the net winding.

Take e=1 for σ=+1 (A), e=0 for σ=−1 (B). At +1 there is a crossing exactly for e=1. At −1 there is a crossing exactly if (−1)ᴰ=σ. Write d=1 then, else 0. The remaining roots form t conjugate pairs with D=2t+e+d+2. Each pair gives y=2+2 Re ζ in (0,4). Up to sign,

$$T/z=(z-1)^e(z+1)^d G(z),\qquad G(z)=z^t Q(2+z+1/z).$$

Choose leading coefficient L for G. It is integral because the linear factors are monic. Its reciprocal symmetry gives an integral polynomial Q by subtracting the leading multiple of each successive power of z+1/z, then translating by two. Q has distinct interior roots. G starts L+A₁z+⋯. In particular −Σζ over all crossings equals A₁/L + d−e.

Write g = P*/T. For R=P*/P at a crossing, ζR′(ζ)/R(ζ) is the argument derivative. Since g=R/(R−σ), its residue is ζ divided by this negative real number. Define

$$r_\zeta=-P^*(\zeta)/(\zeta T'(\zeta))>0,\quad W=\sum r_\zeta,\quad T_j=\sum r_\zeta\zeta^j.$$

Thus rζ = |P*(ζ)| / |(T/z)′(ζ)|. Conjugate masses agree. Inversion gives g(z)+g(1/z)=1. Comparing residues and the terms at 0 and ∞ gives

$$g(z)=(z-z^{-1})/L+1/2+\tfrac12\sum_\zeta r_\zeta(\zeta+z)/(\zeta-z).$$

The difference has no poles and is constant, then inversion forces zero. At zero the constant term by division is (A₁+(d−e−k)L)/L². Hence W = 2(A₁+(d−e−k)L)/L²−1 and −Σζ = k+L(1+W)/2. For real x inside the disk the sum in 2g−1 uses the Poisson kernel (1−x²)/(1−2x Re ζ+x²). The coefficient at xʲ of g for j≥1 is Tⱼ plus 1/L when j=1.

## Endpoints and orbit gains

G(1)=Q(4), G(−1)=(−1)ᵗQ(0)>0. If d=0, the absolute value of T(−1) is 2|P(−1)|=2ᵉ|Q(0)|, so B0 has even Q(0). If d=1 the mass at −1 is |P(−1)|/(2ᵉ|Q(0)|). In B1, |P(1)|=Q(4) since T(1)=2P(1) up to the sign set by σ=−1. Reduction modulo two gives P(−1) ≡ P(1) ≡ Q(4) ≡ Q(0) ≡ Q(2). Thus an even endpoint reserves twice the minimum mass. In A the +1 mass is |P(1)|/(2ᵈQ(4)). These facts require no hypothesis about α.

For B and a present prime orbit p=3,5,7, divisibility of T by Φₚ implies p divides 2P(1), hence P(1). The reduction of P*(ζₚ) modulo 1−ζₚ is zero because the quotient is the field of p elements. The nonzero absolute norm is ≥p. At a present fourth-root orbit with D odd, P*(i)=σP(i)=iᴰ conjugate(P(i)). Its real and imaginary parts have equal magnitude, so its Gaussian norm is ≥2. When Φ₄ is present in B1 the endpoint numerator is even. Each gain is used once.

## Nonunits

The repository [README](https://github.com/d-day/pisot-search) describes global trace −2 minimality as open. Its [nonunit pilot](https://github.com/d-day/pisot-search/blob/main/muse-resume/pipeline/branch_b.py) flags conditional bounds. Separate nonunit work is needed. Do not interpret a unit-mode certificate as covering the pilot's similarly named branch B.

For completeness write ρᵢ for interior roots, uⱼ=Σρᵢʲ, C=Π|(b−ρᵢ)/(1−bρᵢ)|<1. The nonzero integer reciprocal resultant satisfies

$$1\le|\mathrm{Res}(P,P^*)|=\beta^{2D}C^2\exp\left(-\sum_{j\ge1}(u_j+b^j)^2/j\right).$$

To see this, multiply |1−xy| over ordered pairs of roots. The exterior diagonal gives β²−1, the two mixed groups give β²⁽ᴰ⁻¹⁾ C² Π|1−bρᵢ|², and the remaining product gives exp(−Σuⱼ²/j). Expand the logarithms of the mixed factors and of 1−b² by absolutely convergent series. Keeping j=1 gives D > (2+β−1/β)²/(2 log β) for trace −2. This quotient increases for β≥3 since 2(β+1/β) log β > 2+β−1/β there. The nonunit certificates test rational thresholds using an upper enclosure of log. At D≤37 they imply β<11.54 and m≤11.

For m≥2, q≥(m−1)(β+m/β)>m²−1 by β>m, so σc₁≥m(m+2). The upper bound in the disk argument gives the other end in nonunits.csv. Apply the listed signed interval for both signs, with m strictly below the degree's β ceiling. Keep empty rows empty. These are outer windows only. In particular do not omit c₀=−10 or −11 just because they are absent from a conditional pilot.

A finite independent fallback is coefficient enumeration. For each surviving degree, sign, m and c₁, bound |c_{D−j}| by binom(D−1,j) + B binom(D−1,j−1) with B the certified β ceiling, by elementary symmetric sums. Fix the trace, reject reducibles over the rationals, and count roots exactly by a Schur test with boundary handling or rational isolating disks. A direct exact disk implementation can enumerate rational centers and radii until disjoint Rouché disks certify all roots, after testing gcd(P,P*) and squarefreeness. Require a single exterior root real and positive, certified by a disk centered on the positive real axis. This exhaustive fallback is finite and potentially very expensive. It has not been run.

As a smaller representation, either P* ± P for m>1 has degree D and at least D−2 distinct circle roots by the same winding count. It can have at most one off-circle reciprocal pair, necessarily real by conjugation. A search using this observation must retain exceptional pairs and possible multiple circle roots. The ordinary unit simple-pole argument used up the other two degrees at zero and infinity, a step unavailable here.
