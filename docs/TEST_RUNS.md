# Test runs

A test run does real work on real nodes and counts toward nothing. Use one to try a
changed enumerator or verifier, work stealing, the subtask timer, or the dashboard.

It is the `speculative` mode of `cluster/node/run.sh`. There is no third mode.

## Start one

Set these in `node.env` while the node is stopped, then start it:

```
PISOT_MODE=speculative
PISOT_SPECULATIVE_RUN_ID=t10-steal-1
PISOT_TEST_KIND=smoke
PISOT_TEST_BY=Drew
PISOT_T_MIN=10
PISOT_T_MAX=10
PISOT_SUB_TIMEOUT=2
```

Nodes with the same run id share the cells, claim them and steal from each other as in the
real search. They need the same `PISOT_S3_QUEUE`, or the same `PISOT_TEST_QUEUE`.

`PISOT_TEST_KIND` (`smoke`, `benchmark`, `verification`, `eta`) and `PISOT_TEST_BY` only
label the run on the dashboard.

Runs with different ids are separate, so several can go at once on different nodes, also
on the same t. A node works on one run at a time.

To run again from zero, use a new run id. The same id resumes.

| Line | Good for |
|---|---|
| t=9 | the fastest full line; use a 1-2 s timer to see splits |
| t=10 | uneven cells, so stealing and splitting happen |
| t=11 | harder verifier work |

`docs/SMOKE_TESTS.md` has the measured cost of each.

## Power-on self-test (POST)

A node can test itself when it powers on, before it does any search work. Set `PISOT_POST` in
`node.env`; it is off by default.

| `PISOT_POST` | Covers |
|---|---|
| `fast` | t=8-9, the cells the search covers |
| `long` | t=8-10, every cell, the excluded ones too |

* `PISOT_POST_T_MAX` (8 to 11) stops either one at another line.
* It is a test run on that node alone, so it shows on the dashboard as a "Fast self-test" or
  "Long self-test" with its own row and box.
* When it finishes, `check_test_run.py` compares its answers with the committed ledger. In
  excluded cells, which mostly have no ledger row, a FOUND survivor fails the test.
* **Pass:** the node goes on to its normal work. The test runs once per boot and code version.
* **Fail:** the node does no search work, sends `self-test failed` and powers off after the
  grace period. The evidence stays in `$DATA/speculative/post-.../`, with the check in `check.txt`.
* A held node (`PISOT_HOLD=1`) runs the test too, and stays up whatever the result.

## What keeps it apart from the proof

| | Proof | Test run |
|---|---|---|
| Results, checkpoints, events, `job_done` | `$DATA/` | `$DATA/speculative/<run id>/` |
| Queue | `PISOT_S3_QUEUE` | `<PISOT_S3_QUEUE>/test-runs/<run id>` |
| Event egress | `shadow/<shard>/` | `shadow/test-<run id>-<shard>/` |
| Status feed | the usual fields | a separate `test_run` block |

`worker.py --test-run` refuses any results file, checkpoint folder or queue that is not named
after the run. Without `--test-run` it refuses a test queue, whose done markers would make
the proof skip cells.

## What the dashboard shows

A `TEST 1` row under the normal one, for each t of the run. A second run at the same time is
`TEST 2`, in its own color. Each run also has a Testing Checkpoints box, with what kind of
test it is, its rows again, the cells it is working on and its own event counts. Production
Checkpoints and the counts under the heatmap are proof work only.

A row is drawn by the same code, so colors, exclusions,
undecided spots and % work the same way.

* The cells come from the list the worker wrote to `run.json`. Excluded cells are the ones the
  run really leaves out.
* A cell has the color of the node working on it, and turns green when any node finishes it.
* Normal rows and proof totals do not change. Speed, cost and active cells include the test,
  because the node really is busy.
* The row goes away 30 s after the last cell finishes, or as soon as no node is working on
  the run (failed, stopped, offline).

## Check the results

```
python3 analysis/check_test_run.py --run-dir <node 1 folder> --run-dir <node 2 folder> \
    --feed <status feed json>
```

It checks that every cell was done, that the answers match the committed ledger, and that the
feed showed the same thing. To compare a changed enumerator with an earlier run, pass that
run's results as `--ledger` with `--strict`.
