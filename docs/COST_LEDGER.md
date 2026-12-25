# Cost ledger

The cost ledger records every powered-on minute with its rate and activity so modelled spend reconciles directly against cloud bills.\
It is off by default (`PISOT_COST_LEDGER` in `node.env`); `cost_state.json`, budget guards, and the dashboard keep working unchanged.

## Terms

These short names appear in the ledger setup and report commands below.

| Term | Meaning |
| :--- | :--- |
| Sidecar (`cost.py watch`) | Small background process launched by `run.sh` that logs activity stretches once a minute. |
| Standing cost | Daily share of monthly storage/snapshot costs written from `~/.config/pisot/cost.json`. |
| Unattributed spend | Difference between a cloud's real bill and the sum of modelled + standing ledger rows on those billed days. |

## Turn it on

Add these lines to `node.env` and restart `pisot-node.service`.\
Nodes need S3 `PutObject` on `cost/*`, while generating reports needs `GetObject` and `ListBucket`.

```bash
PISOT_COST_LEDGER=s3://<bucket>/cost     # record on disk and upload to S3
PISOT_COST_LEDGER=local                  # record on disk only
PISOT_HOURLY_USD=0.60                    # node rate; if omitted every record logs $0
```

## What is recorded

Each record stores one stretch of one activity: node name, start second, duration, rate, and dollars (`rate * seconds / 3600`).\
Startup time before the sidecar boots is backfilled on launch; the final few seconds before poweroff can be lost.

| Activity label | Meaning |
| :--- | :--- |
| `proof` or `proof:<job>` | Proof search, standalone or as a queued job. |
| `test:<run>` | Test run or test job. |
| `selftest:<run>` | Power-on self-test. |
| `drain` | Graceful shutdown checkpointing in-flight pieces. |
| `grace:<why>` | Idle grace period before poweroff. |
| `idle`, `hold` | Powered on with no work, or held intentionally. |
| `boot` | Time from power-on until the sidecar started. |
| `gap` | Time on in the same boot with no sidecar running. |
| `other` | No activity tag was written. |

## Standing costs (when machines are off)

Disks, snapshots, and other always-on charges are logged once a day from a private local file (`~/.config/pisot/cost.json`, kept out of git because it names nodes and sizes).\
Already-written days are never overwritten by later edits; `nodes` maps each node to its cloud.

```json
{"nodes": {"aws-east1": "aws", "gcs-cent1": "gcp"},
 "standing": [{"name": "aws-east1 disk", "node": "aws-east1", "usd_per_month": 4.0},
              {"name": "snapshots", "cloud": "aws", "usd_per_month": 1.2}]}
```

```bash
python3 cluster/cost.py standing --uri s3://<bucket>/cost --days 3
```

## Recording provider bills

Feed real cloud totals into the ledger so reports can measure unattributed gaps.

| Source | Command / rule | Notes |
| :--- | :--- | :--- |
| AWS Cost Explorer | `cost.py billed --cloud aws --days 7 --run` | `~$0.01`/call; dry-runs without `--run`. Counts gross usage only (excludes credits/refunds); flags recent days marked `Estimated`. |
| Other clouds (manual) | `cost.py billed --cloud gcp --date 2026-12-20 --usd 3.02 --note "console"` | Preserves note and source. GCP console days use Pacific time — match day boundaries or expect small midnight drift. |

## Reading and publishing reports

Run `cost.py report` to inspect totals by node, activity, job, and cloud bill comparison.\
Comparisons are meaningful only when every node on that cloud runs the ledger and standing rows exist for the billed days.

```bash
python3 cluster/cost.py report --uri s3://<bucket>/cost --since 2026-12-20
python3 cluster/cost.py report --json --publish s3://<bucket>/cost_summary.json
```

The report flags missing rates, unmapped nodes, billed days without standing rows, nodes silent on a billed day, and conflicting records for the same minute.

## Cross-checking against `cost_state.json`

Verify that the new ledger matches the legacy running counter (should agree within 1 minute of the hourly rate):

```bash
python3 cluster/cost.py compare --ledger $DATA/cost_ledger.jsonl \
    --cost-state $DATA/cost_state.json --cost-start $DATA/speculative/<run>/cost_start.json
```

## Limits and cost

Keep these boundaries in mind when reading ledger output.

| Item | Detail |
| :--- | :--- |
| Modelled rates | Uses static `PISOT_HOURLY_USD` and does not track live Spot price swings. |
| Excluded infra | S3 requests, egress, and orchestrator host are absent unless added under `standing`. |
| Budget guard | Still reads `cost_state.json` (ledger migration is future work). |
| Dashboard publish | Dashboard reads public `cost_summary.json` from the status bucket; publishing is manual (`report --publish`). |
| Edge gaps | Sidecar belongs to `run.sh`, so it misses time after `stop_sidecars` and boots where `run.sh` never starts (boot-time unit planned). |
| GCP storage | `gs://` ledger URIs are unsupported; GCP nodes log locally only. |
| Clock steps | Backward NTP steps are skipped; forward steps count up to the next tick. |
| S3 overhead | 1 upload/min per node ≈ 43,000 PUTs/mo (`~$0.22`/node/mo); reports read 1 object per node-hour. |
| Real-account testing | Cost Explorer and S3 uploads were tested with stand-ins only. |

## Implementation and tests

| File / command | Role |
| :--- | :--- |
| `cluster/cost.py` | Sidecar (`watch`), standing rows, billed ingestion, report, and compare tool. |
| `cluster/node/run.sh` | Starts `cost.py watch` and updates `$DATA/activity`. |
| Tests | `python3 -m unittest cluster.test_cost -v` and `bash cluster/node/test_run.sh`. |
