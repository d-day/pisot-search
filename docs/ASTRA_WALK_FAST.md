# The fast Astra walk

The Astra walk is an exact check that tries to rule out every polynomial a survivor still allows.\
`analysis/astra/verify_fast.py` does the same work with whole numbers instead of fractions, and builds each step on the one before.

On the node runs below it gave identical results and ran the walk 5.2 times faster on the hard survivors.

The proof path can select it, but nothing does: the default everywhere is the original `analysis/astra/verify.py`.\
Both reviewers said "approve with conditions".\
The project owner's `PROOF-PATH` approval is still needed, and "Before proof use" lists what is done and what is not.

## What it is

This section says what the fast walk is and how it differs from the reference walk, so you know what a comparison is comparing.\
The reference is `check` in `analysis/astra/verify.py`; the fast version is `check` in `analysis/astra/verify_fast.py`, with the same arguments.

A survivor is a case the search left open; a checker run gives saved survivors to the verifier to settle (`docs/TEST_RUNS.md`).\
The walk builds a candidate polynomial's coefficients one level at a time, as lists called prefixes, and drops a prefix when a test on it fails.\
The cap (`max_prefixes`) is how many prefixes a walk call may visit before it stops.

- **Test switch:** `PISOT_TEST_WALK=fast`, in a `--survivors` checker run only.\
  The default is `python`, the reference walk.
- **Proof switch:** `PISOT_ASTRA_WALK=fast`, never in a test run; see "Selecting it for proof work".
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
It matters because equality was proven for ordinary integer inputs, not for every object Python lets a caller pass.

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

The docstring of `verify_fast.py` says the same and points here.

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
Numbers come from the node runs or from the reviewers.

### The whole survivor population

Every survivor of the certified lines was checked once with each walk, in runs named `walkfull-<set>-py` and `walkfull-<set>-fast`.\
`compare_walk_runs.py --manifest` was run again on 2026-12-27 on the copied results of all six pairs, and exited 0 each time.

| Set | Survivors | Walk speed-up |
|---|---|---|
| `easy1` to `easy4` | 509,688 | 2.4 times |
| `hard` | 1,167 | 5.5 times |
| `controls` | 202 | 1.3 times |

- **Differences:** none, in any answer or walk trace.
- **Fallbacks:** 0.
- **Exceptions:** 0.
- **Controls:** 201 known Pisot polynomials were FOUND by both walks; the degree-38 row stops at the cap in both.
- **Reach:** this evidence stops at `t = 13` and `L = 8`.

### Earlier runs and the reviewers' checks

Four earlier node runs used the same two survivor sets, once with each walk:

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

- **Reviewed versions:** `analysis/astra/walk_reviewed.json` is the one list, with full ids.\
  They are `verify.py` blob `3526faee1f1dc4254536f49bb4f3a19ca0f9eb2b` and `verify_fast.py` blob `f3d723c90b1c5e77b1bb7e5fc6a8c83c7af25896`.
- **Since the first review:** the reviewers first read `verify_fast.py` blob `22eed3b`.\
  The current blob differs only in its docstring and in the check that `import verify` loads the file beside it.
- **Any change needs a new review:** `analysis/test_astra_walk_reviewed.py` fails, and the fast walk refuses to start, when either file changes by one byte.
- **To update the list:** get the change reviewed by `math-fable` or ASTRA, not by its author.\
  Then put the new `git hash-object` id and the SHA-256 of the file with LF line endings in `walk_reviewed.json`, in the same pull request.
- **Line endings:** both checks read the files as git stores them, so a Windows checkout gives the same ids.

## Selecting it for proof work

This section says how the proof path would be switched, and what keeps the switch from being used by accident.\
It is off: with `PISOT_ASTRA_WALK` absent, empty or `python`, the same survivors get the same answers from the same walk as before the setting existed.\
What does change in that mode is listed under "What changes with the setting off".

