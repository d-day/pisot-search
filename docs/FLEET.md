<!-- Generated from docs/fleet.json by `python3 checks/check_fleet.py --write`. Do not edit by hand. -->

# Fleet

This page lists every machine the search can use, and which ones can exist together.
It is the one place that says how many nodes each cloud has.

Last looked at the clouds: `2026-12-25`.
The state column is what a person saw on that day, not a live feed.

## The plan

These counts are what the fleet is meant to be.
`make check` fails if the nodes below, the cluster files or the dashboard disagree with them.

| Group | Nodes | Name in `fleet.json` |
|---|---|---|
| Google cluster | 1 | `gcp` |
| AWS cluster | 3 | `aws` |
| Oracle, small group | 3 | `oracle-small` |
| Oracle, big group | 1 | `oracle-big` |
| Oracle, Always Free Arm | 1 | `oracle-free` |
| Local | 1 | `local` |

Active Oracle group: `small`.

## Google


| Node | Shape | Place | Size | Dashboard | Cost | State |
|---|---|---|---|---|---|---|
| `gcs-cent1` | `c4-highcpu-32` | us-central1-a | 32 vCPU | `GCP` | $0.45/h | stopped |

* **`gcs-cent1`:** Google reports this as TERMINATED, which is its word for stopped. The machine and its disk still exist. Has no S3 access yet, so it takes a fixed slice (PISOT_SHARD) instead of the shared queue.


## AWS


| Node | Shape | Place | Size | Dashboard | Cost | State |
|---|---|---|---|---|---|---|
| `aws-east1` | `c7i.8xlarge` | us-east-1 | 32 vCPU | `AWS-E1` | $0.63/h | stopped |
| `aws-east2` | `c7i.8xlarge` | us-east-2 | 32 vCPU | `AWS-E2` | $0.39/h | stopped |
| `aws-west2` | `c7i.8xlarge` | us-west-2 | 32 vCPU | `AWS-W2` | $0.52/h | stopped |

* **`aws-east1`:** A Spot instance that exists and is stopped.

* **`aws-east2`:** A Spot instance that exists and is stopped.

* **`aws-west2`:** A Spot instance that exists and is stopped.


## Oracle small group

The small group and the big group are mutually exclusive.
The trial credit fits one group at a time, because a stopped node still holds its share. Switch by deleting one group, then creating the other (docs/ORACLE.md, Small group and big node).

| Node | Shape | Place | Size | Dashboard | Cost | State |
|---|---|---|---|---|---|---|
| `oci-e5-ad1` | `VM.Standard.E5.Flex` | us-ashburn-1, availability domain 1 | 4 OCPU, 8 vCPU, 8 GB | `ORA-E5` | $0.136/h | stopped |
| `oci-e3-ad2` | `VM.Standard.E3.Flex` | us-ashburn-1, availability domain 2 | 5 OCPU, 10 vCPU, 10 GB | `ORA-E3` | $0.14/h | held |
| `oci-s3-ad1` | `VM.Standard3.Flex` | us-ashburn-1, availability domain 1 | 3 OCPU, 6 vCPU, 6 GB | `ORA-S3` | $0.129/h | stopped |

* **`oci-e5-ad1`:** A stopped node still holds its share of the trial credit. Made by cluster/ops/oci_burst.sh (oracle-small-3). Created held.

* **`oci-e3-ad2`:** Created 2026-12-25 and running, but held: it does no search until release.sh. It bills from creation until deleted. The third node of the small group, made by cluster/ops/oci_burst.sh with BURST_ADS="2". Availability domain 1 had no E3 capacity on 2026-12-24 or 2026-12-25. 5 OCPU is the most that fits under the trial cap.

* **`oci-s3-ad1`:** A stopped node still holds its share of the trial credit. Made by cluster/ops/oci_burst.sh (oracle-small-3). Created held.


## Oracle big group

One node, as much compute as the allowance fits. It cannot exist while the small group does.

| Node | Shape | Place | Size | Dashboard | Cost | State |
|---|---|---|---|---|---|---|
| `oci-big-1` | `VM.Standard.E5.Flex` | us-ashburn-1 | 12 OCPU, 24 vCPU, 24 GB | `ORA-BIG` | $0.408/h | terminated |

