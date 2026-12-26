# The prime recurrence for negative-trace Pisot numbers

*Research handoff · 19 December 2026*

Our goal is to evaluate one explicit family against two questions. **Does it give the lowest possible degree at each negative trace? Can it also give a useful construction of almost integers?** The questions are independent. Finding a smaller example would settle one case against the minimum-degree conjecture while leaving the approximation mechanism intact.

## 1. The family conjecture

A Pisot number is a real algebraic integer $\beta>1$ whose other conjugates all have modulus strictly less than one. Its degree and trace are the degree of its monic minimal polynomial and the sum of its conjugates.

Let $p_j$ be the j-th prime, starting at 2. Define

$$
[n](z)=1+z+\cdots+z^{n-1},\qquad
A_k(z)=\prod_{j=1}^{2k+2}[p_j](z).
$$

Start with the degree-16 McKee–Smyth example. Its coefficients in descending order are

    1, 1, -1, -4, -6, -7, -7, -7, -6, -4, -2, -1, 0, 1, 2, 2, 1

At step $k\ge1$ take $a=p_{2k+3}$ and $b=p_{2k+4}$. Set

$$
P_{k+1}=[a][b]P_k-zA_k[a+b].
$$

The first step uses 11 and 13. It reproduces the degree-38 polynomial found by MUSE. Write $\beta_k$ for the positive outside root of $P_k$.

**Construction claim.** Each $P_k$ is the minimal polynomial of a Pisot unit of trace $-k$, with degree

$$
d_k=3+\sum_{j=1}^{2k+2}(p_j-1).
$$

A separate proof draft gives an induction for this claim. It awaits independent review. The degree and second coefficient follow directly by multiplication. The key identity for the root count is $P_k^*-P_k=z(z-1)A_k$, where $P_k^*(z)=z^{d_k}P_k(1/z)$. Turning on the correction term continuously moves the new roots of unity inward. The identity prevents subsequent unit-circle crossings.

**Minimum-degree conjecture.** Define $D(k)$ to be the least degree of any Pisot number of trace $-k$. We conjecture

$$
\boxed{D(k)=d_k\quad\text{for every integer }k\ge1.}
$$

**Scope note, 2026-12-26.** The boxed conjecture as stated is refuted for $k\ge29$ by a Herglotz construction of smaller degree.
See `docs/ASTRA_RESULTS.md`.
It remains open for $2\le k\le28$, with $k=1$ settled.
Degree-16 uniqueness below is proven within units only.
Non-units at degree 16 were not covered by that certificate.

The construction supplies the upper bound if the proof checks out. The central challenge is the reverse inequality. Uniqueness at the minimum is a separate question. Neither proximity to an integer nor the largest interior modulus enters the definition of $D(k)$.

| Trace | Predicted minimum degree | Approximate family root |
|---|---:|---:|
| −1 | 16 | 2.015560585586 |
| −2 | 38 | 3.001386942833 |
| −3 | 72 | 4.000245068217 |
| −4 | 122 | near 5 |
| −5 | 188 | near 6 |
| −6 | 270 | near 7 |
| −9 | 622 | 10.00000100010041 |

Taking the smallest available distinct primes minimizes the degree cost within this prescription. The missing argument is why an arbitrary competitor should pay that same cost. A useful theoretical target is a lower bound on the degree forced by trace and root location without assuming the competitor has our cyclotomic factors.

## 2. First decisive test — trace −2

The project’s computer-assisted work reports minimum degree 16 for negative trace and uniqueness at degree 16 for trace −1. The follow-up enumeration reports no trace −2 example through degree 17. Subject to those checks, **the remaining range is 18 through 37**. Degree 38 is our witness, with minimality still open.

1. Audit the earlier certificates and replay the small cases. Preserve the known examples as positive controls.
2. Search all eligible degrees, including odd degrees and nonunits. A single certified example below 38 refutes the conjecture at $k=2$. Verify irreducibility, trace and strict root locations.
3. For a lower bound, document coverage of every branch. Use the exact sign and slope test at $-1$ and the derivative interlacing test under their stated hypotheses. Benchmark the latter before relying on it for runtime estimates.
4. Use the bump, near-integer root, large interior radius, unit constant term, special values at $-1$ and reciprocal factors only to prioritize work. Preserve every branch that fails a resemblance test. A search restricted to the family cannot prove global minimality.

If the degree-38 bound holds, examine which exact inequalities become tight and whether they can be expressed in terms of $k$. A second successful case would be evidence for the conjecture. It would still leave the general lower bound open.

