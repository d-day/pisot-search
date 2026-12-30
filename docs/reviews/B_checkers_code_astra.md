# Root-coordinate checker review

All three checkers accepted unsupported claims on small synthetic inputs.\
Keep step 0 of [the plan](../T14_FABLE_PLAN.md) open.\
These examples show gaps in the proof checks.

- **Fail** for `certify2.py` as a file checker.\
  A level-two proof can escape its range.
- **Fail** for `certcheck` on unrestricted records.\
  A range length can wrap to zero.
- **Fail** for `certcheck-fast`.\
  It inherits the range error and can accept a positive bound in default mode.

## Reproduced failures

The [local probes](../../analysis/root_coordinate_cuts/indep/checker_probes.py) use `t = 16`, `B1`, `L = 2`, mask `0` and `A1 = 5` unless stated otherwise.\
All checkers reject that bare claim.\
The three checker sources at `f19d81b8` match `origin/main` at `12ab4e8d`.

### A negative bound from a positive one

The fast path negates the smallest signed 128-bit integer in release mode.\
It wraps back to the same negative value.

- **Input** in `edge-group` uses one copy per class, no cuts, zero coordinates, unit denominators, no log terms, and the following weights.
- **Constant** in `rust/certcheck-fast/src/fast.rs:837–838` uses the first root sum target before subtracting the coefficient term.
- **Overflow** occurs at `-e.lo` after scaling by the fixed point unit in `table.rs:33–40`.

```text
K = 2^58
nu = [-K, 0]
kap = {"1": K}
e.lo = (-32 K) 2^64 = -2^127
exact upper bound = (32 + 4 - 5/2) K = 33.5 K
fast upper bound  = (-32 + 4 - 5/2) K = -30.5 K
```

The slack is four minus the first free root.\
All resulting root coefficients are negative, so taking their lower ends adds zero.\
The wrapped bound passes `fast.rs:909–926`.

Alone, the witness trips the exact recomputation for the largest printed bound.\
An unrelated valid witness with bound `-1/2` stops that recomputation early at `main.rs:427–451`.\
Default mode then credits all four invalid leaves at `main.rs:459–466` and exits successfully.

- **Control** with the first multiplier increased by one falls back and fails.
- **Cross-check** in `both` prints four `FASTBUG` messages and rejects the group, as do standalone exact Rust and both Python implementations.
- **Repair** with `checked_neg()?` here and at `-f2c.lo` on line 850, which has the same unchecked operation.\
  Test groups as well as individual records.

I reproduced the second overflow in `moment-edge` with `t = 2`, `B1`, `L = 1`, mask `2` and one free root between zero and one half.\
At `A1 = 2` and `A2 = 4` the moment is zero.\
With only the chord weight positive, the fixed square sum causes the same wrap.

```text
sg2 = 2^61
F2 = 4
f2c.lo = -4 × 2^61 × 2^64 = -2^127
exact upper bound = (4 + 1/4) × 2^61
fast upper bound  = (-4 + 1/4) × 2^61
```

Default mode accepts that invalid `leaf2` alongside the control.\
Mode `both` reports one disagreement and refuses it.

### An empty set of bits proves every value

Both Rust programs accept a lone `claim` or `claim2` spanning the smallest through largest signed 64-bit integers.\
For `claim2` they even print all 63 admissible pairs closed.

- **Length** wraps to zero in `rust/certcheck/src/rootmode.rs:1451` and `rust/certcheck-fast/src/rootmode.rs:1660`.
- **Coverage** considers zero set bits out of zero full, so it never expands a pattern (`rootmode.rs:1389–1390,1476` in the exact crate).
- **Repair** by checking width in a wider type before allocation, rejecting unsupported sizes and iterating bounded offsets.\
  Incrementing an inclusive upper endpoint at the integer maximum also overflows (`rootmode.rs:1408–1414`).

### A level-two proof used at level one

Only `certify2.py` accepts `type-confusion`.\
A `leaf` with `a2 = [1000,1000]`, `mu2 = 1` and all other weights zero proves a negative second moment impossible at that one pair.

The bound follows the presence of `a2` (`certify2.py:1112–1126,1143–1148`).\
Storage follows `type` (lines 1215–1225), so every second coefficient gets credit at lines 1265 and 1302.\
Reject mixed record types before evaluation and use the same validated type for storage.

The same error occurs with `Q` at lines 1036–1041.\
In `known-as-root` the valid `qleaf` below becomes a `leaf` in four classes with mask `0` and `A1 = 9`.\
Python certifies the whole claim even though that polynomial has mask `1` and `A1 = 8`.

- **Repair** by forbidding `Q` in root records and level-two fields in ordinary leaves.\
  Require exact integer fields instead of truncating them with `int` (lines 823, 1045–1055 and 1141–1146).
