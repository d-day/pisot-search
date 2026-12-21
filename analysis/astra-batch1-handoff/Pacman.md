# Radial constraint from two power sums

For a unit with dominant root beta and a chosen positive interior root alpha, p = 1/(beta alpha) is the product of the moduli of all remaining roots. Assume there is at least one remaining root.


Write P* = z^D P(1/z), σ = P(0) = ±1, and use the project's normalization P* − σP = −Lz + … . The reciprocal lift G begins L + A₁z + … at zero. The pole polynomial is proportional to (z−1)^e(z+1)^d G, where e is one for A and zero for B and d is the suffix digit. The degree is D = 2t+e+d+2. Put

$$W=\frac{2(A_1+(d-e-2)L)}{L^2}-1.$$

For Δⱼ = Σ(ρʲ−ρ⁻ʲ) over all roots, expand log(σP/P*) at zero. Its first two coefficients are Δ₁ and Δ₂/2. Direct division gives σP/P* = 1 + Lz + (A₁+(d−e−2)L)z² + … . Therefore

$$\Delta_1=L,\qquad \Delta_2=L^2W.$$

Select β > 1 and any positive interior α. Put s = 1/p − p and u = 1/p² − p². A root of radius r < 1 contributes real part (rʲ−r⁻ʲ) cos(jθ) to Δⱼ. Summing the absolute bounds over the remaining roots costs at most s for j = 1 and u for j = 2. This follows by superadditivity of sinh on nonnegative arguments applied to −j log r.

Let X and Y be the contributions of β and α alone to Δ₁ and Δ₂. Substitution of α = 1/(βp) gives

$$X=(1-p)(\beta+\alpha),\quad
Y=\frac{1+p}{1-p}X^2-2s.$$

For L ≥ s one has X ≥ L−s ≥ 0 and L²W ≥ Y−u. Since (1+p)s²/(1−p) = 2s+u, this simplifies to

$$\boxed{ W \ge \frac{1+p}{1-p}-\frac{2(1+p)^2}{pL}. }$$

The right side increases with p and L. For a proposed lower bound p₀, first check L ≥ 1/p₀ − p₀. If so, substitute p₀. This costs one rational comparison after A₁. In particular p₀ = 2/3 gives W ≥ 5 − 25/(3L).

