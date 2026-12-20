# Pisot search fleet operations plan

> **Context.** Administration plan for the project owner's own cloud
> accounts (GCP/AWS) running a pure-mathematics enumeration (Pisot
> numbers). This document covers authorized cloud administration only:
> how the owner's own worker instances are launched, monitored, and
> retired, using each provider's official access mechanisms
> (GCP Identity-Aware Proxy, AWS Systems Manager). Companion document:
> `docs/ETA_AND_MEASUREMENT_PLAN.md`.

## 12. Addendum: easier remote control (GCP IAP + AWS SSM)

Problem: Hanna's VM egress resets outbound port 22, and no GCP
credentials were handed over, so all instance-internal work routes
through T3/Drew's WSL. HTTPS egress works (status feeds, AWS API,
`iap.googleapis.com`, `compute.googleapis.com`,
`tunnel.cloudproxy.app` all reachable, checked 2026-12-20). So use
cloud-native tunnels that ride HTTPS/443:

### GCP: IAP TCP forwarding (`gcloud compute ssh --tunnel-through-iap`)

How it works: `gcloud` opens an authenticated HTTPS/WebSocket tunnel
to Google's IAP endpoint; IAP connects to the VM's internal IP:22
from `35.235.240.0/20`. VM needs no external IP. SSH auth still
applies inside the tunnel (existing `google_compute_engine` key in
instance/project metadata, or OS Login).

Setup checklist (Drew/T3, once):
1. Enable IAP API in the project (`iap.googleapis.com`).
2. Firewall: allow ingress tcp:22 from `35.235.240.0/20`, scoped by
   target tag/service account to the pisot shard(s) only:
   `gcloud compute firewall-rules create allow-ssh-ingress-from-iap
   --direction=INGRESS --action=allow --rules=tcp:22
   --source-ranges=35.235.240.0/20 --target-tags=<shard-tag>`
3. Create a dedicated service account for Hanna (not Drew's personal
   login), least privilege: `roles/iap.tunnelResourceAccessor`
   (ideally bound per-instance), plus compute read
   (`compute.instances.get/list`, `compute.projects.get`) so
   `gcloud compute ssh` can resolve the instance. Avoid
   `compute.instanceAdmin.v1` if possible — it can push SSH keys /
   set metadata; test first with the pre-existing metadata key +
   `--ssh-key-file`. Add start/stop permissions only as a separate,
   explicitly-scoped grant if ops need them.
4. Provide the service-account credential and SSH key to the operator through the owner's existing private channel; store with restricted permissions; never record values in repo, chat, or notes.
5. Hanna installs Google Cloud SDK under `~/workspace/tools/`
   (not present on her VM today; 149G free, Python 3.12 — fine),
   activates SA, tests:
   `gcloud compute ssh <instance> --zone=<zone> --tunnel-through-iap
   --ssh-key-file=<key> --command='hostname; uptime'`
   then a no-op worker-status read before any mutating op.
6. Fallbacks if `gcloud compute ssh` wants metadata-write perms:
   `gcloud compute start-iap-tunnel <instance> 22
   --local-host-port=localhost:2222` + plain
   `ssh -p 2222 -i <key>`, or ProxyCommand with `--listen-on-stdin`.
   OS Login (`roles/compute.osLogin`/`osAdminLogin`) is the cleaner
   long-term auth if metadata keys prove awkward with an SA.

Risks/notes: long-lived SA key on Hanna's VM — scope it narrowly,
rotate on redeploy, audit via GCP logs (IAP tunnel access is logged);
IAP is not for bulk transfer (fine for ops; results already move via
S3/GCS). Firewall rule exposes :22 only to Google's IAP range, which
is strictly better than any direct-SSH exposure.

### AWS: SSM Session Manager / Run Command (same trick, other cloud)

AWS shards: attach IAM role with `AmazonSSMManagedInstanceCore`
(SSM agent is preinstalled on Ubuntu AMIs; verify), then Hanna can
`aws ssm start-session` / `send-command` over HTTPS with the existing
`pisot-cli` identity + added `ssm:StartSession/SendCommand` perms
scoped to the shard instances. No inbound ports, no SSH egress
needed, full command audit in CloudTrail/SSM logs. Prefer
`send-command` with an allowlist of ops (restart watch_status,
warm-resume worker, sync results) over interactive sessions for
routine work; interactive session for diagnosis.

