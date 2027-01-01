# CONTROL Handoff Summary — 128-vCPU Multi-Cloud Cluster Ops

> **Historical snapshot (2026-12-20).**\
> Machine states, `PISOT_AWS_LIB` defaults, and legacy launch commands below are from 2026-12-20.\
> For live fleet state and current job commands, run `python3 cluster/ops/job.py status` and read [`JOBS.md`](JOBS.md), [`cluster/node/README.md`](../cluster/node/README.md), and [`RESEARCH_QUICKSTART.md`](RESEARCH_QUICKSTART.md).

> **Cleanup note.**\
> Files this record names that no longer exist (for example `cluster/control/`, `docs/control-mockup.html`, `cluster/all_shards_watchdog.sh`, `muse-resume/old_racer/`, `docs/archive/`, `analysis/test_patches.py`) were removed in the dead-code cleanup.\
> The last copy of each is in git tag `archive-2026-12`.\
> The text below is unchanged.

*Prepared 2026-12-20 for incoming AI sessions; refreshed 2026-12-20 evening.\
Repository: `d-day/pisot-search` (`main` at `a70fe82`).\
Read [AGENTS.md](../AGENTS.md) first.*\
*Redaction note: Sensitive operational identifiers (AWS account ID, EC2 instance IDs, S3/GCS bucket names & feed URLs, SSH key paths, `ntfy` topic name, and hostnames/IPs) were intentionally stripped by Drew before committing this summary to git.*\
*Note: Full timestamped conversation histories (`docs/CONTROL_HISTORY.md`, 91 turns from `1a429f4a`; and `docs/CONTROL_HISTORY_2.md`, 27 turns from original session `05b6c72d`, including unredacted ops details) exist locally on Drew's machine (excluded from git via `.gitignore`) if deeper context or historical timing comparisons are ever needed.*

---

## 1. Live Infrastructure (1 node running, 1 stopped, 2 terminated; `t = 12..13`)

This lists the machines as they were on 2026-12-20.

*Checked read-only on 2026-12-20 ~16:40 EST.*

| Shard | Provider / Region | Spec | Budget Cap | Status / Mode |
|---|---|---|---:|---|
| **GCP** | GCP `us-central1-a`, instance `gcs-cent1` | `c4-highcpu-32` (32 vCPUs, Spot) | `$8` | **STOPPED** — new node agent on the shared S3 queue (`PR #45` adds its scoped AWS key); the old `pisot-t12` was retired after a backup snapshot |
| **AWS-e2** | AWS `us-east-2` | `c7i.8xlarge` (32 vCPUs) | `$8` | **STOPPED** — instance kept (Spot, stop on interruption); only its 30 GB volume bills |
| **AWS-e1** | AWS `us-east-1` | `c7i.8xlarge` | `$8` (`~$5.17` rem) | **TERMINATED 2026-12-20** — archived (S3 + local), awaiting redeploy |
| **AWS-w2** | AWS `us-west-2` | `c7i.8xlarge` | `$8` (`~$4.97` rem) | **TERMINATED 2026-12-20** — archived (S3 + local), awaiting redeploy |

- **Nothing is on a timer.**\
  The GCP node keeps billing until someone stops it.\
  Per `AGENTS.md`, show the costs and ask before launching or restarting anything.\
  For a job, the system picks the node (`job.py start ... --wake auto`); for a new machine or a resize, Drew chooses where.
- **Retained on AWS:** 7 EBS snapshots on 2026-12-25 (2 in `us-east-1`, 3 in `us-east-2`, 2 in `us-west-2`), plus 1 Google snapshot. The list with what each is for is in `docs/disks.json`.
- **Cloud CLIs (in WSL Ubuntu):** `gcloud` (`~/google-cloud-sdk/bin/gcloud`), `aws` (`~/.local/bin/aws`), and `gh` on Windows (`C:\Program Files\GitHub CLI\gh.exe`, signed in as `d-day`).\
  Exact IDs and bucket URIs stay in local `docs/operational_secrets.md` / `docs/CONTROL_HISTORY.md` (gitignored).
