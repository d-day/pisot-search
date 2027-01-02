# Development environment: known traps

*Future home: `pisot-fleet` (splits with `pisot-lab`: git, testing, and pipeline traps)*

Operational traps that have bitten agents on this project, with fixes.\
Read before running commands on cloud nodes or changing test setups; add new traps in **symptom / cause / fix** form.\
Operator-machine traps (shells, WSL, local installs) live in private notes, not this repo.

## Git, editing, and agent tooling

Traps in git workflows, file edits, and agent tools.

- **CRLF in scripts or hashed files:** `.gitattributes` enforces `eol=lf` on `*.sh`, `*.service`, `*.timer`, `*.env.example`, `*.jsonl`, and `docs/certified_rows.json`.\
  Older Windows checkouts can keep CRLF (`$'\r': command not found` on nodes, or `cluster/certify_rows.py --check` sha256 mismatch in CI).\
  Fix: check `git ls-files --eol <file>`; if `w/crlf`, run `rm <file> && git checkout -- <file>`; strip `\r` (`tr -d '\r'`) from Windows-generated lists before WSL reads them.
- **Push to merged PR branch disappears:** merged branches still accept pushes without appearing in any open PR.\
  Fix: check `gh pr view N --json state` first; if merged, branch from `origin/main` and open a new PR.
- **`git reset --soft HEAD~1` keeps everything staged:** the next commit includes all previously staged files.\
  Fix: follow with `git reset` or check `git status` before committing.
- **PR creation:** use `gh` (authenticated); browser automation fails on GitHub's PR form with `Cannot access a chrome-extension:// URL of different extension`.
- **A failed test shard has no traceback in the check log tail:** the parallel runner prints each shard as it finishes, and the log viewer can truncate the earlier shards. Download the full log for that Actions job through the authenticated Actions API and search it for `FAIL:` and `ERROR:`.
- **Interrupted state-changing call:** a cancelled or rejected tool call may have run partly or fully.\
  Fix: inspect actual state (processes, instances, files) before retrying or reporting.
- **Shell `cd` does not persist:** Bash calls reset working directory when leaving project dirs.\
  Fix: use absolute paths or `cd /abs/path && command` in one call.
- **Edit trimming whitespace:** ending an edit's `old`/`new` text on a space can drop it (producing `live_caps =Exclusions(`).\
  Fix: include the next token and verify with `grep`.
- **Ripgrep look-around:** the Grep tool rejects `(?!...)` and `(?<=...)`.\
  Fix: search with a plain pattern and filter results.
- **Huge background logs & `t3_background_wait`:** background logs can reach 46 MB (never Read whole; use `tail`, `grep`, or `offset`/`limit`); `t3_background_wait` returns `task_not_found` after completion (read the output file).
- **Redacting `ntfy` topics:** the topic appears as `PISOT_NTFY_TOPIC=<topic>` in `node.env` and diffs, not just `ntfy.sh/<topic>` URLs.\
  Filter env lines too, or do not print those files.
- **Delegated `opus` stops with a `[cryptanalysis]` safety redirect:** the model misreads search words (cut, prune, exclude, certificate, witness, LLL) as cryptography. Retry once on `opus-5-5` with the vocabulary note from the top of `AGENTS.md`, and keep the brief as strong; see "Safety stops" in `MODEL_ROUTING.md`.
- **Account IDs in public Actions logs:** a job's step settings print repository variables (`vars.*`) in plain text, and this repository's Actions logs are public.\
  Cause: only secrets are masked in logs. Fix: pass account or federation IDs as repository secrets (`secrets.*`), even when they are not credentials; if a log already printed them, delete it (`gh api -X DELETE repos/OWNER/REPO/actions/runs/RUN/logs`).
- **`check-certify-pin` fails in CI but `checks/certify_pin.py` passes locally:** the local check matches, and CI names `docs/certified_rows.json` (or another pinned file) as a changed blob.
  - Cause: `checks/certify_pin.py --write` reads blob ids from the git index (`git ls-files -s`), not from the working file.
  - Result: regenerate `docs/certified_rows.json` and run `--write` before `git add`, and the pin keeps the old blob; the local check then compares the index with that same old blob.
  - Fix: `python cluster/certify_rows.py`, then `git add docs/certified_rows.json`, then `python checks/certify_pin.py --write`, then `git add checks/certify_pin.json`.
  - Confirm: `python checks/certify_pin.py` and `python cluster/certify_rows.py --check`.