### What not to build

A home-grown control channel (shard polls S3/GCS for command objects)
works over HTTPS on both clouds but is a bespoke command channel:
signing, replay protection, allowlists, audit — all re-inventing
IAP/SSM worse. Only consider if IAP+SSM both prove impossible.

### Acceptance test

From Hanna's VM, no T3 in the loop: (a) GCP IAP ssh `hostname`,
(b) read worker/watch_status process state, (c) AWS SSM
`send-command` hostname on E2, (d) one real but reversible op
(e.g. restart watch_status on one shard) with feed verification.
Then update ops notes: T3 becomes backup, not bottleneck.

## 13. Addendum: symmetric fleet — no special shards

Goal: any worker, any cloud, spin up/down cleanly; no instance holds
unique state or a privileged role. Verdict: **achievable at the
logical level**; physical/economic asymmetry (price, spot capacity,
CPU speed, quotas) remains and is handled by measurement, not by
special-casing code paths.

### Why shards are special today

- GCP: deterministic `--shard 0/4` hash slice, no S3 access, local
  results/checkpoints authoritative for its slice, manual S3-done
  fold-in on restart, GCS status feed, own budget guard.
- AWS: dynamic S3 work-stealing queue (claims/done), S3 status,
  paired A1/B0 claiming, spot restart logic, per-region budgets.
- Everywhere: authoritative state on the instance root volume —
  `q_search_checkpoint/` (split state, survivor sidecars, qparts,
  qcache), results file, `cost_state.json`. Losing an instance means
  extraction/unwind archaeology (E1/W2, 2026-12-20) instead of just
  lease expiry. Worker pending list built once at startup (§11);
  watchdog lives on Drew's PC with provider-specific restart rules;
  binary built/PGO'd per machine with no pinned identity in results.

### Symmetric design

1. **One canonical shared store** (object storage) for queue +
   ledger + checkpoints + status, reachable from both clouds.
   Options: S3 as canonical (GCP workers get scoped AWS keys — they
   already need queue access; cross-cloud egress is small: claims,
   done rows, checkpoint deltas), or GCS canonical (AWS workers get
   scoped GCP SA), or mirrored buckets with one designated writer
   per object prefix. Pick one canonical; mirroring for reads only.
   Conditional writes exist on both (S3 `IfNoneMatch`/`IfMatch`,
   GCS `ifGenerationMatch`) — the existing lease design ports.
2. **Stateless workers**: bootstrap is identical everywhere — pull
   code at pinned git SHA, build or fetch `enum_q` (record binary
   hash in shadow ledger), join queue, claim tasks. No shard hash,
   no provider branch in worker.py beyond a thin launch adapter
   (instance type, hourly rate, credentials source).
3. **Checkpoint state in the store**, not (only) on disk: on each
   subtask completion (or every N sec / M subtasks), upload split
   state + survivor sidecar delta + qparts manifest under
   `ckpt/<task>/`, conditional on lease ownership. Local disk is a
   cache. Preemption/termination = lease expires (existing 1800s
   TTL), another worker claims and resumes from store checkpoint.
   No unwind, no snapshot extraction, no "never wipe" terror —
   worst case is re-doing ≤ checkpoint-interval work.
   Size check needed: split JSON + surv sidecars for heavy tasks;
   delta/compress, and qcache can be shared via store or treated as
   disposable optimization (B0 twin pairing becomes a scheduling
   hint, not correctness).
4. **Results/shadow/status as store objects**: `done/<key>.json`
   (exists), `shadow/<run_id>/...` events (§4), `status/<worker>.json`
   heartbeats. Dashboard and ETA read the store, not per-provider
   feeds; coverage/denominators computed once, correctly (§1.5).
   Merge/dedupe by key with survivor-conflict check (existing
   `merge_results.py` logic) as a store-side invariant, idempotent
   under at-least-once execution.
5. **Reconciler instead of watchdog-on-PC**: desired state =
   {workers per provider, budget cap, t range, caps version, code
   SHA}; thin provider adapters (GCP IAP/Compute API, AWS SSM/EC2
   API, §12) launch/terminate to match, respecting spot capacity
   and per-provider price. Budget is a fleet budget with per-provider
   burn rates, not four siloed caps with stranded remainders.
   Clean spin-down = stop claiming, checkpoint, exit; or just
   terminate — lease expiry + store checkpoints make it safe.
