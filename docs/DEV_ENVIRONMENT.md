# Development environment: known traps

This guide catalogues environment pitfalls hit on the operator's Windows 10 + WSL2 (Ubuntu) laptop and on cloud nodes, with their fixes.\
Read it before running shell or cloud commands, and add any new trap in the same symptom / cause / fix structure.

Three shells coexist on the laptop — Git Bash, PowerShell, and WSL (`wsl.exe`) — and they do not share `PATH`, Python, credentials, or path syntax.

## Which shell has what

Use this map to pick the right shell for each tool.

| Need | Where it lives |
| :--- | :--- |
| `git`, `gh` | Git Bash / Windows (works on Windows paths and worktrees). |
| `aws` CLI & credentials | WSL only (`~/.local/bin/aws`), on a login shell (`bash -l`). |
| `gcloud` | WSL at `~/google-cloud-sdk/bin/gcloud` (call by full path in scripts if not on `PATH`). |
| `unzip` | Not in Git Bash; use Windows `tar -xf file.zip`, PowerShell `Expand-Archive`, or WSL. |
| Public status feeds | Plain HTTPS (`curl` from Git Bash works without AWS CLI). |
| Cloud SSH keys | WSL `~/.ssh/` (key-pair mapping lives in the local operational secrets file, not git). |
| Python | WSL (`3.14`, with `mpmath`/`sympy`); Windows `python3` may be a Store stub (exit `49`) or bare install; Git Bash `python` (`3.15` since `2026-12-22`) runs repo checks and `cluster/certify_rows.py`. |
| `pip`, `venv`, `boto3` | Not installed in WSL (no `ensurepip`); see "Testing with `boto3`". |
| C compiler (`enum_q`) | WSL `gcc`. |

## Running WSL commands from an agent

Commands crossing from Windows shells into `wsl.exe` break in repeatable ways.

| Symptom | Cause | Do this |
| :--- | :--- | :--- |
| `aws: command not found` in `wsl -d Ubuntu -- bash script.sh` | Non-login shell skips profile adding `~/.local/bin` to `PATH`. | Run `wsl -d Ubuntu -e bash -l script.sh` (or `bash -lc '...'`). |
| Empty loop vars (`--region: expected one argument`, `value: 0`) | Git Bash → `wsl.exe` → bash strips quotes and `$var`. | Put variables, loops, pipes, or nested quotes in a scratchpad LF script and run `wsl -d Ubuntu -e bash -l /mnt/c/.../script.sh`. |
| `C:/Program Files/Git/mnt/c/...: No such file` (exit `127`) | Git Bash rewrites POSIX paths (`/mnt/c/...`, `/tmp/...`) passed to Windows `wsl.exe`. | Call `wsl.exe` from PowerShell, or prefix `MSYS_NO_PATHCONV=1` in Git Bash. |
| `unexpected EOF while looking for matching '` from PowerShell `wsl ... bash -lc` | Three quoting layers (PowerShell, `wsl.exe`, bash) plus Python quotes. | Write a script file (e.g. PowerShell single-quoted here-string with `Set-Content -NoNewline`, or Write tool for LF). |
| `head` / `systemctl` / `pgrep` "not recognized" after `wsl ... \| head` | PowerShell parses pipes and unquoted `;` in the outer shell. | Keep Unix pipes inside the WSL script (or use `Select-Object -First N` in PowerShell). |
| `wsl ... bash -c "pkill -f test_ops.sh; ..."` exits `15`/`143` | `pkill -f` matches and kills its own `bash -c` command line. | Use bracket trick: `pkill -f '[t]est_ops.sh'` (`pgrep -f '[a]stra_flat'`). |
| `syntax error near unexpected token '('` when referencing `$PATH` | WSL appends `/mnt/c/Program Files (x86)/...` to `PATH`. | Always quote `"$PATH"` (`export PATH="$HOME/.local/bin:$PATH"`) in a script file. |
| Git Bash reading `/home/<user>/...` gets `C:/Program Files/Git/home/...` | Git Bash has its own `/home`, unrelated to WSL. | Run inside WSL, or read via `\\wsl.localhost\Ubuntu\home\<user>\...`. |
| Nested heredoc / commit message in `bash -c '...'` fails with `delimited by end-of-file` | Heredoc delimiters break inside `-c` strings. | Write commit message to file (`git commit -F file`) and put heredocs in script files. |
| `/tmp/...` files disappear between Read/Write, `gh`, and Python | WSL `/tmp`, Git Bash `/tmp`, and Windows `C:\tmp` are three separate folders. | Exchange files via a Windows drive path (`C:/Users/...` = `/mnt/c/Users/...`), and verify `gh pr edit` with `gh pr view N --json body`. |
| `wsl -e bash ...` fails (`execvpe(bash) failed`) | Docker Desktop set `docker-desktop` (no bash) as default WSL distro. | Always specify `-d Ubuntu`: `wsl -d Ubuntu -e bash -l script.sh`. |

