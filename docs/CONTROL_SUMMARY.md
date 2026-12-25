# CONTROL handoff summary — 128-vCPU multi-cloud cluster ops

This living operational reference records the `2026-12-20` infrastructure baseline, standard operating procedures (SOPs), and measured timings for `d-day/pisot-search` (`main` at `a70fe82`; read [`AGENTS.md`](../AGENTS.md) first).

Sensitive identifiers (IDs, buckets, keys, `ntfy` topics, hostnames) are omitted from git.\
Full local transcripts (`docs/CONTROL_HISTORY.md`, 91 turns; `docs/CONTROL_HISTORY_2.md`, 27 turns) and `docs/operational_secrets.md` stay gitignored on Drew's machine.

> **Cleanup note.**\
> Removed files mentioned below (`cluster/control/`, `docs/control-mockup.html`, `cluster/all_shards_watchdog.sh`, `muse-resume/old_racer/`, `docs/archive/`, `analysis/test_patches.py`) are preserved in git tag `archive-2026-12`.

## 1. Infrastructure snapshot (`2026-12-20 ~16:40 EST`, `t = 12..13`)

Nothing runs on an automatic timer; per [`AGENTS.md`](../AGENTS.md), show resources and costs for Drew's approval before launching or restarting any node.

| Shard | Provider / region | Spec | Budget cap | Status / mode |
| :--- | :--- | :--- | :--- | :--- |
| `GCP` | GCP `us-central1-a` (`gcs-cent1`) | `c4-highcpu-32` (32 vCPUs, Spot) | `$8` | `STOPPED` — new node agent on shared S3 queue (`PR #45` adds scoped AWS key); old `pisot-t12` retired after snapshot |
| `AWS-e2` | AWS `us-east-2` | `c7i.8xlarge` (32 vCPUs) | `$8` | `STOPPED` — persistent Spot kept; only 30 GB volume bills |
| `AWS-e1` | AWS `us-east-1` | `c7i.8xlarge` | `$8` (`~$5.17` rem) | `TERMINATED 2026-12-20` — archived (S3 + local), awaiting redeploy |
| `AWS-w2` | AWS `us-west-2` | `c7i.8xlarge` | `$8` (`~$4.97` rem) | `TERMINATED 2026-12-20` — archived (S3 + local), awaiting redeploy |

### Supporting infrastructure

| Component | Detail |
| :--- | :--- |
| Retained snapshots (`2026-12-25`) | 7 AWS EBS snapshots (2 `us-east-1`, 3 `us-east-2`, 2 `us-west-2`) + 1 Google snapshot; full alias list in [`docs/FLEET.md`](FLEET.md) ("Frozen disks"). |
| CLIs | WSL Ubuntu: `gcloud` (`~/google-cloud-sdk/bin/gcloud`), `aws` (`~/.local/bin/aws`); Windows: `gh` (`C:\Program Files\GitHub CLI\gh.exe`, user `d-day`). |
| Quotas | AWS Paid Plan (credits first): 32 Spot vCPUs in `us-east-1`/`us-east-2`/`us-west-2`/`eu-north-1`, 5 elsewhere; GCP 32 vCPUs (96 denied). |
| S3 queue (`queue/t12-13/{done,claims}/`) | Conditional `IfNoneMatch`/`IfMatch` leases (`lease_ttl=1800s`); falls back to `awscli` on Ubuntu 24.04 unless `PISOT_AWS_LIB=1` (`cluster/node/README.md`); releases leases cleanly on stop (`release_all()`). |
| Node agent (`PR #36`) & panel (`PR #31`) | Generic `cluster/node/` + `cluster/ops/` scripts (`aws`/`gcp`/`local`; real `clusters/*.env` gitignored); legacy nodes not yet migrated; control panel disabled (`docs/control-mockup.html`, `PR #37`). |

## 2. Search and fleet state (`2026-12-20 ~16:40 EST`)