## Testing

Traps that cause false passes, skips, or unrelated CI failures.

- **Queue tests with and without `boto3`:** `cluster/s3_queue.py` falls back to `ClientError = Exception` without `boto3`, changing absent vs transient error handling.\
  Test both paths; `cluster/test_aws_lib.py` tests the pinned node library (`cluster/node/aws_lib.txt`, installed when `PISOT_AWS_LIB=1`).\
  `cluster/node/test_jobs.py` intentionally forces the `aws` CLI path with a fake `aws`, so its "boto3 could not be imported" log is normal.
- **End-to-end worker checks:** skipped unless `muse-resume/pipeline/enum_q` is built (`gcc -O2 -o enum_q enum_q.c -lm` on Linux).\
  Point `--s3-queue` at a throwaway prefix under `test/` in the status bucket, never a live queue, and delete it afterwards.
- **Unrelated CI failures:** a PR's `test` job can fail on an untouched flaky test (e.g. `test_jobs`) already fixed on `main`.\
  Fix: merge `origin/main` and push before debugging.
- **`make test` on the operator laptop:** about 50 minutes on 6 cores under WSL, which froze for several minutes; `analysis/test_shadow_ledger.py` hit a worker run's 600 s timeout (990 s vs 14 s in CI), `cluster.test_dynamo_soak` `Burst` saw no throttled write, and `analysis/test_decouple_check.py` alone took 1,128 s.\
  Cause: load, not code (CI passed both suites on the same code). Fix: run `make test` in CI or as a program job on a node (`cluster/ops/job.py`), per `HEAVY-COMPUTE` in `AGENTS.md`.

## Cloud nodes and ops

Traps when running commands, starting nodes, or reading fleet state.

- **SSH background hang (exit 124):** `ssh host 'cmd &'` keeps stdout/stderr open.\
  Fix: `ssh host 'setsid nohup cmd >log 2>&1 </dev/null &'`.
- **`kill` permission denied:** node processes run as `pisot`.\
  Fix: `sudo kill` and restart with `sudo -u pisot` from the pipeline dir.
- **Missing `numpy` on nodes:** bootstrap installs `mpmath` and `sympy`, not `numpy`.\
  Fix: use `mpmath`, or install deliberately and say so.
- **`gcloud compute ssh` exit 255:** usually the VM is `TERMINATED` or held.\
  Fix: check `gcloud compute instances describe` status first.
- **AWS SSH `Permission denied (publickey)`:** key pair may not match region filename.\
  Fix: read `KeyName` via `aws ec2 describe-instances` and match `aws ec2 describe-key-pairs` fingerprints (`SHA256:`) against `ssh-keygen -lf ~/.ssh/<file>`.
- **No cluster files from Windows checkout:** real `cluster/ops/clusters/*.env` live in WSL `~/pisot-ops-main` (checkout has `.example` only).\
  Fix: `job.py status` and `job.py fleet` read public HTTPS `status_fleet.json` / `status_jobs.json` first (`~0.7 s`, no credentials), falling back to cluster files (`PISOT_CLUSTERS_DIR`, `~/.config/pisot/clusters_dir`, `~/pisot-ops-main`) then `status_orchestrator.json` if stale (`> 5 min`) or with `--live`.\
  Run writes (`start.sh`, `stop.sh`, `job.py start`) and `--live` from WSL; stopped nodes' job reports stay hours old by design.
- **Stale `~/pisot-ops-main` clone:** `remote.origin.fetch` tracks only `node-agent`, so `git fetch origin` never updates `origin/main` and `git checkout --detach origin/main` moves backwards.\
  Fix: note `git rev-parse --short HEAD`, run `git fetch origin main`, verify `git merge-base --is-ancestor HEAD FETCH_HEAD`, then `git checkout --detach FETCH_HEAD` (gitignored `clusters/*.env` stay intact).
