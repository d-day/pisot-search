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
* **A root-owned copy:** the helper is copied out of `/opt/pisot/src`, which the `pisot` user owns, so that user cannot edit what runs as root.
* **Off by default:** `bootstrap.sh` does not install it. `snapshot_mount_setup.sh <cluster> --remove` takes it away again.

Two risks remain, and you should know them.

* **A crafted file system:** mounting any disk image makes the kernel read its structure. These are our own snapshots, so the risk is small, and it is the same one any mount carries.
* **What the snapshot holds:** a copy of a node's disk holds that node's settings and keys. The job can read them, as it can already read the node's current ones. `snapshot_inspect.py` reports counts, names, sizes and cell keys, and never the content of a file; a test checks this.

## How to run it

Each step that costs money or changes a machine needs Drew's go first ([AGENTS.md](../AGENTS.md), `CLOUD-DEPLOY` and `SPENDING`).\
Waking a node is quoted by `job.py start ... --pick-only`.

1. **Allow the mount on the node.** The node must be running.
   ```
   cluster/ops/snapshot_mount_setup.sh aws-east1 --check
   cluster/ops/snapshot_mount_setup.sh aws-east1
   ```
2. **Make and attach the volume.** The snapshot and node must be in the same region. `--dry-run` shows the plan and the price.
   ```
   python3 cluster/ops/snapshot_volume.py attach aws-e1-archive --node aws-east1 --dry-run
   python3 cluster/ops/snapshot_volume.py attach aws-e1-archive --node aws-east1
   ```
3. **Start the job on that node.** The files are on one machine, so `--node` names it ([AGENTS.md](../AGENTS.md), `NODE-PLACEMENT`).
   ```
   python3 cluster/ops/job.py start inspect-e1-archive --node aws-east1 \
       --code <commit> --workdir cluster \
       --program "snapshot_inspect.py --out {out} --code {code} --alias aws-e1-archive" \
       --what ... --learn ... --series ...
   ```
4. **Read the report** (`job.py show inspect-e1-archive` prints where it is in S3).
5. **Clean up.** Delete the volume, then remove the mount rule.
   ```
   python3 cluster/ops/snapshot_volume.py detach aws-e1-archive
   cluster/ops/snapshot_mount_setup.sh aws-east1 --remove
   ```

Run `python3 cluster/ops/snapshot_volume.py status` at any time to see which volumes exist.\
A volume left behind bills about `$0.08` per GB-month, so `status` is worth running after a session.

## Reading the report

The first line of `report.md` is the answer.

| Verdict | Meaning | Action |
|---|---|---|
| `COVERED` | All rows are in the ledger | None needed |
| `READ BY A PERSON` | The ledger lacks some rows | Look first |
| `UNDECIDED` | The walk timed out | Run it again |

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
