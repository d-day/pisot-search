# CONTROL Handoff Summary — 128-vCPU Multi-Cloud Cluster Ops

*Prepared 2026-12-20 for incoming AI sessions. Repository: `d-day/pisot-search` (`main` at `02c8a00`).*
*Redaction note: Sensitive operational identifiers (AWS account ID, EC2 instance IDs, S3/GCS bucket names & feed URLs, SSH key paths, `ntfy` topic name, and hostnames/IPs) were intentionally stripped by Drew before committing this summary to git.*
*Note: Full timestamped conversation histories (`docs/CONTROL_HISTORY.md`, 91 turns from `1a429f4a`; and `docs/CONTROL_HISTORY_2.md`, 27 turns from original session `05b6c72d`, including unredacted ops details) exist locally on Drew's machine (excluded from git via `.gitignore`) if deeper context or historical timing comparisons are ever needed.*

---

## 1. Live Infrastructure (4 Shards, 128 vCPUs Total, `t = 12..13`)

| Shard | Provider / Region | Spec | Budget Cap | Mode |
|---|---|---|---:|---|
| **GCP** | GCP `us-central1-a` | `c4-highcpu-32` (32 vCPUs) | `$12` | `--shard 0/4` |
| **AWS-e1** | AWS `us-east-1` | `c7i.8xlarge` (32 vCPUs) | `$8` | `--s3-queue --window 5` |
| **AWS-e2** | AWS `us-east-2` | `c7i.8xlarge` (32 vCPUs) | `$8` | `--s3-queue --window 5` |
| **AWS-w2** | AWS `us-west-2` | `c7i.8xlarge` (32 vCPUs) | `$8` | `--s3-queue --window 5` |

