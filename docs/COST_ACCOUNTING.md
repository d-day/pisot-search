# Cost accounting: modelled spend is not the bill

The dashboard's run-cost numbers are a model, not a measurement.\
On 2026-12-22 the model said $28.27 total while AWS alone had billed about $38.4.\
This document records how the model works, where the AWS gap actually sat (confirmed against Cost Explorer the same evening), and how to keep the two numbers reconciled.

## How modelled spend is computed

The dashboard's cost is an estimate: hours run times an hourly price.

- **Per node:** `watch_status.py` multiplies its own elapsed time by a fixed `PISOT_HOURLY_USD` from the node's config.\
  It adds the result to `cum_usd` in `cost_state.json`, which survives restarts on the same disk.
- **Per service:** the dashboard sums `cum_usd` over the service's feeds.\
  The KPI sums the services.
- **Budget guard:** `cluster/gcp_budget_guard.py` uses the same rate times a 1.35 safety multiplier for its cap.\
  The dashboard does not apply that multiplier.
- **Burn rate:** `watch_status.py` now publishes `hourly_usd` in its feed and pulse.\
  The dashboard sums it over live feeds only, and warns when live nodes have no active work.

## What the model excludes

Some real costs are missing from that estimate.

- **Disk and address:** a 100 GB gp3 volume is about $0.011/h and a public IPv4 address $0.005/h.\
  Neither is in the instance price, so neither was in the model.
- **Stopped machines:** a stopped instance bills no compute, but its volume (and any retained snapshots) keep billing.\
  The model counts nothing while `watch_status` is not running.
- **Unwatched time:** provisioning, benchmarks, and any period where the machine ran but the node agent did not.\
  The model only counts `watch_status` elapsed time.
- **Lost cost state:** a redeployed node starts at $0 unless `cost_state.json` is restored from the unwind archive. Spend by terminated predecessors then vanishes from the model, not from the bill.
- **Storage and transfer:** S3 requests and storage, snapshot storage, and data transfer out.\
  Each is small here; together they are not zero.
- **Spot movement:** `PISOT_HOURLY_USD` is fixed at deploy time.\
  Spot prices move, so a fixed rate drifts from the billed average in either direction.

## The 2026-12-22 reconciliation (confirmed)

Modelled feeds read at about 18:10 EST, minutes after the screenshot.\
Billed figures are the December bill (estimated, in progress) from Cost Explorer / Billing, refreshed 18:34 EST the same day: gross $38.35 for Dec 1–22, credits applied $38.38, net −$0.04. The $38.39 "credits used" read earlier that evening and the $38.35 gross differ by timing/rounding; the delta below uses the gross figure.

| Node | Modelled | Modelled hours | Billed Spot hours | Billed Spot $ | Avg billed $/h |
|---|---:|---:|---:|---:|---:|
| AWS-E1 (`c7i.8xlarge`, us-east-1) | $10.80 | 21.0 | 20.568 | $12.70 | 0.617 |
| AWS-E2 (`c7i.8xlarge`, us-east-2) | $12.77 | 31.9 | 36.919 | $13.81 | 0.374 |
| AWS-W2 (`c7i.8xlarge`, us-west-2) | $1.76 | 2.9 | 19.799 | $10.06 | 0.508 |
| **AWS modelled / billed gross** | **$25.32 / $38.35** | 55.9 | 77.286 | $36.57 | |
| GCP (`c4-highcpu-32`, us-central1) | $3.02 | 6.7 | — | not read | |
| **Total modelled** | **$28.34** | | | | |
| **AWS gap (billed gross − modelled)** | **$13.03** | | | | |

Billed AWS is about 51% above modelled AWS.\
GCP billed was not read, so the true total gap is larger than $13.03.

Billed gross by service: EC2 compute $36.58, EC2-Other $1.13 (EBS volumes $0.99, snapshots $0.09), VPC/public IPv4 $0.43 (87.986 address-hours), S3 $0.18 (requests), data transfer $0.04. Daily gross (UTC): Dec 20 $12.46, Dec 21 $21.00, Dec 22 $4.88.\
There was no on-demand `c7i.8xlarge` time at all — the only on-demand compute was $0.01 of small-instance Explore-AWS test usage.

