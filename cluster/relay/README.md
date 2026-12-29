# Pulse relay (Cloudflare Worker)

The dashboard gets its numbers in two parts:

| part  | what                                                         | size (gzip)  | how often                         | path |
|-------|--------------------------------------------------------------|--------------|-----------------------------------|------|
| pulse | KPIs, rates, active tasks, FOUND cells, last 8 actions       | ~1.7 KB (0.6) | every tick (1 s)                 | node → relay WebSocket → open dashboards |
| full  | everything, including heatmap, certificate and coverage maps | ~30 KB (3.5)  | every 30 s, and as soon as a cell finishes (at most one upload per 2 s) | node → S3/GCS object, gzipped |

The relay is one Worker and one Durable Object.\
It keeps the newest pulse of
each feed in memory and pushes every pulse to every open dashboard; nothing is
stored per pulse.

Usage counters are saved once a minute per UTC day (`GET /stats`), so
`analysis/feed_meter.py` can tell later whether the traffic justifies any of
this.

If the relay is down, or a node has no token, the dashboard reads the full
feed as before, so it falls back to 30 s updates and never shows STALE because
of the relay.

## Cost

The Workers Free plan is enough for 4 nodes at 1 pulse/s with up to 100
viewers.\
It needs no card, and over a free limit calls fail until 00:00 UTC;
nothing is billed.\
Per day:

- **Requests:** 100k free.\
  Incoming WebSocket messages count 20 to 1, so
  4 × 86,400 pulses ≈ 17k.\
  Messages to viewers are free.
- **Duration:** 13,000 GB-s free.\
  One object awake all day ≈ 10,800 GB-s (83%).\
  This sets the ceiling of about one relay per account; more nodes cost
  requests, not duration.
- **Bandwidth:** free.
- **Optional orchestrator node summary (`ORCH_PULSE_NODES=1`):** rides the same single Durable Object WebSocket with compact per-node `{n, s, c, j}` (name, status, `cpu_pct`, current job; a parked node's hold is not repeated here, the status file carries it) at `~4,320` requests/day (`4.3%`) at 1 s or `~144`/day (`0.14%`) at 30 s. Off by default.

S3 still serves the full feed.\
Gzipped every 30 s, that costs about
2,880 PUTs/day per node ($0.014/day), against 86,400 ($0.43/day) for
uncompressed uploads every second.

## Setup (once, about 10 minutes)

These steps put the relay online for the first time.

1. **Account.**\
   Sign up at <https://dash.cloudflare.com/sign-up> (free, no
   card).\
   Open *Workers & Pages* once and pick a `workers.dev` subdomain;
   the relay URL will be `https://pisot-relay.<subdomain>.workers.dev`.\
   Keep that hostname out of git: nodes advertise it to the dashboard in
   their feed (`pulse_url`).

2. **Deploy.**\
   From this directory, using Node 18 or newer:

   ```sh
   npx wrangler@4 login      # opens a browser to authorize wrangler
   npx wrangler@4 deploy     # prints the https://pisot-relay.<subdomain>.workers.dev URL
   ```

   For non-interactive deploys using `CLOUDFLARE_API_TOKEN`, use the *Edit Cloudflare Workers* template or grant only **Account → Workers Scripts → Edit** and **Account → Account Settings → Read** (plus optional **User → User Details → Read**). No KV, R2, D1, or Zone permissions are needed.

3. **Node token.**\
   Nodes need it to publish; dashboards don't.\
   It never goes
   in git or on a command line.\
   Keep it outside every git checkout (the ops
   directory is a checkout of this public repo):

   ```sh
   mkdir -p ~/.config/pisot && chmod 700 ~/.config/pisot
   (umask 077; openssl rand -hex 24 > ~/.config/pisot/pulse_token)
   npx wrangler@4 secret put PULSE_TOKEN < ~/.config/pisot/pulse_token
   ```

