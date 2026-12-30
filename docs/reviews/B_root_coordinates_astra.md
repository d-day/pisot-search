# Independent check of the root-coordinate certificates

**Finding in [§5(ii)](../../analysis/root_coordinate_cuts/DERIVATION2.md#5-theorem-3-the-parity-link)** — the companion polynomial can be odd at an endpoint pole.\
The [proposed correction](#review-of-the-proposed-parity-correction) fixes that bound.\
The three root-mode implementations inspected use the weaker, valid bound.

*Reviewer* `gpt-6.3-astra`, high effort, 2026-12-28 to 2026-12-29.\
I did not write the original derivation or checkers.

**[Full replay complete](#full-corpus-result).**\
The independent checker agreed on all 1,296 claims at `t = 14` and `t = 15`.\
No window is claimed closed and no proof-path change is approved.

## Counterexample

Theorem 3 gives the right congruences.\
The subsequent consequence (ii) claims evenness at integer roots of the augmented polynomial, except at 2 in `B0`.

$$P(z)=z^3-2z^2-z+1.$$

The signs at −1, 0, 1, 2, 3 are −, +, −, −, +. Hence there is one root in each of (−1,0), (0,1), (2,3). Neither possible rational root is a zero, so this monic cubic is irreducible and defines a Pisot unit of trace −2.

Subtracting P from its reciprocal gives z(z−1). Thus `A0` has t=0, L=1, Q=1, with the extra pole at 4. Evaluating S at 1 gives twice P(1), so W̃(4)=−1.

Direct expansion also gives

$$S=(z+1)(2z^2-5z+2),\qquad \widetilde W(y)=2y-9.$$

The statement allows degree three.\
The cubic cannot occur in either target row.\
In general the extra endpoint is a root of Q̃ without being a root of Q.

## Which checks depend on this

The relevant terms are `W4` in `A0` and `W0` in `B1`.\
At either endpoint use 1 for odd Q and 2 for even Q, as in §8.\
Interlacing gives nonvanishing, while Theorem 3 gives parity.

I inspected these paths after writing my checker.\
The files match the corresponding sources at the report’s commit `4b0e114c`.

- [Python](../../analysis/root_coordinate_cuts/certify2.py) sets `wmin` at lines 383–386 and uses it at line 691.
- [Rust](../../rust/certcheck/src/rootmode.rs) computes `q_odd` from the class and removed factors, then sets the endpoint bounds at lines 325–342 and uses them at line 946.
- [Fast Rust](../../rust/certcheck-fast/src/rootmode.rs) has the same guards. Its [fast path](../../rust/certcheck-fast/src/fast.rs) uses `rl.w` at line 747.

I found no use of the false stronger endpoint bound there.\
An erroneous class assignment could still affect a certificate.\
The independent walk covered the published ranges across all four classes.

## Review of the proposed parity correction

I checked [the diff in `#788`](https://github.com/d-day/pisot-search/commit/d50c9b0060c10401f6358b75955d86457884d630) at `d50c9b00`.\
The change fixes (ii) and gives the right endpoint bounds.\
The adjacent wording of (i) still needs a correction if “the first three cells” includes `A1` at even integers.

### 1. Pass — integer roots of Q

The new (ii) restricts the assertion to actual roots of Q. Theorem 2 gives strict interlacing at every root of Q̃, so the integer value of W̃ there cannot vanish. Theorem 3 gives the following identities modulo two.

$$
\begin{array}{ll}
\mathrm{A0},\mathrm{B1}:&\widetilde W\equiv Q,\\
\mathrm{A1}:&\widetilde W\equiv yQ,\\
\mathrm{B0}:&Q\equiv y\widetilde W.
\end{array}
$$

At a root of Q the first two lines force W̃ even. In the last line one can cancel the integer site modulo two exactly when it is odd. Thus the absolute value is at least two in every listed case except the even root in `B0`.

### 2. Pass — endpoint bounds

Section 2 puts all roots of Q strictly inside the interval from 0 to 4. Thus Q is always nonzero at either endpoint. At an added endpoint root of Q̃, Theorem 2 again makes W̃ nonzero.

| Case | Endpoint | Minimum |
|---|---|---|
| `A1` | 0 and 4 | 2 |
| `A0` | 4 | 1 odd, 2 even |
| `B1` | 0 | 1 odd, 2 even |

The last column gives the minimum magnitude of W̃, using the parity of Q at that endpoint. In `A1` the factor y makes W̃ even at both endpoints. In `A0` and `B1` the parity agrees with Q.

The cubic in [the original counterexample](#counterexample) has Q equal to one and W̃ equal to −1 at 4. This meets the revised `A0` bound. For `B1` an equally sharp example is

$$
P=z^3-z-1,\qquad Q=1,\qquad\widetilde W=2y-1.
$$

The cubic has discriminant −23 and changes sign between 1 and 2. Its conjugate pair has squared modulus equal to the reciprocal of the real root. It has no rational root, so it is a Pisot unit and the value at 0 is −1.

Say that the lower bound of two **can fail** for odd Q. Oddness forces an odd value, which can also have magnitude greater than one. For example,

$$
P=z^3-3z^2-2z+1,\qquad Q=1,\qquad\widetilde W(4)=-3.
$$

The signs at −1, 0, 1 and 4 alternate, giving two roots inside the unit circle and one above one. Neither possible rational root is a zero.

### 3. Pass — no further exception in `B0`

The only possible integer roots of Q are 1, 2 and 3. In particular neither 0 nor 4 is a root, and `B0` adds neither endpoint. The congruence at an even site forces Q even but does not imply that Q vanishes.

The exception at 2 is necessary. Direct substitution in (1) and (2) gives

$$
P=z^4-z^3-1,\qquad Q=y-2,\qquad \widetilde W=2y-5.
$$

Here W̃ equals −1 at 2. The derivative has sign given by the factor below, apart from the double zero at zero.

$$
P'(z)=z^2(4z-3).
$$

There are exactly two real roots, one between −1 and −4/5 and one between 5/4 and 2. Their product has magnitude greater than one, so the remaining conjugate pair lies inside the unit circle.

Any monic integer factor missing the large root would have nonzero constant term of magnitude below one, proving irreducibility.

Use “`B0` has no **endpoint** pole.” The displayed example has an interior pole at 2.

### 4. Pass for the new bounds — mismatch with the broad reading of (i)

The [Python rules at the reviewed commit](https://github.com/d-day/pisot-search/blob/d50c9b0060c10401f6358b75955d86457884d630/analysis/root_coordinate_cuts/certify2.py#L348-L403) implement (ii) and the endpoint table in all four cases.\
They also handle nonroot sites correctly under the following precise version of (i).

> At odd integer sites in all four cases, and at even integer sites in `A0` and `B1`, odd Q implies odd W̃ and hence absolute value at least one.

The code reconstructs the parity of Q from U and every removed factor. A mask site is a root of Q and gets the bound in (ii). At other sites the code uses the endpoint rules first, then the oddness rule above.

In `B0` it rejects odd Q at 0, which would also mean odd Q at every even site. Residue restrictions can reject further classes or strengthen bounds on U. They do not change this calculation of the parity of Q.

Read across the table row by row, “the first three cells” gives three true implications but omits the odd sites in `B0`. Read as the three cases `A0`, `B1` and `A1`, it fails for `A1` at even sites. Here is a counterexample to both oddness and nonvanishing.

$$
P=z^4-3z^3+2z^2-2z+1,\qquad
D=z(z-1)(z+1),\qquad Q=1.
$$

$$
\widetilde W=2y^2-13y+18,\qquad
\widetilde W(0)=18,\quad\widetilde W(2)=0,\quad\widetilde W(4)=-2.
$$

There are no negative roots. On the unit interval P is strictly decreasing because

$$
P'(x)\le -5x^2+4x-2<0.
$$

The signs at 1/2 and 1 are positive and negative, respectively. There is exactly one root above one by the single sign change in

$$
P(1+x)=x^4+x^3-x^2-3x-1.
$$

It lies between 2 and 3. The two real roots therefore have product greater than one, so the conjugate pair lies inside the unit circle. The same constant-term argument as for `B0` proves irreducibility.

This example tests the general statement of §5. It has `t = 0` and `k = −3`, outside the two search rows. The checker sets both endpoint bounds to two and omits `W2`, so the wording problem does not supply a false bound to the checker.

I checked `rules()` locally against the case identities at all five sites for 3,200 inputs.\
These covered four cases, eight masks, four classes and 25 selections of removed factors.\
The selections were none, each of the 23 single factors and the pair `c8` and `c12`.

The code rejected 176 impossible `B0` inputs and matched every expected site bound on the remaining 3,024.\
The case argument covers arbitrary products.\
The 3,200 comparisons concern the site bounds alone and exclude residue states.

One related clarification in §8 would help. Replace “then W̃(j) may be zero” with “no bound is used here.” For example, interlacing forces every companion root above zero in `B0`, even though `rules()` omits `W0`.

## Independent construction

I committed the [derivation](../../analysis/root_coordinate_cuts/indep/progress.md) before reading the proof blocks.\
The root order, two sums, parity link and power of two in the resultant agree with my derivation.

The [implementation](../../analysis/root_coordinate_cuts/indep/) uses standard Python.\
It reads the record format, including the order of the strict inequalities indexed by `kap`.\
It does not import the generator or the original checkers.

- `numbers_exact.py` constructs real cyclotomic polynomials and isolates every root by rational sign changes. It encloses correctly rounded `Decimal.ln` values with adjacent representable numbers.
- `patterns.py` constructs the interlaced order. When Q loses a factor, the possible quotient classes are all preimages of the parent class modulo two.
- `witness.py` uses exact rational derivatives and maximizes the tangent over enclosing intervals. It checks signs for the distances with positive weight.
- `coverage_check.py` unions verified ranges and intersects the children of each split. Empty pairs are checked again with every certificate and split disabled.

In §8 the `X` product must use the free roots of U.\
Using every Q root at a masked site would give zero.\
In §9 the reversed index in the mirror identity generalizes to degree minus one minus the index.

## Run record

Local checks preceded the cluster pilot.\
The first sample witness in `root_t14_A0_L8_m0_c00_57_59.jsonl` gave a negative upper bound.

- Eight unit tests passed, including the four factors with even evaluations.
- A second single check accepted line 134 of `root_t14_A0_L8_m0_c11_60_66.jsonl` with `c5` in state `w`.
- A negative weight and a coincident root were rejected by the new checker.
- The 32 sample claim ranges matched the [text report](../../analysis/root_coordinate_cuts/certs/claims-t14-8/claims_report.txt).
- The first named empty pair follows from the sum alone. With `t = 15`, `A0`, `L = 2`, `mask = 2`, `A₁ = 57`, the total 1.5 cannot include the fixed root 2.

## Sample pilot

The parent reported that `astra-indep-1` ran `d27f0332` on `aws-east2` in 26 seconds.\
The program exited with status 3.\
It read 148 files and checked 10,272 certificates and 32 claims.

- Both programs accepted the control.
- Both rejected `negative`, `positive`, `coordinate`, `class` and `drop`.
- My checker rejected six original records and left the claim at `claims_t14_L8.jsonl:17` open for first coefficients 49 through 51 in classes `00` and `01`.
- The other 31 claims were covered.

## Why six bounds were too high

My first checker allowed the last companion root to use the entire sum of 22.\
That is a valid upper bound, but it ignores the contributions required from the other 13 roots.\
The reported Rust acceptance is mathematically justified for all six witnesses.

The affected records are in two files.

- `00` refers to `root_t14_B0_L8_m0_c00_49_51.jsonl`.
- `01` refers to `root_t14_B0_L8_m0_c01_49_51.jsonl`.

Every record uses only the logarithm `n`, with weight 1 and no strict slack. The only declared polynomial is `c7` in state `n`. No mirrored partner, fixed root or integer site weight occurs, so neither mirror cancellation nor the `B0` rule for `W2` explains these differences.

Write the two equality weights after division by `lden` as u and w. The 196 distances each contribute one to the gradient dotted with the point, by homogeneity. For the largest first coefficient A in the record the constant term of the tangent is

$$
C=\log\left(2\cdot 8^{14}\prod_{i,j}|y_i^*-v_j^*|\right)-196-u(28-A/8)-22w .
$$

All six have positive u, so smaller first coefficients only lower the bound. The maximum uses 51 at `00:32` and `01:25`, and 50 elsewhere. The last coordinate has positive coefficient

$$
g=w+\sum_{i=1}^{14}\frac{1}{v_{14}^*-y_i^*}.
$$

Let the lower cut for each free root be the left endpoint of its interval. Since each companion root exceeds the corresponding free root, the first 13 companion roots must consume at least the sum of the first 13 lower cuts. Thus the replacement cap and bound are

$$
H=22-\sum_{i=1}^{13}\ell_i,\qquad B_{\rm new}=B_{\rm old}-g(22-H).
$$

The table gives rounded values for reproducing the correction.

| Class:line | g | H |
|---|---:|---:|
| `00:32` | 16.785337823 | 4.499336019 |
| `00:348` | 7.734912736 | 9.048917340 |
| `00:365` | 17.018340775 | 4.609252283 |
| `00:366` | 26.559000783 | 4.054294151 |
| `00:534` | 3.686649822 | 8.185980679 |
| `01:25` | 16.785337823 | 4.499336019 |

These are the resulting upper bounds with the common multiplier denominator divided out.

| Class:line | Original | Corrected |
|---|---:|---:|
| `00:32` | 205.116295 | −88.638262 |
| `00:348` | 88.746734 | −11.428760 |
| `00:365` | 269.732725 | −26.228946 |
| `00:366` | 460.278599 | −16.341417 |
| `00:534` | 29.543625 | −21.383827 |
| `01:25` | 205.116295 | −88.638262 |

The [second calculation](../../analysis/root_coordinate_cuts/indep/test_b0.py) rebuilds the boxes directly from counts and brackets the two cubic roots by bisection.\
It computes the gradients by differentiating products, and bounds the logarithm with a rational series and a geometric remainder.

Every corrected result lies inside the separate interval, each narrower than 5 × 10⁻²³.\
The signs are strict by more than 11, so the zero rule and rounding cannot explain the discrepancy.

## Corrected replay

I changed the checker after seeing the six disagreements.\
The parent reported the following results from `result.json` for `astra-indep-2` at `c7420e0` on `oci-e3-ad2`.\
The program ran for 98 seconds on 10 cores.

- All 148 files were read.
- All 10,272 certificates passed, with 0 failures.
- All 32 claims were covered, with 0 uncovered and `complete: true`.
- In `exact` mode, `certcheck-fast` individually accepted `c00-32`, `c00-348`, `c00-365`, `c00-366`, `c00-534` and `c01-25`.
- Both programs accepted the control.
- Both rejected `negative`, `positive`, `coordinate`, `class` and `drop`.

This establishes agreement on the sample after correction.\
The checker learned from the first run, so this sample cannot serve as an independent first attempt again.\
It leaves the rest of the corpus and the validity of the general method open.

## Another loose bound

After the replay I tested the last root when it already has an upper cut.\
The replay version then ignored the sum bound.\
The Rust [format notes](../../rust/certcheck/README.md) describe this issue at `fb_t14_B0_L5_m0_c01_23.jsonl:6556`, which I have not retrieved.

I constructed a separate [test](../../analysis/root_coordinate_cuts/indep/test_indep.py) in `B1` with t=4, L=2 and first coefficient 3. The five companion roots sum to 6 and the first four exceed 0, 1, 1 and 1. So the fifth is below 3 even though its explicit cut is 4.

With the multipliers in `test_last_root_with_cut`, the tangent reduces to

$$
-1/2-v_1+(v_5-y_4)/2.
$$

The lower bound on the fourth free root is 2. Using 4 gives an upper bound of 1/2, whereas 3 gives zero, enough because the weighted slacks are strict. The implementation now takes the lesser of both bounds and preserves the original cut as a candidate.

This change came after `astra-indep-2`.\
The synthetic test passes locally.\
The corrected checker covered every published claim.\
I did not run the full corpus with the looser bound to isolate its effect.

## Different ways to split a pattern

There is a second distinction when a split record is missing.\
The independent walk follows explicit cuts.\
The Rust notes describe inserting every root of a factor at once in state `q` or `w`.

I checked line 133 of `root_t14_A0_L8_m0_c11_60_66.jsonl` in the sample.\
It cuts at the second root of `c5` in state `w`.\
The seven free roots in the affected interval have eight possible distributions.

Two distributions are empty by the interval check.\
The other six require further evidence.\
Both constructions reach the same distribution list if the intermediate split is present.

I ran the [split-deletion test](../../analysis/root_coordinate_cuts/indep/test_indep.py) locally, omitting only line 133 in memory.\
I used all three `c11` files in the sample group `t = 14`, `A0`, `L = 8`, `mask = 0`.\
All 197 witnesses passed.

- Without that split the independent checker left exactly `A₁ = 60..66` open in the published `57..223` range.
- Restoring the split without changing any witness closed all seven gaps.

One open class prevents coverage of those seven values.\
The original sample contains the split.\
This finding concerns the altered input only.

A direct partition could still reach the descendants because strict interlacing forbids a free root at that cut.\
I did not run either Rust checker on the altered file.\
Whether the two approaches give different verdicts on it remains undecided.

## Why the first storage read failed

The parent ran `astra-indep-3` at `ad3bb5d7` on `oci-e5-ad1`.\
It exited with status 4 after about two seconds, before any certificate check.\
The first copy of `claims_report.txt` returned status 1 and the original code discarded its error text.

The [runner](../../cluster/node/program_job.py) removes `AWS_*` variables from a program’s environment.\
That Oracle node lacked a usable instance role for the read.\
The placement explains the failure, though the exact error text is lost.

Reading `claims_report.json` with the operator’s identity tests a different file and identity.\
The [new probe](../../analysis/root_coordinate_cuts/indep/cloud.py) checks access to `claims_report.txt` first and reports only recognized diagnostic phrases from the first 300 characters of standard error.\
A simulated access denial tested this change separately from the arithmetic.

## Four witnesses for the watched value

The parent repeated the job as `astra-indep-3b` on `aws-east2` at the same commit.\
I checked the saved reports and matched each of the [four inputs](../../analysis/root_coordinate_cuts/indep/watch.jsonl) to its recorded hash.\
The run exited with status 0 in 9.956 seconds.

- `cloud_tag` starts with `6f628cbb`.
- `report_sha256` starts with `16ec558b`.
- `root_sha256` starts with `ea7ba395`.

For `t = 14`, `A0`, `L = 7`, `mask = 0`, `A₁ = 46`, each file from `certsearch-stage1a-1` contains one witness.\
Four passed, zero failed, and one single-value claim was covered with zero uncovered.\
The [published range](../../analysis/root_coordinate_cuts/certs/claims-t14-8/claims_report.txt#L74) starts at 46 and ends at 195.

| File | Bytes | Upper bound |
|---|---:|---:|
| `root_t14_A0_L7_m0_c00_46_46.jsonl` | 709 | −1.0242769941545042 |
| `root_t14_A0_L7_m0_c01_46_46.jsonl` | 709 | −1.0242769941545042 |
| `root_t14_A0_L7_m0_c10_46_46.jsonl` | 729 | −0.36046836977037944 |
| `root_t14_A0_L7_m0_c11_46_46.jsonl` | 729 | −0.36046836977037944 |

The [second calculation](../../analysis/root_coordinate_cuts/indep/test_watch.py) differentiates the products directly and uses a rational logarithm series. It shares no bound or box code with `witness.py`. The two sums are

$$
\sum y_i=28-46/7=150/7,\qquad \sum v_i=28+3-2-7/2=51/2.
$$

There are no cuts or removed factors. The first fourteen roots of each kind lie in (0,4). The last companion root lies between 4 and its entire sum.

At the even sites the first class bit gives the parity of Q. For bit zero, divide the products at `X0`, `X4` and `W4` by 2. For bit one, divide by 1 and include `W0`.

The resultant term uses the product of 210 absolute differences times the fifteenth power of 7. Each difference contributes minus one to the tangent intercept before weighting. Maximizing the linear terms at the appropriate ends gives intervals of width below 3 × 10⁻²⁴ around the values shown, before decimal rounding.

All four upper bounds are negative.\
This agrees with the existing claim at 46 without using the wider files that also cover 47.\
It does not check the rest of that range.

## Why the missing files are harmless for these pairs

The same run reported 5,554 pairs in 121 groups at `t = 15`, with `open_pairs = 0`.\
I checked that all 121 entries in `empty-groups.json` have empty gap lists.\
A [separate table](../../analysis/root_coordinate_cuts/indep/empty121.csv) gives a direct arithmetic check for the smallest listed first coefficient in each group.

Let S be the sum of the sites selected by the mask among 1, 2 and 3. At least twelve free roots remain, each strictly positive. Their sum must satisfy

$$
0 < L\sum_{\rm free} y_i = L(30-S)-A_1.
$$

The table gives the cutoff, the smallest listed coefficient and their difference. This is the largest possible numerator for any listed pair in the group. It is nonpositive in every row, independently of parity.

Among all pairs, 5,516 numerators are negative and 38 are zero. Equality is impossible because the intervals are open. This proves emptiness even if the parity test were omitted entirely.

A false declaration of emptiness would allow an unsupported exclusion.\
For any positive numerator this argument must leave the pair open unless there is another proof.\
An explicit configuration satisfying the interval and sum constraints tests that boundary.

For `A0`, `L = 2`, `mask = 2`, `class = 11`, the cutoff is 56. I changed 57 to 55, leaving a free sum of one half. Take the fourteen free poles and append the fixed site and the endpoint in this order.

$$
1/210,\,2/210,\,\ldots,\,14/210,\,2,\,4.
$$

Take the fifteen adjacent midpoints and set the last companion root to 30 minus their sum. It exceeds 4, and both sums and all strict gaps hold. The checker left 55 open and rejected 56 and 57 as empty.

This mutation demonstrates feasibility of the continuous constraints only.\
The argument checks every pair in the supplied list.\
I did not reconstruct the list of missing files from the raw search results.

## Two groups checked on one node

The parent reported a complete `astra-indep-3c` run at `0d4fcbce` on `aws-east2`.\
Both winning records came from `aws-east2/1`.\
The parent reported about 40 seconds elapsed, including 26 seconds of program time.

| Item | Certificates | Seconds |
|---|---:|---:|
| `t14-B1-L4-m3` | 868 | 5.4 |
| `t15-A0-L2-m2` | 1,060 | 8.0 |

Both groups had zero failed certificates and one covered root claim each.\
The second group included all 12 empty pairs in this selection.\
Neither group had level-two claims.

The parent’s comparison returned 40 files, 1,531,349 bytes, two claims and 12 empty pairs.\
I verified the expected counts locally from the [two-item list](../../analysis/root_coordinate_cuts/indep/test2.jsonl) and saved claims.\
I subsequently read and reconciled the saved winning records myself.

## Eight groups agree with the saved claims

`astra-indep-4` ran the independent checker at `0d4fcbce` on [eight groups](../../analysis/root_coordinate_cuts/indep/selected.jsonl).\
It agreed with `claims-t14-8` on all 47 claims.\
All eight items completed with zero failed certificates and zero uncovered claims.

I read both copies of `winning_results.jsonl` and compared their 7,204 bytes.\
They matched exactly.\
I reconciled one copy with `corpus.py` at `b6b94d82` and checked the recorded claim and pair hashes.

- `t = 14` contributed 611,835 certificates.
- `t = 15` contributed 105,772 certificates.
- The total was 717,607 certificates in 214 files, or 663,239,121 bytes.

The table rounds `seconds_total` to whole seconds, including input staging.\
These times overlap because the nodes worked concurrently.

| Group | Certificates | Seconds |
|---|---:|---:|
| `t14-A0-L4-m0` | 182,771 | 1,543 |
| `t14-A1-L6-m0` | 176,944 | 2,254 |
| `t14-B0-L5-m0` | 251,252 | 1,997 |
| `t14-B1-L4-m3` | 868 | 10 |
| `t15-A0-L2-m2` | 1,060 | 20 |
| `t15-A1-L7-m0` | 12,646 | 119 |
| `t15-B0-L3-m0` | 10,532 | 93 |
| `t15-B1-L5-m0` | 81,534 | 807 |

Four accepted witnesses in `t14-A0-L4-m0` had an upper bound of zero.\
The [sign test](../../analysis/root_coordinate_cuts/indep/witness.py) permits equality only when a strictly positive gap carries positive weight.\
The summary gives a count, so I cannot identify those four lines from it.

The parent reported about 62 minutes elapsed with `--item-concurrency 2` and no work-list splitting.\
`aws-west2` finished six groups and `aws-east2` finished two.\
The latter started about 40 minutes later for an unknown reason.

Every winning record shows the first attempt.\
The parent reported no expired lease, so this run did not test takeover.\
The matching exports describe the same eight results.

Neither Rust checker was rerun on these eight groups.\
Agreement here compares the independent results with the saved claims.\
It does not establish agreement on every intermediate decision or on untested groups.

## Expected counts for eight groups

These are expected counts for [the eight items](../../analysis/root_coordinate_cuts/indep/selected.jsonl), including the two above.\
The completed run matched these counts.\
The first table counts certificate files only.

| Item | Files | Bytes |
|---|---:|---:|
| `t14-A0-L4-m0` | 38 | 164,207,615 |
| `t14-A1-L6-m0` | 25 | 186,883,884 |
| `t14-B0-L5-m0` | 19 | 216,281,553 |
| `t14-B1-L4-m3` | 12 | 656,952 |
| `t15-A0-L2-m2` | 28 | 874,397 |
| `t15-A1-L7-m0` | 4 | 11,361,957 |
| `t15-B0-L3-m0` | 20 | 8,785,766 |
| `t15-B1-L5-m0` | 68 | 74,186,997 |
| Total | 214 | 663,239,121 |

I counted the saved claims by item after verifying the three claim-file hashes.\
The root column counts first-coefficient ranges.\
Level two counts second-coefficient ranges for a given first coefficient.

| Item | Root | Level two |
|---|---:|---:|
| `t14-A0-L4-m0` | 2 | 12 |
| `t14-A1-L6-m0` | 2 | 8 |
| `t14-B0-L5-m0` | 2 | 14 |
| `t14-B1-L4-m3` | 1 | 0 |
| `t15-A0-L2-m2` | 1 | 0 |
| `t15-A1-L7-m0` | 1 | 0 |
| `t15-B0-L3-m0` | 2 | 0 |
| `t15-B1-L5-m0` | 2 | 0 |
| Total | 13 | 34 |

All 12 empty pairs belong to `t15-A0-L2-m2`.\
The other seven items have zero.\
Empty pairs do not increase the total of 47 claims.

Each item must complete with no failed certificates and no uncovered claims.\
The [checker](../../analysis/root_coordinate_cuts/indep/run.py) compares the root ranges with the published report before reporting completion.\
The [comparison](../../analysis/root_coordinate_cuts/indep/corpus.py) subtracts those root counts from each item’s claim count and checks the level-two counts above.

The updated comparison rejects counts shifted between groups even when the totals still match.\
The revision used for `astra-indep-3c` checked only aggregate claim counts for the eight-item list.

## Full-corpus result

The independent checker agreed with [`claims-t14-8`](../../analysis/root_coordinate_cuts/certs/claims-t14-8/claims_report.txt) on all 1,296 claims.\
All 421 items completed with zero failed certificates and zero uncovered claims.\
The run checked 11,260 files totaling 11,206,742,735 bytes.

| Category | Certificates | Claims |
|---|---:|---:|
| Primary `t = 14` | 10,050,791 | 1,040 |
| Primary `t = 15` | 2,119,233 | 256 |
| Later copies | 83,875 | 0 |

The run checked 12,170,024 primary certificates and covered 580 root claims and 716 level-two claims.\
The runner checked all 5,554 listed pairs in 121 groups for emptiness without using certificates.\
It checked the 83,875 later copies separately, so none could contribute to coverage.

This was a corrected replay.\
I changed the checker after the first six disagreements and again after finding that a last companion root with a cut still needs its sum bound.\
Neither Rust checker ran in `astra-indep-5`.

### Evidence I checked

I retrieved both `winning_results.jsonl` exports from `astra-indep-5`.\
They were identical, each with 421 lines and 377,261 bytes.\
I reconciled each independently with [`corpus.py`](../../analysis/root_coordinate_cuts/indep/corpus.py) and [`full.jsonl`](../../analysis/root_coordinate_cuts/indep/full.jsonl).

The common SHA-256 digest is `c648722857e7f265153dc41ec57b96c7c6d0478c7fa86570d587ebed7e9060c8`.\
The two files describe a single set of results.

I also checked these fields directly in the exports.

- All records named `astra-indep-5` and commit `cc7ff83ca456f03af7614a9e745e3b12ac94651e`.
- The item identifiers and payload tags matched.\
  Where the runner loaded claims or the pair report, the recorded hashes matched its pins.
- The empty-pair count for every group matched [the arithmetic table](../../analysis/root_coordinate_cuts/indep/empty121.csv).
- The eight groups from `astra-indep-4` matched their earlier counts for certificates, files, bytes, claims, gaps, empty pairs and zero bounds.

In 86 groups, 1,058 primary certificates reached an upper bound of zero.\
The checker requires a positive weight on a strict inequality in that case.\
The exports do not identify the individual lines.

Compared with `0d4fcbce`, the only change in [`cloud.py`](../../analysis/root_coordinate_cuts/indep/cloud.py) imports the same `LEVEL2_SHA256` value from `corpus.py`.\
The witness and coverage logic was unchanged.\
The revised full comparison checks the claim count for each item.

### Execution and retry

The parent reported a run from 16:02 to 18:35 EST on 2026-12-29, or 21:02 to 23:35 UTC.\
The elapsed time was 2 hours 33 minutes.\
The winner files assign 216 items to `aws-east2` and 205 to `aws-west2`.

The parent reported these options and Drew’s approval of the `CELL-VISIBLE` exception for `--cell-feed no`.

```text
--items full.jsonl --item-concurrency 8
--node aws-east1 --node aws-east2 --node aws-west2
--wake 2 --budget 5 --disk-gb 16 --cell-feed no
```

The command could wake two nodes and `aws-east1` did not participate.\
Eight mostly single-process items occupied about 25% of each 32-core node.\
The parent reported about $1.00 on `aws-east2` and $1.50 on `aws-west2`, or $2.50 in total, subject to ledger lag.

I checked the failed result for `t14-B0-L9-m4` on `aws-west2`.\
The initial S3 `head-object` probe timed out after 20.026 seconds.\
This happened before witness checking.

The item succeeded on attempt two on `aws-east2`.\
The other 420 winners succeeded on attempt one.\
The parent reported that no lease expired, so this retry did not test takeover after expiry.

The parent counted 1,194 records under `pieces/wl.astra-indep-5` during the run.\
That snapshot contained 421 items, 394 leases, 378 results and one manifest.\
The parent observed no throttling events in `CloudWatch` and reported no work-list pacer.

The timeout occurred on S3, outside the `DynamoDB` table operations.\
The table snapshot was taken before completion.\
I used the two final exports to establish the final counts.

## What the full comparison checks

All eight selected lines occur byte for byte in [the full list](../../analysis/root_coordinate_cuts/indep/full.jsonl).\
The full run checked them again within 421 items.\
The eight-group totals must never be added to the full totals.

The [comparison](../../analysis/root_coordinate_cuts/indep/corpus.py) requires one winning record for every listed identifier.\
It rejects missing, repeated or unexpected identifiers.\
For each result it checks the following.

- The program reported completion, zero failed certificates and zero uncovered claims.
- The payload hash `cloud_tag` matches the item, including its source names and expected sizes.
- The group key, number of files and combined bytes match the manifest.
- Each of the 417 ordinary groups has its published number of claims.\
  The other four groups check certificates only and must have zero claims.

The [runner](../../analysis/root_coordinate_cuts/indep/cloud.py) checks individual input sizes, records the certificate hashes and checks the pinned claim inputs.\
[Group checking](../../analysis/root_coordinate_cuts/indep/run.py) compares the exact ordinary root ranges to the published report.\
It rejects any claim, missing-file pair or absence of witnesses in a certificate-only group.

The comparison requires 11,260 files, 11,206,742,735 bytes, 1,296 claims and 5,554 empty pairs.\
The certificate counts have three separate targets.

| Category | Certificates |
|---|---:|
| Primary `t = 14` | 10,050,791 |
| Primary `t = 15` | 2,119,233 |
| Later copies | 83,875 |

## Evidence for the claim counts

Before `7e019996`, moving one claim between groups could preserve the global total and pass full reconciliation.\
The revised comparison checks an exact count for each of the 421 identifiers.\
It requires each primary group in the published report to appear exactly once.

The [text report](../../analysis/root_coordinate_cuts/certs/claims-t14-8/claims_report.txt) gives 580 root ranges across 417 primary groups.\
At level two it counts 355 distinct combinations of cell, mask and first coefficient.\
Those combinations can have different numbers of accepted second-coefficient ranges.

The certificate filenames alone cannot supply those counts.\
Six ordinary groups have level-two files but no level-two claims.\
For example, `t14-A0-L2-m2` has such files and contributes only root claims.

I used the [saved level-two claims](../../analysis/root_coordinate_cuts/indep/claims_l2_t14.jsonl) from `claims-t14-8/out/claims/`.\
The comparison verifies the same SHA-256 digest as the runner.\
Of the 355 combinations, 349 have two ranges and six have three, giving 716 claims across 68 groups.

I compared the expected counts for all 421 items with the three saved claim files.\
All matched, including zero for the two groups without claims and both later copies.\
Only primary items can contribute to the 1,296 claims.

The [regression tests](../../analysis/root_coordinate_cuts/indep/test_corpus.py) accept a valid synthetic full summary and reject both of these transfers with unchanged totals.

- `t14-A0-L4-m0` to `t14-A1-L6-m0`.
- `t15-A0-L2-m0` to `t15-A0-L2-m1`.

I replayed the saved `astra-indep-3c` and `astra-indep-4` results through the original and revised comparisons.\
Each printed the same bytes as `36e2ce5d`.

## Limits of the full comparison

Current winners report only `claims`.\
The runner verifies the root ranges, so the comparison can infer the level-two count by subtraction.\
It also checks `root_claims` and `level2_claims` individually if supplied.

The summary alone cannot detect a substituted range or a changed split between levels that preserves the item total when separate counts are absent.\
It checks no per-item target for certificate or empty-pair counts.\
Shifts that preserve the corresponding aggregate totals can therefore escape detection.

The comparison does not verify individual certificate hashes, enforce one shared run identifier or repeat the witness calculations.\
I checked the shared run identifier and the per-item empty-pair counts separately for `astra-indep-5`.

## Groups that check certificates only

These four groups use paths absent from the eight-group test.\
The two `t = 15` groups have no published root claims and their witnesses count toward the primary total.

| Group | Files | Bytes |
|---|---:|---:|
| `t15-A0-L7-m0` | 4 | 4,733,119 |
| `t15-B0-L7-m0` | 2 | 7,836,444 |
| `t14-A0-L4-m0-overridden` | 1 | 11,844,119 |
| `t14-A1-L4-m0-overridden` | 9 | 64,109,271 |

The later copies require special handling.\
Each level-two file from `certsearch-fin-1` has a same-named primary file from `certsearch-stage1a-1`.\
The runner must read the later source separately, skip loading claims and never use these witnesses for primary coverage.

Among ordinary groups, 43 combine `root` and `l2` files without `fb`, and four combine `root` and `fb` without `l2`.\
The eight groups had either `root` alone or all three kinds.\
These new combinations use the same ordinary checking path.

The [local test](../../analysis/root_coordinate_cuts/indep/test_corpus.py) used the four real group keys and all 16 filenames, simulated storage and one synthetic witness per file.\
I checked which source was requested and that later copies loaded no claims.\
The fixture used synthetic sizes, claims and pair data.

All free roots in the example lie between zero and one. Their sum is below the number of roots, while the required sum exceeds that number for the range on each file. Thus the multiplier on the root sum alone gives a strict contradiction.

All 16 witnesses passed and the four groups each produced zero claims and zero empty pairs.\
Setting one multiplier per group to zero preserved file sizes and caused one rejection per group.\
In the full run all four real groups completed with zero claims and zero empty pairs.

| Group | Certificates |
|---|---:|
| `t15-A0-L7-m0` | 5,415 |
| `t15-B0-L7-m0` | 8,863 |
| `t14-A0-L4-m0-overridden` | 13,414 |
| `t14-A1-L4-m0-overridden` | 70,461 |

## What remains open

[Revision `d50c9b00` of `#788`](#review-of-the-proposed-parity-correction) fixes the endpoint bounds in §5(ii).\
Re-read at `4714fcc0` — §5 bounds and `rules()` pass, but in `A1` zero is possible at 2 only away from poles and “is false” should say “can fail” for odd Q.\
The Python site bounds need no change.

- Drew decides whether this satisfies the independent review requested in [`ASTRA_REVIEW_QUEUE.md`](../ASTRA_REVIEW_QUEUE.md).
- [Draft `#710`](https://github.com/d-day/pisot-search/pull/710) remains unmerged.
- Takeover after lease expiry and the Rust verdict on the deleted split remain untested.

**This review claims no window closed.**\
It approves no change to the proof path.\
Under `PROOF-PATH`, applying Steps 2 through 4 of [`T14_FABLE_PLAN.md`](../T14_FABLE_PLAN.md) still requires Drew’s approval.
