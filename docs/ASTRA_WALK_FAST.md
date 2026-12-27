# The fast Astra walk

The Astra walk is an exact check that tries to rule out every polynomial a survivor still allows.\
`analysis/astra/verify_fast.py` does the same work with whole numbers instead of fractions, and builds each step on the one before.\
On the node runs below it gave identical results and ran the walk 5.2 times faster on the hard survivors.

It runs in test runs only, and the default stays the original `analysis/astra/verify.py`.\
Both reviewers said "approve with conditions", and neither approved counting its results toward the proof.\
The project owner's `PROOF-PATH` approval is still needed, and "Input contract" says how far the equivalence is proven.

## What it is

This section says what the fast walk is and how it differs from the reference walk, so you know what a comparison is comparing.\
The reference is `check` in `analysis/astra/verify.py`; the fast version is `check` in `analysis/astra/verify_fast.py`, with the same arguments.

A survivor is a case the search left open; a checker run gives saved survivors to the verifier to settle (`docs/TEST_RUNS.md`).\
The walk builds a candidate polynomial's coefficients one level at a time, as lists called prefixes, and drops a prefix when a test on it fails.\
The cap (`max_prefixes`) is how many prefixes a walk call may visit before it stops.

- **Switch:** `PISOT_TEST_WALK=fast`, in a `--survivors` checker run only.\
  The default is `python`, the reference walk.
- **Trace:** `PISOT_TEST_WALK_TRACE=1` adds `walk_trace` to each survivor's line, with either walk.\
  It holds one entry per walk call: the cap, the return values, `complete`, the number of candidates, `candidates_sha256` (a SHA-256 of the ordered candidate list), or the exception raised.
- **Counters:** with the fast walk, each survivor's line also has `walk`: calls, fallbacks to `verify.py`, prefixes and seconds.

### How it is faster

Two parts of the work change, and the rest is copied.\
`analysis/astra/verify_fast.py` has the full derivation in its docstring; this is the short version.

- **Integers:** every value `x` is stored as the whole number `x*G`, where `G = 2*W*L**d`.\
  Here `L` is `q[0]`, `W` is the product of the denominators of the fixed masses, and `d` is as in `verify.check`.
- **Reused determinants:** each child prefix's moment determinant is built from its parent's by adding one row and one column.\
  The method is fraction-free Bareiss elimination, which keeps every number whole.
- **Copied parts:** three blocks are copied from `verify.py`: the set-up before the walk, the per-level bounds, and the step that turns the surviving paths into polynomials.\
  The order in which prefixes are visited and counted against the cap is the same.
- **Fallback:** anything outside the integer assumptions reruns the whole call in `verify.check` and is counted in `walk.fallbacks`.\
  The cases are a value that is not whole over `G`, a zero pivot, `verbose`, and a leading coefficient that is not positive.

## Input contract

This section says for which inputs the fast walk is proven and tested to match `verify.check`, and what can still differ outside them.\
It matters because the docstring of `verify_fast.py` says "for every input", which is wider than what was proven.

Proven and tested, as reported by both reviewers:

- **Coefficients:** `q` is a list of Python integers with `q[0] > 0`.
- **Other arguments:** `k` is an integer, `delta` is 0 or 1, and the case is the documented `A` or `B`.
- **Containers:** ordinary lists, and ordinary `info`, `control` and `max_prefixes` arguments.

Outside that domain the mathematical result is still the same, or the call falls back to `verify.check`.\
The exception text can differ, and ASTRA reproduced two ways:

- **Different message:** `check('A', 0, [None])` raises `TypeError` in both engines, with different messages.\
  The fast walk fails earlier, when it compares `q[0]` with zero.
- **Extra context:** an exception raised by the fast walk after a fallback has `_Fallback` as its `__context__`.\
  ASTRA saw this in 31 of its paired calls; for example `check('B', 0, [0, 1])` raises the same `ZeroDivisionError('Fraction(2, 0)')` in both.

Neither changes a mathematical result.\
`_astra_attempt` in `muse-resume/pipeline/pisot_solver.py` turns any exception into a fall-through to LLL.\
Read from the code: `walk_trace.py` records the exception's type and message, so a comparison of two traces would show a text difference.

The module's wording of identical behaviour for every input is therefore too broad.\
Treat this page as the stricter statement until that docstring is corrected.

## How to run

This section gives the settings and the one command that compares two runs.\
Both runs are ordinary checker runs, so every rule of `docs/TEST_RUNS.md` applies, including a proposal before each one.

- **Fast run:** `--survivors <file> --set PISOT_TEST_WALK=fast --set PISOT_TEST_WALK_TRACE=1`.
- **Reference run:** the same survivor file with `--set PISOT_TEST_WALK_TRACE=1` and the default walk.
- **Results:** add `--copy-results`, so each node sends its run folder and `job.py wait` or `job.py results` can copy it to the laptop (`docs/JOBS.md`).
- **Settings:** the full list of test settings is in `docs/JOBS.md`, "Test settings".
- **Older nodes:** a node accepts a new setting only once it runs code that has it.\
  A node on older code gives the job up with "is not a setting a job can carry".