- **Oracle guest powered off while `RUNNING`:** Oracle bills self-powered-off guests until stopped via API (`docs/ORACLE.md`, "Prices"; `cluster/node/README.md`, "Cloud stop").\
  Fix: check `s3://<status bucket>/parked/<node>.json` (`"by":"node"`); `start.sh <node>` stops-then-starts when parked or when `guest_silent_off` (`cluster/ops/lib.sh`) sees feed age > 15 min (`PISOT_GUEST_SILENT_SEC`) and 12 failed SSH probes (`PISOT_SILENT_SSH_TRIES`); `stop.sh <node>` ends billing; `job.py fleet` flags any `running` node silent > 15 min.
- **Oracle HTTP 429 tenant rate limit:** starting several Oracle nodes at once can fail with `"status": 429` / `"Too many requests for the tenant"` (`did not reach running` after 90 s).\
  Fix: queue the job first, start Oracle nodes one at a time or a few seconds apart (AWS is unaffected), and retry a refused `stopped` node alone; note in proposals if simultaneous start is required.
- **Orchestrator `ntfy` 404 or silent:** `load_conf` in `watchdog.py` reads plain `KEY=value` without shell expansion (`NTFY_TOPIC=${NTFY_TOPIC:-...}` becomes a literal topic; checked for `orchestrator.env.example` by `checks/test_agents_links.py`).\
  Fix: write plain `NTFY_TOPIC=<topic>`, restart `pisot-orchestrator`, and verify via `printf %s "$t" | sha256sum | cut -c1-8`.
- **Oracle retention rule refused (`BucketVersioningEnabled`, 403):** Oracle Object Storage cannot hold a retention rule and versioning on the same bucket.\
  Fix: create the bucket with `--versioning Disabled`, then `oci os retention-rule create` (leave `--time-rule-locked` out, or the rule becomes permanent after 14 days).
- **S3 `ChecksumSHA256` ends in `-N`:** `aws s3 cp` uploads files over 8 MiB in parts, so the stored value is a hash of the part hashes, not the file's SHA-256.\
  Fix: compare against a local composite (SHA-256 of the concatenated 8 MiB part digests, base64, plus `-N`).
- **Wake skips parked node:** `stop.sh` parks a node and `job.py wake` / `--wake auto` never starts parked nodes ("no node can take it right now").\
  Fix: `cluster/ops/start.sh <node>` clears the parked marker.
- **`load_cluster` leaks IDs across nodes:** calling `load_cluster` twice in one shell leaves `OCI_NODE_ID` or `AWS_NODE_ID` from the first node set, sending SSH to the wrong node.\
  Fix: run each in a subshell: `( load_cluster a; ... )`.
- **Relay `ddb_auto.errors` with `updater failed (502)`:** `pisot-ddb-escalate` Lambda missing handler.\
  Fix: deploy with `deploy_ddb_escalate.sh` and confirm `errors` stays `0` in the first minute.

## Node lifecycle traps

Lessons that have caused lost nodes, duplicate runs, or idle bills.

- **Kill order:** on legacy workers, kill `run_job.sh` before `worker.py` or `run_job.sh` falls through to `sudo poweroff`.\
  On `cluster/node/` nodes, use `cluster/ops/stop.sh` (drain, exit 75).
- **Unexpected exit 0 vs exit 76:** exit 0 triggers poweroff; `EXIT_HELD_ELSEWHERE = 76` (`worker.py`, `run.sh`) prevents stale-claim idle exits from marking a job done, but still check `worker.log` before assuming poweroff means finished.
- **Self-poweroff vs Spot interruption:** self-poweroff disables a persistent Spot request (`instance-stopped-by-user`); Spot interruption leaves it open so AWS restarts it when capacity returns.
- **Ubuntu 24.04 apt `botocore`:** predates S3 conditional writes, so `s3_queue.py` falls back to `aws` CLI (15–30 s per-call timeouts) unless `PISOT_AWS_LIB=1` installs pinned `boto3` (`cluster/node/README.md`, "AWS library").
- **Ubuntu `unattended-upgrade` / `needrestart`:** restarts `pisot-node` mid-job (~04:00 UTC) and disturbs benchmark CPU.\
  Fix: `cluster/node/needrestart-pisot.conf` -> `/etc/needrestart/conf.d/pisot.conf` (installed by `bootstrap.sh`; add once as root on older nodes).
