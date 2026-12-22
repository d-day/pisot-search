# Test runs

A test run does real work on real nodes and counts toward nothing. Use one to try a
changed enumerator or verifier, work stealing, the subtask timer, or the dashboard.

It is the `speculative` mode of `cluster/node/run.sh`. There is no third mode.

## On your own PC

`cluster/ops/test.sh` starts and ends a run on this machine's node (`PROVIDER=local`). It
costs nothing and starts no cloud machine. In WSL, from `cluster/ops/`:

```
./test.sh local-pc start --t 11 --kind verification --by Drew   # the node must be stopped
./test.sh local-pc wait                                         # progress, until it is complete
./test.sh local-pc end                                          # drain if needed, put the node back
```

* **Settings:** the run's settings come from the cluster file plus the options, in
  `~/.pisot/test.env`. They override `~/.pisot/node.env`, which is not edited, until `end`
  removes them. `start.sh local-pc` before `end` resumes the run.
* **Code:** `start` first updates the node to `PISOT_REF`. It refuses if the code is still too
  old to know test runs, because such code would do the cells as proof work.
* **Alone:** the node uses no S3 queue unless you add `--shared`.
* **Keep `wait` open:** WSL shuts down, and stops the node with it, when nothing in it is open.
  Nothing is lost; `start.sh local-pc` resumes.
* **Dashboard:** the cluster file needs `PISOT_STATUS_S3_URI` ending in `/status_local_pc.json`.

`end` prints the command that checks the results.

## On any other node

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

### The local PC

The local node is drawn as `LOCAL`, in violet, with its own card, sparkline and event marker.

* It is on the page while its feed is live and for one hour after its last update. The rest of
  the time the page looks as if it did not exist.
* Its speed counts in Combined Speed. It is left out of Bench & ETA, which projects the rented
  machines.

## Check the results

```
python3 analysis/check_test_run.py --run-dir <node 1 folder> --run-dir <node 2 folder> \
    --feed <status feed json>
```

It checks that every cell was done, that the answers match the committed ledger, and that the
feed showed the same thing. To compare a changed enumerator with an earlier run, pass that
run's results as `--ledger` with `--strict`.
