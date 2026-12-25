# Root-bound caps for t = 14 to 17

**Status: computed, not reviewed.** The certificates are checked in exact arithmetic, but nobody has reviewed the inequality behind them independently. Fable wrote both the inequality and the checker, so do not call these cells proved empty.

Fifteen cells just below ASTRA's whole-branch caps hold no Pisot unit of trace −2. Each one is excluded at the root of the search, before any coefficient after the first is chosen. The worker skips them through `ROOT_EXCL_L` in `muse-resume/pipeline/worker.py`.

## What changes

A cell is one (t, case, L). ASTRA's caps exclude every L from a threshold upwards. These certificates exclude single values of L just below that threshold, so the threshold moves down.

| t | Case | ASTRA's first excluded L | With these certificates | Cells removed |
|---|---|---|---|---|
| 14 | A0 | 10 | 9 | L = 9 |
| 14 | A1 | 10 | 8 | L = 8 and 9 |
| 14 | B0 | 10 | 9 | L = 9 |
| 14 | B1 | 10 | 9 | L = 9 |
| 15 | A0 | 11 | 10 | L = 10 |
| 15 | A1 | 10 | 9 | L = 9 |
| 15 | B0 | 11 | 10 | L = 10 |
| 15 | B1 | 10 | 9 | L = 9 |
| 16 | A0 | 11 | 10 | L = 10 |
| 16 | A1 | 11 | 10 | L = 10 |
| 16 | B1 | 11 | 10 | L = 10 |
| 17 | A0 | 12 | 11 | L = 11 |
| 17 | B0 | 12 | 11 | L = 11 |
| 17 | B1 | 11 | 10 | L = 10 |

The task list for t = 12 to 17 goes from 185 cells to 170. Case B0 at t = 16 is unchanged: its L = 10 cell is not excluded in full.

On the exclusion map, the 15 squares these certificates added are ringed (see also [EXCLUSION_LIBRARY.md](../../docs/EXCLUSION_LIBRARY.md)):

![The map with the root-bound caps ringed](../../docs/images/exclusions/root-caps.png)

## How to check

```
python3 analysis/root_caps/check_caps.py witnesses   # 5 seconds, standard library only
python3 analysis/root_caps/check_caps.py kernel      # under a minute, needs mpmath
python3 analysis/root_caps/check_caps.py premises    # about 25 minutes, needs mpmath
python3 -m unittest analysis/test_root_caps.py       # part of make test
```

- **`witnesses`:** checks all 140 certificates in exact arithmetic. It then checks that each capped cell is covered for all eight vanishing patterns and every first coefficient, that the cells join ASTRA's caps without a hole, and that the result equals `ROOT_EXCL_L`.
- **`kernel`:** builds the kernel from its definition at 120 digits and checks that every constant lies inside the enclosures the checker uses.
- **`premises`:** tests each step of the argument on real Pisot unit polynomials of any trace.
- **The unit test:** repeats the table check and makes sure four kinds of broken input are refused: a weakened certificate, a missing pattern, an uncovered first coefficient, and a hole below ASTRA's cap.

The saved output of the three commands is in [check_caps_run.txt](check_caps_run.txt).

## What a certificate says

The argument is ASTRA's energy inequality for the whole-branch caps, taken further. The full statement is in [DERIVATION.md](DERIVATION.md).

- **The node:** a cell, one of the eight patterns of which of Q(1), Q(2), Q(3) vanish, and a range of the first coefficient $A_1$ of $H_0$.
- **The witness:** rational numbers τ and λ₀…λ₄ and integer polynomials $P_i$. Nothing about how they were found is trusted.
- **The check:** `certify.py` evaluates an upper bound $\mathcal B$ for a quantity that is at least 0 whenever a Pisot unit exists in the node. A negative $\mathcal B$ excludes the node.
- **The range:** $\mathcal B$ is a concave quadratic in $A_1$. So one witness covers a whole range of first coefficients.

Three things go beyond ASTRA's caps.