- **Fingerprint:** it has the same fields as before, but not the same value.\
  Its code id covers the bytes of `q_search.py` and `pisot_solver.py`, so a node that takes this change starts its unfinished piece checks again, once.\
  Any edit to those two files does the same.
- **Setting:** `PISOT_ASTRA_WALK=python` or `fast`, in the node's own `node.env`.\
  Any other value stops the program at start-up.
- **One selection:** `muse-resume/pipeline/walk_selection.py` reads the settings once per process.\
  The engine, the fingerprint and the row's record all come from that one answer.\
  Both inline checks in `q_search.py` and the recheck in `recertify.py` pass the engine explicitly, with the caps and LLL budgets they always had.
- **Never in a test run:** `cluster/node/run.sh` removes it from test work and says so in the log.\
  `worker.py --test-run`, `check_run.py`, `check_item.py` and a `recertify.py` started by hand in a test run refuse it, and no job can carry it.
- **The test setting never in proof work:** `run.sh` turns `PISOT_TEST_WALK` into `PISOT_WALK_ENGINE` for a test-only search run.\
  It first drops any inherited `PISOT_WALK_ENGINE`, and `cluster/jobs.py` does not hand one on.\
  With `fast` in it, a proof worker, a recheck and a direct call all refuse to run unless `PISOT_RUN_MODE` and `PISOT_TEST_RUN_ID` say this is a test run.
- **Start-up check:** with `fast`, a worker, a recheck and each pool process check the code once, before the first survivor.\
  A failed check stops the process instead of writing `ERROR` rows.
- **What runs:** the start-up check reads both files from the solver's own `analysis/astra` folder and compares the bytes with the reviewed ids.\
  It then runs those same bytes as private modules.\
  The solver takes the walk, its counters and the exact root count from them for every survivor.
- **What is refused:** the modules the process had already loaded must match too, in every function, default, constant and import.\
  Before each survivor the private modules are compared with what they were at the start.
  So is what the solver is handed: the walk, its counters and the two functions of the exact root count.

### What the start-up check does not cover

The check runs inside the process it checks, so it catches mistakes and stale files, not a deliberate attack.\
These can still change an answer after it has passed:

- **Other pipeline code:** `pisot_solver.py`, `q_search.py`, `evidence.py` and `walk_selection.py`.
- **Python and libraries:** Python itself, its standard library, `mpmath` and `sympy`.
- **Objects changed in place:** the check asks whether a list or dictionary is still the same object, not whether its contents are.
- **The list of reviewed versions:** `analysis/astra/walk_reviewed.json` is what everything is compared with.\
  Changing it together with a walk file passes, so its changes need the same review.
- **A second copy of `walk_selection.py`:** it loads and checks its own walk.
- **A wholly made-up bound walk:** one that brings its own record of what was checked passes.

### What changes with the setting off

These apply to every node that takes this code, whichever walk it runs.

- **Checkpoint metadata:** it has a new `kept` list when the cell has a `FOUND` row (`cluster/ckpt_sync.py`).\
  Otherwise the metadata has the same fields as before.
- **Claiming a cell:** a node reads that metadata for every cell it claims, also a `B0` cell it only filters from its cache.\
  If the metadata or the node's own saved answers cannot be read in three tries, the cell is set aside and not stored.\
  Before, metadata that could not be read was taken for missing.
- **Dropped progress:** `FOUND` rows in it are saved first and put back into the cell's result (`q_search.py`).\
  This includes a piece that was split after a restart, whose own progress is never opened again.\
  Before, they were lost and the survivor was checked again.
- **Live view:** a recheck that says `FOUND` now counts as a solution, and an inline `EMPTY` it contradicts no longer counts as dead (`watch_status.py`).
- **Order of rechecks:** `recertify.load_recert` now answers `FOUND` for a `FOUND` record followed by an `EMPTY` one.\
  Before, the later `EMPTY` won.