| Area | State |
| :--- | :--- |
| Progress | `t=12` complete (`26/26` certified tasks in `a37c3b9`, `22` `BUDGET_EXCEEDED` undecided); `t=13` partial (10 rows); `0` valid Pisots. |
| Undecided survivors | `muse-resume/pipeline/recertify.py` reruns `BUDGET_EXCEEDED`/`ERROR` at 2M → 20M low priority into `recert_results.jsonl` (never rewrites ledger; auto-started unless `PISOT_RECERTIFY=0`; GCP held ~1,148 across `t=11..13`). |
| Node agent lifecycle | `SIGTERM` = 30 s drain, `SIGUSR1` = 180 s patient drain, exit `75` = stopped with work left; `update.sh` applies latest code unless in-flight + `ENUM_Q_VERSION` change. Measured on `local-pc`: stop ~3 s, start ~6 s, restart+update ~5 s (`local-pc` stopped with `t=9` test data). |
| Unwound shards | `AWS-e1` (480 rows, 22 splits, `1.05B` in-flight nodes) and `AWS-w2` (470 rows, 10 splits, `39.77B` nodes) archived with SHA-256 (S3 + local), synced to `done/`, and torn down (snapshots retained). |
| Watchdogs | New `cluster/orchestrator/watchdog.py` ([`docs/ORCHESTRATOR.md`](ORCHESTRATOR.md)) respects parked nodes (not yet deployed); legacy `PisotCloudWatchdog` (`all_shards_watchdog.sh`) disabled `2026-12-20` — leave off while `AWS-e2` is intentionally stopped. |

## 3. Standard operating procedures (SOPs)

Follow these five procedures so upgrades, shutdowns, and redeploys never lose checkpoints or ledger rows.

### SOP A: Warm-resume + S3 sync (0% lost work)

Never wipe `q_search_checkpoint/` unless explicitly asked (checkpoints hold 40–120B nodes / `$5–$15`).

1. **Sync local completions to S3:** push any local `t >= 12` rows from `q_search_results.jsonl` into `s3://<status-bucket>/queue/t12-13/done/`.
2. **Sync S3 into GCP:** merge S3 `done/` into GCP `q_search_results.jsonl` and remove duplicate `split_*.json` (for shard-mode GCP without S3 access).
3. **Update over heredoc SSH (`ssh ... <<'REMOTE'`):**
   - Kill `run_job.sh` **first** (`pkill -KILL -f '[r]un_job\.sh'`) before `worker.py` (otherwise `run_job.sh` runs `sudo poweroff`); always use heredoc + `[r]` bracket trick so SSH does not kill itself.
   - **Never run `git reset --hard origin/main`** on a worker (`q_search_results.jsonl` is tracked); run `git fetch origin main` and checkout specific files (`git checkout origin/main -- muse-resume/pipeline/watch_status.py`).
   - Rebuild via `bash cluster/build_linux.sh` (2-pass PGO + `-fno-math-errno`) if `enum_q.c` changed.
   - Clear `claims/` only when all S3-queue AWS nodes are stopped, then relaunch `setsid bash ~/run_job.sh </dev/null >>/tmp/run_job.out 2>&1 &`.

### SOP B: Clean shutdown + merge results

1. **Stop local watchdog:** kill `all_shards_watchdog.sh` so stopped VMs are not restarted.
2. **Collect results:** sync S3 `done/` and `scp` `q_search_results.jsonl` from GCP and all running AWS nodes.
3. **Power off fleet:** stop GCP VM (`--async`) and all 3 AWS instances (`aws ec2 stop-instances`).
4. **Merge and verify:** deduplicate by `(case, t, delta, L)` into `muse-resume/pipeline/q_search_results.jsonl` on `main`, confirm `valid_pisots == 0`, commit, and push.

### SOP C: Push notifications (`ntfy`)

Strict 5-event baseline: (1) startup benchmark, (2) valid Pisot found (`urgent`), (3) job done, (4) watchdog/budget failure, (5) shard imbalance — titles include region/hostname (`02c8a00`), lines `<= 28` chars for mobile; full current catalog in [`docs/NOTIFICATIONS.md`](NOTIFICATIONS.md).

### SOP D: Windows PowerShell 5.1 & WSL2 caveats

| Trap | Rule |
| :--- | :--- |
| PowerShell 5.1 syntax | No `&&`, `\|\|`, `<`, or nested `\"`; put multi-line WSL/SSH/Python work in `.sh`/`.py` files run via `wsl -d Ubuntu -e bash /mnt/c/...`. |
| WSL2 idle & Job Object kills | Run persistent watchdogs (`PisotCloudWatchdog`, `PisotPipelineWatchdog` via `start_watchdog.ps1`) as user-level Windows Scheduled Tasks (`ExecutionTimeLimit = PT0S`, `MultipleInstances = IgnoreNew`, 5-min trigger) so a hidden `wsl.exe` stays attached. |
| `gh` & git stalls | Run `gh` on Windows (`d-day`); open PRs on branches (never push to `main`); set `GIT_HTTP_LOW_SPEED_LIMIT/TIME` for WSL HTTPS clones. |

