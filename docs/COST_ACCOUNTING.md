# Cost accounting: modelled spend is not the bill

Dashboard run-cost figures are a model (runtime × fixed hourly rate), not a cloud bill.\
On `2026-12-22`, the model read `$28.27` total while AWS alone had billed `~$38.4`; this note explains the model, locates the confirmed AWS gap, and records how to keep both numbers reconciled.

## Terms

These short names separate modelled estimates from billed charges below.

| Term | Meaning |
| :--- | :--- |
| `cum_usd` | Running modelled spend persisted in `cost_state.json` on a node's disk. |
| Unwind archive | Saved copy of a node's `data/` directory (including `cost_state.json`) taken before retiring or redeploying it. |
| Standing cost | Storage and snapshot charges that keep accruing while machines are stopped. |
| Idle burn | Modelled hourly cost of machines that are powered on with zero active search tasks. |

## How modelled spend is computed

Each node tracks its own modelled runtime cost independently; the dashboard sums those feeds.

| Component | Formula / source |
| :--- | :--- |
| Per node (`watch_status.py`) | Multiplies elapsed watch time by fixed `PISOT_HOURLY_USD` and accumulates into `cum_usd` in `cost_state.json`. |
| Per service & KPI | Dashboard sums `cum_usd` over each service's feeds, then sums services. |
| Budget guard (`cluster/gcp_budget_guard.py`) | Applies a `1.35×` safety multiplier to the same rate (not shown on the dashboard). |
| Live burn rate | `watch_status.py` publishes `hourly_usd`; dashboard sums live feeds and flags idle burn when nothing is active. |

## What the model excludes

Six real-world charges never enter `watch_status.py`.

| Missing cost | Why it diverges |
| :--- | :--- |
| Disk and IPv4 | A 100 GB `gp3` volume (`~$0.011/h`) and public IPv4 (`$0.005/h`) are outside instance price. |
| Stopped machines | Stopped instances stop billing compute, but attached volumes and snapshots keep billing while `watch_status.py` is off. |
| Unwatched time | Provisioning, benchmarks, and any period when the machine ran without the node agent. |
| Lost cost state | Redeploying without restoring `cost_state.json` resets modelled spend to `$0`, erasing predecessor spend from the dashboard. |
| Storage and transfer | S3 requests, snapshot storage, and egress are small individually but nonzero together. |
| Spot drift | `PISOT_HOURLY_USD` is fixed at deploy time, while real Spot prices move in both directions. |

## The `2026-12-22` reconciliation (confirmed)

Modelled feeds were read around 18:10 EST; AWS Cost Explorer gross figures for Dec 1–22 (refreshed 18:34 EST) showed `$38.35` gross, `$38.38` credits applied, and `−$0.04` net (the `$38.39` "credits used" read earlier differed only by timing/rounding).

| Node | Modelled | Modelled h | Billed Spot h | Billed Spot $ | Avg billed $/h |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `AWS-E1` (`c7i.8xlarge`, `us-east-1`) | `$10.80` | 21.0 | 20.568 | `$12.70` | `$0.617` |
| `AWS-E2` (`c7i.8xlarge`, `us-east-2`) | `$12.77` | 31.9 | 36.919 | `$13.81` | `$0.374` |
| `AWS-W2` (`c7i.8xlarge`, `us-west-2`) | `$1.76` | 2.9 | 19.799 | `$10.06` | `$0.508` |
| **AWS modelled / billed gross** | **$25.32 / $38.35** | 55.9 | 77.286 | `$36.57` | — |
| `GCP` (`c4-highcpu-32`, `us-central1`) | `$3.02` | 6.7 | — | Not read | — |
| **Total modelled** | **`$28.34`** | — | — | — | — |
| **AWS gap (billed gross − modelled)** | **`$13.03`** | — | — | — | — |

Billed AWS was ~51% above modelled AWS; GCP billed was unread, so total fleet gap exceeded `$13.03`.