* **`oci-big-1`:** Deleted. 12 OCPU is the most the trial account accepted for E5. Made by cluster/ops/oci_burst.sh with BURST_GROUP=big. Cannot exist while the small group does.


## Oracle Always Free Arm

Always Free allowance: 2 OCPU and 12 GB of A1 in total.
docs/ORACLE.md. Oracle may now publish 4 OCPU and 24 GB; that was not verified, so the smaller figure is the limit here.

| Node | Shape | Place | Size | Dashboard | Cost | State |
|---|---|---|---|---|---|---|
| `oci-free-a1` | `VM.Standard.A1.Flex` | us-ashburn-1 | 2 OCPU, 2 vCPU, 12 GB | none | $0.04/h | planned |

* **`oci-free-a1`:** Not created. The A1 quota shows 41 cores free and 0 used in each availability domain on 2026-12-24. Arm: test runs only until the parity test passes (docs/ORACLE.md). The orchestrator is meant to live on this allowance too (docs/ORCHESTRATOR.md), so the role of this node is not decided. Not on the dashboard yet. Its feed, status_oci_free_a1.json, is not in DEFAULT_ORA_LIST in docs/dashboard.html.


## Local


| Node | Shape | Place | Size | Dashboard | Cost | State |
|---|---|---|---|---|---|---|
| `local-pc` | `local` | the laptop, under WSL | 2 workers | `LOCAL` | $0 | stopped |

* **`local-pc`:** Off most of the time. The dashboard shows it only while a run is going.


## Disk sizes

A disk is where a machine keeps its files.
Now is the size that exists, or is planned for a node that is not made yet.
Sizes are in gigabytes (GB).

Smallest is the least the provider will make for the image we use.
Largest is the most one disk of ours could be, given what the account allows today.

| Node | Now | Smallest | Largest | Billed while the node is off |
|---|---|---|---|---|
| `gcs-cent1` | 100 | 10 | 4,096 | yes |
| `aws-east1` | 100 | 8 | 16,384 | yes |
| `aws-east2` | 100 | 8 | 16,384 | yes |
| `aws-west2` | 100 | 8 | 16,384 | yes |
| `oci-e5-ad1` | 50 | 50 | 30,720 | yes |
| `oci-e3-ad1` | 50 | 50 | 30,720 | no |
| `oci-s3-ad1` | 50 | 50 | 30,720 | yes |
| `oci-big-1` | 50 | 50 | 30,720 | no |
| `oci-free-a1` | 50 | 50 | 200 | no |
| `local-pc` | n/a | n/a | 60 | n/a |

Limits were read on `2026-12-25`.
A job that needs more room than a node has is the reason to make a disk bigger than the smallest one (docs/JOBS.md, "Disk size").

* **AWS:** Minimum: the Ubuntu 24.04 image used by the three nodes has an 8 GB root volume (read from the image). Maximum: AWS's documented limit of 16 TiB for one gp3 volume, not read from the API. The regional gp3 quota read in all three regions is 50 TiB, so the one-volume limit is the tighter one.
* **Google:** Minimum: the Ubuntu 24.04 image is 10 GB (read). Maximum: the regional DISKS_TOTAL_GB quota in us-central1, 4096 GB (read). The node's Hyperdisk is not counted in that quota (usage reads 0), so the real Hyperdisk limit was not found; 4096 is a cautious cap.
* **Oracle:** Minimum: Oracle's documented 50 GB boot-volume minimum, not read from the API. Maximum: the block-storage limit in availability domain 1, 30,620 GB free plus 100 GB used. Every disk in that domain shares it.
* **Laptop:** No minimum is set. Maximum: free space on the laptop's C: drive, 60 GB. The WSL disk is a file that grows into it, so the laptop's own 1 TB virtual disk is not the limit.
* **`oci-free-a1`:** Always Free block storage is 200 GB in total (limit total-free-storage-gb, read on 2026-12-25); more is billed.

## Frozen disks

A frozen disk is storage that keeps billing while no machine is using it.
Most are snapshots, which are saved copies of a disk.
They are listed so none is forgotten and none is deleted before its work is done.

A snapshot is billed on the data it holds, so its size here is an upper bound.

Last listed from the clouds: `2026-12-25`.

