# Development environment: known traps

Things that have bitten agents (and people) working on this project, with the
fix that works.\
Read this before running commands on the operator's laptop or
on cloud nodes.\
When you hit a new trap, add it here in the same form:
**symptom**, **cause**, **do this**.

The operator's laptop is Windows 10 with WSL2 (Ubuntu).\
An agent there usually
has three shells: Git Bash (the default "Bash" tool), PowerShell, and WSL
reached through `wsl.exe`.\
They do not share PATH, Python, credentials or
path syntax.

## Which shell has what

Different tools only work in certain command windows.

| Need | Where it lives |
|---|---|
| `git`, `gh` | Git Bash / Windows.<br>Works on Windows paths. |
| `aws` CLI, AWS credentials | WSL only (`~/.local/bin/aws`), and only on a **login** shell. |
| `gcloud` | WSL, at `~/google-cloud-sdk/bin/gcloud`.<br>It may not be on PATH; call it by full path in scripts. |
| `unzip` | Not in Git Bash.<br>Use Windows `tar -xf file.zip` (bsdtar reads zip), PowerShell `Expand-Archive`, or WSL. |
| Public status feeds | Plain HTTPS: `curl` from Git Bash works without the AWS CLI. |
| SSH keys for cloud nodes | WSL `~/.ssh/`.<br>Which key file belongs to which AWS key pair is in the local operational secrets file, not in the repo. |
| Python | Use WSL (currently 3.14, with mpmath and sympy).<br>On Windows, `python`/`python3` is either the Microsoft Store stub (fails with exit 49) or, in some agent workspaces, a bare install without numpy/scipy/matplotlib.<br>Since 2026-12-22 the Git Bash `python` is 3.15 and runs the repo checks and `cluster/certify_rows.py`; check before relying on it elsewhere. |
| `pip`, `venv`, `boto3` | System Python in WSL has no `pip` and no `boto3`; `venv` works.<br>The nodes' pinned `boto3` is in the venv `~/.venvs/pisot-aws` (installed 2026-12-27).<br>See "Testing with boto3". |
| C compiler for `enum_q` | WSL `gcc`. |

## Running WSL commands from an agent

Commands sent from Windows into Linux often break in these ways.

**Symptom:** `aws: command not found` inside `wsl -d Ubuntu -- bash script.sh`.\
**Cause:** a non-login shell does not read the profile that puts `~/.local/bin` on PATH.\
**Do this:** `wsl -d Ubuntu -- bash -l script.sh` (or `bash -lc '...'`).

**Symptom:** loop variables come out empty inside `wsl -d Ubuntu -- bash -lc '... for r in a b; do aws ... --region $r; done'`
(errors like `argument --region: expected one argument`, `Invalid length for parameter Key, value: 0`).\
**Cause:** the command line goes Git Bash → `wsl.exe` (Windows argument parsing) → bash, and quoting and `$var` do not survive the trip reliably.\
**Do this:** anything with variables, loops, pipes into Python, or nested quotes goes in a script file.\
Write it to the scratchpad, then run it with `wsl -d Ubuntu -- bash -l /mnt/c/.../script.sh`.\
Single simple commands without `$` are fine inline.

**Symptom:** `bash: C:/Program Files/Git/mnt/c/Users/.../script.sh: No such file or directory`, or exit 127.\
**Cause:** Git Bash rewrites arguments that look like POSIX paths (`/mnt/c/...`, `/tmp/...`) when it calls a Windows program such as `wsl.exe`.\
**Do this:** call `wsl.exe` from the PowerShell tool, which leaves paths alone, or set `MSYS_NO_PATHCONV=1` for that one command in Git Bash.

**Symptom:** `unexpected EOF while looking for matching '` from `wsl ... bash -lc "python3 -c '...\"...\"...'"` sent from PowerShell.\
**Cause:** three quoting layers (PowerShell, `wsl.exe`, bash) plus Python's own quotes.\
**Do this:** script file.\
A PowerShell single-quoted here-string written with `Set-Content -NoNewline` works well for short ones.

**Symptom:** from the PowerShell tool, `wsl -d Ubuntu -- bash -c "a; b" | head` fails with
`head: The term 'head' is not recognized`, or `systemctl`/`pgrep` "not recognized as a cmdlet".\
**Cause:** PowerShell parses the line first.\
The pipe after `wsl ...` and any `;` that is not protected by quotes it understands run in PowerShell, not in WSL.\
**Do this:** keep every Unix tool inside the WSL script (`... | tail -15` goes in the script file).\
In PowerShell, use `Select-Object -First N` on WSL output if needed.

