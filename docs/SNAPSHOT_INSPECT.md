# Inspecting a frozen snapshot

A frozen disk is a saved copy of a machine's disk.\
It keeps billing while nobody uses it ([FLEET.md](FLEET.md), "Frozen disks").\
Before deleting one, we want to know if it holds anything the ledger on `main` lacks.

This page is the harness route for looking inside an AWS snapshot, with no hand-typed command on a node.

The look runs as a program job, so the dashboard shows it with a description ([JOBS.md](JOBS.md), "Program jobs").\
The volume is attached from the laptop, and the node mounts it read-only through one narrow root helper.

## The pieces

Four small files do the work, two on the laptop and two on the node.\
Each one has a single job.

* `cluster/ops/snapshot_volume.py`: laptop tool. `attach` makes a volume from the snapshot and attaches it to a node. `detach` deletes it again.
* `cluster/ops/snapshot_mount_setup.sh`: laptop tool. Installs or removes the mount helper on one running node.
* `cluster/node/snapshot_mount.py`: the helper itself, installed as `/usr/local/sbin/pisot-snapshot-mount`.
* `cluster/snapshot_inspect.py`: the program job. It mounts, reads, compares with the ledger, unmounts and writes `report.md`.

## Why a root helper

A job runs as the node's `pisot` user.\
That user may run `poweroff` as root and nothing else (`cluster/node/bootstrap.sh`), on purpose.\
Mounting a disk needs root, so this adds one more rule, and it stays off until you ask for it.

* **Two commands:** the sudoers rule names `pisot-snapshot-mount mount` and `pisot-snapshot-mount umount`, and no others.
* **No arguments:** the helper takes no device, path or option. It mounts the one disk that has nothing mounted on it, and refuses if there are none or several.
* **Read-only:** it mounts `ext4` with `ro,noload,nosuid,nodev,noexec`, so nothing on the snapshot is changed or run.
* **A root-owned copy:** `snapshot_mount_setup.sh` sends the helper and installer from your checkout into a root-owned temporary folder on the node, and runs them there. Nothing runs as root from `/opt/pisot/src`, which the `pisot` user owns and can edit.
* **Leftovers:** the helper refuses to mount over something already mounted, and `--remove` unmounts before it removes anything.
* **Off by default:** `bootstrap.sh` does not install it. `snapshot_mount_setup.sh <cluster> --remove` takes it away again.

Two risks remain, and you should know them.

* **A crafted file system:** mounting any disk image makes the kernel read its structure. These are our own snapshots, so the risk is small, and it is the same one any mount carries.
* **What the snapshot holds:** a copy of a node's disk holds that node's settings and keys. The job can read them, as it can already read the node's current ones. `snapshot_inspect.py` reports counts, names, sizes and cell keys, and never the content of a file; a test checks this.

## How to run it

Each step that costs money or changes a machine needs Drew's go first ([AGENTS.md](../AGENTS.md), `CLOUD-DEPLOY` and `SPENDING`).\
Do steps 2 and 3 close together, with the node already running.

Why the node must be running, and why this is a real risk:

* A copy of a root disk carries the same label as the disk the node boots from.
* A node that stops and starts with the copy attached may boot from the old copy.
* A job node powers itself off about 5 minutes after it runs out of work, so the copy can easily be attached when that happens.
* So `attach` refuses a node that is not running, and you detach right after the job ends, before reading the report.

**A restart guard covers our own start paths.**
`snapshot_volume_guard` in `cluster/ops/lib.sh` runs before every AWS start, and refuses with exit code `3` while a volume tagged `pisot-snapshot-inspect` is attached to the node.

What it covers, and what it does not:

