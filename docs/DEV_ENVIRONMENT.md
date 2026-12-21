# Development environment: known traps

Things that have bitten agents (and people) working on this project, with the
fix that works. Read this before running commands on the operator's laptop or
on cloud nodes. When you hit a new trap, add it here in the same form:
**symptom**, **cause**, **do this**.

The operator's laptop is Windows 10 with WSL2 (Ubuntu). An agent there usually
has three shells: Git Bash (the default "Bash" tool), PowerShell, and WSL
reached through `wsl.exe`. They do not share PATH, Python, credentials or
path syntax.

## Which shell has what

| Need | Where it lives |
|---|---|
| `git`, `gh` | Git Bash / Windows. Works on Windows paths. |
| `aws` CLI, AWS credentials | WSL only (`~/.local/bin/aws`), and only on a **login** shell. |
| `gcloud` | WSL, at `~/google-cloud-sdk/bin/gcloud`. It may not be on PATH; call it by full path in scripts. |
| `unzip` | Not in Git Bash. Use Windows `tar -xf file.zip` (bsdtar reads zip), PowerShell `Expand-Archive`, or WSL. |
| Public status feeds | Plain HTTPS: `curl` from Git Bash works without the AWS CLI. |
| SSH keys for cloud nodes | WSL `~/.ssh/`. Which key file belongs to which AWS key pair is in the local operational secrets file, not in the repo. |
| Python | Use WSL (currently 3.14, with mpmath and sympy). On Windows, `python`/`python3` is either the Microsoft Store stub (fails with exit 49) or, in some agent workspaces, a bare install without numpy/scipy/matplotlib. Do not rely on it. |
| `pip`, `venv`, `boto3` | Not installed in WSL (no `ensurepip`). See "Testing with boto3". |
| C compiler for `enum_q` | WSL `gcc`. |

## Running WSL commands from an agent

**Symptom:** `aws: command not found` inside `wsl -d Ubuntu -- bash script.sh`.
**Cause:** a non-login shell does not read the profile that puts `~/.local/bin` on PATH.
**Do this:** `wsl -d Ubuntu -- bash -l script.sh` (or `bash -lc '...'`).

**Symptom:** loop variables come out empty inside `wsl -d Ubuntu -- bash -lc '... for r in a b; do aws ... --region $r; done'`
(errors like `argument --region: expected one argument`, `Invalid length for parameter Key, value: 0`).
**Cause:** the command line goes Git Bash → `wsl.exe` (Windows argument parsing) → bash, and quoting and `$var` do not survive the trip reliably.
**Do this:** anything with variables, loops, pipes into Python, or nested quotes goes in a script file. Write it to the scratchpad, then run it with `wsl -d Ubuntu -- bash -l /mnt/c/.../script.sh`. Single simple commands without `$` are fine inline.

**Symptom:** `bash: C:/Program Files/Git/mnt/c/Users/.../script.sh: No such file or directory`, or exit 127.
**Cause:** Git Bash rewrites arguments that look like POSIX paths (`/mnt/c/...`, `/tmp/...`) when it calls a Windows program such as `wsl.exe`.
**Do this:** call `wsl.exe` from the PowerShell tool, which leaves paths alone, or set `MSYS_NO_PATHCONV=1` for that one command in Git Bash.

**Symptom:** `unexpected EOF while looking for matching '` from `wsl ... bash -lc "python3 -c '...\"...\"...'"` sent from PowerShell.
**Cause:** three quoting layers (PowerShell, `wsl.exe`, bash) plus Python's own quotes.
**Do this:** script file. A PowerShell single-quoted here-string written with `Set-Content -NoNewline` works well for short ones.

**Symptom:** from the PowerShell tool, `wsl -d Ubuntu -- bash -c "a; b" | head` fails with
`head: The term 'head' is not recognized`, or `systemctl`/`pgrep` "not recognized as a cmdlet".
**Cause:** PowerShell parses the line first. The pipe after `wsl ...` and any `;` that is not protected by quotes it understands run in PowerShell, not in WSL.
**Do this:** keep every Unix tool inside the WSL script (`... | tail -15` goes in the script file). In PowerShell, use `Select-Object -First N` on WSL output if needed.

