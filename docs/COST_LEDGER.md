# Cost ledger

Every minute a machine is on is recorded with what it cost and what it was doing.\
The totals can then be compared with the provider's bill, so the gap shows up instead of surprising anyone.

This is off by default.\
A node keeps the ledger only when `PISOT_COST_LEDGER` is set in its `node.env`.\
Nothing else changes: `cost_state.json`, the budget guard and the dashboard work as before.

## Turn it on

The ledger is switched on with settings on each node.

```
PISOT_COST_LEDGER=s3://<bucket>/cost     # node.env: record on disk and upload to S3
PISOT_COST_LEDGER=local                  # record on disk only
PISOT_HOURLY_USD=0.60                    # the node's rate; without it every record shows $0
```

Restart the node's service.\
The node needs put on `cost/*` in the bucket.\
Reading the report needs get and list on it.

## What is recorded

A record covers one stretch of one activity.\
It holds the node, the start second, the length, the rate and the dollars (rate × seconds ÷ 3600).

| What | Meaning |
|---|---|
| `proof` or `proof:<job>` | searching for the proof, alone or as a job |
| `test:<run>` | a test run or test job |
| `selftest:<run>` | the power-on self-test |
| `drain` | stopping: pieces saving their place |
| `grace:<why>` | waiting out the grace period before powering off |
| `idle`, `hold` | on with no work; held on purpose |
| `boot` | from power-on until the sidecar started |
| `gap` | on, in the same boot, with no sidecar running |
| `other` | no activity was written |

The time before the sidecar starts is added when it does start, so a machine's minutes are counted from power-on.\
The last seconds before a poweroff can be lost.

## Costs that run while nothing does

Disks, snapshots and the like cost money while a machine is off.\
They are written once a day from a private file, `~/.config/pisot/cost.json`.\
It stays out of git because it names nodes and sizes.

```
{"nodes": {"aws-east1": "aws", "gcs-cent1": "gcp"},
 "standing": [{"name": "aws-east1 disk", "node": "aws-east1", "usd_per_month": 4.0},
              {"name": "snapshots", "cloud": "aws", "usd_per_month": 1.2}]}
```

```
python3 cluster/cost.py standing --uri s3://<bucket>/cost --days 3
```

A day already written is kept.\
Changing the file does not rewrite earlier days.\
The `nodes` map says which cloud each node bills to.

## What the provider billed

- **AWS:** `cost.py billed --cloud aws --days 7 --run` asks Cost Explorer.\
  One call costs about one cent.\
  Without `--run` it only says what it would do.
- **Credits:** the request counts usage only (usage, discounted usage, savings-plan usage).\
  Credits and refunds are left out, so the figure is what was used, not what was paid.
- **Other clouds:** record a figure by hand, with `--cloud gcp --date 2026-12-20 --usd 3.02 --note "console"`.\
  The note and the source are kept.
- **Recent days:** a day is marked estimated when Cost Explorer says so (its `Estimated` flag), and the report lists those days.
- **GCP days:** console days follow Pacific time.\
  Enter figures for the same day boundaries you use for the ledger, or expect a small gap near midnight.

## Read it

These commands show the totals.

```
python3 cluster/cost.py report --uri s3://<bucket>/cost --since 2026-12-20
python3 cluster/cost.py report --json --publish s3://<bucket>/status_cost.json
```

The report gives the total, then cost by node, by activity and by job.\
Against each bill it shows the model for the same days only, and the difference as "unattributed".\
It warns about nodes with no rate, nodes with no cloud, billed days with no standing rows, nodes with no records on a billed day, and records that disagree about the same minute.

The comparison only means something when every node on that cloud has the ledger on and standing rows exist for the days.

## Check it against the older file

This compares the new ledger with the older running total.

```
python3 cluster/cost.py compare --ledger $DATA/cost_ledger.jsonl \
    --cost-state $DATA/cost_state.json --cost-start $DATA/speculative/<run>/cost_start.json
```

Both use the same rate and start together, so they should agree to within a minute of the rate.

## Limits

These are the costs and errors the ledger cannot see.

- **Modelled, not billed:** the rate is a number someone set.\
  Spot prices move, and the ledger does not see them.
- **Not in the ledger:** S3 and transfer costs, and the orchestrator's host.\
  Put those in `standing` if they matter.
- **No budgets yet:** the budget guard still reads `cost_state.json`.\
  Moving it to the ledger comes later.
- **Dashboard:** it reads `status_cost.json` from the status bucket.\
  The bucket serves only `status_*.json` publicly, so the object must have that name.\
  Publish it with `report --publish s3://<status bucket>/status_cost.json`, after `billed`.\
  `cluster/ops/billed_sync.sh` does this on its daily run when `COST_PUBLISH_URI` and `COST_LEDGER_URI` are set.\
  Without them nothing publishes it.
- **Billed per node:** `report --billed-uri s3://<status bucket>/status_billed.json` adds `billed_by_node` to the summary, and `billed_sync.sh` passes it.\
  A cloud with one machine (Google) gives it the whole bill (`basis` is `billed`).\
  AWS names each node itself: the daily request also groups by the `pisot-cluster` tag, and a day on which any cost carries it has `by_node` in `status_billed.json`.\
  On such a day each node gets AWS's figure (`billed_usd`), and the rest of the day (S3, the address, anything untagged) goes to `unattributed`.\
  Any other day, and any other cloud, is shared out by the nodes' modelled time that day, and a node with any such day says `est.`.\
  A billed day with no ledger time is left in `unattributed`, never spread, so days before the ledger started show up there.\
  Nodes are mapped to clouds with the `nodes` setting, or the cluster files and `docs/fleet.json` when that is empty.\
  The tag counts for AWS billing only from the day it was switched on (2026-12-26), so older days stay shared out.\
  Oracle's usage API did not group by the freeform tag, so Oracle stays shared out.
- **Gaps at the edges:** the sidecar belongs to `run.sh`.\
  It misses the time between the last `stop_sidecars` and power-off, and a boot where `run.sh` stops for good.\
  A boot-time unit of its own is planned for a later PR.
- **GCP:** `gs://` ledger URIs are not supported.\
  GCP nodes keep the disk ledger only.
- **Clock steps:** if NTP steps the clock back, that stretch is not counted.\
  A step forward is counted as elapsed time up to the next tick.
- **Not tested against a real account:** the Cost Explorer call and the S3 uploads were tested with stand-ins only.

## S3 cost

One upload a minute per node is about 43,000 requests a month, roughly $0.22 per node at $0.005 per 1,000.\
Reports read one object per node-hour.

## How it is built

These are the files that do the work.

- **`cluster/cost.py`:** the sidecar (`watch`), the daily rows, the billed figures, the report and the check.
- **`cluster/node/run.sh`:** starts the sidecar and writes the activity file `$DATA/activity`.
- **Tests:** `python3 -m unittest cluster.test_cost -v` and `bash cluster/node/test_run.sh`.