- **Five sites and eight patterns.** The integers $|Q(0)|,\dots,|Q(4)|$ are all used, with their parity rules, and each vanishing pattern gets its own certificates.
- **A resultant identity.** $|\mathrm{Res}(H_0,P^*)|$ equals a known factor times a perfect square $n^2$, with $n$ a nonzero integer. ASTRA's caps use only that the resultant is at least 1.
- **A pair-reduced energy.** The product over conjugate pairs of roots is exactly $|Q(0)Q(4)|/L^2$, so those pairs can be taken out of the energy sum.

The last two are new and are the part most in need of review. Certificates that use the identity are marked `circ`; those that also use the pair reduction are marked `disc`. The rest are marked `old`.

- **Case B:** 57 of the 58 certificates are `disc`. These seven cells rest on both new steps.
- **Case A:** 45 certificates are `old`, 33 are `circ` and 4 are `disc`.
- **One cell needs neither new step:** t = 14, A1, L = 8 has only `old` certificates.

## Evidence

- **Exact check:** all 140 certificates are negative. The least negative is −0.0037 (t = 15, A1, L = 9). Several cells have margins below 1, so there is no room for an error in a constant.
- **Kernel:** for every size used (M = 44 to 60), the constants from the definition lie inside the checker's enclosures.
- **Premises on real polynomials:** 3,343 Pisot unit polynomials, none failed. 1,379 of them have degree 21 to 38.
- **The resultant identity:** it holds in exact integers on every one. On 3,004 of them the square factor is larger than 1, so the identity says more there than ASTRA's bound does.
- **The bound taken apart:** in 79,032 trials the checker's value equals a quantity that is at least 0 plus six slacks, to within 2 × 10⁻¹⁰. Every slack is at least 0, up to rounding of 3 × 10⁻¹⁴.
- **A tight case:** for the unit $z^8-z^7-z^6+z^2-1$ the bound is 0 to within $3\times10^{-6}$ in variants `old` and `circ`. A checker constant that was too small would make it negative there.

## What is not shown

- **No independent review.** The identity and the pair reduction were derived and tested by the same author as the checker. A reviewer from another model is wanted, as for the other items in [docs/FABLE_REVIEW.md](../../docs/FABLE_REVIEW.md).
- **No search was run.** Nothing here compares against `enum_q`. No capped cell has search results at t = 14 to 17 to compare with.
- **Trace −2 units are not tested directly.** Real Pisot units of trace −2 are too rare, so the premise test takes the trace as a parameter, as the review of item A.1 did.
- **The test polynomials are unlike the capped cells.** They have L from 1 to 5, and only five have negative trace. The capped cells have L from 8 to 11. The test checks the formulas, not those cells.
- **The kernel's majorant property** is taken from the review of item A.1. Here it is only sampled.

## What it is worth

This is an estimate, not a measurement. No t = 14 run exists to measure against.

- **Evidence used:** production's t = 13 ledger, which records 1,265 hours over 26 of its 28 cells.
- **The top cells there:** A0, A1 and B1 at L = 8 took 483 of those hours, 38%.
- **Carried over to t = 14:** if the cost spreads over L in the same way, the four L = 9 cells are roughly a third of the t = 14 compute.
- **Case B0 at t = 14, L = 8:** A1 and B0 share one enumeration. With A1 capped, B0 runs its own tree.
- **What that tree costs:** at t = 13, L = 4 to 6, where both trees were run, B0's own tree took 46% to 50% of the joint tree's nodes.

## What is not included

- **Windows inside open cells.** The same method limits $A_1$ to a short window in the cells just below. That needs a change to the search queue and is not in this folder.
- **t = 13.** The method also excludes A0, A1 and B1 at t = 13, L = 8. Those cells have already been searched, so no cap is added.
- **Lower L at t = 15 to 17.** Only the one or two values of L just below ASTRA's caps were tried.

## Files

| File | What it is |
|---|---|
| `caps_witnesses.jsonl` | The 140 certificates, one per line |
| `certify.py` | The exact checker (interval arithmetic, standard library) |
| `check_caps.py` | The three checks above |
| `check_caps_run.txt` | Their saved output |
| `tight_unit.jsonl` | Witnesses for the tight case |
| `DERIVATION.md` | The inequality, step by step |
| `gen/` | The search that found the witnesses. Not trusted; see [gen/README.md](gen/README.md) |
