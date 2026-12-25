# Billed cost on the dashboard

The dashboard originally showed only modelled dollars (elapsed time × fixed hourly rate), which read `$28` on `2026-12-22` while AWS had billed `$38` ([`docs/COST_ACCOUNTING.md`](COST_ACCOUNTING.md)).\
This feature publishes real cloud bills so the dashboard displays billed spend beside modelled spend.

Status: AWS checked against the real account; Google awaits billing export rows; Oracle reached the API with no usage rows yet.

## Terms

These billing words appear in the setup steps and limits below.

| Term | Meaning |
| :--- | :--- |
| Modelled spend | Estimated cost computed from node runtime × fixed `PISOT_HOURLY_USD`. |
| Billed spend (before credits) | Raw cloud usage charges before promotional credits are subtracted (what burns the `$200` AWS and `$300` Google/Oracle caps). |
| Cost Explorer | AWS billing API (`~$0.01` per request) queried once daily for usage totals. |
| Status bucket | Publicly readable S3 bucket serving `status_*.json` feeds to `docs/dashboard.html`. |

## What you will see

The dashboard displays real billed totals alongside live modelled rates so stale bills never hide active burn.

| Dashboard element | What it displays |
| :--- | :--- |
| Main card (`Total Billed Cost`) | Sum of every cloud's bill before credits against combined limit (e.g. `$48.36 / $500`), "as of" date, share used, and per-cloud breakdown in tooltip. |
| Provider cards | Modelled `Session Cost` (with idle burn and session hours) and `Total Cost` (with total hours and billed figure in tooltip). |
| Live burn | Current `$/h` from feeds, marked `idle` when machines are up with no active work (bills lag up to a day, so live burn is the only fresh signal). |
| Missing data | Always lists `AWS`, `GCP`, and `ORA`; missing clouds show `not set up` or `stale since <date>`, never `$0`. |

## How the numbers arrive

Each cloud exposes daily billing through a different API, merged by `cost.py sync` into `status_billed.json`.\
`cluster/ops/billed_sync.sh` runs once daily from the operator's laptop, refetching every day since `BILLED_SINCE` so missed days catch up automatically.

| Cloud / step | Source | Cost & cadence | Notes |
| :--- | :--- | :--- | :--- |
| AWS | Cost Explorer daily usage (`fetch_aws_billed` in `cluster/cost.py`, `PR #175`) | `$0.01`/call, 1/day (`~$0.30`/mo) | Refuses to run more than once per hour. |
| Google | Cloud Billing export to BigQuery (`cost` summed per day for Pisot project) | Free tier / minimal query | Requires one-time console export setup below. |
| Oracle (optional) | `oci usage-api usage-summary request-summarized-usages` | Free | Runs only when `PISOT_OCI_TENANCY` is set; covers whole tenancy before credits; lags up to a day. |
| Publisher | `cost.py sync` → `status_billed.json` | Negligible S3 PUT | Keeps last good figure for any cloud whose fetch fails. |

## Set it up

Follow these five steps on the operator's laptop to publish daily billed totals.

1. **Write settings file:** create `~/.config/pisot/billed.env` (mode `600`, never in git; keys listed in `cluster/ops/billed_sync.sh`) with `BILLED_PUBLISH_URI` pointing to `status_billed.json` in the status bucket.
2. **Set display caps:** add `BILLED_CAPS="aws=200 gcp=300 oci=300"` (for Oracle also set `PISOT_OCI_TENANCY` and optional `PISOT_OCI_PROFILE`).
3. **Dry run:** run `bash cluster/ops/billed_sync.sh --dry-run` (makes 1 Cost Explorer call, writes nothing, prints summary).
4. **Publish:** run `bash cluster/ops/billed_sync.sh` without `--dry-run` (object must be publicly readable like other `status_*.json` feeds).
5. **Schedule daily:** on Windows, scheduled task `Pisot billed sync` runs daily at 07:00 (catches up if off), executing `~/.config/pisot/run_billed_sync.sh` in WSL (set `REPO=` to a `main` checkout; logs to `~/.cache/pisot/billed_sync.log`); dashboard refreshes within 5 minutes.

## What is published

Only aggregate daily totals leave the laptop, with no account identifiers or service breakdowns.

| Field | Detail |
| :--- | :--- |
| Content | Daily dollar totals per cloud and fetch timestamp (no account IDs, billing accounts, or service rows). |
| Object path | `status_billed.json` in the status bucket. |
| Public-read rule | Prefix `status_` matches the existing `status_*.json` bucket policy without changing permissions. |

## One manual step: Google's billing export

Google's export setup is console-only; until rows arrive, Google displays `not set up`.

| Setting | Value |
| :--- | :--- |
| Console path | Billing → Billing export → Standard usage cost |
| Dataset location | `US` multi-region (backfills current + previous month; single regions do not backfill) |
| Delay | First rows take a few hours; full backfill up to 5 days; normal lag `< 1` day |
| Required roles | `Billing Account Costs Manager` on billing account; `BigQuery User` on project |

## Verification against real accounts

These checks record the first real API runs against AWS and Oracle.

| Check | Date | Observed | Status |
| :--- | :--- | :--- | :--- |
| AWS dry run | `2026-12-23` | Returned `$48.36` since `2026-12-01`, matching AWS Budget (`$48.36` 4 hours earlier); fixed `Dimension` → `Dimensions` filter bug in code and mock test. | Confirmed |
| Oracle dry run | `2026-12-24` | Reached usage API with no usage rows yet; card shows `Oracle has reported no usage yet` (never `$0`); compare first real figure against console cost analysis. | Awaiting rows |

## Known limits

Keep these caveats in mind when reading billed totals.

| Limit | Detail |
| :--- | :--- |
| Before credits | Reports gross usage, not out-of-pocket charges (as of `2026-12-22`, credits covered the entire AWS bill). |
| Whole account | AWS Cost Explorer covers the whole AWS account, not only Pisot nodes. |
| Not used by guards | Budget guards and `--wake` still read modelled dollars, so `--wake` undercounts AWS spend against its `$200` limit (follow-up PR needed). |
| Time zones | AWS days are UTC; verify Google's day boundary against the console once real figures arrive. |
| API cost | Cost Explorer costs `$0.01`/call; sync makes 1 call per run and enforces a 1-hour minimum interval. |
