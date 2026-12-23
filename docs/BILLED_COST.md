# Billed cost on the dashboard

The dashboard's cost card shows modelled dollars: elapsed time times a fixed hourly rate. On 2026-12-22 that model said $28 while AWS had billed $38 ([COST_ACCOUNTING.md](COST_ACCOUNTING.md)). This change makes the card show what the clouds billed.

Status: plan, being built in this pull request.

## What you will see

- **Main card:** "Billed", the sum of both clouds' bills before credits, with an "as of" date. Before credits is what uses up the $200 (AWS) and $300 (Google) caps.
- **Provider cards:** billed and modelled side by side.
- **Live burn:** the $/h from the feeds stays. Bills run up to about a day behind, so the live rate is the only fresh number.
- **Missing data:** a cloud with no billed figure says "not set up" or "stale since <date>". It is never shown as $0.

## How the numbers arrive

1. **AWS:** Cost Explorer, daily, usage only. About $0.01 per request, one request a day, so about $0.30 a month. The code is `fetch_aws_billed` in `cluster/cost.py`, already merged (#175) and so far tested with stand-ins only.
2. **Google:** the Cloud Billing export to BigQuery, `cost` summed per day for the Pisot project. Setting the export up is a console step (see below).
3. **`cost.py sync`:** fetches both, keeps the last good figure for a cloud that fails, and publishes `billed_summary.json` to the status bucket.
4. **Schedule:** a daily timer on the operator's machine, using its existing sign-ins. A missed day is caught up on the next run.

## What is published

Daily dollar totals per cloud and the fetch time. No account IDs, no billing account, no service breakdown. The file sits in the status bucket, next to the feeds that are already public.

## One manual step: Google's billing export

Google's setup page describes console steps only, so this is done by hand.

- **Where:** Billing, Billing export, Standard usage cost.
- **Dataset location:** US multi-region. It backfills the current and previous month. A single region does not backfill.
- **Delay:** the first rows can take a few hours, a full backfill up to five days. Data is normally less than a day behind.
- **Roles:** Billing Account Costs Manager on the billing account, BigQuery User on the project.

Until it has data, the Google side shows "not set up".

## Known limits

- **Before credits:** the AWS figure is usage, not what was paid. As of 2026-12-22 credits covered the whole AWS bill.
- **Whole account:** a Cost Explorer total covers the AWS account, not only Pisot nodes.
- **Not a guard:** budget guards and `--wake` still use modelled dollars. `--wake` therefore undercounts AWS spend against its $200 fleet limit. A later pull request should feed it the billed figure.
- **Time zones:** AWS days are UTC. Google's day boundary is not stated on the pages read, so the first real figures must be compared with the console.
- **Cost Explorer is not free:** $0.01 a request. The sync makes one call per run and refuses to run more than once an hour.
