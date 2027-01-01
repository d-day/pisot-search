# Configuration and status audit

This audit says where each fact about the nodes and jobs lives, who can read it, and how long a status question takes.\
It was asked for after a job queued for `oci-s3-ad1` was never claimed, because every tool said the node was running when it was off.

Dated 2026-12-26. Nothing here has been built or deployed; the specification below needs Drew's approval before live rollout.

## Goal

These are the three aims, as given:

- **Store on the orchestrator** as much information as possible, except secrets.
- **Answer status questions very fast.**
- **Run as few commands as possible** to get node information and to get jobs run.

## Summary

An agent asking "which nodes are available?" runs a 19-second command that needs the real cluster files.\
The orchestrator's public feed already reads in 0.7 seconds, but it has six fields per node and no jobs.

The cheapest big gain is to publish a richer, secret-free fleet document from the orchestrator and make it the first thing every tool reads.\
Writes (start a node, queue a job) stay where the cloud credentials are.

## What a status question costs today

Measured from the WSL laptop on 2026-12-26.

| Question | Time | Needs |
|---|---|---|
| `job.py fleet` | 19.3 s | cluster files, cloud CLIs |
| `job.py list` | 8.9 s | `aws` credentials |
| `aws s3 cp` of the orchestrator feed | 2.7 s | `aws` credentials |
| HTTPS read of the orchestrator feed | 0.7 s | nothing |

- **Why `fleet` is slow:** it starts one `bash` per node, and each calls a cloud CLI (`aws`, `oci`, `gcloud`) to ask the cloud for the state. They run eight at a time, so the slowest CLI sets the time.
- **Why `list` is slow:** it reads the job list and every node report from S3 one object at a time.
- **Why the feed is fast:** one small object (2,995 bytes), public, no tool start-up.

Commands an agent runs to get a test going, as the docs describe them (inferred, not timed end to end):

1. `job.py fleet` for node state.
2. `job.py list` for what is queued.
3. `job.py start ...` to queue the job, with `--wake N` to start nodes.
4. `job.py wait` or `results` for the outcome.

## Where each fact lives today

Each row is one kind of fact. "Public" means readable over plain HTTPS with no credentials (checked).

| Fact | Where | Public |
|---|---|---|
| Node settings | `cluster/ops/clusters/*.env` in WSL `~/pisot-ops-main` | no |
| Node shape and price | the same cluster files (`docs/fleet.json` until 2027-01-01) | no |
| Frozen disks | `docs/disks.json` in the repo | yes |
| Machine state, spend, hold reason | `status_orchestrator.json` | yes |
| A node's own meters | `status_<node>.json` (33 KB each) | yes |
| Costs | `status_cost.json` | yes |
| Jobs and node reports | job list under `queue/jobs/` | no (403) |
| Parked markers | `parked/<node>.json` | no (403) |

- **Cluster files:** 9 files, 10.7 KB in all. They are the only place that holds a node's `WAKE` flag, budget, idle grace, job list address and queue.
- **Node feeds:** already hold `vcpus`, `hourly_usd`, `budget_cap_usd`, `disk`, `cum_usd` and `run_mode`, but only as of the node's last run.
- **Orchestrator feed row:** has only `name`, `mode`, `provider`, `state`, `spend_usd`, `hold`.
- **Orchestrator host:** `oci-free-micro`, a 1 GB machine. It checks the nodes every 120 s and uploads every 30 s. It watches 7 nodes, not the PC's local node.

## What is secret and what is not

The 53 distinct keys in the cluster files fall into three groups.\
The repository and the status bucket are public, so the first two groups must never reach either.

**Secrets, never stored in a feed or a document:**

- `PISOT_PULSE_TOKEN`
- `PISOT_NTFY_TOPIC` (a private topic name)
- `OCI_AWS_CREDENTIALS_FILE`, `GCP_AWS_CREDENTIALS_FILE` (paths to credentials)
- `OCI_SSH_KEY`, `AWS_SSH_KEY` (paths to keys)

*(Note: `PISOT_AWS_LIB` was verified on 2026-12-26 as `bool(1)` on `aws-east2.env` and `aws-west2.env`. It is a `0`/`1` toggle, not a credential path, and belongs in the safe/config group below.)*