## Where the gap sat, confirmed

Decomposing the $13.07 gap against the earlier credits-used figure explains about $12.99 of it; the residual is rounding/timing.

1. **Uncounted machine hours (confirmed, largest, about +$12.0).** AWS billed 77.286 Spot node-hours; the model counted 55.9. W2 alone billed 19.799 h against 2.9 modelled (+16.9 h, about +$10.25 at modelled rates) and E2 billed 36.919 h against 31.9 (+5.0 h, about +$2.01); E1 modelled slightly *more* hours than billed (−0.43 h). This is the lost-cost-state / unwatched-time mechanism: predecessor spend from before the Dec 20 terminations and redeploys is in the bill but not in any feed's `cum_usd`. W2's 2.9 cumulative modelled hours against 19.8 billed is the clearest case.
2. **Rate error (net about −$0.8, mostly refuted as a cause).** Only E1's rate was understated (modelled avg $0.51/h vs $0.617 billed, about +$2.12 on billed hours).\
   E2 and W2 actually billed *cheaper* than modelled ($0.374 vs $0.40; $0.508 vs $0.60), clawing back about $2.9. Stale fixed rates were not the bleed; if anything the model overpriced two of three regions.
3. **Unmodelled infrastructure (confirmed, $1.51).** EBS volumes $0.99 + snapshots $0.09 + public IPv4 $0.43.
4. **S3 and transfer (confirmed, $0.22).** S3 requests $0.18, data transfer $0.04.
5. **On-demand time (refuted).**\
   Zero on-demand `c7i.8xlarge` hours.\
   The ~10 h on-demand alternative explanation is dead.

The example cluster configs now carry rates from the billed Spot averages plus about $0.016/h disk/IPv4 (east1 0.63, east2 0.39, west2 0.52). Those are trailing averages, not a promise: set `PISOT_HOURLY_USD` from the Spot price at deploy time, as the config comments say.

## The idle bleed, going forward

At the screenshot the fleet was 4 live nodes, 128 vCPUs, 0 active, about 0% CPU — modelled burn $2.10/h, about $50/day.\
By the Cost Explorer check later that evening the picture had changed: only the us-east-2 node was running; the us-east-1 and us-west-2 nodes were stopped (persistent Spot requests), each keeping its 100 GiB gp3 volume.\
Current burn is therefore about **$0.41/h modelled**, not $2.10/h.\
The stopped side still drips: three 100 GiB volumes are about $24/month and 8 retained snapshots about $2.40/month whether anything runs or not.\
No unattached volumes were found.\
Each provider card shows its live burn and flags it as idle burn when no work is active, so a return to the screenshot state is visible immediately.

## Keeping modelled and billed reconciled

These habits keep the estimate close to the real bill.

- **Record billed spend:** use the cost ledger (`docs/COST_LEDGER.md`): `cost.py billed` for the figures, then `cost.py report --publish`.\
  The dashboard shows bill minus model over the billed days only, and marks an incomplete comparison with "?".
- **Set rates at deploy:** `cluster/ops/deploy.sh` prints the current Spot price.\
  Put that price, plus about $0.016/h for disk and IPv4, in the cluster file's `PISOT_HOURLY_USD`.
- **Restore cost state on redeploy:** `cost_state.json` is part of the unwind archive (see `docs/CONTROL_SUMMARY.md`).\
  Restoring it is what keeps predecessor spend in the model — the confirmed $12 above is what skipping it costs in visibility.
- **Caps stay per service:** `PISOT_SERVICE_BUDGET_USD` gates the dashboard budget bar per service, as before.\
  This change does not alter cap semantics or values.

## Remaining manual items (recommendations only)

These jobs are still left for a person to decide on.

- **Record GCP billed spend** with `cost.py billed --cloud gcp`; it is the one service still unreconciled.
- **Decide on retained storage:** 8 snapshots (~$2.40/month) and the stopped nodes' volumes (~$24/month for all three) bill regardless of work.\
  Deleting snapshots or volumes is an ops decision with checkpoint implications; nothing here deletes anything.
- **Register MFA** on the AWS root user; sign-in currently relies on email codes.