**Symptom:** `wsl ... bash -c "pkill -f test_ops.sh; ..."` exits with code 15 or 143 and the rest never runs.
**Cause:** `pkill -f` matches the `bash -c` process itself, whose command line contains the pattern, and kills it.
**Do this:** use the bracket trick, `pkill -f '[t]est_ops.sh'` (and `pgrep -f '[a]stra_flat'`), which matches the target but not its own command line.

**Symptom:** `syntax error near unexpected token '('` from a WSL command that mentions `$PATH`.
**Cause:** WSL appends Windows directories to PATH (`/mnt/c/Program Files (x86)/...`), so an expanded `$PATH` contains spaces and parentheses.
**Do this:** quote it (`export PATH="$HOME/.local/bin:$PATH"`), inside a script file.

**Symptom:** Git Bash command reads `/home/<user>/...` and gets `C:/Program Files/Git/home/...: No such file`.
**Cause:** Git Bash has its own `/home`. WSL home paths mean nothing there.
**Do this:** run the command inside WSL, or open the file from Windows tools (Read tool, PowerShell) as `\\wsl.localhost\Ubuntu\home\<user>\...`.

**Symptom:** a commit message or nested heredoc inside `wsl ... bash -c '...'` gives `here-document delimited by end-of-file` and runs half the lines as commands.
**Cause:** heredoc delimiters and quotes do not survive being passed as one `-c` string.
**Do this:** write the message to a file and use `git commit -F file`, and put any heredoc in a script file.

**Symptom:** `/tmp/...` paths given to the Read/Write tools or to Windows programs point at the wrong place.
**Cause:** WSL `/tmp`, Git Bash `/tmp` and Windows temp are three different directories.
**Do this:** exchange files through `/mnt/c/...` (WSL view) = `C:\...` (Windows view), for example the session scratchpad.

## Git and worktrees

**Symptom:** inside WSL, `git` in a worktree fails with
`fatal: not a git repository: /mnt/c/.../C:/Users/.../.git/worktrees/<name>`.
**Cause:** a worktree created by Windows git records its `.git` pointer as a Windows path, which WSL git cannot follow.
**Do this:** run all git commands from Git Bash. If WSL needs a copy of the tracked tree (to build or test), list files in Git Bash
(`git ls-files > files.txt`) and copy in WSL with `tr -d '\r' < files.txt | tar -cf - -T - | tar -xf - -C /tmp/copy`.

**Symptom:** `warning: in the working copy of 'X', LF will be replaced by CRLF`.
**Cause:** Windows git converts line endings. A shell script with CRLF fails in WSL or on a node (`$'\r': command not found`).
**Do this:** commit scripts with LF (the warning alone is harmless), and strip `\r` (`tr -d '\r'`) from any file list or script that Windows produced before WSL reads it.

**Symptom:** `git show HEAD:f | grep -c $'\r'` in Git Bash reports CRs on every line of a file that has none.
**Cause:** in that pipeline the `$'\r'` pattern effectively matches every line, so you get the line count.
**Do this:** count bytes: `git cat-file -p HEAD:f | tr -cd '\r' | wc -c` (0 means LF only). With `core.autocrlf=true` the working copy may show CRLF even though the commit is LF.