**Symptom:** `wsl ... bash -c "pkill -f test_ops.sh; ..."` exits with code 15 or 143 and the rest never runs.\
**Cause:** `pkill -f` matches the `bash -c` process itself, whose command line contains the pattern, and kills it.\
**Do this:** use the bracket trick, `pkill -f '[t]est_ops.sh'` (and `pgrep -f '[a]stra_flat'`), which matches the target but not its own command line.

**Symptom:** `syntax error near unexpected token '('` from a WSL command that mentions `$PATH`.\
**Cause:** WSL appends Windows directories to PATH (`/mnt/c/Program Files (x86)/...`), so an expanded `$PATH` contains spaces and parentheses.\
**Do this:** quote it (`export PATH="$HOME/.local/bin:$PATH"`), inside a script file.

**Symptom:** Git Bash command reads `/home/<user>/...` and gets `C:/Program Files/Git/home/...: No such file`.\
**Cause:** Git Bash has its own `/home`.\
WSL home paths mean nothing there.\
**Do this:** run the command inside WSL, or open the file from Windows tools (Read tool, PowerShell) as `\\wsl.localhost\Ubuntu\home\<user>\...`.

**Symptom:** a commit message or nested heredoc inside `wsl ... bash -c '...'` gives `here-document delimited by end-of-file` and runs half the lines as commands.\
**Cause:** heredoc delimiters and quotes do not survive being passed as one `-c` string.\
**Do this:** write the message to a file and use `git commit -F file`, and put any heredoc in a script file.

**Symptom:** `/tmp/...` paths given to the Read/Write tools or to Windows programs point at the wrong place.\
**Cause:** WSL `/tmp`, Git Bash `/tmp` and Windows temp are three different directories.\
**Do this:** exchange files through `/mnt/c/...` (WSL view) = `C:\...` (Windows view), for example the session scratchpad.

**Symptom:** Python cannot find a file that `gh` just wrote to `/tmp`, yet `gh pr edit --body-file /tmp/b.md` succeeds and changes nothing.\
**Cause:** Git Bash's `/tmp` is its own folder; Windows Python reads `/tmp` as `C:\tmp`.\
**Do this:**

- Give both programs a drive path, such as the scratchpad `C:/Users/<user>/.../b.md`.
- Read the result back with `gh pr view N --json body`.

**Symptom:** `wsl -e bash ...` fails with `CreateProcessCommon: execvpe(bash) failed: No such file or directory`.\
**Cause:** installing Docker Desktop made `docker-desktop` the default WSL distro (`wsl -l -v` shows the `*`), and it has no bash.\
**Do this:** always name the distro: `wsl -d Ubuntu -e bash -l script.sh`.

## Git and worktrees

These are the git problems met when working from both Windows and Linux.

**Symptom:** inside WSL, `git` in a worktree fails with
`fatal: not a git repository: /mnt/c/.../C:/Users/.../.git/worktrees/<name>`.\
**Cause:** a worktree created by Windows git records its `.git` pointer as a Windows path, which WSL git cannot follow.\
**Do this:** run all git commands from Git Bash.\
If WSL needs a copy of the tracked tree (to build or test), list files in Git Bash
(`git ls-files > files.txt`) and copy in WSL with `tr -d '\r' < files.txt | tar -cf - -T - | tar -xf - -C /tmp/copy`.

**Symptom:** WSL keeps warning that git on Windows drives is slow and suggests moving the project to Linux.\
**Cause:** a Linux program is using files under `/mnt/c`, reached through a slow bridge.\
**Do this:** ignore it; it is a performance tip, not an error.\
Do not move the working copies:

- They stay at `C:\Users\<user>\pisot-*`, and git runs from Git Bash, which is fast on C:.
- Moving them would slow the Windows-side tools (agent file tools, Git Bash, `gh`, editors), which would reach the files through `\\wsl.localhost\...`.\
  It would also break the paths in scripts and notes.
- For a heavy WSL job, such as building `enum_q` or a full test suite, use the clone in WSL's home directory (`~/pisot-search`).\
  Fetch the branch there and run at native speed.\
  It is an ordinary clone of GitHub, so it never conflicts with the Windows copies.