4. **Point the nodes at it.**\
   Add these to each cluster file under
   `~/pisot-ops/cluster/ops/clusters/` (the ops scripts copy every `PISOT_*`
   line into the node's `node.env`), or on a running node to
   `/etc/pisot/node.env`:

   ```sh
   PISOT_PULSE_URL=https://pisot-relay.<subdomain>.workers.dev
   # cluster files are sourced by bash, so this reads the one token file:
   PISOT_PULSE_TOKEN=$(cat "$HOME/.config/pisot/pulse_token" 2>/dev/null)
   ```

   In `/etc/pisot/node.env` write the token itself: systemd does not expand
   `$(...)`.

   The watcher reads them at start, so on a running node restart it with
   `sudo systemctl restart pisot-node`.\
   That costs one drain: in-flight
   subtasks checkpoint and resume.

5. **Check.**

   ```sh
   curl https://pisot-relay.<subdomain>.workers.dev/health   # ok
   curl https://pisot-relay.<subdomain>.workers.dev/latest   # newest pulse per feed
   curl https://pisot-relay.<subdomain>.workers.dev/stats    # counters per day
   ```

   On the node, `status.log` prints `pulse relay: connected to <host> as feed
   <id>`, and the full feed's `meter.pulses` keeps growing. The dashboard picks the relay up from
   the feed by itself.\
   To try a relay before any node uses it, add
   `?relay=wss://pisot-relay.<subdomain>.workers.dev/ws` to the dashboard URL.

## Endpoints

These are the web addresses the relay answers, and who uses each one.

| path                | who        | what |
|---------------------|------------|------|
| `GET /node?feed=ID` | nodes      | WebSocket, `Authorization: Bearer <PULSE_TOKEN>`.<br>A newer connection for the same feed replaces the old one. |
| `GET /ws`           | dashboards | WebSocket, read only.<br>Gets the newest pulse of every feed at once, then each new pulse.<br>Only origins in `ALLOWED_ORIGINS` (or none) are accepted. |
| `GET /latest`       | anyone     | Newest pulse per feed, JSON. |
| `GET /stats`        | anyone     | Counters per UTC day: `pulses_in`, `pulse_bytes_in`, `delivered`, `delivered_bytes`, `node_connects`, `viewer_connects`, `viewers_rejected`, `peak_viewers`, `dropped_rate`, `dropped_size`. |
| `GET /health`       | anyone     | `ok` |
| `POST /ddb/escalate` | dashboard (token) | Step DynamoDB `pisot-pieces` capacity up symmetrically (`25 → 100` or `100 → 200`).<br>Requires `Authorization: Bearer <DDB_ESCALATE_TOKEN>`, allowed `Origin`, `target ∈ {100, 200}`, and `current < target ≤ 200`. |

## DynamoDB capacity escalation

The dashboard `#ddbCap` pill reads the optional `ddb` field (`{actual, max, wanted_s, paced_s, sdk_retried}`) carried on the 1 s pulse stream (`watch_status.py`).
When a piece-queue run is active, it shows `<demand> of <cap>` in three symmetric tiers (`25` calm blue free tier, `100` yellow, `200` red with flame hard ceiling).

Workers never hold `dynamodb:UpdateTable`.
When demand exceeds the current cap (or pacing/retries occur), the pill glows red/amber (`! ↑`) and clicking calls `POST /ddb/escalate` on the relay, which forwards to an authenticated AWS Lambda Function URL (`pisot-ddb-escalate`, IAM scoped strictly to `dynamodb:UpdateTable` on `pisot-pieces`).

Secrets set on the relay (via `wrangler secret put`, never in git):

- **`DDB_ESCALATE_TOKEN`:** Bearer token checked on `POST /ddb/escalate` (`503` when unset, `401` on mismatch).
- **`DDB_UPDATE_TOKEN`:** Bearer token forwarded to the updater endpoint (`DDB_UPDATE_URL`).
- **`DDB_UPDATE_URL`:** HTTPS URL of the `pisot-ddb-escalate` Lambda Function URL (`501` when unset).

### Automatic raise (off by default)

With `DDB_AUTO_RAISE=1` the relay raises the table itself, from the `ddb` field of the pulses it already receives.\
Nothing new is needed on the nodes or in AWS: it uses the same updater Lambda and secrets as the dashboard click.

- **Sum:** the `wanted_s` of every node that pulsed in the last 60 s, one entry per host.
- **Trigger:** the sum is at least `DDB_AUTO_UTIL` (default `0.7`) of the cap the nodes report, or the nodes spent 2 s or more waiting for the table in one sample.
- **Size:** one jump to the smallest rung `R` above the cap with `R ≥ sum / 0.7`, never above `DDB_AUTO_MAX` (default `200`). The rungs are `100`, `200`, `300`, `400`, `500`.
- **After a raise:** no new decision for 45 s, then none until every node reports the raised cap (a node re-reads the table every 30 s, or every 5 s while it waits for it), for at most 2 minutes. Waiting time counts only from nodes already on the current cap.
- **After a failed call:** it waits 30 s.
- **Lowering:** not here. `ddb_idle_watchdog.py` still lowers the table.
- **Decisions:** `GET /stats` has `ddb_auto` with the counters, the last decision and its numbers, the last raise and the last error. It does not show `DDB_AUTO_MAX`.
- **Live setting:** since 2026-12-29 the deployed relay has `DDB_AUTO_RAISE=1` and `DDB_AUTO_MAX=500`, because a full cluster run goes above 400.\
  Both are set only at deploy time: `npx wrangler deploy --var DDB_AUTO_RAISE:1 --var DDB_AUTO_MAX:500` turns it on, a plain `wrangler deploy` turns it off.
- **Code and tests:** `src/autoraise.js` holds the rules; `npm test` runs them (`test/`).

Workers poll `describe_table` at startup and every `30 s` inside `LeaseKeeper.tick()`, so running nodes pick up an escalation automatically with no restart.

To return `pisot-pieces` back to free tier automatically when idle, `cluster/orchestrator/ddb_idle_watchdog.py` runs as an AWS Lambda on a 10-minute EventBridge rule (`pisot-ddb-idle-watchdog-10m`, deployed via `cluster/orchestrator/deploy_ddb_watchdog.sh`).
After `20 min` with no significant CloudWatch traffic (and respecting AWS's 4-decreases/UTC-day + 1-hour cooldown), it lowers capacity straight back to `25`.

Limits: pulses over 16 KB or faster than 4/s per feed are dropped (and
counted); at most `MAX_VIEWERS` (100) dashboards at once.\
The relay overwrites
`pulse.feed` with the feed the token connected as and adds `relay_ms`.\
Counters for the last minute can be lost if Cloudflare restarts the object.

## Local test

This runs the relay on your own computer, to try it before going live.

```sh
echo PULSE_TOKEN=local-test-token > .dev.vars     # gitignored
npx wrangler@4 dev --port 8787
```

Then run a watcher with `PISOT_PULSE_URL=http://127.0.0.1:8787` and
`PISOT_PULSE_TOKEN=local-test-token`, and open the dashboard with
`?relay=ws://127.0.0.1:8787/ws`.