- **Configuration** matters because `assert` enforces signs and final negativity (lines 1066 and 1157).\
  Refuse to start with assertions disabled or use explicit errors.
- **Input checks** should reject reversed ranges and invalid masks.\
  Lines 1254–1256 accept a reversed `claim` without visiting any value, and lines 332–333 ignore high mask bits.\
  Those two format issues alone establish no false nonempty exclusion.

### Two reporting failures in Rust

The first loses input records.\
The second can overstate how much was closed.

- **Concatenated gzip** in `two-members` carries the valid control followed by the uncovered claim.\
  Python reads both and fails.\
  Both Rust binaries report success with one certificate and **zero claims** because `GzDecoder` stops at the first member (exact `main.rs:75–83`, fast `main.rs:79–87`).\
  Use `MultiGzDecoder` or reject trailing input.
- **Large admissible range** in `summary` uses `L = 2^60`, `A1 = 0` and a single pair claim at zero.\
  The §13 range below comes from `certify2.a2_range`.\
  The failed conversion to `i64` becomes “no admissible” in Rust, and both summaries count the group closed.\
  Return a separate error for unsupported values.

```text
1 - 2^64 ≤ A2 ≤ 2^64
```

The conversion is in exact `rootmode.rs:1645` and fast `rootmode.rs:1856`.\
The summaries are in exact `main.rs:697–723` and fast `main.rs:909–935`.\
The singleton itself is covered by impossible companion sums, so this is a reporting error.

## Code checked against the derivation

I read §§8–11 and 13–14 at `12ab4e8d`, the requested Python sections including their callers, and the Rust checking paths.\
Below, bare Rust filenames refer to `rust/certcheck/src` unless marked fast.\
The conclusions assume the stated mathematical premises.

### Splits and classes

I found no missing child in the enumeration for well-formed input.\
The two implementations use different intermediate patterns.

- **Initial patterns** enumerate all four classes and all distributions over mask gaps (`certify2.py:804–814,1278–1284,1327–1336`, `rootmode.rs:1608–1619`).
- **Cuts** split one count every way.\
  The site must be safe, the auxiliary declared, or the reduced rational denominator must not divide `L` (`certify2.py:261–273,756–763`, `rootmode.rs:109–141,1155–1192`).\
  The test `n >= 4 * d` at line 130 can wrap and refuse valid large denominators.\
  Use wider arithmetic.
- **Companion positions** require a forced nonzero value before coverage uses the split.\
  Interlacing leaves at most two choices, with fixed roots removing impossible ones (`certify2.py:574–583,765–771,1166–1175`, `rootmode.rs:474–514,1194–1232`).
- **Auxiliary states** mean neither polynomial contains the factor (`n`), the companion contains it (`w`), or `Q` contains it (`q`).\
  Only `q` removes one free root per conjugate and drops residues.\
  Rust distributes all remaining counts at once for `w` and `q`, while Python waits for explicit cuts (`certify2.py:741–755`, `rootmode.rs:1261–1360`).
- **Parity** stays fixed where the divisor is odd.\
  An even divisor rules out an odd parent and requires both child parities for an even parent (`certify2.py:775–801`, `rootmode.rs:1340–1359`).\
  This affects the even sites for `c8` and `c16`, and the odd sites for `c12` and `c24`.
- **Residues** use free counts left of `s3`, right of `s1`, or over all intervals, respectively.\
  The sign selects equal or opposite residues, and the minimum positive value must satisfy all conditions including parity (`certify2.py:364–379,724–740`, `rootmode.rs:293–324,1238–1259`).

### Leaf bounds and coverage

For properly typed records I found the expected signs and directions of rounding in the exact inequalities.\
That finding does not cover the driver errors above.

- **Log terms** require every positive-weight difference to stay on its declared side, including each conjugate.\
  The derivatives use reciprocals or the polynomial derivative divided by its value.\
  Fixed roots contribute absolute evaluations or resultants (`certify2.py:637–712,1054–1085`, `rootmode.rs:828–1016`, `num.rs:129–160`).
- **Rounding** uses an upper logarithm and switches to the lower bound on log two for negative exponents.\
  The positive series tail uses a geometric bound with ratio at most one eighth.\
  Python uses 192 fractional bits and Rust uses 256 (`certify2.py:55–95`, `num.rs:356–425`).
- **Linear terms** choose upper endpoints for positive coefficients and lower endpoints for negative ones.\
  The last companion cap subtracts lower bounds of other roots from its sum.\
  Rust keeps the constant and conjugate coefficients together before taking the smaller bound (`certify2.py:1095–1110,1132–1136`, `rootmode.rs:1057–1111`, `table.rs:282–398`).
