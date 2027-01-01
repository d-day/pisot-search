# Changing the CI limits from the tollbooth page

> [!NOTE]
> **TL;DR:** Drag the two lines on the tollbooth page, press **Update**, tap the Bark notice on your phone, press **Confirm**. The new lines are written to the status bucket. Everything here is off until the switches under "Switching it on" are set.

## What it does

The two whole-run lines of the CI time warning (pull requests, and `main`/nightly/manual) normally live in `checks/ci_run_time.py`. With this feature you can change them without a commit.

- **The page only asks.** It sends the two numbers to the relay and shows what happens next.
- **The relay only holds the request.** One request at a time, in `cluster/relay/src/cilimits.js`. It never decides anything.
- **The orchestrator decides.** `cluster/orchestrator/ci_limits.py` polls the relay every 5 s, makes a one-time token, sends the Bark notice, and checks the token itself.
- **The bucket holds the result.** The orchestrator writes `status_ci_limits.json` (`{"pr": s, "full": s, "set_at": ts}`). It is public like the other `status_*.json` objects, so no bucket policy changes. `checks/ci_run_time.py --limits-url` reads it.

## The steps

| Step | Who | What happens |
|---|---|---|
| 1 | Page | **Update** posts `{pr, full}` to `/ci-limits/request`. |
| 2 | Orchestrator | Keeps the numbers and the token's SHA-256, sends Bark with a link `PAGE#confirm=<id>.<token>`. |
| 3 | Page (phone) | The link opens the page, which shows the numbers and **Confirm**. |
| 4 | Orchestrator | Checks id, expiry and token. Writes the object with the numbers it kept. |

## What keeps it safe

- **The token is only on your phone.** It sits after the `#`, so no server log sees it, and the page removes it from the address bar at once.
- **One use, ten minutes.** A used or expired link changes nothing.
- **The orchestrator writes its own copy of the numbers**, never the relay's, so a hijacked relay cannot change them after the notice.
- **Wrong token:** nothing is written; five tries per request, then it is refused.
- **Range:** whole seconds, 60 to 1800, checked on the page, the relay and the orchestrator.
- **Spam:** anyone can ask the relay for a request, but the worst outcome is one Bark notice every 20 seconds. Nothing is applied without the token.
- **Ordering:** the Bark key and the relay token never reach the page.

## Switching it on

> [!IMPORTANT]
> Each switch needs a deploy. Do them in this order, and only after the code is merged.

1. **Relay:** `npx wrangler@4 secret put CI_LIMITS_TOKEN` (a new random value, for example `openssl rand -hex 24`), then `npx wrangler@4 deploy` with the same `--var` flags as today (`DDB_AUTO_RAISE`, `DDB_AUTO_MAX`; a plain deploy turns them off, see `cluster/relay/README.md`).
2. **Orchestrator:** in `~/.config/pisot/orchestrator.env` set `ORCH_CI_LIMITS=1`, `ORCH_CI_LIMITS_TOKEN` (the same value), and `ORCH_CI_LIMITS_PAGE_URL` (the tollbooth page URL with `?relay=<relay https URL>`), then restart the orchestrator. It also needs `ORCH_PULSE_URL`, `PISOT_BARK_KEY` and `ORCH_STATUS_S3_URI`. Its AWS user (inline policy `pisot-orchestrator`) lists the files it may write one by one, so `s3:PutObject` on `status_ci_limits.json` must be added to that list. Without it a correct Confirm fails with `AccessDenied` in the journal and nothing is saved.
3. **CI:** `ci-run-time.yml` and `tollbooth.yml` pass `--limits-url` (the public bucket URL). If the object is missing or refused, both fall back to the built-in lines and say so in the log.

## Checking it

- **Relay:** `curl -i https://<relay>/ci-limits/poll` answers `401` when on and `503` when off.
- **Orchestrator:** the journal says `ci limits desk on: writes s3://…/status_ci_limits.json`, or `ci limits desk off: missing …`.
- **Tests:** `node --test` in `cluster/relay`, `python3 cluster/orchestrator/test_ci_limits.py`, `python3 analysis/test_dashboard_tollbooth.py`.