**Symptom:** `warning: in the working copy of 'X', LF will be replaced by CRLF`.\
**Cause:** Windows git converts line endings.\
A shell script with CRLF fails in WSL or on a node (`$'\r': command not found`).\
**Do this:** commit scripts with LF (the warning alone is harmless), and strip `\r` (`tr -d '\r'`) from any file list or script that Windows produced before WSL reads it.

**Symptom:** `git show HEAD:f | grep -c $'\r'` in Git Bash reports CRs on every line of a file that has none.\
**Cause:** in that pipeline the `$'\r'` pattern effectively matches every line, so you get the line count.\
**Do this:** count bytes: `git cat-file -p HEAD:f | tr -cd '\r' | wc -c` (0 means LF only).\
With `core.autocrlf=true` the working copy may show CRLF even though the commit is LF.

**Symptom:** `cluster/certify_rows.py --check` passes on the laptop but fails in CI on the ledger's `sha256`.\
**Cause:** a working copy checked out before the `eol=lf` rule keeps CRLF, so hashing it on disk hashes the wrong bytes.\
**Do this:**

- Before hashing committed data on Windows, run `git ls-files --eol <file>`.
- If it shows `w/crlf` with `eol=lf`, run `rm <file> && git checkout -- <file>`.

**Symptom:** a push to a PR's branch never shows up in any open PR.\
**Cause:** that PR was already merged; its branch still accepts pushes.\
**Do this:** check `gh pr view N --json state` first; if merged, branch from `origin/main` and open a new PR.

**Symptom:** after `git add -A && git commit -m tmp && git reset --soft HEAD~1`, the next commit takes every file, not only the ones just added.\
**Cause:** `reset --soft` keeps everything staged.\
**Do this:** follow it with `git reset` (unstage), or check `git status` before committing.

**Symptom:** `git push` from WSL hangs with no output.\
**Cause:** it waits on the Windows credential manager.\
**Do this:** push from a Windows clone with Git Bash.