- **Quotas:** AWS Paid Plan (free credits first), 32 Spot vCPUs in us-east-1/us-east-2/us-west-2/eu-north-1, 5 elsewhere; GCP stays at 32 vCPUs (96-vCPU request denied).
- **S3 Work-Stealing Queue (`s3://<status-bucket>/queue/t12-13/{done,claims}/`):** conditional `IfNoneMatch` / `IfMatch` leases (`lease_ttl=1800s`, heartbeat); `cluster/s3_queue.py` falls back to `awscli` on Ubuntu 24.04.\
  Nodes use a pinned `boto3` of their own instead; this is on by default (`PISOT_AWS_LIB=0` in `node.env` turns it off; `cluster/node/README.md`, "AWS library").\
  Nodes now **release their leases when stopped** (`release_all()`), so another node can take the tasks immediately.
- **Generic node agent (new, PR #36):** `cluster/node/` runs the same way on any machine, configured by one `node.env`.\
  `cluster/ops/` has local bash scripts `deploy / start / stop / update / teardown <cluster>` for `PROVIDER=aws|gcp|local` (see `cluster/ops/README.md`; real `clusters/*.env` are gitignored).\
  The existing GCP and AWS-e2 nodes were **not** migrated to it.
- **Fleet control panel (PR #31):** disabled until further notice (setup was not completed).\
  The dashboard link reads "Control (soon)".\
  A redesign proposal is `docs/control-mockup.html` (PR #37, mock data only).

## 2. Current State (as of 2026-12-20 ~16:40 EST)

This is how far the search had got on that date.

- **Progress:** `t = 12` is **complete** — all `26/26` tasks under certified caps are in the merged ledger (`a37c3b9`).\
  `22` of its survivors are `BUDGET_EXCEEDED`: **undecided, not ruled out**.\
  `t = 13` is partial (`10` rows in the ledger).\
  **`0` valid Pisots** found.
- **Undecided survivors:** the worker certifies survivors inline with a small budget, so hard ones end up `BUDGET_EXCEEDED`/`ERROR`.\
  `muse-resume/pipeline/recertify.py` (new on `main`) reruns them with rising budgets (2M, 20M nodes) at low priority and appends to `recert_results.jsonl`; it never rewrites the ledger.\
  `--summary` shows what is unresolved.\
  The worker starts it automatically after a task with undecided survivors (`PISOT_RECERTIFY=0` disables).\
  GCP held about `1,148` undecided survivors across t=11..13 when it was written.
- **Stop / start behaviour (node agent):** SIGTERM = 30 s drain, SIGUSR1 = patient drain (180 s); in-flight subtasks checkpoint, leases are released, exit code `75` means "stopped, work remains".\
  Before every start `update.sh` applies the newest code **unless** tasks are in flight and `ENUM_Q_VERSION` changed (then it holds).\
  Measured on Drew's PC: stop about 3 s, start about 6 s, restart-with-update about 5 s.
- **Local node:** Drew's PC can run as a node (`PROVIDER=local`, user-level service in `~/.pisot`, 2 workers, lowest priority, no auto-start).\
  It is currently stopped and only has t=9 test data.
- **Unwound shards:** `AWS-e1` (`480` rows, `22` splits, `1.05B` in-flight nodes) and `AWS-w2` (`470` rows, `10` splits, `39.77B` in-flight nodes) were archived with verified SHA-256 (S3 + local PC), synced into S3 `done/`, and torn down (Spot requests cancelled, instances terminated, root volumes deleted; EBS snapshots retained).
- **Orchestrator:** its replacement, `cluster/orchestrator/watchdog.py`, leaves parked nodes (stopped on purpose) off; see `docs/ORCHESTRATOR.md`.\
  It is not deployed yet.
- **Local Watchdog:** the `PisotCloudWatchdog` scheduled task (`cluster/all_shards_watchdog.sh`) is **Disabled** as of 2026-12-20.\
  If enabled it would restart `AWS-e2` and `GCP` whenever they are stopped (it skips a shard that finished or hit the 95% budget cap), so leave it off while e2 is intentionally stopped.

## 3. Standard Operating Procedures (SOPs)

These are the set ways of doing routine jobs, so that no work is lost.

### A. **`Warm-Resume + S3 Sync`** (Preferred Restart / Upgrade Strategy — 0% Lost Work)
Never wipe `q_search_checkpoint/` unless explicitly asked (in-flight checkpoints routinely hold 40–120B nodes / $5–$15 of work):
1. Check which nodes write to the S3 queue.
   - **On the queue:** a node writes each finished cell to `s3://<status-bucket>/queue/t12-13/done/` itself (`cluster/s3_queue.py`), so there is nothing to sync by hand before a restart.
   - **Which nodes:** the nodes whose cluster file sets `PISOT_JOBS` reach S3.\
     `gcs-cent1` is listed as reaching it (its credentials were not tested); the old GCP shard (`--shard 0/4`) did not.
2. Ask before restarting a node that is not on the queue.
   - **Why:** it keeps its rows only in its own `data/` folder.
   - **Saving them:** the old way was to copy `done/` records into its `q_search_results.jsonl`; `cluster/ledger_archive.py` and `muse-resume/pipeline/merge_results.py` now add rows to the ledger.
3. Update each node with `cluster/ops/update.sh CLUSTER`, and do not log in to restart a worker by hand.
   - **What it does:** a running node gets a patient drain and a restart, and its start-up step runs the safe updater (`cluster/node/update.sh`).\
     A stopped node updates itself the next time it starts.
   - **What the updater does:** it fetches the newest commit and checks it out detached, never uses `reset --hard` or `clean`, and rebuilds `enum_q` only if `enum_q.c` changed (`cluster/build_linux.sh`).\
     It holds the update back if tasks are in flight and `ENUM_Q_VERSION` changed.
   - **Check first:** `update.sh CLUSTER --check` only reports what an update would do.\
     `--force` restarts in-flight tasks, so ask before using it.
   - **Never `git reset --hard` on a live worker:** `muse-resume/pipeline/q_search_results.jsonl` is tracked in git, so a hard reset silently reverts completed rows.
   - **Stop order, if a worker is ever stopped another way:** `run_job.sh` before `worker.py`, or the machine powers itself off (`AGENTS.md`, `STOP-ORDER`).
   - **Claims:** clear `s3://<status-bucket>/queue/t12-13/claims/` only if ALL S3-queue AWS nodes are stopped.\
     Then start the nodes with `cluster/ops/start.sh`; a start runs the node's own service, so there is no `run_job.sh` to launch by hand.

### B. Clean Shutdown + Merge Results

This stops the nodes and saves what they found.

1. Stop the nodes with `cluster/ops/stop.sh CLUSTER` (several clusters, or `all` with `--yes`).
   - **What it does:** a patient drain, then power off.\
     A node still in its out-of-work wait is refused unless you add `--skip-grace`, so its data can be collected first.
   - **No restart:** the orchestrator leaves a node stopped on purpose alone (`docs/ORCHESTRATOR.md`).
2. Copy the finished-cell records from the S3 queue's `done/` folder to a local folder with `aws s3 sync`.\
   Do not `scp` rows off a node.
3. Archive the records that are new: `python3 cluster/ledger_archive.py add done/*.json`.
   - **Summaries:** it also writes the small summary file beside each new cell that the dashboard reads.
   - **Safe to repeat:** it skips cells already in `q_search_results.jsonl`.
   - **Never changes a cell:** an archived record that differs is reported as a problem.
4. Check that `valid_pisots == 0` in the new rows, run `make check`, then commit on a branch and open a pull request.
   - **Rows from another `q_search_results.jsonl`:** merge them with `muse-resume/pipeline/merge_results.py`, never by hand.
   - **Conflicts:** it refuses two rows for one cell with different survivors.

### C. Push Notifications (`ntfy`) — Strict 5-Event Policy
User only wants alerts for: (1) startup benchmark, (2) valid Pisot found (`urgent`), (3) job done, (4) watchdog/budget failure, (5) shard imbalance.\
All notification titles include region/hostname (`02c8a00`).\
The current list, and the 10-minute out-of-work notice, are in `docs/NOTIFICATIONS.md`.

### D. Windows PowerShell 5.1 & WSL2 Persistence Caveats

These are problems with running the project from a Windows computer.

- No `&&`, `||`, `<`, or nested `\"` inside `"..."` in PowerShell.\
  Put multi-line WSL/SSH/Python scripts in a `.sh`/`.py` file and invoke `wsl -d Ubuntu -- bash /mnt/c/...`.
- **WSL2 idle shutdown (`vmIdleTimeout`) & Antigravity Job Object:** Background `setsid` Linux daemons inside WSL2 get killed when no `wsl.exe` client remains attached (default idle timeout), and Windows child processes spawned from agent `run_command` die on Job Object close / server restart.\
  Always launch persistent local watchdogs (`PisotCloudWatchdog` for `cluster/all_shards_watchdog.sh`, or `PisotPipelineWatchdog` via `muse-resume/pipeline/start_watchdog.ps1`) as a **user-level Windows Scheduled Task** (`ExecutionTimeLimit = PT0S`, `MultipleInstances = IgnoreNew`, 5-min repeat trigger) so an active hidden `wsl.exe` client stays attached and survives server restarts and sleep/wake.
- **Compact mobile notifications:** Keep `watch_status.py` notification lines `<= 28` chars for iPhone 13 Pro without line-wrapping.
- `gh` is installed on Windows (`C:\Program Files\GitHub CLI\gh.exe`, signed in as `d-day`); use it for PRs.\
  It is not installed in WSL.\
  Make changes on a branch and open a PR; do not push to `main`.
- WSL shuts itself down when idle and the git-over-HTTPS clone from WSL can stall; run long jobs from a script with an attached `wsl.exe` and set `GIT_HTTP_LOW_SPEED_LIMIT/TIME` to fail fast.

### E. Redeploying Unwound AWS Shards (`AWS-e1` / `AWS-w2`)
1. **Restore state before first worker start:** After provisioning a replacement Spot instance and building `enum_q` (`bash cluster/build_linux.sh`), extract the shard's unwind archive (`unwind-e1-2026-12-20.tar.gz` or `unwind-w2-2026-12-20.tar.gz`) and restore `q_search_checkpoint/`, `q_search_results.jsonl`, and `cost_state.json` (plus `run_job.sh`) *before* starting the worker.\
   This preserves `~1.05B` in-flight nodes for E1 and `~39.77B` in-flight nodes for W2.
2. **Remaining budget per shard:** `AWS-e1` has `~$5.17` remaining (`$2.83/$8.00` spent); `AWS-w2` has `~$4.97` remaining (`$3.03/$8.00` spent).\
   Restoring `cost_state.json` with `--budget-usd 8` automatically enforces the remaining budget.
3. **Status feed key names:** Reuse `status_aws.json` for `AWS-e1` and `status_aws_west2.json` for `AWS-w2` so the dashboard quadrants resume seamlessly.
4. **Never `git reset --hard` on an instance:** Because `q_search_results.jsonl` is git-tracked, a hard reset wipes local progress.\
   Always update scripts with single-file checkout (`git fetch origin main && git checkout origin/main -- muse-resume/pipeline/watch_status.py`).
5. **Post-redeploy cleanup:** Once replacement instances are verified running and reporting green, delete the retained snapshots that `docs/disks.json` says are kept until the redeploy; their ids are in the local `docs/disk_ids.local.json` and add the new instance IDs to `cluster/all_shards_watchdog.sh`.
6. **Prefer the node agent for new nodes:** `cluster/ops/deploy.sh <cluster>` creates a node that installs `cluster/node/` itself, and `stop.sh` / `start.sh` / `update.sh` / `teardown.sh` manage it.\
   Restore the unwind archive into the node's `/var/lib/pisot/data` before its first worker start (the same checkpoint rules apply).

## 4. Operational Timings and Process Notes (measured 2026-12-20/21)

Timings come from the cloud records and node logs, not from wall-clock wrappers.\
Costs are at the Spot prices seen during the tests.

### Measured timings

This is how long common actions took when measured.

| Operation | Time | Source |
|---|---|---|
| Deploy (AWS us-east-1), EC2 launch to node service started | about 67 s | EC2 LaunchTime; bootstrap marker and service start |
| Stop, `stop.sh` request to powered off (AWS us-east-1) | about 57 s | stop log; EC2 `StateTransitionReason` |
| Stop, `stop.sh` on an idle node (AWS us-west-2) | 74 s | `time` on the command |
| Start, request to EC2 running | about 18 s | EC2 `LaunchTime` |
| Start, EC2 running to OS booted | about 8 s | `uptime -s` |
| Start, OS booted to service active | about 7 s | `systemctl show -p ActiveEnterTimestamp` |
| **Start, request to service active** | **about 33 s** | sum of the above |
| Status feed interval (`watch_status.py -i 30`) | about 48 s observed between writes | `updated_ts` in the status object |

### Procedures

These habits keep measurements and settings right.

- **Read timings from the machine.**\
  For EC2, use `LaunchTime` and `StateTransitionReason`.\
  On the node, use `uptime -s`, `systemctl show -p ActiveEnterTimestamp pisot-node` and the bootstrap marker.\
  Don't rely on `time` around a pipeline; a pipeline gave "0 s" for a 57 s stop.
- **Confirm a start or stop from the cloud side,** not from the script's exit code.\
  A tool result can go missing mid-run, so check the instance state again before repeating a step.
- **Verify a deploy with four checks:** service active, `PISOT_HOLD` set as intended, no `enum_q` processes, and `node.env` byte-identical to what `render_node_env` produces from the cluster file (matching SHA-256).
- **Config values go in the cluster file.**\
  Each node's file must set its own name, its own status object, and its own `PISOT_REF`.\
  Copied files need those lines changed.

### Dashboard

This explains when the dashboard shows a node as live.

- The dashboard shows a node as **LIVE** when its status object is under 60 s old.\
  An idle node therefore appears live only if it keeps writing its status.
- The feed interval was 120 s, which made an idle node flicker to STALE for about half of each cycle.\
  It is now 30 s (PR #47 merged).
- An idle held node reads as LIVE with 0 active nodes, which is the intended behaviour.

### Process notes

These are lessons about pausing and stopping nodes.

- **Hold mode (`PISOT_HOLD=1`)** keeps the status feed and cost guard running but starts no worker: no search, no queue claims, no power-off.\
  It is the right way to test deploy, start, stop and teardown.\
  Setting `PISOT_WORKERS=0` is not equivalent, because the worker clamps the count to at least one and still searches.
- **Stop drains and releases.**\
  A patient drain writes checkpoints and releases queue leases.\
  Released leases show `session: null` and `ts: 0`, and any node can claim those tasks after that.
- **Checkpoints stay on the disk that wrote them.**\
  A node resumes only the checkpoints on its own disk.\
  Restore checkpoints to the node that will run the task before it starts.
- **Leases expire by timestamp.**\
  A node that stops without draining leaves claims that another node can take over after the lease TTL.\
  The `gcs-cent1` deploy took over seven tasks whose checkpoints were on another node's disk.
- **Spot quota and key pairs:**
  - `MaxSpotInstanceCountExceeded` appeared once, right after a termination.\
    A retry about 90 s later succeeded.
  - Key pairs are per region, and a name can point to different key material.\
    The local key matches the us-east-2 `pisot-ssh` but not the us-west-2 one, so it was imported under its own name in us-west-2 and us-east-1.
  - Security groups are per region.\
    Look up the group ID in each region.
- **Cost settings need checking.**\
  `PISOT_HOURLY_USD` is a fixed value that the cost guard uses.\
  The `aws-east1` config still has 0.40, while the observed Spot price was about 0.60 in us-east-1.\
  Set it per node from the price seen at deploy time.
- **Shell pitfalls on this machine:**
  - Nested quoting across `wsl bash -c` and `git commit -F -` broke more than once.\
    Put multi-line commands and messages in script files.
  - `git push --force-with-lease` needs an explicit `=<branch>:<sha>` when the remote has no tracking ref.
  - `deploy.sh --dry-run` needs `--yes` when it isn't interactive.
  - Nodes running as root can't read a repo owned by the service user without `git -c safe.directory='*'`.