**Account and instance identifiers, kept only in a private store:**

- `OCI_COMPARTMENT_ID`, `OCI_SUBNET_ID`, `OCI_AD`
- `AWS_SECURITY_GROUP`, `AWS_INSTANCE_PROFILE`, `AWS_KEY_NAME`
- `GCP_PROJECT`, `GCP_INSTANCE`

**Safe to publish:**

- `PROVIDER`, `WAKE`, `PISOT_HOLD`, `PISOT_NODE_NAME`
- `PISOT_T_MIN`, `PISOT_T_MAX`, `PISOT_WINDOW`, `PISOT_REF`
- `PISOT_BUDGET_USD`, `PISOT_HOURLY_USD`, `PISOT_IDLE_GRACE_MIN` (retired 2026-12-29 for `PISOT_IDLE_GRACE_SEC`)
- `PISOT_MACHINE_TYPE`, `OCI_SHAPE`, `OCI_OCPUS`, `OCI_MEMORY_GB`, `AWS_INSTANCE_TYPE`, `GCP_MACHINE_TYPE`
- `AWS_VOLUME_GB`, `OCI_BOOT_GB`, `GCP_DISK_GB`, the spot and preemptible flags
- `PISOT_JOBS` and `PISOT_S3_QUEUE` as on or off (the addresses carry the bucket name)

## Findings

Each finding says what is wrong and how sure the evidence is.

1. **The truth about a node can be wrong.**\
   Oracle kept three powered-off nodes `RUNNING` for six hours.\
   Fixed and merged in pull request #442; it was verified read-only against the real nodes, but the stop-then-start path has not run on a real instance.
2. **The real cluster files exist in one place.**\
   They live only in `~/pisot-ops-main` in WSL.\
   Fixed for reads by #440 (look there, then fall back to the orchestrator feed). A lost laptop loses the only copy of the node settings; the orchestrator host probably holds a subset, which was not checked.
3. **The fast source is too thin.**\
   The orchestrator feed answers state, but not cores, price, budget, `WAKE`, disk or jobs.\
   That is why `fleet` needs the slow path.
4. **Jobs and reports are private.**\
   Any job question needs `aws` credentials and about 9 seconds.
5. **Three sources can drift.**\
   `docs/fleet.json`, the cluster files and the feeds each hold prices and sizes.\
   Only `docs/fleet.json` is checked (`make check`).\
   Since 2027-01-01 that file is gone, and the cluster files are the one source.
6. **The orchestrator host is small.**\
   1 GB of memory limits what it can compute each round.\
   Publishing one more small document is cheap; adding heavy work is not.

## Proposals

None of these is built.\
Each is its own pull request, and 1 and 2 change a running machine, so each needs Drew's approval before deploying.