- **Unfinished piece checks:** they start again, once, because the code id changes.
- **Merging:** `merge_results.py` keeps the strongest answer from any file, so a later `EMPTY` replaces an undecided one.
- **Checks that stop more often:** `checks/check_results.py` fails when an answer is taken back or contradicted, and `cluster/ledger_archive.py add` reports a record that disagrees.
- **Certificates:** `cluster/certify_rows.py` blocks a row when a recheck names a survivor the ledger does not list.\
  `cluster/generate_certificates.py` reads all saved evidence for every cell it certifies, also what this machine kept without a split file, and stops on a conflict.\
  It reuses an `EMPTY` from the ledger only if that answer counts toward the proof.\
  It also stops on a solution or an unresolved decision in an archived cell, which it counts as completed but does not list.\
  It does not start if an archived cell lacks its summary file, or a summary its cell, and it stops if a file or folder cannot be read.
- **Fields that count:** a ledger survivor is ruled out only by its own `lll_status`, a recheck only by its own `status`.\
  If a record has both and they differ, the stronger answer counts, and it is never `EMPTY`.\
  A field that is there with the value `null` differs from `EMPTY`; only an absent field is ignored.\
  `checks/check_survivors.py` reports such a ledger survivor.
- **Spelling of a recheck:** `cluster/certify_rows.py` stops on a recheck whose `t`, `delta`, `L` or `Q` is not a whole number, such as `"09"`.
- **Archived cells:** the summary file beside each one marks its unresolved decisions, so rechecks and the live view keep them.\
  It also names its solutions, so a recheck of another survivor in the same cell shows in the live view.\
  A summary without either has the same content as before.

## Provenance

This section says what a row checked with the fast walk records, so a later defect can be traced to the rows it touched.\
Each such survivor has an extra field `astra_walk`, in `q_search_results.jsonl`, the ledger archive, the checkpoints and `recert_results.jsonl`.

**No `astra_walk` field means the reference Python walk.**

- **`engine`:** `fast`.
- **`method`:** what settled the survivor: `astra_exact`, `astra_candidates`, `lll` or `astra_unresolved`.
- **`source`:** the first 12 digits of the blob ids of `verify.py` and `verify_fast.py`.\
  They must be the ids in `walk_reviewed.json`, or the row's `EMPTY` does not count.\
  After a new version is pinned, older fast rows stop counting until the list also names their version, which needs a small change to `evidence.py`.
- **`caps`:** `walk` and `late` are the prefix caps, `lll` the node budget; 0 means that step was off.
- **`calls`, `fallbacks`:** walk calls for this survivor, and how many of them were redone by `verify.py`.
- **`errors`:** only if a walk call raised: its cap and the exception.
- **`error`:** only in a search row, if the whole check raised.
- **`unresolved`, `withheld`:** only for an unresolved decision, described next.
- **`scope`:** only in a test-only search run, where it is `test`.\
  Such a row counts for nothing in the ledger, even if its answer is right.

`checks/check_survivors.py` refuses a ledger row whose `astra_walk` is incomplete or does not add up, and `cluster/certify_rows.py` does not count its `EMPTY`.\
A resumable check also has the engine, the walk cap and both blob ids in its fingerprint, so progress made with one walk is never continued with the other.\
Progress of a test run also has the run's id.

## Unresolved decisions

This section is about one rare case: the walk finished, but the direct test of a polynomial it left did not settle.\
An example is an exact count of one root outside the unit circle, which means Pisot, while the numerical root test says no.

- **Reference walk:** the survivor goes on to LLL, whose `EMPTY` is accepted.\
  LLL's last step is the same numerical root test, so it can hide the conflict.\
  This behaviour is unchanged.
- **Fast walk:** no `EMPTY` is accepted for that survivor.\
  It is stored `BUDGET_EXCEEDED` with the method `astra_unresolved`.\
  If LLL then raised, the status is `ERROR`, with the same method.\
  Every reader treats both as undecided.
- **Fast walk in a test run:** the same rule holds.\
  Before this rule a test run said `EMPTY` there, so a comparison with an older run can differ in this one way.
- **What it records:** `unresolved` has the polynomial, its exact count and the numerical answer.\
  `withheld` has the answer that was not accepted.