## Git and worktrees

Windows and WSL disagree on worktree pointers, line endings, and credentials.

| Symptom | Cause | Do this |
| :--- | :--- | :--- |
| WSL `git` in a worktree fails (`fatal: not a git repository: .../C:/Users/...`) | Windows git writes a Windows path into `.git` that WSL git cannot follow. | Run all git commands from Windows / Git Bash; to build/test in WSL, export via `git ls-files > files.txt` and `tr -d '\r' < files.txt \| tar -cf - -T - \| tar -xf - -C /tmp/copy`. |
| WSL warns git on `/mnt/c` is slow | Linux reading Windows filesystem crosses the 9P bridge. | Ignore warning; keep working copies at `C:\Users\<user>\pisot-*` (moving breaks Windows tools/scripts), and use native WSL clone `~/pisot-search` for heavy builds/tests. |
| `LF will be replaced by CRLF` / `$'\r': command not found` | Windows git converts line endings; CRLF breaks Linux/WSL scripts. | Commit scripts with LF; strip `\r` (`tr -d '\r'`) from Windows-generated files before WSL reads them. |
| `git show HEAD:f \| grep -c $'\r'` reports every line in Git Bash | `$'\r'` matches every line in that pipeline. | Count raw CR bytes: `git cat-file -p HEAD:f \| tr -cd '\r' \| wc -c` (`0` = LF only). |
| `cluster/certify_rows.py --check` passes locally, fails CI `sha256` | Pre-`eol=lf` checkout still has CRLF on disk. | Check `git ls-files --eol <file>`; if `w/crlf` with `eol=lf`, run `rm <file> && git checkout -- <file>`. |
| Push to PR branch does not appear in any open PR | PR was already merged; branch still accepts pushes. | Check `gh pr view N --json state`; if merged, branch from `origin/main` and open a new PR. |
| After `git add -A && git commit -m tmp && git reset --soft HEAD~1`, next commit grabs all files | `reset --soft` keeps everything staged. | Run `git reset` to unstage and verify `git status` before committing. |
| `git push` from WSL hangs silently | Waits on Windows credential manager. | Push from Windows / Git Bash. |
| Browser PR creation fails (`Cannot access a chrome-extension:// URL`) | Browser extension blocks GitHub PR form. | Open PRs with Windows `gh` CLI (`C:\Program Files\GitHub CLI\`). |
| Cancelled/rejected state-changing tool call actually ran | Interrupted calls may finish partly or fully. | Inspect actual processes, instances, or files before retrying or reporting. |
| `cd` in one Bash call does not persist | Tool resets working directory outside project roots. | Use absolute paths or `cd /abs/path && cmd` in one call. |

## Editing files and agent tooling

Keep these editor, search, and agent quirks in mind.

| Symptom / quirk | Cause | Do this |
| :--- | :--- | :--- |
| Edit yields `live_caps =Exclusions(` | Trailing whitespace in `old`/`new` snippet was trimmed. | Never end an edit target on whitespace; include the next token and verify with search. |
| Regex look-around `(?!...)` / `(?<=...)` rejected | Ripgrep does not support look-around by default. | Search a plain pattern and filter matches afterward. |
| Huge background task log (up to 46 MB) | Reading whole file floods context. | Use `tail`, search, or bounded `StartLine`/`EndLine` reads. |
| `t3_background_wait` returns `task_not_found` | Task already completed. | Read its output file directly. |
| Raising/lowering `vmmem` priority fails (`Access is denied`) | Requires Windows admin rights. | Run heavy WSL jobs under `nice -n 10` instead. |
| Private `ntfy` topic leaks in diffs | Appears as `PISOT_NTFY_TOPIC=<topic>` in `node.env`, not just `ntfy.sh/<topic>`. | Filter env lines too, or avoid printing `node.env` files. |

## Testing

Common reasons local test runs fail or skip on the laptop.

| Symptom | Cause | Do this |
| :--- | :--- | :--- |
| Dashboard tests print `[skip] node unavailable` in WSL | Node is installed on Windows only. | Put a `node` wrapper on WSL `PATH`: `exec "/mnt/c/Program Files/nodejs/node.exe" "$@"`. |
| `wsl ... bash /mnt/c/x.sh` fails in Git Bash | Git Bash rewrites `/mnt/c/...`. | Run `wsl` from PowerShell. |
| Queue tests behave differently without `boto3` | `cluster/s3_queue.py` falls back to `ClientError = Exception` when `boto3` is absent. | Test both ways (and `cluster/test_aws_lib.py` with pinned `boto3`); install throwaway `boto3` into `/tmp/bt` below. |
| End-to-end worker checks skipped | `muse-resume/pipeline/enum_q` is not built. | Build `gcc -O2 -o enum_q enum_q.c -lm` in a WSL copy; point `--s3-queue` only at a throwaway `test/` prefix and delete after. |
| PR `test` job fails in untouched test (e.g. `test_jobs`) | Flaky test already fixed on `main`. | Merge `origin/main` into branch and push before debugging. |

Throwaway `boto3` in WSL without touching system Python:

```sh
curl -sS -o /tmp/get-pip.py https://bootstrap.pypa.io/get-pip.py
python3 /tmp/get-pip.py -q --target /tmp/pipt
PYTHONPATH=/tmp/pipt python3 -m pip install -q --target /tmp/bt boto3
PYTHONPATH=/tmp/bt python3 -m unittest cluster/test_s3_queue.py
```

## Long-running jobs on the laptop

Laptop jobs die or crawl unless scheduled and checked properly.

| Symptom | Cause | Do this |
| :--- | :--- | :--- |
| Long WSL job dies after ~1 h or end of agent turn | Agent background tasks time out, and WSL exits when its `wsl.exe` client disconnects (`setsid nohup` alone is insufficient). | Run persistent local jobs as a user-level Windows Scheduled Task (`ExecutionTimeLimit = PT0S`, `MultipleInstances = IgnoreNew`, 5-min repeat trigger, like `PisotCloudWatchdog` and `PisotPipelineWatchdog`), or run on a cloud node; always log progress and partials. |
| `git clone` over HTTPS hangs in WSL | Stalled TCP connection. | Set `GIT_HTTP_LOW_SPEED_LIMIT=1000 GIT_HTTP_LOW_SPEED_TIME=20` and wrap in `timeout` with retry. |
| `nice 19` laptop job (e.g. `recertify.py`) runs far slower than expected | Competing normal-priority `enum_q_w` or `worker.py` runs. | Check `ps -eo ni,etime,args \| grep -E 'enum_q\|worker.py'` before promising ETAs and disclose competing work. |
| PowerShell script breaks on `&&`, `\|\|`, `<`, or `\"` | Windows PowerShell 5.1 lacks PowerShell 7 operators. | Use script files and PowerShell 5.1-safe syntax (`;`, `$LASTEXITCODE`). |
| Fresh WSL build/auth errors (`stdio.h` missing, `xdg-open` unsupported) | Missing `build-essential`/`libc6-dev`/`python3-sympy`/`python3-mpmath`; no Linux browser; `gh` is Windows-only. | Install packages once; use `gcloud auth login --no-launch-browser`; run `gh` on Windows. |

## Cloud nodes

SSH, permissions, and instance-state pitfalls on AWS, GCP, and Oracle nodes.

| Symptom | Cause | Do this |
| :--- | :--- | :--- |
| `ssh host 'cmd &'` hangs until timeout (exit `124`) | Background process keeps `stdout`/`stderr` open. | Run `ssh host 'setsid nohup cmd >log 2>&1 </dev/null &'`. |
| `kill` returns `Operation not permitted` on worker | Processes run as user `pisot`. | Use `sudo kill`, and restart with `sudo -u pisot` from the pipeline directory. |
| `No module named numpy` on a node | Bootstrap installs `mpmath` and `sympy`, not `numpy`. | Use `mpmath`, or install `numpy` deliberately and note it. |
| `gcloud compute ssh` exits `255` | VM is usually `TERMINATED` or stopped. | Check `gcloud compute instances describe` before debugging SSH. |
| AWS `ssh` gives `Permission denied (publickey)` | Instance launched with a different key pair than the region filename suggests. | Read `KeyName` from `aws ec2 describe-instances` and match `aws ec2 describe-key-pairs` fingerprints against `ssh-keygen -lf ~/.ssh/<file>`. |

## Node lifecycle traps (from operations history)

Each trap below previously caused a surprise poweroff, duplicate run, or idle bill.

| Trap | Mechanism | Mitigation |
| :--- | :--- | :--- |
| Kill order | Killing `worker.py` before legacy `run_job.sh` falls through to `sudo poweroff`. | Stop `run_job.sh` first; on `cluster/node/` nodes use `cluster/ops/stop.sh` (clean drain, exit `75`). |
| Unexpected exit `0` | Stale S3 leases made booting nodes find 0 claimable cells, exit `0`, and power off. | Worker exit `76` prevents marking done; still check `worker.log` before assuming completion. |
| Self-poweroff vs Spot reclaim | Self-poweroff marks persistent Spot `instance-stopped-by-user` (AWS will not restart); Spot reclaim leaves request open for auto-restart. | Know which stop path occurred before expecting auto-recovery. |
| Ubuntu 24.04 `botocore` | Apt `botocore` predates S3 conditional writes, so `s3_queue.py` uses `aws` CLI (15–30 s timeouts). | Test CLI path, or enable `PISOT_AWS_LIB=1` for pinned `boto3` ([`cluster/node/README.md`](../cluster/node/README.md)). |
| Watchdog restarting finished VM | Watchdog restarts stopped VMs that then sit idle because the done marker blocks `worker.py`. | Remove finished nodes from watchdog, not just poweroff. |
| Broken `@reboot` / user-data | Double-escaped `\$VAR` skipped startup and fell through to poweroff. | Inspect rendered user-data on the node after editing launch scripts. |
| Budget guard early stop & idle leak | `gcp_budget_guard.py` (used on AWS too) counts `1.35× PISOT_HOURLY_USD` and stops at 95% of `PISOT_BUDGET_USD`; `run.sh` then kills sidecars before guard's `poweroff`. | Suspect budget guard on unexpected "stopped on request"; check node state. |
| Cloud quotas | GCP global `CPUS_ALL_REGIONS` (32 on new accounts) overrides regional quotas; AWS `MaxSpotInstanceCountExceeded` often comes from stale open Spot requests. | Check global quotas and open Spot requests. |
| Stale dashboard counts | Leftover `split_*.json` looks active; summing `done` across shards double-counts. | Verify coverage against S3 `done/` markers. |
| Held node billing | `PISOT_HOLD=1` in `/etc/pisot/node.env` runs only feed + guard (no search) while billing. | Check journal for `PISOT_HOLD=1: idle`; changing hold state is Drew's decision. |

## Pipeline and research lessons

| Rule | Lesson learned |
| :--- | :--- |
| Positive proof of completion | Never assume absence of failure means done (past bugs checkpointed nonzero `enum_q` exits, dropped `resume_cursor`, ignored `pending_atomic`, or exited `0` on leased-elsewhere cells). |
| Exact cross-check on every cut | Verify set equality of $Q$ and survivors against `RAW` on trace −1 plus witness controls (degree-16 trace −1 Pisot must survive); caught `L_rem == 1` vs `>= 1` (`RAW=441 vs FB=438`). |
| Keep exact arithmetic exact | `sum(...)/2` yielded float `0.0` instead of `Fraction(0)` and tripped integrality checks; use `Fraction`/integers end to end. |
| `BUDGET_EXCEEDED` is undecided | Never count as ruled out; raising LLL budget rarely closes `10^10..10^13`-point boxes — use exact leftover enumeration + root test. |

## Reading cloud evidence correctly

| Trap | Fact |
| :--- | :--- |
| Timezones | `aws s3 ls` prints laptop local time; JSON `ts`, CloudTrail, and node journals are UTC. |
| Console output timestamps | `aws ec2 get-console-output` timestamp is capture time, not last log line; read `journalctl -D <vol>/var/log/journal` or CloudTrail for poweroff time. |
| `LaunchTime` | Resets on every start/Spot restart; check CloudTrail `StopInstances`/`StartInstances` (`AWSServiceRoleForEC2Spot` = Spot, not human). |
| Stale instance IDs | Spot/redeploys replace IDs; confirm with `aws ec2 describe-instances` before acting on any documented ID. |
| `session: null, ts: 0` | Clean lease release (`S3WorkQueue.release`), immediately claimable — not a bug. |
| Quiet `B δ=0` cell | In `A1B0` mode, `B δ=0` waits for its `A δ=1` twin's cache, then finishes in seconds (`B13 δ0 L8` took 2 s); extra nodes cannot speed it up. |

## Listing disks

Traps hit while auditing disks for `docs/fleet.json`.

| Symptom / trap | Cause | Do this |
| :--- | :--- | :--- |
| `oci bv boot-volume list` / `oci compute instance list` empty | Nodes live in the `pisot` compartment, not the root tenancy compartment. | List compartments via `oci iam compartment list --compartment-id <tenancy>` and pass the `pisot` compartment ID. |
| Looping over `aws ec2 describe-*` iterates key names | Output wraps lists inside one top-level key (`Snapshots`, `Volumes`, `Images`). | Unwrap the key before iterating. |
| Google `DISKS_TOTAL_GB` shows `0` with 100 GB Hyperdisk | Regional disk quotas do not count Hyperdisks. | Do not rely on `DISKS_TOTAL_GB` to infer Hyperdisk limits. |
| Snapshot sizes look huge | Cloud size shows source disk size; billing uses stored blocks (`storageBytes` on GCP). | Treat listed size as an upper bound. |
| Cloud IDs in tracked files fail `make check` | Public repo forbids raw instance/volume/snapshot/OCID strings. | Use aliases in `docs/fleet.json` and keep real IDs in gitignored `docs/disk_ids.local.json`. |

## Before destructive cloud actions

Check these three rules before cancelling requests or deleting volumes.

| Action | Risk & safe procedure |
| :--- | :--- |
| Cancelling Spot / terminating | Spot root volumes have `DeleteOnTermination=true`; take a snapshot and wait for `completed` first. |
| Cancelling Spot while stopped | Terminates the instance and deletes its root volume (~14 min later on `2026-12-21`); to pause a node, stop its service and leave the Spot request alone. |
| Inspecting a stopped disk safely | Create a volume from a snapshot, attach to a throwaway Ubuntu helper in the same AZ, mount `-o ro,noload`, then delete helper and copy volume. |