1. **Publish `status_fleet.json` from the orchestrator.**\
   One public document, rewritten every 30 s with the feed, holding for each node:
   - `name`, `provider`, `state` (with the guest-off correction from #442), `hold`
   - `vcpus`, `hourly_usd`, `budget_usd`, `spend_usd`, `wake`
   - `disk_free_gb`, last report time and age, current job
   - an `age_sec` for the whole document, so a reader can tell it is stale

   It is about 5 KB and no secrets, so it reads in under one second over HTTPS.
2. **Publish a job summary beside it.**\
   `status_jobs.json`: each job's id, state, nodes, and the plain-English `what`, `learn` and `series` the dashboard already shows.\
   It carries no queue contents and no addresses.
3. **Keep the identifiers in a private store on the orchestrator.**\
   One private S3 object per node (`config/<node>.json`) holding the identifiers above, so the cluster files can be rebuilt on any machine.\
   Secrets stay out of it, in each machine's own files.
4. **Make tools read the document first.**\
   `job.py fleet` reads `status_fleet.json` (0.7 s), and falls back to cluster files, then to the cloud, if it is missing or older than 5 minutes.\
   Add one command, `job.py status`, that prints nodes and jobs together from the two documents, so a proposal needs one command instead of two.
5. **Point agents at the one address.**\
   Put the document's address in `AGENTS.md` so an agent does not have to find the cluster files.

Recommendation: 1 and 4 first.\
Together they cut the status question from about 19 s and two commands to under 1 s and one, and they change nothing that starts or stops a machine.\
2 and 3 follow.

## Not covered

- **Live orchestrator host check:** `oci-free-micro` was not logged into to verify its exact `aws --version`, whether `boto3` is installed, or whether its `clusters/*.env` copies match `~/pisot-ops-main`.
- **A timed end-to-end run of the four-command flow:** the timings above are per command.
- **Actual AWS bill verification:** S3 write estimates below are calculated from `us-east-2` PUT pricing (`$0.005 / 1,000` PUTs).
- **Dashboard reader changes:** `status_orchestrator.json` and `docs/dashboard.html` stay unchanged.

## Finalized specification (plan-only, off by default)

Verified against the live AWS bucket policy, `pisot-orchestrator` IAM policy, and all 53 unique keys in the 9 real `~/pisot-ops-main/cluster/ops/clusters/*.env` files on 2026-12-26.\
All new orchestrator publishers and leasing stay **off by default** until Drew approves the live rollout.

### Exact key classification (all 53 live cluster `.env` keys)

- **Group A — local secrets and key/credential paths (6, never in S3 or public feeds):** `AWS_SSH_KEY`, `GCP_AWS_CREDENTIALS_FILE`, `OCI_AWS_CREDENTIALS_FILE`, `OCI_SSH_KEY`, `PISOT_NTFY_TOPIC`, `PISOT_PULSE_TOKEN`.
- **Group B — private IDs and bucket/relay URIs (15, private `config/<node>.json` only):** `AWS_INSTANCE_PROFILE`, `AWS_KEY_NAME`, `AWS_SECURITY_GROUP`, `GCP_AWS_REGION`, `GCP_INSTANCE`, `GCP_PROJECT`, `OCI_AD`, `OCI_AWS_REGION`, `OCI_COMPARTMENT_ID`, `OCI_SUBNET_ID`, `PISOT_COST_LEDGER`, `PISOT_JOBS`, `PISOT_PULSE_URL`, `PISOT_S3_QUEUE`, `PISOT_STATUS_S3_URI`.
- **Group C — non-sensitive settings (32, private `config/<node>.json` and selected `status_fleet.json` fields):** `AWS_INSTANCE_TYPE`, `AWS_REGION`, `AWS_SPOT`, `AWS_VOLUME_GB`, `GCP_DISK_GB`, `GCP_DISK_TYPE`, `GCP_MACHINE_TYPE`, `GCP_SPOT`, `GCP_ZONE`, `OCI_BOOT_GB`, `OCI_MEMORY_GB`, `OCI_OCPUS`, `OCI_PREEMPTIBLE`, `OCI_SHAPE`, `PISOT_AWS_LIB`, `PISOT_BUDGET_USD`, `PISOT_HOLD`, `PISOT_HOURLY_USD`, `PISOT_IDLE_GRACE_MIN`, `PISOT_MACHINE_TYPE`, `PISOT_NODE_NAME`, `PISOT_POWEROFF_WHEN_DONE`, `PISOT_REF`, `PISOT_REPO_URL`, `PISOT_SHADOW_EGRESS`, `PISOT_SHARD`, `PISOT_T_MAX`, `PISOT_T_MIN`, `PISOT_WINDOW`, `PISOT_WORKERS`, `PROVIDER`, `WAKE`.
- **Fail-closed guard (`cluster/ops/config_store.py`):** unknown keys abort `push`; hard regex denylist blocks secret keys/values; anonymous HTTPS probe of `config/` must return HTTP `403` before any upload; rebuilt `.env` files are written `chmod 600`.
- **Out of scope:** `~/.config/pisot/{billed,watchdog}.env` stay operator-local and outside `config_store.py`.

### Live S3 bucket policy and IAM update

- **S3 bucket policy change: none.** `PublicReadStatus` already grants public `s3:GetObject` on `status_*.json`, so `status_fleet.json`, `status_jobs.json`, and `status_orch_<host>.json` are automatically public.
- **Anonymous privacy verified:** `config/_probe.json` returns HTTP `403`; `leases/` is likewise private.
- **`pisot-orchestrator` IAM additions (no `s3:DeleteObject`, no `config/*` write):**
  - `s3:GetObject`: add `queue/jobs/spec/*`, `queue/jobs/nodes/*`, `leases/orchestrator.json`.
  - `s3:ListBucket` prefixes: add `queue/jobs/spec/*`, `queue/jobs/nodes/*`, `leases/*`.
  - `s3:PutObject`: add `status_fleet.json`, `status_jobs.json`, `status_orch_*.json`, `leases/orchestrator.json`.

### `status_fleet.json` (`ORCH_PUBLISH_FLEET=1`, off by default)

- **Cadence & cost:** rewritten every round (`120 s`) and republished every `30 s` from cached state (`~2,880` PUTs/day, `~$0.014/day`).
- **Top-level fields:** `v` (`1`), `generated_at`, `updated_ts`, `last_check_ts`, `age_sec`, `stale_after_sec` (`300`), `check_interval_sec`, `publish_every_sec`, `host`, `owner`, `lease_expires_ts`, `cpu_pct`, `includes_local` (`false`), `jobs_source`, `notes` (self-describing scope, `availability` enum, and commands), `nodes[]`.
- **Per-node fields:** `name`, `cluster`, `provider`, `mode`, `state` (with `#442` guest-off fix), `availability`, `hold`, `hold_by` (`"node"|"person"|"unknown"|null`), `vcpus`, `cpu_pct` (from node feed when available, else `null`), `hourly_usd`, `budget_usd`, `spend_usd`, `remaining_usd`, `wake`, `jobs_enabled` (bool), `queue_enabled` (bool), `disk_free_gb`, `disk_total_gb`, `disk_source`, `last_report_ts`, `report_age_sec`, `feed_updated_ts`, `job`, `idle_poweroff`, `note`.
- **Leak guard:** scan serialized JSON before upload and refuse/alert on `s3://`, `gs://`, `ntfy.sh/`, `ocid1.`, `arn:aws`, `i-<17hex>`, `AKIA`/`ASIA`, or `-----BEGIN`.

### `status_jobs.json` (`ORCH_PUBLISH_JOBS=1`, off by default)

- **Cadence & RAM safety:** read once per `120 s` round (`~720` PUTs/day, `~$0.004/day`), sharing `store.nodes()` with `status_fleet.json`. Force `PISOT_JOBS_READERS=1` on the 1 GB swapless `oci-free-micro` VM (peak `724/952 MB`).
- **Top-level fields:** `v` (`1`), `generated_at`, `updated_ts`, `check_interval_sec`, `stale_after_sec` (`300`), `owner`, `done_limit` (`20`), `counts` (`on`, `stopped`, `done`, `refused`), `notes`, `jobs[]`.
- **Per-job allowlist:** `id`, `state`, `proof`, `work`, `t_min`, `t_max`, `cells_count`, `priority`, `shared`, `nodes`, `active_nodes`, `given_up_nodes` (names only), `same_node_as`, `kind`, `by`, `created_ts`, `started_ts`, `disk_gb`, `disk_grew_gb`, `disk_grew_node`, `budget_usd`, `about` (`what`, `learn`, `series` only).
- **Excluded:** `queue`, `program`, `code`, `workdir`, `pip`, `items`, `certs`, `recheck`, `watch`, `settings`, `enum_q`, `note`, cell lists, claims, S3 URIs, and raw error text.

### Active/standby multi-orchestrator (`ORCH_LEASE_ENABLED=0`, off by default)

- **Per-host feed:** every orchestrator writes only its own public `status_orch_<host_slug>.json` (includes `host`, `role`, `lease_enabled`, `lease_owner`, `lease_expires_ts`, `updated_ts`, `started_ts`, `last_check_ts`, `shape`, `cpu_pct`).
- **Atomic lease:** private `leases/orchestrator.json` (`owner`, `session`, `acquired_ts`, `renewed_ts`, `expires_ts`, `ttl_sec=420`) using S3 conditional writes (`If-None-Match: "*"` / `If-Match: <etag>`). Only the active holder publishes shared `status_*.json`, sends `ntfy` alerts, and starts nodes.
- **Graceful release:** on SIGTERM/SIGINT, conditional `PutObject` sets `expires_ts: 0` (no `s3:DeleteObject` needed).
- **Manual fallback:** `ORCH_MODE=active|standby` works with `ORCH_LEASE_ENABLED=0` for single-host forks or manual takeover without conditional writes.
- **`aws` CLI v1 trap:** `oci-free-micro` has `aws` CLI v1 (no `--if-match`/`--if-none-match`). `lease.py` reuses `cluster/node/aws_lib.py`'s pinned `boto3` and refuses to claim `active` if conditional writes are unavailable.
- **Sleep/wake fencing:** verify both `time.monotonic()` and `time.time()` deltas against the last confirmed renewal before any side effect or shared upload.

### Cloudflare relay budget for live node and job status

| Path | Speed | Payload |
|---|---|---|
| Cloudflare WebSocket | 1 s (existing) | Live node pulse, tasks, `cpu_pct` |
| S3 `status_orchestrator.json` | 30 s (unchanged) | Orchestrator bar, CPU |
| S3 `status_fleet.json` | 30 s (~`$0.014/day`) | Fleet state, `cpu_pct`, `availability`, disk |
| S3 `status_jobs.json` | 120 s (~`$0.004/day`) | Job summary (`on`, `stopped`, 20 `done`) |
| Cloud CLI checks | 120 s (unchanged) | Same `aws`/`oci`/`gcloud` polling rate |

- **Fits easily on the free tier:** Cloudflare Workers Free gives `100,000` requests/day, `13,000` GB-s/day Durable Object duration, and free bandwidth. One object awake all day already uses `~10,800` GB-s (`83%`).
- **Incoming WebSocket messages count 20:1:** riding the existing single Durable Object WebSocket with compact node/job status + `cpu_pct` every `30 s` adds only `~144` requests/day (`0.14%`). Even every `1 s` is `~4,320` requests/day (`4.3%`). Outgoing viewer messages are free.
- **Avoid:** a second Durable Object (pushes duration past `13,000` GB-s/day) and per-item HTTP POSTs (counted `1:1`).
- **Keep S3 too:** the relay stores only the newest pulse in memory; S3 remains the durable HTTPS snapshot for `job.py status` and cold agents.

### Cold-research-AI hardening (`job.py fleet` and `job.py status`)

- **Fast-first fallback:** `job.py fleet` reads HTTPS `status_fleet.json` (`~0.7 s`, fresh `<= 300 s`) first, then cluster files + cloud CLIs, then `status_orchestrator.json`; `--live` bypasses the cached feed.
- **Combined view:** `job.py status [--json] [--all] [--live]` fetches `status_fleet.json` and `status_jobs.json` in parallel (`0` both ok, `2` partial, `1` none).
- **Unambiguous labels:** exclude `oci-free-micro` from `nodes[]`; separate `PARKED` (`hold_by`) from `STOPPED_WAKEABLE` / `STOPPED_MANUAL`; flag `includes_local: false` (`local-pc` not in feed); print explicit `STALE` banners and next-command hints.

### Implementation PR order

1. **PR 1 (`status_fleet.json`):** `watchdog.py` (`ORCH_PUBLISH_FLEET=1`, `cpu_pct`, `availability`, `hold_by`, `notes`, leak guard) + tests + `docs/ORCHESTRATOR.md`.
2. **PR 2 (`status_jobs.json`):** `watchdog.py` (`ORCH_PUBLISH_JOBS=1`, `PISOT_JOBS_READERS=1`, strict allowlist, shared `store.nodes()`) + tests + `docs/ORCHESTRATOR.md`.
3. **PR 3 (`job.py fleet`/`status` + docs):** `wake.py` + `job.py` + `AGENTS.md` + `docs/JOBS.md` + `docs/DEV_ENVIRONMENT.md` + `docs/TEST_RUNS.md` + `docs/RESEARCH_QUICKSTART.md` + `cluster/ops/README.md` + `checks/check_fleet.py` + `docs/FLEET.md`.
4. **PR 4 (`config_store.py`):** 53-key fail-closed backup/rebuild with anonymous HTTP `403` check + tests + `Makefile`.
5. **PR 5 (`lease.py` + per-host feed):** active/standby leasing, sleep/wake fencing, conditional-write probe + tests + `docs/ORCHESTRATOR.md`.