* **Covered:** `start.sh`, `job.py --wake`, `test.sh`, `teardown.sh` and the orchestrator's watchdog all start AWS nodes through `node_start`, so all of them are refused. `start.sh` refuses before it removes the parked marker.
* **Watchdog:** a refusal is a hold, not a failed start. It shows `start refused` on the dashboard, sends one alert, and starts the node by itself once the volume is deleted.
* **Watchdog permission:** the orchestrator's AWS user needs `ec2:DescribeVolumes` ([ORCHESTRATOR.md](ORCHESTRATOR.md)). Without it the guard is blind there: the node starts, the row says `could not check for a snapshot-inspection volume`, and one alert is sent.
* **Not covered:** AWS restarting an interrupted Spot node itself. Those nodes run on persistent requests that stop when AWS interrupts them ([ORCHESTRATOR.md](ORCHESTRATOR.md)). No script of ours is involved, so no guard can see it.
* **Not covered:** a failed check. If the `DescribeVolumes` call fails, for example without that permission, the guard warns and the start goes ahead, so a missing permission cannot stop the watchdog restarting a preempted node.
* **Not covered:** other providers. Only AWS volumes exist.

So the volume should still exist for as short a time as possible, and `detach` is the first thing to do when the job ends.
`snapshot_volume.py status` shows what is attached.

0. **Keep the node up.** A job that fails at once leaves the node idle, and it powers itself off after its grace period with the volume attached.
   `touch /var/lib/pisot/data/stay_up` on the node (as `pisot`) holds it ([README](../cluster/node/README.md), "Running out of work"); remove it in step 4.
1. **Allow the mount on the node.** The node must be running.
   ```
   cluster/ops/snapshot_mount_setup.sh aws-east1 --check
   cluster/ops/snapshot_mount_setup.sh aws-east1
   ```
2. **Make and attach the volume.** The snapshot and node must be in the same region, and the node must be running. `--dry-run` shows the plan and the price.
   ```
   python3 cluster/ops/snapshot_volume.py attach aws-e1-archive --node aws-east1 --dry-run
   python3 cluster/ops/snapshot_volume.py attach aws-e1-archive --node aws-east1
   ```
3. **Start the job on that node.** The files are on one machine, so `--node` names it ([AGENTS.md](../AGENTS.md), `NODE-PLACEMENT`).
   ```
   python3 cluster/ops/job.py start inspect-e1-archive --node aws-east1 \
       --code <40-digit commit id> --workdir cluster \
       --program "snapshot_inspect.py --out {out} --code {code} --alias aws-e1-archive --expect-gb 100" \
       --what ... --learn ... --series ...
   ```
   `--code` must be the full 40-digit id (`git rev-parse <commit>`).
   A short id is not fetched: the node logs `couldn't find remote ref` and gives the job up after 3 tries.
   A second try needs a new job id and a `--what` that says what is different.
4. **Clean up first.** As soon as the job ends, delete the volume, then remove the mount rule and the `stay_up` file. The report is in S3, so it can be read afterwards.
   ```
   python3 cluster/ops/snapshot_volume.py detach aws-e1-archive
   cluster/ops/snapshot_mount_setup.sh aws-east1 --remove
   ```
   Park the node again with `stop.sh` if it was parked before.
5. **Read the report.** `job.py show inspect-e1-archive` prints where it is in S3.

Run `python3 cluster/ops/snapshot_volume.py status` at any time to see which volumes exist.\
A volume left behind bills about `$0.08` per GB-month, so `status` is worth running after a session.

## Reading the report

The first line of `report.md` is the answer.

| Verdict | Meaning | Action |
|---|---|---|
| `COVERED` | All read, all matching | None needed |
| `READ BY A PERSON` | Something differs or is odd | Look first |
| `UNDECIDED` | Not everything was read | See below |

`COVERED` needs everything read and everything matching: each row's cell, counts and a hash of its survivors.

Folders the `pisot` user cannot enter are sorted by who owns them and where they are:

* **Set aside, not blocking:** a folder the job was refused entry to (a permission error and nothing else), owned by root or by a service account (a user id below 1000, such as `chrony` or `_apt`), that is one of the logs, caches and service-state folders seen on the e1 disk, or is inside one (`SYSTEM_FOLDERS` in `cluster/snapshot_inspect.py`), or a `systemd-private-*` folder in `/tmp` or `/var/tmp`. The fixed names `/root`, `/lost+found`, `/etc/ssl/private` and `/var/lib/private` are also set aside. The report lists every one and the `COVERED` line says how many were skipped.
* **Blocking:** everything else it could not read, including any system folder not on that list. That covers a folder owned by a login user (a user id of 1000 or more), anything under `/home`, `/opt`, `/srv`, `/mnt`, `/media` or `/data`, other programs' data (`docker`, `mysql`, `kubelet` and the like), the rest of `/tmp`, `/usr`, `/var/backups`, `/boot` and `/run`, a path in an unknown place, one the tool could not look at, and any error that was not a refusal of entry.
* **Names that always block:** a path with `pisot`, `q_search`, `recert`, `checkpoint`, `unwind`, `muse-resume`, a results file or a cell folder name (`split_A_t12_d0_L2` and the like) in any part of it, even in system space and even for the fixed names. A results file or checkpoint that failed to open always blocks too.
* **Why:** search output lives in the places on the blocking side, and root owns anything that was run with `sudo`, so ownership alone proves nothing. A disk with a system folder not yet on the list comes out `UNDECIDED` until it is added, which is the safe direction.
* **In the report:** each blocking folder is shown with its owner and mode, so you can see at a glance that `/home/ubuntu` is `ubuntu`'s own folder.
* **Expect `UNDECIDED`** on a disk with a home folder the job cannot enter, even when everything it did read matches.

Any of these makes it `UNDECIDED` instead, and a `UNDECIDED` snapshot must never be deleted on the strength of the report:

* **Unreadable paths:** the job runs as `pisot`, which cannot enter another user's home folder; a read error also counts, and the report shows its error text. Snapshots of the old machines kept their results in `/home/ubuntu`, so they will usually come out `UNDECIDED`.
* **Journal not replayed:** the disk is mounted with `noload`, so a snapshot taken from a running machine may lack its newest changes. The report says so.
* **Out of time, wrong size, or nothing found:** the walk timed out, the disk is not the `--expect-gb` size, or no results file and no checkpoint folder was found.

Reading those folders would need more privilege than this route gives (a root-owned reader, or an ID-mapped mount).\
That is a separate decision for Drew.

The four old `*-unwind` snapshots may not need it, because their results were also saved as `unwind-*.tar.gz` archives.\
A comparison of those archives with the ledger was made by hand on 2026-12-26 (480 and 470 rows, none missing).

It is not recorded in this repository, so repeat it before relying on it.

* **Links:** never followed, because an absolute link on a mounted snapshot points at the running node. One that ends at a folder already read inside the snapshot is accepted.
* **Odd files:** other links, and results-like files the tool lists but does not read, make the verdict `READ BY A PERSON`.
* **Root-only folders:** `/root`, `/lost+found`, `/etc/ssl/private` and `/var/lib/private` cannot be entered on any Linux disk. They are listed in the report and do not block `COVERED`, unless a part of the path matches a name that always blocks.
* **Unfinished cells:** a checkpoint for a cell the ledger lacks is half-done search state, not a result.
* **Never count undecided as covered:** `HONEST-REPORT` in `AGENTS.md` applies. A timeout or a failed mount is not an all-clear.
* **Exit status:** `0` the report is written, `1` could not mount or read, `75` stopped on request.

## Tests

Three suites cover the pieces, and none of them needs a cloud or a disk.\
Run them with `python3 -m unittest`.

* `python3 -m unittest cluster.node.test_snapshot_mount`: device choice, refusals, the installer and its sudoers text.
* `python3 -m unittest cluster.ops.test_snapshot_volume`: attach and detach against a fake AWS; no id is ever printed.
* `python3 -m unittest cluster.test_snapshot_inspect`: verdicts, the timeout case, and that no file content reaches the report.

None of them touches a real cloud or mounts a disk.\
The first real run is the first time the mount helper meets a real disk, which is why it is a separate, approved step.