### SOP E: Redeploying unwound AWS shards (`AWS-e1` / `AWS-w2`)

1. **Provision & restore before start:** deploy via `cluster/ops/deploy.sh <cluster>` (preferred over legacy) and build `enum_q`; extract `unwind-e1-2026-12-20.tar.gz` or `unwind-w2-2026-12-20.tar.gz` into `/var/lib/pisot/data` (`q_search_checkpoint/`, `q_search_results.jsonl`, `cost_state.json`, `run_job.sh`) *before* starting the worker (preserves `~1.05B` / `~39.77B` in-flight nodes).
2. **Preserve budgets & feeds:** restoring `cost_state.json` with `--budget-usd 8` keeps remaining budgets (`~$5.17` for `AWS-e1`, `~$4.97` for `AWS-w2`); reuse `status_aws.json` and `status_aws_west2.json`.
3. **Safe updates:** never `git reset --hard`; use single-file `git checkout`.
4. **Post-verify cleanup:** once healthy and green, delete unwind snapshots tracked in [`docs/FLEET.md`](FLEET.md) (IDs in local `docs/disk_ids.local.json`) and update watchdog IDs if applicable.

## 4. Measured timings and process notes (`2026-12-20..21`)

All timings come from cloud metadata and node logs (never outer shell `time` wrappers, which once reported `0 s` for a 57 s stop).

| Operation | Measured time | Source |
| :--- | :--- | :--- |
| Deploy (`us-east-1`, launch → service active) | ~67 s | EC2 `LaunchTime`, bootstrap marker, `systemd` |
| Stop (`stop.sh` → powered off, `us-east-1`) | ~57 s | Stop log, EC2 `StateTransitionReason` |
| Stop idle node (`stop.sh`, `us-west-2`) | 74 s | Command timing |
| Start: request → EC2 running | ~18 s | EC2 `LaunchTime` |
| Start: EC2 running → OS booted | ~8 s | `uptime -s` |
| Start: OS booted → service active | ~7 s | `systemctl show -p ActiveEnterTimestamp` |
| **Start total (request → service active)** | **~33 s** | Sum of start phases |
| Status feed interval (`watch_status.py -i 30`) | ~48 s observed | `updated_ts` in status object |

### Operational habits and lessons

| Area | Rule |
| :--- | :--- |
| Cloud-side verification | Always confirm start/stop state from cloud APIs, not script exit codes; verify deploys with 4 checks: service active, expected `PISOT_HOLD`, zero `enum_q`, and `node.env` SHA-256 matching `render_node_env`. |
| Cluster file isolation | Every copied cluster file must update its node name, status object key, `PISOT_REF`, and deploy-time `PISOT_HOURLY_USD` (e.g. `aws-east1` once lagged at `0.40` vs `~0.60` Spot). |
| Dashboard liveness | Nodes show `LIVE` when status object `< 60 s` old; interval tightened from 120 s to 30 s (`PR #47`) so held idle nodes stay steadily `LIVE` without flickering `STALE`. |
| Hold vs workers | Use `PISOT_HOLD=1` to pause work (runs feed + guard, zero search/claims/poweroff); `PISOT_WORKERS=0` clamps to `1` and still searches. |
| Drains, checkpoints & leases | Clean drains release leases (`session: null, ts: 0`) for immediate takeover; checkpoints stay local to the disk that wrote them (unclean stops hand cells over after TTL without checkpoints, as seen when `gcs-cent1` took 7 tasks). |
| Regional AWS quirks | Retry `MaxSpotInstanceCountExceeded` after ~90 s; SSH key pairs and security groups are per-region (import local key explicitly so fingerprints match across `us-east-1`/`us-east-2`/`us-west-2`). |
| Shell pitfalls | Put multi-line commands/commit messages in files; use explicit `=<branch>:<sha>` with `git push --force-with-lease` when untracked; pass `--yes` to non-interactive `deploy.sh --dry-run`; root reading `pisot`-owned git repos needs `git -c safe.directory='*'`. |