- **Second moment** uses the negative square tangent and the line joining the outer endpoints of the square function.\
  The fixed square sum enters with the opposite sign to the moment.\
  Both ends are checked, with equality allowed only for positive slack weight (`certify2.py:1112–1158`, `rootmode.rs:735–805,1044–1055,1111–1132`).
- **Coverage** takes a union over successful alternatives and an intersection over every child of each split.\
  An ordinary leaf covers every second coefficient at a covered first coefficient.\
  A correctly typed `leaf2` contributes only its own interval at its fixed first coefficient (`certify2.py:1251–1336`, `rootmode.rs:1451–1485,1522–1593`).
- **Known polynomials** use isolated simple roots inside the open interval, derive the mask and divisors, and split only on remaining possibilities.\
  Python strips factors first and checks separation from the remainder.\
  Rust isolates the full polynomial and evaluates site parity directly (`certify2.py:821–904,951–1024,1359–1384`, `leafmode.rs:37–167,248–389,402–588,591–693`).

Python can also refuse valid witnesses if it needs an explicit site cut to fix a sign (`certify2.py:676,683`) or cannot separate points at its chosen precision (line 851).\
Rust can infer signs from entire boxes (`rootmode.rs:828–840`), but rejects unresolved overlapping irrational enclosures (`table.rs:81–86`).

### Fast path

The promise in `rust/certcheck-fast/README.md` that every overflow falls back is false.\
I found no further wrong acceptance while tracing the following paths.

- **Parsing** falls back to the ordinary parser outside the restricted syntax (`jsonfast.rs:36–136,141–276`, `main.rs:147–167`).
- **Root isolation** uses numerical guesses, then checks distinct cells by exact endpoint signs or exact roots (`fastq.rs:182–254`).\
  The Rust subdivision starts at width four, so 90 halvings give 88 fractional bits of width, despite the comment on `ENC` (`num.rs:9,248,303–327` in the exact crate).\
  The endpoints still enclose the roots.
- **Products** round mantissas outward and use the upper numerator log minus a lower denominator log.\
  Fixed-point reciprocals enclose either sign and the floating reciprocal sum excludes integers too large for exact conversion (`fast.rs:170–197,209–356,425–451,797–810`).
- **Bounds** use upper coefficients on positive auxiliary roots, a lower estimate for the subtracted gradient product, and strict negativity (`fast.rs:461–466,530–556,909–926,1074–1136`).\
  I did not formally verify floating-point error constants or the compiler.
- **Mode** `both` takes the exact witness verdict at `main.rs:253–267`.\
  Coverage still uses the shared bit counts and accelerated sum comparisons, including in `exact` mode of this binary (`rootmode.rs:662–725,760–888,1758–1799`).\
  Their ambiguous comparisons revert to rational sums.\
  A clean disagreement count alone cannot validate shared code.

## Local comparisons

I ran 41 small groups and compared 104 separate corpus records by line.\
The programs were `indep`, `certify2.py`, standalone `certcheck`, and `certcheck-fast` in `fast` and `both` modes.\
Finite agreement cannot prove soundness.

### Inputs and agreements

The archive groups come from `sample_t14_L8.tgz` at `A0`, mask `0`.\
I used all four classes for two short ranges and supplied claims restricted to those ranges.

- **Sample** passed with 26 leaves and two splits for `57..59`, then 209 leaves and 31 splits for `60..66`.\
  The latter includes 62 leaves in state `n`, 47 in `q` and 49 in `w` for `c5`.
- **Broken sample** failed after shifting `57..59` to `58..60` or deleting the `[6,8]` child at `root_t14_A0_L8_m0_c10_57_59.jsonl:2`.
- **Witness edits** failed after negating the `n` weight.\
  Rounding the first numerator from `1100713929727` to `1100713929728` over `2^44` still gave a negative bound.\
  Tripling all numerators and the denominator preserved the point and exercised exact fallback.
- **Zero** passed with positive slack weight and failed without it.\
  A `w` split at `s4` passed when forced, failed with one child missing and failed with both children when nonvanishing was unproved.
- **Parity** passed through `m4` then `c8`.\
  Removing the four `q` witnesses of changed class `10` or extending the pair range by one broke coverage.\
  I checked `qlabels` directly on all four classes for the four even factors and `c5`.
- **Trace** used the [trace +2 example](B_root_coordinates_astra.md) with both claim types.\
  All accepted because the records have no trace field and the checkers assume trace −2.\
  The input says nothing about trace +2.
- **Mask** removal from a record failed, with Python raising `KeyError`.\
  Removing one of eight whole claims left seven successful claims.\
  The checkers do not assert all-mask coverage.
