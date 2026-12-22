# Test runs

A test run does real work on real nodes and counts toward nothing. Use one to try a
changed enumerator or verifier, work stealing, the subtask timer, or the dashboard.

It is the `speculative` mode of `cluster/node/run.sh`. There is no third mode.

## Start one

Set these in `node.env` while the node is stopped, then start it:

```
PISOT_MODE=speculative
PISOT_SPECULATIVE_RUN_ID=t10-steal-1
PISOT_T_MIN=10
PISOT_T_MAX=10
PISOT_SUB_TIMEOUT=2
```

Nodes with the same run id share the cells, claim them and steal from each other as in the
real search. They need the same `PISOT_S3_QUEUE`, or the same `PISOT_TEST_QUEUE`.

To run again from zero, use a new run id. The same id resumes.

| Line | Good for |
|---|---|
| t=9 | the fastest full line; use a 1-2 s timer to see splits |
| t=10 | uneven cells, so stealing and splitting happen |
| t=11 | harder verifier work |

`docs/SMOKE_TESTS.md` has the measured cost of each.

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

A `TEST` row under the normal one. It is drawn by the same code, so colors, exclusions,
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