- **Cloud CLIs (in WSL Ubuntu):** `gcloud` (`~/google-cloud-sdk/bin/gcloud`) and `aws` (`~/.local/bin/aws`), with per-region AWS SSH keys in `~/.ssh/` (see local `cluster/all_shards_watchdog.sh` or `docs/CONTROL_HISTORY.md` on Drew's machine for exact VM/instance IDs and bucket URIs).
- **Quotas:** AWS Paid Plan (using free credits first, 32 Spot vCPUs/region); GCP stays at 32 vCPUs (96-vCPU request was denied).
- **S3 Work-Stealing Queue (`s3://<status-bucket>/queue/t12-13/{done,claims}/`):**
  - Conditional `IfNoneMatch` / `IfMatch` leases (`lease_ttl=1800s`, 600s ETag CAS heartbeat).
  - `cluster/s3_queue.py` auto-falls back to `awscli` on Ubuntu 24.04 (apt `botocore` lacks `IfNoneMatch`/`IfMatch`).
  - `muse-resume/pipeline/worker.py` honors `--window` in `--s3-queue` mode (`4ac74eb`) and pre-claims `B0` twins alongside `A1` for local `qcache` dedupe.

## 2. Current State (as of 2026-12-20 09:04 EST)
- **Progress:** `t = 12` is **~95% done** (`35+/38` cleared); `t = 13` is **~20% done** (`484` synced on GCP, `470–480` on AWS shards, **`0` valid Pisots**, `$11.05` cumulative spend).
- **Expected Remaining Wall-Clock:** `t = 12` clears within ~30–60 min; full `t = 13` (`~500–800B` nodes total) projects to **~10–15 hrs (~`$16–$24` total)** at ~12–15M/s fleet rate.
- **Active Nodes:** GCP (`81.9%` CPU) and `AWS-e2` (`100%` CPU) are running (`v0.8` + PGO, `02c8a00`). `AWS-e1` is stopped with `MaxSpotInstanceCountExceeded` on restart (likely a stale open Spot request or quota limit); `AWS-w2` was Spot-preempted at `13:50Z` and currently returns `InsufficientInstanceCapacity`.
- **Local Watchdog:** Running under Windows Task Scheduler (`PisotCloudWatchdog` -> `cluster/all_shards_watchdog.sh`, logging to `cluster/all_shards_watchdog.log`). Checks each shard's live `status*.json` every 120s before restarting so cleanly finished (`active_tasks == 0 & completed_tasks > 0`) or budget-capped (`>= 95%`) VMs are **never** restarted in an idle-billing loop. Exits cleanly once all 4 shards finish/cap.

## 3. Standard Operating Procedures (SOPs)

### A. **`Warm-Resume + S3 Sync`** (Preferred Restart / Upgrade Strategy — 0% Lost Work)
Never wipe `q_search_checkpoint/` unless explicitly asked (in-flight checkpoints routinely hold 40–120B nodes / $5–$15 of work):
1. Sync any locally completed `t >= 12` tasks from `q_search_results.jsonl` into `s3://<status-bucket>/queue/t12-13/done/`.
2. Sync S3 `done/` into GCP `q_search_results.jsonl` and delete duplicate `split_*.json` on GCP (because GCP runs `--shard 0/4` without S3 access).
3. On each VM via **heredoc SSH** (`ssh ... <<'REMOTE'`):
   - **CRITICAL:** Kill `run_job.sh` **FIRST** (`pkill -KILL -f '[r]un_job\.sh'`), BEFORE killing `worker.py` — otherwise `run_job.sh` falls through to `sudo poweroff`!
   - Never run `pkill -f` inline inside `ssh "cmd"` (it kills the SSH shell itself); always use heredoc + `[r]` bracket trick.
   - `git fetch origin main && git reset --hard origin/main` (does NOT touch untracked `q_search_checkpoint/`).
   - If `enum_q.c` changed: `bash cluster/build_linux.sh` (2-pass PGO + `-fno-math-errno`).
   - Clear `s3://<status-bucket>/queue/t12-13/claims/` only if ALL S3-queue AWS nodes are stopped, then relaunch `setsid bash ~/run_job.sh </dev/null >>/tmp/run_job.out 2>&1 &`.

### B. Clean Shutdown + Merge Results
1. Kill local `all_shards_watchdog.sh` first so it doesn't restart stopped VMs.
2. Sync S3 `done/` + `scp` `q_search_results.jsonl` from GCP and all running AWS nodes.
3. Stop GCP VM (`--async`) and all 3 AWS instances (`aws ec2 stop-instances`).
4. Deduplicate/merge by `(case, t, delta, L)` into `muse-resume/pipeline/q_search_results.jsonl` on `main`, verify `valid_pisots == 0`, commit & push.

### C. Push Notifications (`ntfy`) — Strict 5-Event Policy
User only wants alerts for: (1) startup benchmark, (2) valid Pisot found (`urgent`), (3) job done, (4) watchdog/budget failure, (5) shard imbalance. All notification titles include region/hostname (`02c8a00`).

### D. Windows PowerShell 5.1 & WSL2 Persistence Caveats
- No `&&`, `||`, `<`, or nested `\"` inside `"..."` in PowerShell. Put multi-line WSL/SSH/Python scripts in a `.sh`/`.py` file and invoke `wsl -d Ubuntu -- bash /mnt/c/...`.
- **WSL2 idle shutdown (`vmIdleTimeout`) & Antigravity Job Object:** Background `setsid` Linux daemons inside WSL2 get killed when no `wsl.exe` client remains attached (default idle timeout), and Windows child processes spawned from agent `run_command` die on Job Object close / server restart. Always launch persistent local watchdogs (`PisotCloudWatchdog` for `cluster/all_shards_watchdog.sh`, or `PisotPipelineWatchdog` via `muse-resume/pipeline/start_watchdog.ps1`) as a **user-level Windows Scheduled Task** (`ExecutionTimeLimit = PT0S`, `MultipleInstances = IgnoreNew`, 5-min repeat trigger) so an active hidden `wsl.exe` client stays attached and survives server restarts and sleep/wake.
- **Compact mobile notifications:** Keep `watch_status.py` notification lines `<= 28` chars for iPhone 13 Pro without line-wrapping.
- No `gh` CLI installed locally; push branches and give Drew the `https://github.com/d-day/pisot-search/pull/new/<branch>` link.