## 3. Almost integers directly from the dominant root

The familiar Pisot phenomenon fixes $\beta$ and takes large powers. The sum of the conjugates’ powers is an integer, and the interior contributions decay. Here we **keep the exponent at one and vary the trace**. The root itself approaches the moving integer $N=k+1$.

| Trace | Target integer | Approximate excess $\beta_k-N$ |
|---|---:|---:|
| −9 | 10 | $1.00010041084\times10^{-6}$ |
| −99 | 100 | $1.00000001000\times10^{-12}$ |
| −999 | 1,000 | $1.000000000001\times10^{-18}$ |

### Where the six powers come from

Put $x=1/\beta_k$ and define

$$
H(x)=1-2x-\frac{P_1^*(x)}{(1-x)A_1(x)},\qquad
E_k(x)=H(x)+\sum_{j=5}^{2k+2}\frac{x^{p_j+1}}{1-x^{p_j}}.
$$

The exact equation is

$$
\frac{P_k^*(x)}{(1-x)A_k(x)}=1-Nx-E_k(x),
\qquad \beta_k-N=\frac{E_k(x)}{x}
\quad\text{at the root}.
$$

To check it, reverse the recurrence and divide by $(1-x)A_{k+1}$. Each step subtracts $x$ times

$$
\frac{1-x^{a+b}}{(1-x^a)(1-x^b)}
=1+\frac{x^a}{1-x^a}+\frac{x^b}{1-x^b}.
$$

Direct division using the seed gives $H(x)=x^7+x^{11}-x^{12}+x^{13}+O(x^{14})$. The first added prime, 11, cancels the negative term. For $k\ge2$ this gives $E_k(x)=x^7+x^{11}+x^{13}+O(x^{14})$ uniformly near zero, since the tail is bounded by a geometric series over all larger integers.

For large $N$, the expression $1-Nx-E_k(x)$ is positive at $1/(2N)$ and negative at $1/N$. The root in between has $x\sim 1/N$. Under the construction claim it corresponds to the unique outside root. Thus $\beta_k-N=O(N^{-6})$. Substituting $x=1/(N+O(N^{-6}))$ gives

$$
\boxed{\beta_k=N+N^{-6}+N^{-10}+N^{-12}+O(N^{-13}).}
$$

This explains the initial blocks of zeros when $N$ is a power of ten. Increasing the target tenfold reduces the leading absolute error by a factor approaching one million. Later digits combine higher-order terms and decimal carries. The same expansion applies between powers of ten.

### Research goals for the approximation

- Obtain explicit, certified two-sided bounds for the error and a cutoff for each desired precision. Evaluate the reciprocal equation directly to avoid expanding very large polynomials.
- Determine which cancellations come from the degree-16 seed and which persist because the added primes enter at increasingly high powers.
- Compare accuracy against the size of the target integer, polynomial degree and computational cost. Any comparison with the near-integer $e^{\pi\sqrt{163}}$ should specify the metric. A numerical resemblance alone supplies no arithmetic connection or novelty claim.

## 4. What to report back

Keep separate conclusions for the construction proof, the minimum-degree search and the approximation estimates. Report exact certificates or counterexamples, the highest degree completely covered, unsearched ranges, and which observations remain heuristic. Check prior literature before claiming a new construction or theorem.

### Companion documents

- [Pisot-prime-family-proof.md](https://chatgpt.com/library?file_id=libfile_ddc15750ffc88191ab340a1a5cb2cde6&account_id=1e1f83aa-3b21-460f-8870-948f8c3cea5c)
- [trace-minus-2-notes.md](https://chatgpt.com/library?file_id=libfile_c980c97135a0819183b6c9529d5ca8a4&account_id=1e1f83aa-3b21-460f-8870-948f8c3cea5c)
- [trace-minus-2-sieve-strategy.md](https://chatgpt.com/library?file_id=libfile_9e6df6d3daf0819194e996746f0eec18&account_id=1e1f83aa-3b21-460f-8870-948f8c3cea5c)
- [trace-minus-2-derivative-sieve.md](https://chatgpt.com/library?file_id=libfile_7d360bd8af18819185ed70c7e6b40a9f&account_id=1e1f83aa-3b21-460f-8870-948f8c3cea5c)
- [trace-minus-2-family-hints.md](https://chatgpt.com/library?file_id=libfile_d7587992ebc88191814c9f461694b6fe&account_id=1e1f83aa-3b21-460f-8870-948f8c3cea5c)

The companion links require access to the original Library. The definitions and research questions above are self-contained.