- **`@reboot`/startup script failure:** can fall through to poweroff (e.g. double-escaped `\$VAR` in heredoc); always inspect rendered user-data on the node after editing launch scripts.
- **Budget guard fires below cap:** `gcp_budget_guard.py` (runs on AWS too) bills uptime at 1.35x `PISOT_HOURLY_USD` and stops at 95% of `PISOT_BUDGET_USD`; `run.sh` then kills sidecars before the guard hits `sudo poweroff`, so the node can idle-bill.\
  An unrequested "stopped on request" is usually this.
- **Quotas:** GCP has a global `CPUS_ALL_REGIONS` cap (32 on new accounts) above regional quotas; AWS Spot vCPU quotas are per region (`MaxSpotInstanceCountExceeded` right after stop is usually a stale open Spot request).
- **Dashboard stale counts:** leftover `split_*.json` files for finished cells show as "active", and summing shard `done` counts over-counts; verify coverage against S3 `done/` markers.
- **Hold mode (`PISOT_HOLD=1`):** takes effect on service restart; node runs feed + budget guard only, does no search, and keeps billing.\
  Check journal for `PISOT_HOLD=1: idle`; changing hold is the operator's decision.
- **Orchestrator `git pull` on `oci-free-micro`:** fails with `fatal: detected dubious ownership in repository at '/opt/pisot/src'` (checkout owned by `pisot`, detached `HEAD`, unit runs as `ubuntu` with `-` hiding errors).\
  Fix: add `/etc/systemd/system/pisot-orchestrator.service.d/update.conf` and `sudo systemctl daemon-reload`:

  ```
  [Service]
  ExecStartPre=
  ExecStartPre=-+/usr/sbin/runuser -u pisot -- /usr/bin/bash /opt/pisot/src/cluster/node/update.sh
  ```

  Verify with `sudo runuser -u pisot -- bash /opt/pisot/src/cluster/node/update.sh --check` (only needed on micro; A1 layout uses admin-owned clone).
- **Orchestrator stays on old code (`oci-free-micro`):** the log says `[update] HOLD: tracked files were modified on this node` at every restart, and restoring the file fails with `unable to unlink ... Permission denied`.\
  Cause: `cluster/ops/clusters/` belonged to `ubuntu` (it holds the private cluster files), but the updater runs as `pisot` and could not replace the `*.env.example` files there.\
  Fix (applied 2026-12-31; repeat if the host is rebuilt): let the `pisot` group write to the folder. The private `*.env` files stay `ubuntu`, mode `600`.

  ```bash
  sudo chgrp pisot /opt/pisot/src/cluster/ops/clusters
  sudo chmod 2775 /opt/pisot/src/cluster/ops/clusters
  ```

  If a file is already held, look at `git diff` first, then restore it as `pisot` with `git checkout -- <file>`.
- **Dashboard settings lag:** `watchdog.py` builds the public feed from cluster files on `oci-free-micro` (`/opt/pisot/src/cluster/ops/clusters/`), so `job.py status` lags `job.py fleet --live` after `set_env.sh`.\
  Fix: copy changed cluster files to micro (omit `PISOT_BARK_KEY`) and restart `pisot-orchestrator`.
- **Cluster file vs live `node.env`:** cluster files are read at deploy time only; `set_env.sh` does not edit them.\
  Fix: check live value via `set_env.sh <node> KEY=VALUE --dry-run` ("now: ...") and mirror to the cluster file.
- **Multi-node ops and grace flags:** `start.sh`, `update.sh`, and `set_env.sh` on multiple nodes require `--yes`; changing settings during the 45 s idle grace requires `--skip-grace` (documented for budget cap changes).
- **`set_env.sh` prints secrets:** confirmation prints `PISOT_BARK_KEY=<the key> is set...`; pipe through `sed` to redact and never log it.
- **Stopped node holds update on `ENUM_Q_VERSION` change:** `start.sh --expect-commit=main` warns `CODE MISMATCH` when tasks are in flight.\
  Fix: after approving task restart (archived, not deleted), run `update.sh <node> --force --skip-grace --yes`.