- **Corpus** used `rust/certcheck/corpus/mkcorpus.py:edits` with its fixed seed on an ordinary sample leaf, a `c5` divisor leaf and a synthetic `leaf2`.\
  All five columns agreed line by line, accepting 54 and rejecting 50.

### Other disagreements

These three differences have explanations independent of the failures above.\
No other verdict differences appeared in the compared cases.

- **Mirror** in `mirror` uses upper slacks at `c5.0` and `c10.1`.\
  Given the §9 identity, the strict bound is exactly zero.\
  Rust and `indep` accept, while Python conservatively refuses an upper bound of `2^-90` (`certify2.py:1102–1110`, `table.rs:312–367`).\
  Fast mode falls back.\
  Moving the first coefficient up one fails everywhere.
- **Implicit cut** in `sample-auto` removes `root_t14_A0_L8_m0_c11_60_66.jsonl:133`.\
  Both Python checkers require this explicit `c5.1` split.\
  Rust already enumerates the entire partition at `g` (`rootmode.rs:1282–1337`), so the descendants still suffice.\
  This is different from deleting an actual child.
- **Known polynomial** in `known-slack` adds a valid strict slack with weight one to the witness below.\
  Python accepts, with bound below `-1.05`.\
  Both Rust checkers conservatively refuse every nonempty slack map in this mode (`leafmode.rs:418–422`, fast `fast.rs:946–949`).

```text
Q(y) = 3y² - 4y + 1
t = 2, B1, L = 3
x = (1/2, 1/2, 1/2)
lambda(W0) = 1
nu = (0, -2)
```

The unmodified witness passes directly and through a `c5` split.\
An uncovered claim, a wrong sign, a repeated root and a root at four fail.\
Only the witness terms with positive weight need their signs fixed, so the three equal coordinates are allowed.

## Consequences for the plan

I found no evidence here that the [earlier replay](B_root_coordinates_astra.md) of `claims-t14-8` lost any exclusion.\
I checked the published ranges without rerunning the full witness replay.

- **Root** ranges in `claims_report.txt` number 580, with maximum width 202.
- **Pair** ranges in `indep/claims_l2_t14.jsonl` number 716, with maximum width 94.
- **Scope** of `both` protects the earlier run from the two fast-only witness errors.\
  Neither small range inventory triggers the width error.\
  The independent replay did not use Python's mixed-type dispatch.\
  This review cannot establish completeness of the original input files.

Hold step 0 until the checkers are repaired or a restricted input contract is enforced and independently verified.\
Recheck affected records and the complete list of expected claims before granting any exclusion.

- **Step 1** measurements stand independently of the certificates.
- **Step 2** needs every admissible value in every mask.\
  One unsupported root exclusion can reopen a cell.
- **Step 3** needs all masks at that first coefficient.\
  Losing a leaf can reopen every dependent prefix without another complete proof.
- **Step 4** needs all masks at each pair.\
  A bad root can affect all second coefficients there, whereas a bad pair alone does not invalidate a root proof.
- **Steps 5 and 6** get no validation from this review.\
  A known-polynomial failure concerns the particular `Q` claim only.

## Reproduction and limits

I built both crates locally on Linux with the pinned `rustc 1.100.1`, cached dependencies and the release profile.\
Run the following in a Linux copy from its repository root with the build directory on a Linux filesystem.

```bash
export CARGO_TARGET_DIR="$(mktemp -d)"
for crate in certcheck certcheck-fast
do
    cargo build --locked --offline --release -j2 --manifest-path "rust/$crate/Cargo.toml"
    "$CARGO_TARGET_DIR/release/$crate" --selftest
done
python3 -I analysis/root_coordinate_cuts/indep/checker_probes.py "$CARGO_TARGET_DIR/release"
```

The script prints observations, with `1` for accept, `0` for failure and `-` where no comparison ran.\
Use `--verbose` for Rust diagnostics.\
Its exit status alone does not mean all verdicts were sound.

- **Rust** passed both self-tests and all 9 exact and 10 fast library tests with `cargo test --release --locked --offline --lib`.\
  I set `QDIR` to a folder containing the five coefficient lists below for the isolation test.\
  Three returned matching intervals and two declined the fast path.

```text
[3, -4, 1]
[1, -3, 1]
[1, -6, 11, -6]
[1, -2, 1]
[1, -5, 4]
```

- **Python** passed 11 tests in `test_indep.py` and seven in `test_coverage_math.py`.
- **Omissions** include known-polynomial mode in `indep`, which has no such implementation.\
  I did not ask Python to enumerate the full 64-bit ranges or print the huge `summary` range.\
  I called its range function separately.
- **Not reviewed** were Theorem 4 and the mirror identity as mathematics, cluster runs, `rust/certsearch/claims.py` and `enum_q`.\
  I did not replay the full archive or the external corpus.\
  No checker or proof rule changed.