- **It stays:** nothing but a `FOUND` clears it automatically.\
  It needs a person and an independent check.
- **One order for all readers:** `muse-resume/pipeline/evidence.py` ranks the answers on record for a survivor: `FOUND`, then unresolved, then `EMPTY`, then undecided.\
  Merging, rechecks, the live view, the row certifier and the certificate generator all use it, so the order of files does not matter.
- **When progress is dropped:** a changed setting or a further copy from another node can replace saved progress.\
  `FOUND` and unresolved rows in it first go to `kept_<cell>.jsonl` beside the checkpoints, and the cell's result takes them back in.\
  Before a cell is stored, everything saved for it is read once more, the progress of split or abandoned pieces included.\
  If one of those files is there but cannot be read, the cell is neither stored nor cleaned up: the worker sets it aside, reports it, and goes on with the others.\
  `cluster/ckpt_sync.py` also sends them with the checkpoint, and does not resume a copy made with the other walk.\
  It takes evidence only from a copy that differs in nothing but the walk; a copy of another trace has the same name in the bucket.
- **Known limit:** kept rows are also dropped with a bucket copy of the same trace made under another `ENUM_Q_VERSION`, mode or research switch.\
  This is not worse than before, when no such rows were kept.
- **Conflicts that stop:** `cluster/ledger_archive.py`, `checks/check_results.py` and `cluster/generate_certificates.py` stop when an answer would be lost or two contradict each other.\
  `cluster/certify_rows.py` also blocks a row when a recheck names a survivor the ledger does not list.
- **A walk that raised:** it is recorded in `errors` and excludes nothing.\
  LLL then searches the whole box itself, so its `EMPTY` counts, under the method `lll`.
- **How often:** never seen.\
  None of the 510,855 survivors above took this path, with either walk.

## Before proof use

This section lists the gates between "reviewed" and "counts toward the proof".\
The last ones are open, so results of fast runs still count for nothing.

1. **Done:** the first review's conditions.\
   They are a stricter `compare_walk_runs.py`, a test of the `2**48` constant, a guard on the copied blocks, and a check that the right `verify.py` is loaded.
2. **Done:** the full comparison above, with the long walks and the known-answer controls.
3. **Reviewed, with changes to this document:** the selection, the start-up check, the provenance and the rule for unresolved decisions.\
   `math-fable` approved them at commit `90b5853` in the third review round.\
   ASTRA's final review then asked for three fixes: saved answers of a piece that splits after a restart, evidence without a split file, and reuse of an `EMPTY` that does not count.\
   ASTRA confirmed those three at `bc0b980` and asked for two more: saved files that cannot be read, and archived cells without their summary.\
   Its review of `6128944` then asked for six: three about answers another node saved, one about reading the archive, two about the row certifier.\
   ASTRA confirmed those six at `d9a3639` and asked for one more: answers saved by a node that is behind the copy in the bucket.\
   ASTRA confirmed that one at `7a1ab92`, for uploads that end in order, and asked for two more: uploads of one cell that overlap, and cells that are claimed but not started.\
   ASTRA confirmed those two at `bdb6beda` and approved with changes.\
   The one it requires before a switch is the step about local progress under "First use on proof work".\
   Those changes are made in this document only, and ASTRA has not read them yet.
4. **Done (2026-12-28):** the project owner approved `PISOT_ASTRA_WALK=fast` under `PROOF-PATH`; `cluster/node/run.sh` now defaults proof mode to `PISOT_ASTRA_WALK=fast` (rollback: `PISOT_ASTRA_WALK=python` in `node.env`).
5. **Open each time the walk is switched:** the steps under "First use on proof work" (drain, update, clean local progress before starting `fast` on any node with prior `python` checkpoints).
6. **Open for each new size:** the gate under "First cells at a new size" (`t = 14` reference comparison before fast `t = 14` rows count).

### One walk per queue