**Opening pull requests:** use `gh` (installed in `C:\Program Files\GitHub CLI\`, already authenticated). Driving github.com through the browser extension fails on the PR form with `Cannot access a chrome-extension:// URL of different extension`.

**Symptom:** a cancelled or rejected tool call, such as a job restart, turns out to have run anyway.
**Cause:** a call stopped while running may have run partly or fully.
**Do this:** after any rejected or interrupted call that changes state, check the actual state (processes, instances, files) before you retry or report.

**Symptom:** a `cd` in one Bash tool call does not hold in the next call.
**Cause:** the tool resets the working directory when it ends outside the project's directories.
**Do this:** use absolute paths, or `cd /abs/path && command` in the same call.

## Editing files

**Symptom:** after an edit whose replacement text ended with a space, code read `live_caps =Exclusions(`.
**Cause:** trailing whitespace at the end of an edit's `old`/`new` text was trimmed.
**Do this:** never end an edit's text on whitespace. Include the next token, then check the line with `grep`.

**Searching:** the Grep tool is ripgrep, which rejects look-around (`(?!...)`, `(?<=...)`). Search with a plain pattern and filter the hits afterwards.

## Agent tooling

- **Background task output can be huge** (one run wrote 46 MB). Do not Read it whole. Use `tail`, `grep`, or Read with `offset`/`limit`.
- **`t3_background_wait` returns `task_not_found`** when the task has already finished. Read its output file instead of waiting.
- **Changing the priority of the WSL VM** (`vmmem`) from PowerShell fails with "Access is denied" without admin rights. To keep the laptop responsive, run heavy WSL jobs under `nice -n 10` instead.

## Testing

**Testing with boto3.** `cluster/s3_queue.py` falls back to `ClientError = Exception` when boto3 is missing, which changes which errors count as "absent" and which count as "transient". Run queue tests both ways. To get boto3 without touching system Python:

```sh
curl -sS -o /tmp/get-pip.py https://bootstrap.pypa.io/get-pip.py
python3 /tmp/get-pip.py -q --target /tmp/pipt
PYTHONPATH=/tmp/pipt python3 -m pip install -q --target /tmp/bt boto3
PYTHONPATH=/tmp/bt python3 -m unittest cluster/test_s3_queue.py
```

**End-to-end worker checks** are skipped unless `muse-resume/pipeline/enum_q` is built:
`gcc -O2 -o enum_q enum_q.c -lm` in a WSL copy of the tree (see Git and worktrees).
For queue behaviour, point `--s3-queue` at a throwaway prefix under `test/` in the status bucket, never at a live queue prefix, and delete the prefix afterwards.

## Long-running jobs on the laptop

**Symptom:** a long WSL job dies after about an hour, or when the agent's turn ends.
**Cause:** background tasks started through the agent have a time limit, and WSL processes die when the `wsl.exe` client that started them exits (and WSL itself idles out).
**Do this:** for anything long, use a detached session that outlives the client (`setsid nohup ... &` inside a WSL session kept alive by a scheduled task), or run it on a cloud node. Write progress to a log file and have the job write partial results as it goes, so it can resume.

## Cloud nodes

**Symptom:** an `ssh host 'cmd &'` call hangs until it times out (exit 124), though the remote process started.
**Cause:** the backgrounded process keeps the session's stdout/stderr open.
**Do this:** `ssh host 'setsid nohup cmd >log 2>&1 </dev/null &'`.

**Symptom:** `kill` fails with "Operation not permitted" on a worker or monitor process.
**Cause:** node processes run as the `pisot` user.
**Do this:** `sudo kill`, and restart them with `sudo -u pisot` from the pipeline directory so they keep the right owner and working directory.

**Symptom:** a Python helper fails on a node with `No module named numpy`.
**Cause:** nodes have only what the bootstrap installs (mpmath, sympy, no numpy).
**Do this:** use mpmath, or install deliberately and say so.

**Symptom:** `gcloud compute ssh` exits 255 (IAP/ssh error).
**Cause:** usually the VM is not running (TERMINATED or held).
**Do this:** check `gcloud compute instances describe` status before debugging SSH.

## Reading cloud evidence correctly

- **Timezones:** `aws s3 ls` prints times in the laptop's local timezone. JSON `ts` fields, CloudTrail and node journals are UTC. Convert before you compare.
- **`aws ec2 get-console-output`** carries the time the console was captured, not the time of the last line. For when a node powered off, read its journal (`journalctl -D <mounted volume>/var/log/journal`) or CloudTrail.
- **`LaunchTime`** changes on every start, including automatic Spot restarts. To find who stopped or started an instance, use `aws cloudtrail lookup-events --lookup-attributes AttributeKey=EventName,AttributeValue=StopInstances` (and `StartInstances`). `AWSServiceRoleForEC2Spot` means a Spot interruption or automatic restart, not a person.
- **Instance IDs change** when Spot or a redeploy replaces a node, so docs go stale. Confirm with `aws ec2 describe-instances` before you act on an ID from a document.
- **A claim with `session: null, ts: 0`** is a lease released by a clean worker shutdown (`S3WorkQueue.release`), not a placeholder or a bug. Anyone may take it at once.

## Before destructive cloud actions

- Spot root volumes have `DeleteOnTermination=true`. Snapshot them (and wait for `completed`) before cancelling a Spot request or terminating, so no checkpoint can be lost.
- To read a stopped node's disk without starting it (which would start its worker), make a volume from a snapshot, attach it to a throwaway stock-Ubuntu helper in the same availability zone, and mount it `-o ro,noload`. Then tear the helper and the copy volume down.
