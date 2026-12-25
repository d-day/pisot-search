# Pulse relay (Cloudflare Worker)

The relay streams one-second live updates from compute nodes to open dashboards without hammering object storage.\
It runs as one Cloudflare Worker backed by one Durable Object that holds only the newest pulse of each feed in memory.

## Terms

These words describe how live dashboard traffic moves through the relay.

| Term | Meaning |
| :--- | :--- |
| Pulse | Small 1-second snapshot of rates, active tasks, `FOUND` cells, and the last 8 actions. |
| Full feed | Complete JSON status file (including heatmap and coverage maps) uploaded every 30 s to S3 or GCS. |
| Durable Object | Stateful Cloudflare Worker instance that stays awake to fan out WebSocket messages in memory. |
| WebSocket | Persistent two-way browser connection for pushing live updates without polling. |

## Traffic split

The dashboard combines fast pulses from the relay with periodic full snapshots from S3 or GCS.\
If the relay is down or a node lacks a token, the dashboard falls back to 30 s full-feed updates and never marks the node `STALE`.

| Stream | Contents | Size (gzip) | Frequency | Path |
| :--- | :--- | :--- | :--- | :--- |
| Pulse | KPIs, rates, active tasks, `FOUND` cells, last 8 actions | ~1.7 KB (0.6 KB) | Every 1 s | Node → relay WebSocket → open dashboards |
| Full feed | Everything, including heatmap, certificate, and coverage maps | ~30 KB (3.5 KB) | Every 30 s, plus immediately on cell finish (max 1 upload / 2 s) | Node → S3/GCS object (gzipped) |

Usage counters save once per minute per UTC day (`GET /stats`) so `analysis/feed_meter.py` can measure whether relay traffic stays worthwhile.

## Cost

The Cloudflare Workers Free plan covers 4 nodes at 1 pulse/s and up to 100 viewers with no credit card required.\
Exceeding a free limit fails calls until 00:00 UTC instead of billing.

| Resource | Free daily allowance | Expected usage (4 nodes) | Notes |
| :--- | :--- | :--- | :--- |
| Requests | 100,000 | ~17,000 | Incoming WebSocket messages count 20-to-1 (`4 * 86,400 / 20`); viewer fan-out is free. |
| Duration | 13,000 GB-s | ~10,800 GB-s (83%) | One object awake all day; sets a ceiling of ~1 relay per account. More nodes add requests, not duration. |
| Bandwidth | Unlimited (free) | Free | No egress charges. |
| S3 full feed | Paid per PUT | ~$0.014/day per node | 2,880 gzipped PUTs/day vs 86,400 ($0.43/day) for 1 s uncompressed uploads. |

## Setup (once, about 10 minutes)

Follow these five steps to deploy the relay and connect nodes for the first time.\
Keep your `workers.dev` hostname and node token out of git.

1. **Create a Cloudflare account.**\
   Sign up at <https://dash.cloudflare.com/sign-up> (free, no card) and open *Workers & Pages* to pick a `workers.dev` subdomain.\
   Your relay URL becomes `https://pisot-relay.<subdomain>.workers.dev`; nodes advertise it via `pulse_url` in their feed.

2. **Deploy the Worker.**\
   From `cluster/relay/`, using Node 18 or newer:

   ```sh
   npx wrangler@4 login      # opens a browser to authorize wrangler
   npx wrangler@4 deploy     # prints the https://pisot-relay.<subdomain>.workers.dev URL
   ```

3. **Generate and store the node token.**\
   Nodes need this token to publish, while dashboards do not.\
   Store it outside every git checkout:

   ```sh
   mkdir -p ~/.config/pisot && chmod 700 ~/.config/pisot
   (umask 077; openssl rand -hex 24 > ~/.config/pisot/pulse_token)
   npx wrangler@4 secret put PULSE_TOKEN < ~/.config/pisot/pulse_token
   ```

4. **Point the nodes at the relay.**\
   Add these lines to each cluster file in `~/pisot-ops/cluster/ops/clusters/` (or write the literal token into `/etc/pisot/node.env`, because `systemd` does not expand `$(...)`):

   ```sh
   PISOT_PULSE_URL=https://pisot-relay.<subdomain>.workers.dev
   # cluster files are sourced by bash, so this reads the one token file:
   PISOT_PULSE_TOKEN=$(cat "$HOME/.config/pisot/pulse_token" 2>/dev/null)
   ```

   On a running node, restart with `sudo systemctl restart pisot-node` (costs one clean drain).

5. **Verify the connection.**\
   Check the three read endpoints and confirm `status.log` shows `pulse relay: connected to <host> as feed <id>` and `meter.pulses` increases:

   ```sh
   curl https://pisot-relay.<subdomain>.workers.dev/health   # ok
   curl https://pisot-relay.<subdomain>.workers.dev/latest   # newest pulse per feed
   curl https://pisot-relay.<subdomain>.workers.dev/stats    # counters per day
   ```

   The dashboard discovers the relay automatically from the full feed; to test before nodes point to it, append `?relay=wss://pisot-relay.<subdomain>.workers.dev/ws` to the dashboard URL.

## Endpoints

These HTTP and WebSocket paths are served by the Worker.

| Path | Audience | Behaviour |
| :--- | :--- | :--- |
| `GET /node?feed=ID` | Nodes | WebSocket with `Authorization: Bearer <PULSE_TOKEN>`; a newer connection for the same feed replaces the old one. |
| `GET /ws` | Dashboards | Read-only WebSocket; sends newest pulse of every feed immediately, then streams updates; accepts only origins in `ALLOWED_ORIGINS` (or none). |
| `GET /latest` | Anyone | Returns the newest pulse per feed as JSON. |
| `GET /stats` | Anyone | Returns per-UTC-day counters: `pulses_in`, `pulse_bytes_in`, `delivered`, `delivered_bytes`, `node_connects`, `viewer_connects`, `viewers_rejected`, `peak_viewers`, `dropped_rate`, `dropped_size`. |
| `GET /health` | Anyone | Returns `ok`. |

### Guard limits

The relay enforces hard bounds so a noisy node or crowd of viewers cannot exhaust the free tier.\
Counters from the current minute can be lost if Cloudflare restarts the Durable Object.

| Limit | Rule |
| :--- | :--- |
| Pulse size | Pulses over 16 KB are dropped and counted. |
| Pulse rate | Pulses faster than 4/s per feed are dropped and counted. |
| Viewers | At most `MAX_VIEWERS` (100) concurrent dashboards. |
| Tagging | Relay overwrites `pulse.feed` with the authenticated feed ID and adds `relay_ms`. |

## Local test

You can run the relay locally before deploying to Cloudflare.\
Create `.dev.vars` (gitignored) and start Wrangler's local dev server:

```sh
echo PULSE_TOKEN=local-test-token > .dev.vars     # gitignored
npx wrangler@4 dev --port 8787
```

Point a watcher at `PISOT_PULSE_URL=http://127.0.0.1:8787` with `PISOT_PULSE_TOKEN=local-test-token`, then open the dashboard with `?relay=ws://127.0.0.1:8787/ws`.
