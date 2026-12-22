# Disk size for a node

**A node gets a 50 GB disk.** That is enough to finish the t=14 row even if it grows three times faster than the trend and one machine does the whole row. `deploy.sh` refuses to create a bigger one.

Estimated on 2026-12-22. Nobody has run t=14 yet, so most of this is projection.

## What grows with t

Measured from the committed ledger, all cells of a row added up:

| t | Candidates | Survivors | Result rows | Search nodes |
|---|---|---|---|---|
| 11 | 8,299 | 4,837 | 1.3 MB | 31 billion |
| 12 | 86,309 | 55,550 | 16 MB | 55 billion |
| 13 | 664,816 | 454,425 | 142 MB | 801 billion |

From t=12 to t=13, candidates grew 7.7×, survivors 8.2× and nodes 14.6×.

Projection for t=14:

* **Expected:** data 10× t=13 (6.6 million candidates, 4.5 million survivors), nodes 15×. On a 32-vCPU `c7i.8xlarge` at 4.3 million nodes/s that is about 750 machine-hours.
* **Stress case:** three times the expected figures.

## Space needed

In GB, for one machine doing all of t=14:

| What | Expected | Stress | Basis |
|---|---|---|---|
| Ubuntu, packages, updates | 8 | 8 | allowance, **not measured** |
| System journal | 1 | 4 | journald's own cap |
| Code checkout | 0.5 | 1 | the repo is about 90 MB today |
| Candidate files, up to 3 copies | 1.6 | 4.8 | 81 bytes a line |
| Survivors and result rows, 2 copies | 3.2 | 9.5 | 350 bytes a survivor |
| Event log and worker log | 4 | 12 | 5.2 MB an hour, measured on a t=12 run |
| Packing the data at teardown | 2 | 5 | it compresses about 6× |
| **Total** | **20** | **44** | |

## The rule

1. **Size:** the stress total, plus the 10% free space at which the node sends its "disk nearly full" notice, rounded up. 44 / 0.9 gives **50 GB**.
2. **Where it is set:** `DISK_GB` in `cluster/ops/deploy.sh`. It is the default for AWS, GCP and Oracle, and the example cluster files say the same. 50 GB is also Oracle's smallest boot volume.
3. **Enforced:** `deploy.sh` stops before creating anything if a cluster file asks for more. A file that needs more for a stated reason sets `ALLOW_BIG_DISK=1`.
4. **Existing machines:** disks cannot be shrunk. The rule applies when a machine is next created. A cluster file that still says 100 must be changed first.

## Check it against a real run

Early in t=14, on a node:

```
df -h /
du -sh /var/lib/pisot/data
```

Redo the table if either of these happens:

* the first finished t=14 cells show survivors growing more than 30× over the same t=13 cells;
* the data folder passes 20 GB.

Also redo it before starting t=15.

## Not covered

* The size of a freshly installed node has not been measured.
* Newer root caps may make t=14 smaller than this. They are not modelled.
* A local node (`PROVIDER=local`) uses your own computer's disk.