| Cloud | Frozen disks | Their size (GB) | Stopped nodes | Their disks (GB) |
|---|---|---|---|---|
| AWS | 7 | 350 | 3 | 300 |
| Google | 1 | 30 | 1 | 100 |
| Oracle | 0 | 0 | 2 | 100 |

| Alias | Kind | Cloud | Place | Size (GB) | Made | From node |
|---|---|---|---|---|---|---|
| `aws-e1-unwind` | snapshot | AWS | us-east-1 | 30 | 2026-12-20 | `aws-east1` |
| `aws-e1-archive` | snapshot | AWS | us-east-1 | 100 | 2026-12-21 | `aws-east1` |
| `aws-e2-copy-of-e1-unwind` | snapshot | AWS | us-east-2 | 30 | 2026-12-20 | `aws-east1` |
| `aws-e2-copy-of-w2-unwind` | snapshot | AWS | us-east-2 | 30 | 2026-12-20 | `aws-west2` |
| `aws-e2-old-final` | snapshot | AWS | us-east-2 | 30 | 2026-12-21 | `aws-east2` |
| `aws-w2-unwind` | snapshot | AWS | us-west-2 | 30 | 2026-12-20 | `aws-west2` |
| `aws-w2-archive` | snapshot | AWS | us-west-2 | 100 | 2026-12-21 | `aws-west2` |
| `gcp-t12-final` | snapshot | Google | us-central1 | 30 | 2026-12-20 | `gcs-cent1` |

* **`aws-e1-unwind`:** Copy of the E1 disk taken when the old E1 machine was unwound. Keep until: The redeployed E1 is verified (docs/CONTROL_SUMMARY.md).
* **`aws-e1-archive`:** Copy of the E1 disk kept for a read-only check of its checkpoints. Keep until: undecided.
* **`aws-e2-copy-of-e1-unwind`:** The E1 unwind snapshot copied to us-east-2, so it can be read next to the E2 machine. Keep until: The redeployed E1 is verified (docs/CONTROL_SUMMARY.md).
* **`aws-e2-copy-of-w2-unwind`:** The W2 unwind snapshot copied to us-east-2, so it can be read next to the E2 machine. Keep until: The redeployed W2 is verified (docs/CONTROL_SUMMARY.md).
* **`aws-e2-old-final`:** Final copy of the old E2 disk, taken just before that machine was retired. Keep until: undecided.
* **`aws-w2-unwind`:** Copy of the W2 disk taken when the old W2 machine was unwound. Keep until: The redeployed W2 is verified (docs/CONTROL_SUMMARY.md).
* **`aws-w2-archive`:** Copy of the W2 disk taken before its Spot request was cancelled. Keep until: undecided.
* **`gcp-t12-final`:** Backup of the retired pisot-t12 machine's disk, taken before it was replaced by gcs-cent1. It holds 1.79 GB of data. Keep until: undecided.

Each alias stands for one cloud id.
The ids are in `docs/disk_ids.local.json` on the laptop, and git ignores that file.
This repository is public, so no cloud id is written anywhere in it.

The disk of each node has an id there too, under `disk:` and the node name.

## Templates

Example cluster files that are not nodes.

* `oci-prod`: Example cluster file for one Oracle x86 node. It is a starting point, not a node in the fleet.

## How this is kept right

Change `docs/fleet.json` in the same pull request that deploys, resizes or deletes a node.
Then run `python3 checks/check_fleet.py --write` and commit `docs/FLEET.md`.

* **Counts:** `plan` must equal the nodes listed.
* **Cluster files:** each `cluster/ops/clusters/*.env.example` is a node or a template, and its shape, place, disk, workers and cost match.
* **Dashboard:** each tag and status feed in `docs/dashboard.html` is a node here, and the other way round.
* **Exclusive groups:** the small and big Oracle groups cannot both exist.
* **Free Arm:** the A1 nodes together stay inside the free allowance.
* **Disk sizes:** each node's disk is between its smallest and largest, and a largest that differs from the provider's has a reason.
* **Frozen disks:** each has an alias, size, date, source node and a keep-until; the file holds no cloud id (the secret scan rules apply to it).
* **Private ids:** on the laptop, which has `docs/disk_ids.local.json`, every frozen disk must have an id there, and an id with no entry here is a warning. Elsewhere this is skipped.
* **Not checked:** the live clouds. This file is only as new as `verified_on`; it warns after 30 days.