All proof nodes of one queue run the same walk, on code that has this setting.\
Change the walk only while the queue is drained: no cell claimed, and no unfinished checkpoint left in the bucket.\
Each node must also start the new walk with clean local progress.\
These are rules for people; no code enforces them.

Without them an unresolved decision, or a `FOUND`, can be missed:

- **Older code:** a node without this setting ignores `walk` and `kept` in the metadata.\
  It would resume a fast copy, drop the kept rows and store `EMPTY`.
- **Lost work:** a node does not resume a copy made with the other walk, so the cell starts afresh.\
  Its saved answers are handed over in both directions.
- **Old local progress:** the walk that made it is not recorded in it, so it can be taken for the new walk's.\
  See "Progress left on a disk" under "Known limits".

### First use on proof work

After the owner's approval, stop every node of the queue, clear old local progress, set `PISOT_ASTRA_WALK=fast` in every `node.env`, and start again.\
In the first run, check that every new survivor has `astra_walk` with 0 fallbacks.\
At `t = 14`, compare with the reference walk before fast rows count.

An empty bucket and no claims do not prove that the nodes have no unfinished work: it can still be on their disks.\
So do steps 3 to 5 on every node, also on one that is powered off now and may join the queue later.\
Going back to `python` takes the same steps.

1. **Drain:** stop every node of the queue and wait until its worker has ended.\
   No cell may be claimed, and every cell with a checkpoint in the bucket must be done.
2. **Update:** every node gets code that has this setting and the hand-over below.
3. **Reconcile:** look for saved answers in the node's `q_search_checkpoint/` folder, its subfolders included.\
   By default it is in `/var/lib/pisot/data`.\
   `grep -rlE 'FOUND|unresolved|pisot_solutions' q_search_checkpoint/` lists the files to read; not every hit is such an answer.\
   Each `FOUND` or unresolved survivor must be in the stored row of its cell, or be recorded for that cell before it counts.\
   If one is missing or a file cannot be read, stop and do not switch.
4. **Set aside:** move that folder to a new name that says which walk made it, and leave an empty one with the same owner in its place.\
   Never delete it: it can hold hours of paid work.
5. **Set the walk:** put `PISOT_ASTRA_WALK=fast` in the node's `node.env`.\
   Use the same value on every node of the queue.
6. **Start one node,** let it finish a cell that has survivors, and check that cell's row before you start the others.\
   Every survivor in it must have `astra_walk` with `engine` `fast` and `fallbacks` 0.\
   A survivor without that field was checked with the reference walk, so old progress was used: stop.\
   Also look for `errors` and `astra_unresolved`; none has been seen so far.
7. **At `t = 14`,** follow "First cells at a new size": reference walk first, then compare every survivor of those cells with both walks.

### Handing a cell over

A cell can pass from node to node before it is finished.\
Whoever takes it next must see every `FOUND` and unresolved row saved for it.

- **What is sent:** `cluster/ckpt_sync.py` lists those rows in the checkpoint's metadata.\
  If the copy in the bucket is further along, it keeps its tarball, hash and progress, and only gets the missing rows.\
  If the local checkpoint cannot be sent, the rows go alone.
- **When:** every `PISOT_CKPT_SYNC_SEC` seconds for active cells, and before a claim is given back for every claimed cell.\
  That includes cells set aside after errors, dropped because a certificate now covers them, or claimed and not started.
- **In what order:** uploads of one cell take turns, and each reads the metadata again before it writes.\
  So an older upload that ends late cannot remove a row.
- **How long:** a node that stops keeps a cell's claim until its uploads have ended.\
  "A stop has no deadline" below says what that can delay.
- **A finished cell is not a hand-over:** a cell can be marked done with a `FOUND` while an older upload of its metadata, without that row, is still under way.\
  The metadata then ends up without it.\
  The stored row is the answer that counts, and it is correct; no node claims a finished cell.

### Known limits

This section lists the cases in which a saved answer or the right label is not kept, and what to do about them.\
None of them is caught by code.