6. **Heterogeneity by measurement**: on join, worker runs the
   startup bench and registers measured core-sec rate + hourly cost;
   scheduler/ETA use measured $/core-sec per worker. Faster/cheaper
   workers naturally get more claims via work-stealing. Claim
   granularity can later move from task to spec-batch for straggler
   control (§3), same lease machinery.

### What stays asymmetric (and that's fine)

Spot capacity/prices/quotas per provider/region, CPU generation
(c4 vs c7i per-core speed), egress pricing, failure modes. The
reconciler sees these as prices and availability, not as different
kinds of shard. If a provider is down or overpriced, desired-state
shifts workers elsewhere; no work is stranded because no state is
local.

### Migration (no flag day, live search keeps running)

1. Give GCP worker S3-queue access (scoped keys) and drop `--shard`
   hash in favour of the same queue AWS uses; delete the manual
   GCP fold-in SOP. (Also fixes duplicate/capped admission via §11
   reconciliation reading shared done.)
2. Checkpoint upload to store behind a flag; verify resume-from-store
   on a killed test worker; then make local disk cache-only.
3. Unified bootstrap script + pinned SHA + binary hash in shadow
   events; status/shadow/done all in store; dashboard reads store.
4. Reconciler + fleet budget; retire PC watchdog and per-shard caps;
   IAP/SSM (§12) become break-glass, not routine control.
5. Delete provider branches from worker/watch_status; keep adapters
   only in launch/reconcile layer.

Risks: object-store request cost/latency at subtask frequency
(batch checkpoint uploads; measure), cross-cloud credential scope
on workers (least-privilege, per-worker, short-lived where
possible), checkpoint size for survivor-heavy tasks, and
at-least-once duplicate execution (already present today; make
merge idempotence explicit and tested).


## 16. Addendum: any-model orchestration + watchdog on a shard

### Orchestration interface (model-agnostic)

Any of Drew's models — Fable, OpenAI, Muse (Hanna), Antigravity,
and future ones — must be able to
orchestrate the whole system without chat-history archaeology or a
specific PC being awake:

- **State in the store, not in chat**: desired state, caps/config
  version, queue/claims/done, shadow ledger, status heartbeats,
  budget, chosen params — all readable as JSON objects (§13). A
  model cold-starting reads desired-vs-actual and acts; handoff =
  store state + this plan + ops runbook in repo.
- **Small allowlisted ops API/CLI** (same for every model):
  `status`, `set-desired` (workers/budget/t-range/caps version),
  `drain`, `restart-worker`, `abandon-task`, `promote-version`,
  `sweep-params`, each with `--dry-run`, idempotency key, and
  structured JSON output. No raw shell on shards for routine ops;
  IAP/SSM (§12) is break-glass and audited.
- **Per-model identities**: each orchestrator gets its own scoped
  credentials (cloud SA/IAM user + repo access), least privilege,
  revocable independently; every action writes a shadow/audit event
  with actor identity. Spend-increasing or destructive ops above a
  threshold require Drew approval; routine ops within desired-state
  bounds do not.
- **Secrets** in cloud secret manager / scoped credential files,
  never in repo, chat, or model memory. Runbook documents where
  each credential lives and how to rotate, without values.
- **Guardrails in code**: ops API refuses out-of-universe claims,
  budget-cap breaches, and un-parity-checked promotions regardless
  of which model asks (§15 invariants).

### Watchdog on a shard (not Drew's PC)

- Watchdog/reconciler runs as a lightweight role on one of the
  fleet workers (negligible CPU), holding a **leader lease** in the
  shared store (conditional write, heartbeat renewal). If that shard
  dies or is preempted, another worker acquires the lease and takes
  over — watchdog placement is itself symmetric (§13), no special
  shard.
- Duties: desired-vs-actual reconciliation (§13.5), stale-version
  worker drain (§15), lease/claim expiry cleanup, budget guard,
  alerts (ntfy) on valid Pisot / job done / budget / imbalance.
- Self-watchdog paradox: if the entire fleet is down, no shard can
  restart it. Mitigations: provider-native minimum capacity /
  health-check restart for at least one worker per provider in use,
  plus an external dead-man's switch (heartbeat object in store;
  cloud scheduler/alarm or ntfy check alerts Drew if stale > X min).
  Drew's PC becomes an optional observer, never a dependency.