Compare the two run folders:

```
python analysis/astra/compare_walk_runs.py <reference run folder> <fast run folder>
```

It exits 0 only if nothing differs.\
Details are in "Reproduce".

## Evidence

This section lists what was measured and what the reviewers checked.\
Every number here was reported by the node runs or by the reviewers; the author of this page did not re-run or verify them.

Four node runs used the same two survivor sets, once with each walk:

- **Hard set:** `walkcmp2-hard-py` and `walkcmp2-hard-fast`, 1,167 hard survivors.
- **Easy set:** `walkcmp2-easy-py` and `walkcmp2-easy-fast`, a sample of 2,472 easy survivors.

The results and the traces were identical in both pairs, with 0 fallbacks.

| Set | Walk time | Speed-up |
|---|---|---|
| Hard | 5,606 to 1,074 | 5.2 times |
| Easy, cell-weighted | 34,919 to 19,511 | 1.79 times |

- **Hard times:** core-seconds, reference to fast.
- **Easy times:** reference to fast, weighted by cell size (`cell_total` in the sample file, see `docs/TEST_RUNS.md`).
- **ASTRA:** re-derived the equivalence on its own and found no difference in 2,673 paired calls.
- **`math-fable`:** re-derived it on its own and compared 11,078 inputs and 633,033 moment determinants exactly, with no difference.

The repository also has `analysis/test_astra_walk_fast.py`, which compares the two walks, and `analysis/astra/walk_fast_mutants.py`, which checks that deliberate bugs in `verify_fast.py` make those tests fail.

## Review status

This section says who has looked at the fast walk and what they allowed.\
It matters because only an approved, unchanged version may ever be relied on.

| Reviewer | Verdict |
|---|---|
| ASTRA | approve with conditions |
| `math-fable` | approve with conditions |

- **No proof use:** neither reviewer approved counting results toward the proof.\
  The project owner's `PROOF-PATH` approval is still needed, and the default stays `python`.
- **Reviewed versions:** `verify.py` blob `3526fae` and `verify_fast.py` blob `22eed3b`.\
  Any later change to either file needs a new review.
- **Check the versions:** `git hash-object analysis/astra/verify.py analysis/astra/verify_fast.py` prints the two blob ids.\
  On `origin/main` when this page was written they began `3526fae` and `22eed3b`.

The conditions being worked on:

- **Stricter comparison:** a stricter `analysis/astra/compare_walk_runs.py`.
- **Constant pinned:** a test that pins the `2**48` constant.
- **Copies guarded:** a guard that the three copied blocks still equal `verify.py`.
- **Right module:** a check that `import verify` loads the file beside `verify_fast.py`.
- **This page:** the reference you are reading.

## What must happen before proof use

This section lists the gates between "reviewed" and "counts toward the proof".\
None of them is done yet.

1. **Conditions done:** every condition above is finished, and the files are re-reviewed if either changed.
2. **Full comparison:** one recorded comparison over the whole survivor population through the dashboard harness.\
   It includes the long-walk retries and the known positive controls, and `compare_walk_runs.py` must exit 0.
3. **Owner approval:** the project owner approves under `PROOF-PATH`.
4. **Until then:** the default stays `python`, and results of fast runs count for nothing toward the proof.

## Reproduce

This section has the commands, so someone else can repeat the comparison and read its output.\
Each run needs a proposal first (`docs/TEST_RUNS.md`), and the harness places the job (`docs/JOBS.md`).

Preview where a run would go, which writes and starts nothing:

```
python3 cluster/ops/job.py start <id> --survivors analysis/survivor_budgets/recert_results_2026-12-22.jsonl \
    --set PISOT_TEST_WALK=fast --set PISOT_TEST_WALK_TRACE=1 --copy-results \
    --what ... --learn ... --series ... --pick-only
```

With an approved pick, start the fast run with `--wake auto` instead of `--pick-only`.\
Start the reference run the same way, without `--set PISOT_TEST_WALK=fast`.

Then copy both results and compare:

```
python3 cluster/ops/job.py wait <fast id>
python3 cluster/ops/job.py wait <reference id>
python analysis/astra/compare_walk_runs.py <reference run folder> <fast run folder>
```

- **Run folders:** `~/pisot-test-runs/<id>/<node>/` in WSL, or `$TEST_RUNS_DIR` (`docs/JOBS.md`, "Follow a job and read its results").
- **Reference first:** the first folder is the reference walk, the second the fast walk.
- **Exit 0** means no case in one run only, no field difference, and every fast line on the fast walk with no fallback.
- **Fields compared:** `status`, `method`, `bb_nodes`, `leaves`, `prefixes`, `pisot_solutions` and `walk_trace` (cap, return values, `complete`, candidate count and hash).
- **Speed:** the walk and total seconds, overall and per cell; speed never makes the exit status fail.
- **`--json`:** prints the whole report.

To rerun the unit tests that compare the two walks without a node:

```
python -m unittest discover -s analysis -p test_astra_walk_fast.py
```

Parts of those tests need `sympy` and `mpmath` and are skipped, with a message, when those are missing.
