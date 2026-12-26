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
- **Optional orchestrator node summary (`ORCH_PULSE_NODES=1`):** rides the same single Durable Object WebSocket with compact per-node `{n, s, c, j}` (name, status, `cpu_pct`, current job or hold) at `~4,320` requests/day (`4.3%`) at 1 s or `~144`/day (`0.14%`) at 30 s. Off by default.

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

Limits: pulses over 16 KB or faster than 4/s per feed are dropped (and
counted); at most `MAX_VIEWERS` (100) dashboards at once.\
The relay overwrites
`pulse.feed` with the feed the token connected as and adds `relay_ms`.\
Counters for the last minute can be lost if Cloudflare restarts the object.

## Ask Fable (optional, off)

`POST /ask` lets the owner ask Claude Fable one question about a heatmap cell and watch the answer stream in.\
It is off until four things are true: `ASK_ENABLED = "1"`, two secrets, and both prices.\
Until then it answers `503`, and nothing is called.

- **Who:** the owner only.\
  The request needs `Authorization: Bearer <ASK_TOKEN>`, and a browser origin must be in `ALLOWED_ORIGINS`.
- **Money:** a weekly cap, `ASK_WEEKLY_CAP_USD` (default `10`), with a hard stop at `ASK_HARD_STOP_FRAC` of it.\
  The worst-case cost is reserved before the call and settled with the real usage when the answer ends.\
  A viewer who walks away mid-answer is charged the worst case.
- **Prices:** `ASK_PRICE_IN` and `ASK_PRICE_OUT`, USD per million tokens, have no default.\
  Without them the cap could not be kept, so nothing is sent.
- **Pace:** one question every 3 seconds, at most 1000 characters, with at most 4000 characters of counted facts.
- **Never forwarded:** the API key, and any error text from the API.\
  A refused call says `the API answered <status>` and nothing more.

The cap is a slice of the weekly Fable budget, so lower `FABLE_WEEKLY_CAP_USD` for the publisher by the same amount ([FABLE_OBSERVATORY.md](../../docs/FABLE_OBSERVATORY.md)).\
The two budgets are counted separately, one on the orchestrator and one in this object.

To turn it on (Drew's step, after reading the cap above):

```sh
npx wrangler@4 secret put ANTHROPIC_API_KEY     # an API key made for this, with its own spend limit
npx wrangler@4 secret put ASK_TOKEN             # the passphrase you will type on the dashboard
# edit wrangler.toml: ASK_ENABLED = "1", ASK_PRICE_IN, ASK_PRICE_OUT
npx wrangler@4 deploy
```

On the dashboard, a button `Ask Fable 🔒` appears under the cell note once the relay's address is known.\
The passphrase is kept in that tab's `sessionStorage` only.

Test without the network: `npm test` in this directory (Node 18 or newer).

## Local test

This runs the relay on your own computer, to try it before going live.

```sh
echo PULSE_TOKEN=local-test-token > .dev.vars     # gitignored
npx wrangler@4 dev --port 8787
```

Then run a watcher with `PISOT_PULSE_URL=http://127.0.0.1:8787` and
`PISOT_PULSE_TOKEN=local-test-token`, and open the dashboard with
`?relay=ws://127.0.0.1:8787/ws`.