AWS gross by service: EC2 compute `$36.58`, EC2-Other `$1.13` (EBS `$0.99`, snapshots `$0.09`), VPC/IPv4 `$0.43` (87.986 address-hours), S3 `$0.18`, transfer `$0.04`.\
Daily UTC gross: Dec 20 `$12.46`, Dec 21 `$21.00`, Dec 22 `$4.88` (zero on-demand `c7i.8xlarge` hours; `$0.01` small Explore-AWS usage).

## Where the gap sat (confirmed)

Decomposing the `$13.07` gap against credits used accounts for `$12.99` (remainder is rounding/timing).

| # | Cause | Impact | Verdict & evidence |
| :--- | :--- | :--- | :--- |
| 1 | Uncounted machine hours | `~+$12.0` | **Confirmed (largest):** 77.286 billed Spot h vs 55.9 modelled (`W2`: 19.799 vs 2.9 h, `+$10.25`; `E2`: 36.919 vs 31.9 h, `+$2.01`; `E1`: `−0.43 h`) from lost `cost_state.json` / unwatched predecessor time before Dec 20 redeploys. |
| 2 | Fixed-rate error | `~−$0.8` | **Mostly refuted:** `E1` was understated (`$0.51` vs `$0.617`, `+$2.12`), while `E2` (`$0.374` vs `$0.40`) and `W2` (`$0.508` vs `$0.60`) billed cheaper, saving `~$2.9`. |
| 3 | Unmodelled infrastructure | `+$1.51` | **Confirmed:** EBS volumes (`$0.99`), snapshots (`$0.09`), public IPv4 (`$0.43`). |
| 4 | S3 and data transfer | `+$0.22` | **Confirmed:** S3 requests (`$0.18`), data transfer (`$0.04`). |
| 5 | On-demand hours | `$0.00` | **Refuted:** zero on-demand `c7i.8xlarge` hours. |

Example cluster configs now carry trailing billed Spot averages plus `~$0.016/h` for disk and IPv4 (`east1`: `0.63`, `east2`: `0.39`, `west2`: `0.52`); still update `PISOT_HOURLY_USD` from the live Spot price at deploy time.

## The idle bleed going forward

At the screenshot, 4 live nodes (128 vCPUs) sat at ~0% CPU burning `$2.10/h` (`~$50/day`).\
By evening only `aws-east2` remained running (`~$0.41/h` modelled) while `aws-east1` and `aws-west2` stayed stopped on persistent Spot.

Three 100 GiB `gp3` volumes (`~$24/mo`) and 8 snapshots (`~$2.40/mo`, zero unattached volumes) still drip continuously; provider cards now flag idle burn explicitly.

## Keeping modelled and billed reconciled

| Practice | How |
| :--- | :--- |
| Record billed spend | Use [`docs/COST_LEDGER.md`](COST_LEDGER.md): run `cost.py billed`, then `cost.py report --publish`; dashboard compares over billed days only and marks incomplete comparisons with `?`. |
| Set deploy-time rate | Add `~$0.016/h` (disk + IPv4) to the live Spot price printed by `cluster/ops/deploy.sh` in `PISOT_HOURLY_USD`. |
| Restore `cost_state.json` | Restore from unwind archive on redeploy ([`docs/CONTROL_SUMMARY.md`](CONTROL_SUMMARY.md)) so predecessor spend stays visible. |
| Keep per-service caps | `PISOT_SERVICE_BUDGET_USD` continues to gate each service's dashboard budget bar unchanged. |

## Remaining manual items (recommendations only)

| Item | Action for operator |
| :--- | :--- |
| GCP reconciliation | Record GCP billed spend via `cost.py billed --cloud gcp`. |
| Retained storage | Decide whether to keep or delete 8 snapshots (`~$2.40/mo`) and stopped volumes (`~$24/mo`); deleting affects checkpoints. |
| AWS root security | Register MFA on the AWS root user (currently email codes). |
