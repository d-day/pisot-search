# Pulse relay (Cloudflare Worker)

*Future home: `pisot-fleet`*

One Cloudflare Worker and one Durable Object fan out each feed's newest 0.5 s pulse in memory to open dashboards; nothing is stored per pulse.

Usage counters persist once per minute per UTC day (`GET /stats`) for `analysis/feed_meter.py`.
If the relay is down or a node lacks a token, the dashboard falls back to the 30 s full feed and never shows STALE because of the relay.

- **Pulse stream:** KPIs, rates, active tasks, FOUND cells, last 8 actions (up to 24 in a burst), each with its exact time; ~1.7 KB (0.6 KB gzip) every 0.5 s via node → relay WebSocket → dashboards.
- **Full stream:** everything incl. heatmap, certificate, coverage maps; ~30 KB (3.5 KB gzip) every 30 s and on cell finish (≤1 upload / 2 s) via node → gzipped S3/GCS object.

## Cost

Workers Free covers 4 nodes at 2 pulses/s and ≤100 viewers (no card; over-limit calls fail until 00:00 UTC, unbilled):

- **Requests:** 100k/day free; incoming WebSocket messages count 20:1 (`4 × 172,800 ≈ 35k`; about 11 nodes on all day would reach the limit); viewer fan-out is free.
- **Duration:** 13,000 GB-s/day free; one awake object ≈ 10,800 GB-s (83%), capping ~1 relay per account.
- **Bandwidth:** free.
- **Orchestrator summary (`ORCH_PULSE_NODES=1`, off by default):** `{n, s, c, j}` (no parked hold) on the same WebSocket: `~4,320` req/day (`4.3%`) at 1 s or `~144`/day (`0.14%`) at 30 s.
- **Full feed (S3):** gzipped every 30 s ≈ 2,880 PUTs/day/node ($0.014/day) vs 86,400 ($0.43/day) uncompressed at 1 s.

## Setup (once)

Run from this directory with Node 18+ to deploy the relay for the first time.

1. **Account:** sign up at <https://dash.cloudflare.com/sign-up>, pick a `workers.dev` subdomain (`https://pisot-relay.<subdomain>.workers.dev`). Keep that hostname out of git (nodes publish it in `pulse_url`).
2. **Deploy:**

   ```sh
   npx wrangler@4 login
   npx wrangler@4 deploy
   ```

   For `CLOUDFLARE_API_TOKEN`, grant only **Account → Workers Scripts → Edit** and **Account → Account Settings → Read** (plus optional **User → User Details → Read**). No KV, R2, D1, or Zone permissions needed.

3. **Node token:** keep outside every git checkout (never in git or on a command line):

   ```sh
   mkdir -p ~/.config/pisot && chmod 700 ~/.config/pisot
   (umask 077; openssl rand -hex 24 > ~/.config/pisot/pulse_token)
   npx wrangler@4 secret put PULSE_TOKEN < ~/.config/pisot/pulse_token
   ```

4. **Point nodes at it:** add to `~/pisot-ops/cluster/ops/clusters/*.env` (sourced by bash):

   ```sh
   PISOT_PULSE_URL=https://pisot-relay.<subdomain>.workers.dev
   PISOT_PULSE_TOKEN=$(cat "$HOME/.config/pisot/pulse_token" 2>/dev/null)
   ```

   In `/etc/pisot/node.env`, write the literal token (systemd does not expand `$(...)`).
   Restart with `sudo systemctl restart pisot-node` (one drain; checkpoints resume).

5. **Check:**

   ```sh
   curl https://pisot-relay.<subdomain>.workers.dev/health
   curl https://pisot-relay.<subdomain>.workers.dev/latest
   curl https://pisot-relay.<subdomain>.workers.dev/stats
   ```

   Expect `pulse relay: connected to <host> as feed <id>` in `status.log` and growing `meter.pulses`.
   Test before rollout via `?relay=wss://pisot-relay.<subdomain>.workers.dev/ws` on the dashboard URL.

## Endpoints

HTTP and WebSocket routes exposed by the relay.

| Path | Who | Notes |
|---|---|---|
| `GET /node?feed=ID` | Nodes | Bearer `PULSE_TOKEN` |
| `GET /ws` | Dashboards | Read-only WebSocket |
| `GET /latest` | Anyone | Newest pulse JSON |
| `GET /stats` | Anyone | UTC day counters |
| `GET /snapshot?f=…` | Dashboards | Off (`404`) unless `SNAPSHOT_BASE` is set |
| `GET /health` | Anyone | Returns `ok` |
| `POST /ddb/escalate` | Dashboard | Bearer `DDB_ESCALATE_TOKEN` |
| `POST /ddb/lower` | Orchestrator | Bearer `CI_LIMITS_TOKEN` |
| `/ddb-lower/*` | Dashboard, orchestrator | As `/ci-limits/*` |
| `/ci-limits/*` | Tollbooth page, orchestrator | Off (`503`) unless `CI_LIMITS_TOKEN` is set; [docs/CI_LIMITS.md](../../docs/CI_LIMITS.md) |

Route details:

- **`GET /node?feed=ID`:** WebSocket; newer connection replaces old one for the same feed.
- **`GET /ws`:** sends newest pulse per feed immediately, then live pulses; accepts only `ALLOWED_ORIGINS` (or empty).
- **`GET /stats`:** `pulses_in`, `pulse_bytes_in`, `delivered`, `delivered_bytes`, `node_connects`, `viewer_connects`, `viewers_rejected`, `peak_viewers`, `snapshots`, `dropped_rate`, `dropped_size`.
- **`GET /snapshot?f=status_jobs.json,…`:** up to 40 `status_*.json` files from the bucket in one compressed reply; accepts only `ALLOWED_ORIGINS` (or empty). See [Snapshots](#snapshots-off-by-default).
- **`POST /ddb/escalate`:** raises a piece table; requires allowed `Origin`, a `target` from `100` to `700` in steps of `100`, and `current < target`.
- **`POST /ddb/lower`:** lowers a piece table to `100` or `25`. Only the orchestrator can call it, after the phone has confirmed.
- **`/ddb-lower/*`:** the mailbox behind the dashboard's `↓`, with the same steps and safeguards as [docs/CI_LIMITS.md](../../docs/CI_LIMITS.md): the page asks, the orchestrator (`ddb_lower.py`, off unless `ORCH_DDB_LOWER=1`) sends a Bark notice with a one-time link, and only that link lowers the table.
- **Lowering limit:** AWS allows 4 lowerings at the start of a UTC day, then one more each hour.

## Deploy the live relay

Every deploy replaces the command-line settings, so always give all three. Leaving one out turns that feature off without a message.

```bash
npx wrangler deploy \
  --var DDB_AUTO_RAISE:1 \
  --var DDB_AUTO_MAX:700 \
  --var SNAPSHOT_BASE:https://pisot-search-status-773643949985.s3.us-east-2.amazonaws.com/
```

- **`DDB_AUTO_*` (since 2026-12-29):** the automatic table raise, up to 700 units.
- **`SNAPSHOT_BASE` (since 2027-01-01):** snapshots, which make the dashboard load fast.
- **Check what is live:** `npx wrangler deployments list`, then `npx wrangler versions view <version id>`.

## Snapshots (off by default)

One request brings all the dashboard's status files, so a page load does not wait for 17 separate ones (`src/snapshot.js`).

- **Turn on:** deploy with `SNAPSHOT_BASE` (the bucket's public URL, ending in `/`). On since 2027-01-01; see *Deploy the live relay*.
- **Turn off:** deploy without it, but keep the `DDB_AUTO_*` settings. Open pages fall back to the bucket.
- **Reads on demand:** no viewer, no reads. Viewers within 2 s share one read, and an unchanged file is not sent again by the bucket.
- **Left out:** a file slower than 1.5 s, or broken. The page asks the bucket for it.
- **Cost:** one request per page load or return to the tab, plus one a minute per open page for the job list (`~1,440`/day, `1.4%`). Counted as `snapshots` in `/stats`.

## DynamoDB capacity escalation

Dashboard `#ddbCap` reads optional `ddb` (`{actual, max, wanted_s, paced_s, sdk_retried}`) from the 1 s pulse (`watch_status.py`) and displays `<demand> of <cap>`, from blue at `25` to red, on fire from `500`.

After a size change the relay sends every open dashboard `{"ddb_set": {table, actual, at}}`, and sends it again to pages opened later.

Workers never hold `dynamodb:UpdateTable`.
The right half (`↑`) calls `POST /ddb/escalate`, the left half (`↓`) asks your phone first; both end at Lambda Function URL `pisot-ddb-escalate` (its role can only describe and update the two piece tables).

Secrets (via `wrangler secret put`, never in git):

- **`DDB_ESCALATE_TOKEN`:** Bearer token checked on `POST /ddb/escalate` (`503` unset, `401` mismatch).
- **`DDB_UPDATE_TOKEN`:** Bearer token forwarded to `DDB_UPDATE_URL`.
- **`DDB_UPDATE_URL`:** HTTPS URL of `pisot-ddb-escalate` (`501` unset).

### Automatic raise (off by default)

`DDB_AUTO_RAISE=1` reuses the same Lambda and secrets to raise `pisot-pieces` from live pulses (`src/autoraise.js`; tests via `npm test`).

- **Sum:** `wanted_s` across nodes pulsing in the last 60 s (one entry per host).
- **Trigger:** `sum ≥ DDB_AUTO_UTIL × cap` (default `0.7`) or ≥2 s waiting in one sample.
- **Size:** smallest rung `R ∈ {100, 200, 300, 400, 500, 600, 700}` above cap with `R ≥ sum / 0.7`, capped at `DDB_AUTO_MAX` (default `200`).
- **Cooldown:** 45 s, then wait until every node reports the raised cap (re-read every 30 s, or 5 s while waiting), max 2 min; wait time counts only from nodes on the current cap. Failed call waits 30 s.
- **Lowering:** handled by `cluster/orchestrator/ddb_idle_watchdog.py` (10-min EventBridge rule `pisot-ddb-idle-watchdog-10m`, deployed via `cluster/orchestrator/deploy_ddb_watchdog.sh`), dropping back to `25` after `20 min` idle (respects AWS 4-decreases/UTC-day + 1-hour cooldown).
- **Decisions:** `GET /stats` exposes `ddb_auto` (omits `DDB_AUTO_MAX`).
- **Live setting:** on since 2026-12-29. Plain `wrangler deploy` turns it off; use the command in *Deploy the live relay*.

Workers poll `describe_table` at startup and every `30 s` in `LeaseKeeper.tick()`, so running nodes pick up escalations without restarting.

Limits: drops pulses >16 KB or >4/s per feed (counted); `MAX_VIEWERS` `100`.
Overwrites `pulse.feed` with the token's feed and adds `relay_ms`.
Last minute of counters can be lost on Cloudflare object restart.

## Local test

Run the relay locally before deploying.

```sh
echo PULSE_TOKEN=local-test-token > .dev.vars
npx wrangler@4 dev --port 8787
```

Point a watcher at `PISOT_PULSE_URL=http://127.0.0.1:8787` and `PISOT_PULSE_TOKEN=local-test-token`, then open the dashboard with `?relay=ws://127.0.0.1:8787/ws`.