- **Progress left on a disk:** the local split of a cell does not say which walk made it, and the uploader labels it with the node's current walk.\
  ASTRA left an unfinished `B0` split of the reference walk on a node and switched to `fast` with an empty bucket.\
  The old split was uploaded as a fast one, and another fast node resumed it.\
  No answer was wrong, but such rows would mix both walks.\
  This is why step 4 above sets local progress aside.
- **No last upload:** a killed node, a lost connection or claim, a failed upload, or a saved file that cannot be read.\
  Rows saved since the last upload that worked stay on that node, and a failed upload does not keep the claim.\
  Compare its `kept_*.jsonl` and checkpoints by hand before the cell counts.
- **Two owners at once:** the turns hold within one node.\
  If a node loses its claim during an upload, that upload can still overwrite the next owner's.
- **A stop has no deadline:** the worker waits for its uploads, however long they take.\
  Only the wait for an earlier upload, before the final one, writes a warning each minute.\
  The final upload itself, and the wait when the worker closes its upload threads, say nothing.\
  A call that never returns would hold up the next job and the power-off, because `cluster/node/run.sh` and `cluster/node/job_loop.py` wait for the worker.
- **What does limit a stop:** `systemd` kills the worker after 75 seconds, but only when `systemd` stops the service.\
  `boto3` as pinned gives up a call after 15 seconds without contact, and tries twice.\
  The `aws` command gets 300 seconds for each uploaded file.\
  None of these is a limit for the whole stop.\
  A hard deadline would mean ending the worker first, and treating the hand-over as incomplete.\
  A killed worker's claim runs out by itself after 30 minutes.
- **Another search in the same queue:** a full upload replaces a copy made with another trace, `ENUM_Q_VERSION`, mode or research switch, even one that is further along, with its kept rows.\
  Separate searches need separate queues and separate local storage.\
  A cell that is claimed and not started is uploaded without the check that loading it would do.\
  ASTRA forced a split of `ENUM_Q_VERSION` 0 onto a disk, and it replaced a further copy of version 1 with a `FOUND`.\
  The current code writes version 1, so this needs an old or foreign file.
- **Switched off:** with `PISOT_CKPT_SYNC=0` nothing is handed over, so use it only for isolated runs.
- **Piece queue:** it carries no separate evidence between nodes, and is for test runs only.
- **Storage that does not say what is missing:** only the error code `NoSuchKey` counts as "no metadata yet".\
  Amazon S3 gives it for a missing object if the node may list the bucket (`s3:ListBucket`), and `AccessDenied` if it may not.\
  This holds for `boto3` and for the `aws` command.
- **Permission failures:** if the node may not list the queue at all, the worker exits with code 2 at the start, before it claims a cell.\
  If it starts, but reading a cell's metadata is denied or answers a bare 404, it tries three times and sets the cell aside: no wrong row, but no progress either.\
  The bare 404 was tested with a local server and `NoSuchKey` once against the real bucket; `AccessDenied` for a missing object is from Amazon's documentation.

## First cells at a new size

This section is the gate `math-fable` requires before fast rows count at a `t` the comparison has not covered.\
It is a procedure for people; no code enforces it.

1. **Reference first:** run the first `t = 14` cells with the reference walk, as today.
2. **Compare:** run those cells' survivors with each walk through the checker harness, every long walk included.\
   Then run `compare_walk_runs.py --manifest` with a list of exactly those survivors.
3. **Pass:** it exits 0 with 0 fallbacks.
4. **Only then** may fast rows at `t = 14` count.\
   The same holds for each later `t`.

## Later

This section lists what the reviewers asked for once fast rows exist.\
None of it is built.

- **Audit sample:** check again, with the reference walk through the harness, a random 1% of the fast rows of each cell and every `astra_candidates` row.
- **Exceptions:** count the exceptions `_astra_attempt` swallows; each is already recorded in `errors`.
- **Alert:** send a notice for any `fallbacks` above 0.
- **Memory:** measure it on the first long walks at `t = 14`.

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