**Opening pull requests:** use `gh` (installed in `C:\Program Files\GitHub CLI\`, already authenticated).\
Driving github.com through the browser extension fails on the PR form with `Cannot access a chrome-extension:// URL of different extension`.

**Symptom:** a cancelled or rejected tool call, such as a job restart, turns out to have run anyway.\
**Cause:** a call stopped while running may have run partly or fully.\
**Do this:** after any rejected or interrupted call that changes state, check the actual state (processes, instances, files) before you retry or report.

**Symptom:** a `cd` in one Bash tool call does not hold in the next call.\
**Cause:** the tool resets the working directory when it ends outside the project's directories.\
**Do this:** use absolute paths, or `cd /abs/path && command` in the same call.

## Editing files

These are mistakes that have happened when editing files.

**Symptom:** after an edit whose replacement text ended with a space, code read `live_caps =Exclusions(`.\
**Cause:** trailing whitespace at the end of an edit's `old`/`new` text was trimmed.\
**Do this:** never end an edit's text on whitespace.\
Include the next token, then check the line with `grep`.

**Searching:** the Grep tool is ripgrep, which rejects look-around (`(?!...)`, `(?<=...)`).\
Search with a plain pattern and filter the hits afterwards.

## Agent tooling

These are quirks of the AI agents' own tools.

- **Background task output can be huge** (one run wrote 46 MB).\
  Do not Read it whole.\
  Use `tail`, `grep`, or Read with `offset`/`limit`.
- **`t3_background_wait` returns `task_not_found`** when the task has already finished.\
  Read its output file instead of waiting.
- **Changing the priority of the WSL VM** (`vmmem`) from PowerShell fails with "Access is denied" without admin rights.\
  To keep the laptop responsive, run heavy WSL jobs under `nice -n 10` instead.
- **Redacting output:** the private ntfy topic appears as `PISOT_NTFY_TOPIC=<topic>` in `node.env` files and diffs, not only in `ntfy.sh/<topic>` URLs.\
  A filter for the URL alone misses it.\
  Filter env lines too, or do not print those files.

## Testing

These are reasons tests can fail or be skipped on the laptop.

**Symptom:** in WSL the dashboard tests print `[skip] node unavailable`.\
**Cause:** Node is installed on Windows only.\
**Do this:** put a one-line wrapper named `node` on the WSL PATH: `exec "/mnt/c/Program Files/nodejs/node.exe" "$@"`. The dashboard tests then run in full.

**Symptom:** `wsl ... bash /mnt/c/x.sh` from Git Bash fails with `C:/Program Files/Git/mnt/c/x.sh: No such file`.\
**Cause:** Git Bash rewrites arguments that look like Unix paths.\
**Do this:** call `wsl` from PowerShell.

**Testing with boto3.**\
`cluster/s3_queue.py` falls back to `ClientError = Exception` when boto3 is missing, which changes which errors count as "absent" and which count as "transient".\
Run queue tests both ways.\
`cluster/test_aws_lib.py` runs the queue through the nodes' pinned `boto3`; its first lines give the command.

Plain `python3` has no `boto3` on purpose, so it is the "without boto3" case.
`~/.venvs/pisot-aws/bin/python` is the "with boto3" case; it holds exactly the hashed list in `cluster/node/aws_lib.txt`.

```sh
python3 -m unittest cluster/test_s3_queue.py
~/.venvs/pisot-aws/bin/python -m unittest cluster/test_s3_queue.py
```

To rebuild the venv (for example after `aws_lib.txt` changes), without `sudo` and without touching system Python:

```sh
python3 -m venv --without-pip ~/.venvs/pisot-aws
curl -sS -o /tmp/get-pip.py https://bootstrap.pypa.io/get-pip.py
~/.venvs/pisot-aws/bin/python /tmp/get-pip.py -q
~/.venvs/pisot-aws/bin/python -m pip install -q --require-hashes -r cluster/node/aws_lib.txt
```

The venv exists on the laptop only; nodes install their own copy when `PISOT_AWS_LIB=1`.
Only the import was checked after the 2026-12-27 install; the queue tests were not run with it.

**End-to-end worker checks** are skipped unless `muse-resume/pipeline/enum_q` is built:
`gcc -O2 -o enum_q enum_q.c -lm` in a WSL copy of the tree (see Git and worktrees).\
For queue behaviour, point `--s3-queue` at a throwaway prefix under `test/` in the status bucket, never at a live queue prefix, and delete the prefix afterwards.

**Symptom:** a PR's `test` job fails in a test the PR never touched (for example `test_jobs`).\
**Cause:** the test was flaky on main when the branch was made, and main may have fixed it since.\
**Do this:** merge `origin/main` into the branch and push before debugging.

## Long-running jobs on the laptop

Long jobs can be cut off without warning, and this is how to prevent it.

**Symptom:** a long WSL job dies after about an hour, or when the agent's turn ends.\
**Cause:** background tasks started through the agent have a time limit, and WSL processes die when the `wsl.exe` client that started them exits (and WSL itself idles out).\
**Do this:** run persistent local jobs as a **user-level Windows Scheduled Task** (`ExecutionTimeLimit = PT0S`, `MultipleInstances = IgnoreNew`, 5-minute repeat trigger) that keeps a hidden `wsl.exe` client attached.\
That is how `PisotCloudWatchdog` and `PisotPipelineWatchdog` survive server restarts and sleep.\
A bare `setsid nohup` inside WSL is not enough.\
Or run the job on a cloud node.\
Either way, write progress to a log and partial results as you go, so the job can resume.

**Symptom:** `git clone` over HTTPS from WSL hangs forever.\
**Do this:** `export GIT_HTTP_LOW_SPEED_LIMIT=1000 GIT_HTTP_LOW_SPEED_TIME=20` and wrap it in `timeout` with a retry, so a stalled clone fails fast.

**Symptom:** a `nice 19` laptop job, such as `recertify.py`, runs many times slower than measured.\
**Cause:** other threads' test runs and self-tests (`enum_q_w`, `worker.py`) share the laptop at normal priority.\
**Do this:**

- Before starting a job or promising an ETA, run `ps -eo ni,etime,args | grep -E 'enum_q|worker.py'`.
- Say so when other work is competing.

**PowerShell versions:** the agent's PowerShell tool is PowerShell 7 (`&&` and `||` work).\
Scripts or people using Windows PowerShell 5.1 have no `&&`, `||` or `<`, and break on nested `\"`.\
Use script files for both.

**First-time WSL setup** needed `build-essential` (gcc failed with `stdio.h: No such file or directory` until `libc6-dev` was installed), plus `python3-sympy`/`python3-mpmath`.\
`gcloud auth login` in WSL cannot open a browser (`xdg-open: Operation not supported`); use `gcloud auth login --no-launch-browser`.\
`gh` is installed on Windows only, not in WSL.

## Cloud nodes

These are problems met when working on the cloud machines.

**Symptom:** an `ssh host 'cmd &'` call hangs until it times out (exit 124), though the remote process started.\
**Cause:** the backgrounded process keeps the session's stdout/stderr open.\
**Do this:** `ssh host 'setsid nohup cmd >log 2>&1 </dev/null &'`.

**Symptom:** `kill` fails with "Operation not permitted" on a worker or monitor process.\
**Cause:** node processes run as the `pisot` user.\
**Do this:** `sudo kill`, and restart them with `sudo -u pisot` from the pipeline directory so they keep the right owner and working directory.

**Symptom:** a Python helper fails on a node with `No module named numpy`.\
**Cause:** nodes have only what the bootstrap installs (mpmath, sympy, no numpy).\
**Do this:** use mpmath, or install deliberately and say so.

**Symptom:** `gcloud compute ssh` exits 255 (IAP/ssh error).\
**Cause:** usually the VM is not running (TERMINATED or held).\
**Do this:** check `gcloud compute instances describe` status before debugging SSH.

**Symptom:** `ssh` to an AWS node gives `Permission denied (publickey)` with the key file named for its region.\
**Cause:** the node was launched with a different key pair than the file name suggests.\
**Do this:**

- Read the node's `KeyName` from `aws ec2 describe-instances`.
- Match `aws ec2 describe-key-pairs` fingerprints against `ssh-keygen -lf ~/.ssh/<file>` (both `SHA256:` for ed25519).

**Symptom:** `job.py fleet`, `start.sh` or `--wake` says no cluster files, or `fleet` shows no nodes, when run from the Windows checkout.\
**Cause:** the real `cluster/ops/clusters/*.env` files exist only in the WSL clone `~/pisot-ops-main`; the checkout has only `.example` files.\
**Do this:**

- `job.py status` and `job.py fleet` now read public HTTPS `status_fleet.json` / `status_jobs.json` first (`~0.7 s`, no WSL or cluster files needed) and fall back to cluster files + cloud CLIs, then `status_orchestrator.json`, if stale (`> 5 min`) or with `--live`.
- Run from WSL for writes (`start.sh`, `stop.sh`, `job.py start`) or `--live`; the tools look in `PISOT_CLUSTERS_DIR`, `~/.config/pisot/clusters_dir`, then `~/pisot-ops-main`.
- A node's job report in the job list is as old as its last run, so a stopped node's report is hours old by design; use state from the feed (which includes the `#442` Oracle guest-off fix).

**Symptom:** in `~/pisot-ops-main`, `git fetch origin` prints nothing, `origin/main` is days old, and `git rev-list HEAD..origin/main` says `0` while `main` has moved on.\
**Cause:** the clone's fetch setting tracks only `node-agent` (`git config --get-all remote.origin.fetch`), so `origin/main` is never updated; it also sits on a detached `HEAD`, and `git checkout --detach origin/main` there moves it backwards.\
**Do this:**

- Run `git fetch origin main`, check `git merge-base --is-ancestor HEAD FETCH_HEAD` (a fast-forward), then `git checkout --detach FETCH_HEAD`.
- Note the old commit first (`git rev-parse --short HEAD`), so you can go back with `git checkout --detach <that commit>`.
- The gitignored `cluster/ops/clusters/*.env` files stay in place across these moves.

**Symptom:** an Oracle node shows `running` in `job.py fleet`, the orchestrator feed and `start.sh` ("already running"), but never claims a job, `ssh` times out on port 22 and its report in the job list is hours old.\
**Cause:** the node powered itself off after running out of work. Oracle leaves the instance `RUNNING` (and bills it); AWS and Google show stopped.\
**Do this:**

- Look for the node's parked marker: `s3://<status bucket>/parked/<node>.json` with `"by":"node"`, and a status feed whose `updated_ts` is not newer.
- `start.sh <node>` now handles it (stops the instance, then starts it); `stop.sh <node>` ends the billing.
- A node that is `running` but silent in the job list for over 15 minutes is called out by `job.py fleet` for any provider.
- **No marker either (seen on `oci-e3-ad2`, 2026-12-27).**\
  The node had powered off cleanly after its grace period, but `start.sh` still said "already running", because `guest_parked_off` found no `"by":"node"` marker.\
  `start.sh` now also stops-then-starts when the node's own status feed is over 15 minutes old (`PISOT_GUEST_SILENT_SEC`) and SSH fails 12 probes in a row (`PISOT_SILENT_SSH_TRIES`), in `guest_silent_off` in `cluster/ops/lib.sh`.\
  An unreadable feed counts as not silent.\
  It is not yet known why the marker was missing: the write in `park_self` is best effort and leaves no trace when it fails.

**Symptom:** starting several Oracle nodes in one command leaves one of them stopped.\
`start.sh` prints `"status": 429` and `"Too many requests for the tenant"` for `instance_action`, then `did not reach running` after 90 s.

**Cause:** Oracle rate-limits instance actions for the whole tenant, and `start.sh` sends one per node at once (inferred from the error).\
Seen 2026-12-27 starting `oci-e3-ad2`, `oci-e5-ad1` and `oci-s3-ad1` together: the last was refused.

**Do this:**

- Start Oracle nodes one at a time, or a few seconds apart; an AWS node started in the same command was not affected.
- Queue the job first, so a node that starts late still finds work.
- A refused node stays cleanly `stopped` at Oracle; start it again alone. This was not tried on 2026-12-27, so whether an immediate retry succeeds is not confirmed.
- A test that needs all its nodes up together should say so in its proposal, because a late or missing node changes what the run shows.

## Node lifecycle traps (from the operations history)

Each of these has cost a powered-off node, a duplicate run or an idle bill at least once.

- **Kill order.**\
  On a legacy worker, killing `worker.py` before `run_job.sh` makes `run_job.sh` fall through to `sudo poweroff`.\
  Kill the wrapper first.\
  Generic `cluster/node/` nodes: stop with `cluster/ops/stop.sh` (drain, exit 75).
- **Any unexpected worker exit 0 means poweroff.**\
  Several nodes powered themselves off on boot because stale S3 claims had not expired yet: the worker could claim nothing, exited 0 ("job finished"), and the wrapper powered off.\
  Once the duplicate-prevention change (worker exit 76) is merged, this no longer marks the job done, but check `worker.log` before assuming a node that powered off had finished.
- **A self-poweroff disables a persistent Spot request** (`instance-stopped-by-user`), so AWS never restarts that node.\
  A Spot interruption leaves it open, so AWS restarts the node by itself when capacity returns, with no human involved.
- **Ubuntu 24.04's apt `botocore` predates S3 conditional writes**, so on nodes `s3_queue.py` falls back to the `aws` CLI.\
  The CLI path is the one that runs in production: test it, and remember its per-call timeouts (15–30 s).\
  A node with `PISOT_AWS_LIB=1` installs its own pinned `boto3` and does not use the CLI for the queue (`cluster/node/README.md`, "AWS library").
- **Ubuntu's automatic updates restart `pisot-node` mid-job.**\
  Symptom: a SIGTERM at about 04:00 UTC, a clean drain, and the job resuming 8 seconds later on newer code (`oci-e5-ad1`, 2026-12-26).\
  Cause: `unattended-upgrade` installs a library, and `needrestart` restarts every service that has the old one loaded.\
  Fix: `cluster/node/needrestart-pisot.conf`, installed by `bootstrap.sh` as `/etc/needrestart/conf.d/pisot.conf`.\
  Nodes bootstrapped before it need that file written once, as root. The updates also use CPU, so treat benchmark timing on a node with updates in progress as disturbed.
- **A watchdog that restarts stopped VMs** also restarts finished ones, which then sit idle and billing because the job-done marker stops the worker.\
  A finished node needs its watchdog entry removed, not just a poweroff.
- **`@reboot`/startup scripts that fail** have fallen through to poweroff (a double-escaped `\$VAR` in a launch heredoc once meant the startup step never ran). After editing a launch script, read the rendered user-data on the node.
- **The budget guard fires below the number you set.**\
  `gcp_budget_guard.py` runs on AWS nodes too.\
  It counts uptime at 1.35x `PISOT_HOURLY_USD` and stops the worker at 95% of `PISOT_BUDGET_USD`, so logged spend looks well under the cap.\
  `run.sh` then kills its sidecars, including the guard, before the guard reaches `sudo poweroff`, so the node can sit idle and keep billing.\
  A worker that stops with "stopped on request" when nobody asked is probably this.
- **Quotas.**\
  GCP has a global `CPUS_ALL_REGIONS` cap (32 on new accounts) on top of the regional per-family quota, so a regional increase alone does not help.\
  AWS Spot vCPU quotas are per region.\
  `MaxSpotInstanceCountExceeded` right after a stop is usually a stale open Spot request still counting against the limit.
- **Dashboards lie in two known ways.**\
  Leftover `split_*.json` files for finished cells show up as "active", and merging shard feeds by summing `done` (instead of a set union) over-counts.\
  Check coverage against S3 `done/` markers.

- **A running node can be on hold.**\
  `PISOT_HOLD=1` in `/etc/pisot/node.env` takes effect at the next service restart.\
  The node then runs only its status feed and budget guard, with no search, and keeps billing.\
  Check the journal for `PISOT_HOLD=1: idle` before assuming a running node is working.\
  Changing hold state is the operator's decision.

- **The orchestrator's `git pull` fails on the micro.**
  - **Symptom:** `fatal: detected dubious ownership in repository at '/opt/pisot/src'` in `journalctl -u pisot-orchestrator`, once per start, and the orchestrator never gets newer code.
  - **Cause:** the micro's checkout belongs to the `pisot` user and sits on a detached `HEAD`, kept by the node agent's `update.sh`.\
    The unit's own `git pull --ff-only` runs as `ubuntu`, so git refuses it, and the `-` on `ExecStartPre` hides the failure.\
    Even as `pisot`, `git pull` cannot work on a detached `HEAD`, so `safe.directory` would not help.
  - **Do this:** add a drop-in `/etc/systemd/system/pisot-orchestrator.service.d/update.conf`, then `sudo systemctl daemon-reload`.\
    It runs the node agent's own safe update as the owner:

    ```
    [Service]
    ExecStartPre=
    ExecStartPre=-+/usr/sbin/runuser -u pisot -- /usr/bin/bash /opt/pisot/src/cluster/node/update.sh
    ```

  - **Check it:** `sudo runuser -u pisot -- bash /opt/pisot/src/cluster/node/update.sh --check`.\
    `update.sh` holds back an update that would lose work, so it is safe at every start.
  - **Why only the micro:** the unit in `cluster/orchestrator/` assumes a normal clone owned by the admin user (the A1 layout).

## Test jobs and comparison runs

Each of these cost a test run or a wrong comparison on 2026-12-27.

- **Two queued jobs split the nodes.**\
  Symptom: each of two nodes runs a different queued job alone.\
  Cause: a node with nothing left to claim leaves after about 60 s and takes the next job.\
  Do this: queue a comparison run only after the one before it has finished.
- **`job.py wake N` counts nodes that are busy elsewhere.**\
  Symptom: you asked for two nodes and only one started.\
  The plan says "enough nodes (2) are already wanted".\
  Cause: the count includes a node that is running another session's job.\
  Do this: read the plan lines before approving, and pin the job with `--node` when the node set matters.
- **`--wake auto` starts one node.**\
  Use `--wake 2` (or more) for a run meant for several nodes, and `--pick-only` to see which ones.
- **`job.py wait` is what copies results to WSL.**\
  Symptom: the job is done but `~/pisot-test-runs/<job>` is missing.\
  Cause: the waiter was killed before it finished.\
  Do this: run `job.py wait <id>` again; it copies a finished job's results.
- **Piping `job.py wait` hides its progress.**\
  `grep` or `cut` between it and a file holds the output back until the end.\
  Run `python3 -u cluster/ops/job.py wait <id>` and read the file as it grows.
- **A node you saw running may be off minutes later.**\
  Nodes power off after their grace period, so a plan that said "already running" is stale by the time you queue the next job.\
  Check `job.py status` just before you start a run that needs warm nodes.
- **A new job with the same `--what` text is refused,** even when the older job is stopped.\
  Say in the new text what is different this time, in 30 words or fewer per sentence.
- **`--cells` still obeys the caps.**\
  Symptom: the run reports fewer cells than you listed (4 of 6 on 2026-12-27).\
  Cause: `--caps-mode certified` skips cells the proof has excluded, here `A12.0.9` and `B12.1.9`.\
  Do this: compare `cells` in `run.json` with your list before reading a wall time.

## Pipeline and research lessons

- **Nothing is "complete" by absence of failure.**\
  Past bugs marked work done when it was not: a nonzero `enum_q` exit checkpointed truncated output as complete, a task with `pending_atomic` specs was marked complete, a resumed spec's `resume_cursor` was dropped, and a node with only claimed-elsewhere cells reported "job finished".\
  Every completion path needs a positive proof.
- **Every pruning or speed change needs an exact cross-check** before it touches results.\
  That means set equality of Q lines and survivors against RAW enumeration on trace −1 tasks, plus the witness controls (the degree-16 trace −1 Pisot must still be found).\
  A factor-branch check once showed `RAW=441 vs FB=438`, which traced to `L_rem == 1` where `>= 1` was meant, silently dropping non-primitive polynomials.
- **Keep exact arithmetic exact.**\
  In the verifier, `sum(...)/2` produced float `0.0` instead of `Fraction(0)` and tripped an integrality assert.\
  Use `Fraction`/integers end to end in certification code.
- **Busy time in a piece-queue run includes waiting.**\
  A piece's `attempt_wall_sec` holds its `collect_wait_sec` (waiting for its children) and `commit_sec`.\
  In `win-5-pq` those were 2,539 of 10,823 s, and real compute rose about 3%, not 57%.\
  Compare `phases` (`enum_sec`, `filter_sec`) for work, and use the longest chain of dependent pieces, not core use, to explain a tail.
- **`BUDGET_EXCEEDED` is undecided,** not ruled out (also in AGENTS.md).\
  A larger LLL budget rarely helps, because the boxes run to 10^10–10^13 points.\
  Exact leftover enumeration plus a root test is the way to close them.

## Reading cloud evidence correctly

Cloud logs and clocks can be easy to misread.

- **Timezones:** `aws s3 ls` prints times in the laptop's local timezone.\
  JSON `ts` fields, CloudTrail and node journals are UTC.\
  Convert before you compare.
- **`aws ec2 get-console-output`** carries the time the console was captured, not the time of the last line.\
  For when a node powered off, read its journal (`journalctl -D <mounted volume>/var/log/journal`) or CloudTrail.
- **`LaunchTime`** changes on every start, including automatic Spot restarts.\
  To find who stopped or started an instance, use `aws cloudtrail lookup-events --lookup-attributes AttributeKey=EventName,AttributeValue=StopInstances` (and `StartInstances`).\
  `AWSServiceRoleForEC2Spot` means a Spot interruption or automatic restart, not a person.
- **Instance IDs change** when Spot or a redeploy replaces a node, so docs go stale.\
  Confirm with `aws ec2 describe-instances` before you act on an ID from a document.
- **A claim with `session: null, ts: 0`** is a lease released by a clean worker shutdown (`S3WorkQueue.release`), not a placeholder or a bug.\
  Anyone may take it at once.
- **A B δ=0 cell that never starts is usually waiting for its twin.**\
  In mode `A1B0`, the A δ=1 cell at the same (t, L) searches and caches its candidates, and the B δ=0 cell only filters that cache.\
  B finishes seconds after A (B13 δ0 L8 took 2 s), and a second node cannot speed it up.\
  The wait is the A cell's queue.

## Listing disks

Traps met while listing every disk for `docs/fleet.json`.

- **Oracle resources are not in the root compartment.**\
  **Symptom:** `oci bv boot-volume list` and `oci compute instance list` return nothing.\
  **Cause:** the nodes live in the `pisot` compartment, and the tenancy (root) compartment holds none of them.\
  **Fix:** find it with `oci iam compartment list --compartment-id <tenancy>` and pass its id.
- **`aws ec2 describe-*` wraps its list in one key** (`Snapshots`, `Volumes`, `Images`).\
  Unwrap it before you loop, or you iterate over the key name.
- **A Google Hyperdisk is not counted in the regional disk quotas** (`gcloud compute regions describe` shows `DISKS_TOTAL_GB` usage 0 with a 100 GB Hyperdisk attached).\
  Those quotas do not show how large a Hyperdisk may be.
- **Snapshot sizes are the size of the source disk, not what is billed.**\
  Snapshots are billed on the blocks they hold (`storageBytes` on Google).
- **Never paste cloud ids into a document.**\
  Use the alias in `docs/fleet.json` and keep the id in `docs/disk_ids.local.json`; `make check` refuses ids in tracked files.

## Before destructive cloud actions

Some actions erase a machine's disk for good, so check these first.

- Spot root volumes have `DeleteOnTermination=true`.\
  Snapshot them (and wait for `completed`) before cancelling a Spot request or terminating, so no checkpoint can be lost.
- **Cancelling a persistent Spot request while its instance is stopped terminates the instance,** and the root volume goes with it.\
  On 2026-12-21 this happened to one shard 14 minutes after the cancel.\
  Only a snapshot taken beforehand kept its best checkpoint.\
  To pause a node, stop its service and leave the request alone.
- To read a stopped node's disk without starting it (which would start its worker), make a volume from a snapshot, attach it to a throwaway stock-Ubuntu helper in the same availability zone, and mount it `-o ro,noload`.\
  Then tear the helper and the copy volume down.
