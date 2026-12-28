# Billed cost on the dashboard

The dashboard's cost card shows modelled dollars: elapsed time times a fixed hourly rate.\
On 2026-12-22 that model said $28 while AWS had billed $38 ([COST_ACCOUNTING.md](COST_ACCOUNTING.md)).\
This change makes the card show what the clouds billed.

Status: built in this pull request.\
AWS has been checked against the real account; Google waits for the export (below).

## What you will see

The dashboard shows real bills next to its own estimate.

- **Main card:** "Total Billed Cost", the sum of every cloud's bill before credits, against the combined limit (for example `$48.36 / $500`).\
  The line below gives the "as of" date and the share of the limit used.\
  Before credits is what uses up the $200 (AWS) and $300 (Google) caps.\
  Each cloud's own figure is in the card's tooltip.
- **Provider cards:** modelled Session Cost (top right, with the idle burn and session hours below) and Total Cost (the row under it, with total hours below).\
  The cloud's billed figure is in the Total Cost tooltip.
- **Live burn:** the $/h from the feeds shows on each provider card, marked "idle" when the nodes are up but doing no work.\
  Bills run up to about a day behind, so the live rate is the only fresh number.
- **Missing data:** a cloud with no billed figure says "not set up" or "stale since <date>".\
  It is never shown as $0.\
  The card always lists AWS, GCP and ORA (Oracle), so a cloud missing from the published file reads "ORA not set up" rather than vanishing.

## How the numbers arrive

Each cloud reports its bill in its own way.

1. **AWS:** Cost Explorer, daily, usage only.\
   About $0.01 per request, one request a day, so about $0.30 a month.\
   The same request also groups by the `pisot-cluster` tag, so a day carries what AWS says each node cost (`by_node`); the tag counts only from the day it was switched on.\
   The code is `fetch_aws_billed` in `cluster/cost.py`, already merged (#175) and so far tested with stand-ins only.
2. **Google:** the Cloud Billing export to BigQuery, `cost` summed per day for the Pisot project.\
   Setting the export up is a console step (see below).
3. **Oracle (optional):** the usage API (`oci usage-api usage-summary request-summarized-usages`), daily cost summed per day.
   It is free to call and only runs when `PISOT_OCI_TENANCY` is set, so nothing changes until you set it.
   The figure covers the whole tenancy, before credits, and Oracle's reports run up to a day behind.
4. **`cost.py sync`:** fetches them, keeps the last good figure for a cloud that fails, and publishes `status_billed.json` to the status bucket.
5. **Schedule:** run `cluster/ops/billed_sync.sh` once a day from the operator's machine, which has the sign-ins.\
   Each run refetches every day since `BILLED_SINCE`, so a missed day is caught up on the next run.

## Set it up

These steps turn on the billed figures.

1. **Settings file:** write `~/.config/pisot/billed.env` (mode 600, never in git).\
   The keys are listed at the top of `cluster/ops/billed_sync.sh`.\
   The one that must be set is `BILLED_PUBLISH_URI`, the status bucket's `status_billed.json`.
2. **Caps to show:** `BILLED_CAPS="aws=200 gcp=300 oci=300"`.
   For Oracle also set `PISOT_OCI_TENANCY` (the tenancy id, `ocid1.tenancy…`) and, if it is not the default, `PISOT_OCI_PROFILE`.
3. **Try it:** `bash cluster/ops/billed_sync.sh --dry-run` prints the summary and writes nothing.\
   It makes one Cost Explorer call.
4. **Publish:** run it without `--dry-run`.\
   The object must be publicly readable, like the status feeds.
5. **Schedule it daily.**\
   On the operator's Windows laptop this is the scheduled task "Pisot billed sync", every day at 07:00 (it catches up when the laptop was off).\
   It runs `~/.config/pisot/run_billed_sync.sh` in WSL, which holds the repository path (`REPO=`) and logs to `~/.cache/pisot/billed_sync.log`.\
   Point `REPO=` at a checkout of `main` once this is merged.\
   The dashboard picks the file up within 5 minutes.

   To run it from the orchestrator instead, see `pisot-billed-sync.timer` in [ORCHESTRATOR.md](ORCHESTRATOR.md) (off by default).

## What is published

Only totals are made public, with nothing that identifies the accounts.

- **Content:** daily dollar totals per cloud and the fetch time.\
  No account IDs, no billing account, no service breakdown.
- **File:** `status_billed.json` in the status bucket.
- **Name:** it must start with `status_`.\
  The bucket's public-read rule covers only `status_*.json`, and this change leaves that rule alone.

## One manual step: Google's billing export

Google's setup page describes console steps only, so this is done by hand.

- **Where:** Billing, Billing export, Standard usage cost.
- **Dataset location:** US multi-region.\
  It backfills the current and previous month.\
  A single region does not backfill.
- **Delay:** the first rows can take a few hours, a full backfill up to five days.\
  Data is normally less than a day behind.
- **Roles:** Billing Account Costs Manager on the billing account, BigQuery User on the project.

Until it has data, the Google side shows "not set up".

## Checked against the real account

On 2026-12-23 one dry run returned **$48.36** for AWS since 2026-12-01. The account's own AWS budget read $48.364 hours earlier, so the two agree.\
The run also found a bug in the merged Cost Explorer filter (`Dimension` should be `Dimensions`); the stand-in test had the same mistake, so it never failed.\
Both are fixed here.

## Oracle status

Built and tested with the command's documented answer shape.
A real dry run on 2026-12-24 reached the API and got no usage rows yet, so no real figure has been seen.
Until rows arrive the Oracle entry says "Oracle has reported no usage yet", never $0.
The first real figure should be compared with the console's cost analysis.

## Known limits

These are the ways the billed figure can mislead.

- **Before credits:** the AWS figure is usage, not what was paid.\
  As of 2026-12-22 credits covered the whole AWS bill.
- **Whole account:** a Cost Explorer total covers the AWS account, not only Pisot nodes.
- **Not a guard:** budget guards and `--wake` still use modelled dollars.\
  `--wake` therefore undercounts AWS spend against its $200 fleet limit. A later pull request should feed it the billed figure.
- **Time zones:** AWS days are UTC.\
  Google's day boundary is not stated on the pages read, so the first real figures must be compared with the console.
- **Cost Explorer is not free:** $0.01 a request. The sync makes one call per run and refuses to run more than once an hour.