- **Program job S3 access on Oracle/Google:** `program_env()` strips all `AWS_*` vars, so `aws s3` fails.\
  Fix: pass `--s3-read` (replaces deprecated `--set PISOT_TEST_PROGRAM_AWS_KEY=1`, PR #732); AWS nodes use their instance role.
- **Spot start fails with `InsufficientInstanceCapacity`:** AWS has no Spot capacity in that zone now, not a fleet or config fault. Do not retry in a loop, let a shared job run on the nodes that did start, and ask before starting that machine again.
- **New flex node powers off after 600 s, `[restore-spend] unreadable`:** symptom: a node that never reported holds and powers itself off. Cause: its role may not list the bucket, so S3 answers 403, not 404, for the status feed that does not exist yet. Fix: `restore_cost_state.py` proves absence with `aws s3api put-object --if-none-match '*'` of a zero feed; never treat a bare 403 as zero spend, and do not upload a zero feed by hand over a feed that may exist.

## Test jobs and comparison runs

Traps that invalidate comparisons or stall job scripts.

- **Two queued jobs split nodes:** a node with nothing left to claim leaves after ~60 s and takes the next job; queue comparison runs sequentially.
- **`job.py wake N` counts busy nodes:** "enough nodes (2) are already wanted" includes nodes busy on another session's job; read plan lines before approving and use `--node` when the node set matters.
- **`--wake auto` starts one node:** use `--wake 2` (or more) for multi-node runs, and `--pick-only` to preview.
- **`job.py wait` copies results:** if killed early, `~/pisot-test-runs/<job>` is missing; rerun `job.py wait <id>` to fetch finished results.
- **Piping `job.py wait` buffers output:** run `python3 -u cluster/ops/job.py wait <id>` and read the file as it grows.
- **Warm-node plans go stale:** nodes power off after grace; re-check `job.py status` right before starting.
- **Duplicate `--what` refused:** even against a stopped job; explain what differs in <= 30 words per sentence.
- **`--cells` obeys caps:** `--caps-mode certified` skips excluded cells (e.g. `A12.0.9`, `B12.1.9`); check `cells` in `run.json` before reading wall time.
- **`results` upload race:** nodes finish uploading a few seconds after completion; if a node is missing, rerun `results` after `30 s` (scripts should wait for each node's `worker_excerpt.log` in S3).
- **`PARKED` means stopped:** `stop.sh` leaves `PARKED (stopped by stop.sh)` instead of `STOPPED_WAKEABLE`; treat both as stopped.
- **`job.py status` lags the cloud:** the feed is a published copy, often a minute or more old, and `job.py status` accepts one up to `5 min` old. Ask the cloud with `job.py fleet --live`, and follow a job with `job.py wait <id> --poll 5`.
- **`--wake N` starts up to N nodes:** the old `WAKE_MAX = 2` cap is gone (2026-12-31). Each node's cap, the flex limits and the fleet-wide `FLEET_HARD` stop still apply, and `--wake auto` still means one node. Start Oracle nodes one at a time if you hit the `429` trap under "Cloud nodes and ops".

## Pipeline and research lessons

Correctness and performance-reading rules for search and verification.

- **Positive proof of completion:** never infer completion from absence of failure (past bugs: nonzero `enum_q` exit checkpointing truncated output, `pending_atomic` specs marked complete, dropped `resume_cursor`, held-elsewhere cells reported as done).
- **Cross-check every pruning or speed change:** require set equality of Q lines and survivors against RAW enumeration on trace −1 tasks plus witness controls (degree-16 trace −1 Pisot must still be found; e.g. `RAW=441 vs FB=438` caught `L_rem == 1` dropping non-primitive polynomials).
- **Counted state needs its data on disk first:** on `intr-g-4` a power cut kept the fsynced split state but lost survivor lines appended to `surv_*.jsonl` without fsync, so the resumed `B11.1.5` finished with 588 of 610 survivors. The sidecar now fsyncs each append, and a resume that finds fewer whole lines than `surv_count` starts the cell fresh, lines past the count are dropped (their pieces run again), and a sidecar with no split state is set aside (`analysis/test_survivor_sidecar.py`). Only a baseline run of the same pin showed it: the lost survivors were `EMPTY`, so the checker only left a note.
- **Keep exact arithmetic exact:** avoid float division like `sum(...)/2` in certification code; use `Fraction` and integers end to end.
- **Piece-queue busy time includes waiting:** `attempt_wall_sec` includes `collect_wait_sec` and `commit_sec` (2,539 of 10,823 s in `win-5-pq`); compare `phases` (`enum_sec`, `filter_sec`) for compute and the longest dependent chain for tail latency.
- **`BUDGET_EXCEEDED` is undecided:** never count it as ruled out; larger LLL budgets rarely close 10^10–10^13 point boxes (use exact leftover enumeration + root test).

## Cloud evidence, disks, and destructive actions

Rules for reading cloud logs, listing disks, and avoiding data loss.

- **Timezones:** `aws s3 ls` prints local time; JSON `ts`, CloudTrail, and node journals are UTC.
- **Poweroff time:** `aws ec2 get-console-output` timestamps capture time, not last line; use `journalctl -D <mounted volume>/var/log/journal` or CloudTrail.
- **Start/stop attribution:** `LaunchTime` changes on every start; use `aws cloudtrail lookup-events --lookup-attributes AttributeKey=EventName,AttributeValue=StopInstances` (or `StartInstances`); `AWSServiceRoleForEC2Spot` means Spot interruption/auto-restart.
- **Instance IDs drift:** confirm with `aws ec2 describe-instances` before acting on any documented ID.
- **Released claims:** `session: null, ts: 0` is a clean release (`S3WorkQueue.release`), immediately claimable.
- **`A1B0` twin wait:** a B δ=0 cell waits for its A δ=1 twin to cache candidates, then filters in seconds (e.g. B13 δ0 L8 took 2 s); a second node cannot speed it up.
- **Oracle compartment:** nodes and boot volumes live in the `pisot` compartment, not tenancy root; find its id with `oci iam compartment list --compartment-id <tenancy>` (`oci bv boot-volume list` / `oci compute instance list` on root return empty).
- **AWS list wrappers & GCP Hyperdisk quotas:** unwrap `Snapshots`/`Volumes`/`Images` from `aws ec2 describe-*`; GCP `DISKS_TOTAL_GB` ignores Hyperdisks (`storageBytes` is what snapshots bill, not source disk size).
- **No cloud IDs in tracked docs:** use aliases in `docs/disks.json` and keep IDs in gitignored `docs/disk_ids.local.json` (enforced by `make check-secrets`).
- **Destructive Spot actions:** Spot root volumes have `DeleteOnTermination=true`, and cancelling a persistent Spot request while stopped terminates the instance and volume (~14 min later).\
  Snapshot and wait for `completed` before cancelling or terminating; to pause, stop the service instead.\
  To inspect a stopped disk safely, create a volume from a snapshot, attach to a throwaway Ubuntu helper in the same AZ, mount `-o ro,noload`, then tear down helper and copy volume.
- **Ledger record "in the store manifest but not in this checkout" (`StoreMissing`):** symptom: a reader or tool stops with that message for one cell file.\
  Cause: the record is listed in `muse-resume/pipeline/ledger/store_manifest.json` and is not in git or the local cache `muse-resume/pipeline/ledger_cache/`.\
  Fix: where the store settings exist, run `python3 cluster/ledger_store.py fetch <t14/cell file>`; it prints the size first.\
  Without settings, as on nodes today, it exits 2 with "no access". Never copy a record in by hand: every read checks its sha256 against the manifest.
- **Store manifest is pinned as a blob:** `.gitattributes` keeps `store_manifest.json` at LF; a CRLF copy changes the blob id and `checks/certify_pin.py` fails.\
  Fix: `rm` the file and `git checkout -- muse-resume/pipeline/ledger/store_manifest.json`.
