# Live settings

A few node settings can be changed from the job list's bucket, so no node has to be touched, updated or restarted.
One command writes the change, and every node that is running picks it up within about `10 s`.
A stopped node picks it up as soon as it starts.

```
python3 cluster/ops/job.py config set PISOT_IDLE_GRACE_SEC=180    # every node
python3 cluster/ops/job.py config set PISOT_IDLE_GRACE_SEC=60 --node aws-east1
python3 cluster/ops/job.py config clear PISOT_IDLE_GRACE_SEC       # back to each node's own value
python3 cluster/ops/job.py config show                             # what is set, and who has applied it
```

## What can be changed

| Setting | Range | Meaning |
|---|---|---|
| `PISOT_IDLE_GRACE_SEC` | 30 to 480 | Seconds an out-of-work node waits before it powers off. |
| `PISOT_JOBS_STAY_FOR_HELD_MIN` | 0 to 120 | Minutes an idle node stays up while other nodes hold the rest of a job. |
| `PISOT_DISK_WARN_PCT` | 1 to 50 | A notice when the data disk has less than this percentage free. |
| `PISOT_STATUS_FULL_SEC` | 10 to 60 | Seconds between full status uploads to the dashboard feed. |
| `PISOT_BARK_TTL_SEC` | 0 to 600 | Seconds before a non-urgent Bark notice is deleted (0 keeps all). |

* **Whole numbers only.** `config set` checks every word before it writes anything; one wrong word writes nothing.
* **When it takes effect:** the grace period at the next countdown, held-cells wait at the next idle round, the disk level at the next check, the status interval at the next upload and the Bark delay at the next notice.
* **Not mid-countdown:** a node already counting down keeps its deadline.
* **Why 30 to 480 for the grace period:** the job loop retries a job after `20 s` (`RETRY_WAIT_SEC`), which must fit inside the grace, and the budget guard's idle backstop is `10 min` after the grace starts, which must outlast it.

## Where it lives and who wins

* **Objects:** `queue/jobs/live/fleet.json` for every node, and `queue/jobs/live/node-<name>.json` for one node.
* **Order:** a node's file wins over the fleet's, and either wins over the node's own `node.env`.
* **Privacy:** the path is under `queue/`, which the bucket refuses to anonymous readers (the `status_*.json` objects are public). The values are plain numbers, never secrets.
* **What the node keeps:** `$DATA/live_settings.json`, written by the job loop every `10 s`. It holds the values that apply, where each came from, anything refused and the ETags read.
* **Who reads it:** `run.sh` (`live_get`), `job_loop.py`, `watch_status.py`, `node_watch.py` and `pisot_ntfy.py`, through `cluster/live_settings.py`.

## Safe by design

* **Nothing set, nothing changes.** With no object, an older node, or no file, every node uses its own value.
* **A value out of range is left out,** with a log line `live setting ...: refused`; the other values in the file still apply.
* **S3 unreadable:** the last file stays for `15 min`, then the node's own values apply again.
* **Test runs and opt-out:** a node with a test overlay (`PISOT_TEST_OVERLAY`) never uses live settings, so a test's own grace stays what `test.sh` set. `PISOT_LIVE_SETTINGS=0` in `node.env` turns it off for one node.
* **A phone notice** (`settings changed`) goes out on every `config set` and `config clear`, like other changes from outside the node.

## What is not here, on purpose

* **Money:** budgets and caps (`PISOT_BUDGET_USD`), power-off switches, `PISOT_CLOUD_STOP`.
* **Code:** `PISOT_REPO_URL`, `PISOT_REF`, the test searcher and verifier. Write access to the bucket would then run code on every node.
* **What the search excludes:** `PISOT_T_MIN`, `PISOT_T_MAX`, `PISOT_CAPS_MODE` and the rest of the proof path (`PROOF-PATH` in `AGENTS.md`).
* **Secrets and identity:** notice topics, keys, tokens, node name, machine type.
* **Boot-time settings** (`PISOT_STARTUP_BENCH`, `PISOT_UP_PUSH`): they are read before the job loop has read S3, so a live value could never reach them.

## Checking and fixing

* **Who has it:** `job.py config show` compares what each node's last report says it applies with what it should. `old code` means the node has not updated yet.
* **On a node:** `python3 /opt/pisot/src/cluster/live_settings.py show`, and `journalctl -u pisot-node | grep 'live setting'` (a line for each change and each refusal).
* **A node that ignores it:** it has no `PISOT_JOBS`, an older commit, a test overlay, `PISOT_LIVE_SETTINGS=0`, or its file is over `15 min` old.
* **Tests:** `python3 -m unittest cluster.test_live_settings -v`.

## Adding a setting

1. Add it to `SCHEMA` in `cluster/live_settings.py` with a range.
2. Make the code that uses it call `live_settings.effective(NAME, default)` when it needs the value, not once at start-up.
3. Add a test that the value follows the live file, and a row to the table above.
4. A setting that touches money, code or the proof path needs approval first (`AGENTS.md`).
