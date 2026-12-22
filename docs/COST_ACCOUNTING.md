# Cost accounting: modelled spend is not the bill

The dashboard's run-cost numbers are a model, not a measurement. On 2026-12-22 the model said $28.27 total while AWS alone had billed $38.39. This document records how the model works, where the $13.07 AWS gap most likely sits, and how to keep the two numbers reconciled.

## How modelled spend is computed

- **Per node:** `watch_status.py` multiplies its own elapsed time by a fixed `PISOT_HOURLY_USD` from the node's config. It adds the result to `cum_usd` in `cost_state.json`, which survives restarts on the same disk.
- **Per service:** the dashboard sums `cum_usd` over the service's feeds. The KPI sums the services.
- **Budget guard:** `cluster/gcp_budget_guard.py` uses the same rate times a 1.35 safety multiplier for its cap. The dashboard does not apply that multiplier.
- **Burn rate:** `watch_status.py` now publishes `hourly_usd` in its feed and pulse. The dashboard sums it over live feeds only, and warns when live nodes have no active work.

## What the model excludes

- **Disk and address:** a 100 GB gp3 volume is about $0.011/h and a public IPv4 address $0.005/h. Neither is in the instance price, so neither was in the model.
- **Stopped machines:** a stopped instance bills no compute, but its volume (and any retained snapshots) keep billing. The model counts nothing while `watch_status` is not running.
- **Unwatched time:** provisioning, benchmarks, and any period where the machine ran but the node agent did not. The model only counts `watch_status` elapsed time.
- **Lost cost state:** a redeployed node starts at $0 unless `cost_state.json` is restored from the unwind archive. Spend by terminated predecessors then vanishes from the model, not from the bill.
- **Storage and transfer:** S3 requests and storage, snapshot storage, and data transfer out. Each is small here; together they are not zero.
- **Spot movement:** `PISOT_HOURLY_USD` is fixed at deploy time. Spot prices move, and on-demand time (if any) bills at $1.428/h for `c7i.8xlarge`, roughly triple the modelled rate.

## The 2026-12-22 reconciliation

Feeds read at about 18:10 EST, minutes after the screenshot. Session rate is `est_usd` over session elapsed; average rate is `cum_usd` over cumulative elapsed.

| Node | Modelled | Modelled hours | Avg $/h | Session $/h |
|---|---:|---:|---:|---:|
| AWS-E1 (`c7i.8xlarge`, us-east-1) | $10.80 | 21.0 | 0.51 | 0.65 |
| AWS-E2 (`c7i.8xlarge`, us-east-2) | $12.77 | 31.9 | 0.40 | 0.40 |
| AWS-W2 (`c7i.8xlarge`, us-west-2) | $1.76 | 2.9 | 0.60 | 0.60 |
| **AWS modelled** | **$25.32** | **55.9** | | |
| GCP (`c4-highcpu-32`, us-central1) | $3.02 | 6.7 | 0.45 | 0.45 |
| **Total modelled** | **$28.34** | | | |
| **AWS billed** (console, credits used) | **$38.39** | | | |
| **AWS gap** | **$13.07** | | | |

Billed AWS is 52% above modelled AWS. GCP billed was not read, so the true total gap is larger than $13.07.

## Where the gap most likely sits, ranked

1. **Uncounted machine time and lost cost state (largest, unproven).** Repricing the counted AWS hours at the session rates above adds only about $2.85 (E1's early hours at $0.40 instead of $0.65). The remaining roughly $10 is about 17 node-hours at $0.60/h that the model never saw, or about 10 hours billed on-demand instead of Spot. E1 and W2 were terminated on 2026-12-20 with $2.83 and $3.03 modelled spend; if either redeploy did not restore `cost_state.json`, that spend is in the bill but not the model. W2's feed (2.9 cumulative hours) is consistent with a reset or a very recent redeploy.
2. **Stale fixed rates (about $2.85 on counted hours).** Every AWS example config carried `PISOT_HOURLY_USD=0.40`. Observed Spot for `c7i.8xlarge` around 2026-12-20 was about $0.61 in us-east-1, $0.37 in us-east-2, and $0.51–0.69 in us-west-2, against $1.428 on-demand. The example configs now carry region rates plus disk and IPv4, with a note to set the rate from the price at deploy time.
3. **Disk, IPv4, snapshots (about $0.90 on counted hours, plus stopped time).** About $0.016/h per AWS node over 55.9 modelled node-hours. Retained EBS snapshots and stopped-node volumes add a slow drip the model never sees.
4. **S3 and transfer (small, unmeasured).** Status uploads, queue polling, shadow-ledger egress, and dashboard reads. Expected to be cents to low dollars; only Cost Explorer can say.

None of this is proven line-by-line. The static dashboard cannot fetch billed cost, so the proof step is manual (below).

## The idle bleed, going forward

At the screenshot the fleet was 4 live nodes, 128 vCPUs, 0 active, about 0% CPU. Modelled burn was $0.65 + $0.40 + $0.60 + $0.45 = **$2.10/h, about $50/day**, before disk and IPv4. The KPI now shows that burn rate and flags it as idle burn when no work is active.

## Keeping modelled and billed reconciled

- **Record billed spend:** update `docs/cost_reconciliation.json` by hand from each provider's console, with the date read. The dashboard shows billed minus modelled per service; it never invents a billed figure.
- **Read the delta honestly:** modelled spend keeps growing after the recorded date, so a shrinking delta is not proof the model improved. Re-record billed spend before drawing conclusions.
- **Set rates at deploy:** `cluster/ops/deploy.sh` prints the current Spot price. Put that price, plus about $0.016/h for disk and IPv4, in the cluster file's `PISOT_HOURLY_USD`.
- **Restore cost state on redeploy:** `cost_state.json` is part of the unwind archive (see `docs/CONTROL_SUMMARY.md`). Restoring it is what keeps predecessor spend in the model.
- **Caps stay per service:** `PISOT_SERVICE_BUDGET_USD` gates the dashboard budget bar per service, as before. This change does not alter cap semantics or values.

## Manual checks for Drew (recommendations only)

- **Cost Explorer by service and usage type:** EC2 Spot vs on-demand hours, EBS volumes, snapshots, public IPv4, S3. This splits the $13.07 into the ranked causes above.
- **Check for on-demand time:** any `c7i.8xlarge` hours not labelled Spot would explain the gap fastest.
- **Check retained storage:** unattached volumes, the 4 retained snapshots, and any Elastic IPs.
- **Decide on the idle fleet:** 4 nodes at $2.10/h modelled with no active work. Stopping them is an ops decision; nothing here stops anything.
