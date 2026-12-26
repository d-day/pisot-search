<!-- Generated from docs/fleet.json by `python3 checks/check_fleet.py --write`. Do not edit by hand. -->

# Fleet

This page lists every machine the search can use, and which ones can exist together.
It is the one place that says how many nodes each cloud has.

Last looked at the clouds: `2026-12-25`.
The state column says whether a machine exists, not whether it is running.
Running or stopped changes by the hour, so it is not recorded here.
The dashboard's orchestrator bar shows it, and `python3 checks/check_fleet.py --refresh` prints how the clouds differ from this page.

## Which cloud first

We prefer to use the clouds in this order.

1. **Oracle.** Its $300 trial credit lasts only 30 days from signup (docs/ORACLE.md), so it runs out soonest. Spend it first.
2. **Google.** Second: its cap is higher than AWS ($300 against $200, docs/BILLED_COST.md).
3. **AWS.** Third: the lowest cap ($200), but the strongest cluster (three c7i.8xlarge nodes, 96 vCPU in all).
* **Other credits:** The end dates of the Google and AWS credits are not recorded here. Check each cloud's billing page and add them.

## The Oracle rule

You can have **either** the Oracle small group **or** the Oracle big node, **but not both**.

* **Small group:** `oci-e5-ad1`, `oci-e3-ad2`, `oci-s3-ad1` (3 nodes).
* **Big node:** `oci-big-1` (1 node).
* **Why:** The trial credit fits one group at a time, because a stopped node still holds its share. Switch by deleting one group, then creating the other (docs/ORACLE.md, Small group and big node).
* **Free nodes:** outside this rule, but each still has to fit inside the trial credit cap.
* **Enforced:** `make check` fails if a node of the inactive group exists.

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
| Oracle, Always Free x86 micro | 1 | `oracle-free-micro` |
| Local | 1 | `local` |

Active Oracle group: `small`.

## Google


| Node | Shape | Place | Size | Dashboard | Cost | State |
|---|---|---|---|---|---|---|
| `gcs-cent1` | `c4-highcpu-32` | us-central1-a | 32 vCPU | `GCP` | $0.45/h | exists |

* **`gcs-cent1`:** The machine and its disk exist whether or not it is running. Google calls a stopped machine TERMINATED. Reaches S3: its cluster file sets PISOT_JOBS, the work queue and the status feed, and the job list shows it reporting and taking certsearch-stage2b-3 (read 2026-12-25). Whether its credentials work from the node was not tested. The file holds PISOT_HOLD=1. The example file gcp-central.env.example still says it has no S3 access.


## AWS


| Node | Shape | Place | Size | Dashboard | Cost | State |
|---|---|---|---|---|---|---|
| `aws-east1` | `c7i.8xlarge` | us-east-1 | 32 vCPU | `AWS-E1` | $0.63/h | exists |
| `aws-east2` | `c7i.8xlarge` | us-east-2 | 32 vCPU | `AWS-E2` | $0.39/h | exists |
| `aws-west2` | `c7i.8xlarge` | us-west-2 | 32 vCPU | `AWS-W2` | $0.52/h | exists |

* **`aws-east1`:** A Spot instance. The machine and its disk exist whether or not it is running.

* **`aws-east2`:** A Spot instance. The machine and its disk exist whether or not it is running.

* **`aws-west2`:** A Spot instance. The machine and its disk exist whether or not it is running.


## Oracle small group

Either this group or the big node, never both (see "The Oracle rule" above).

| Node | Shape | Place | Size | Dashboard | Cost | State |
|---|---|---|---|---|---|---|
| `oci-e5-ad1` | `VM.Standard.E5.Flex` | us-ashburn-1, availability domain 1 | 4 OCPU, 8 vCPU, 8 GB | `ORA-E5` | $0.136/h | exists |
| `oci-e3-ad2` | `VM.Standard.E3.Flex` | us-ashburn-1, availability domain 2 | 5 OCPU, 10 vCPU, 10 GB | `ORA-E3` | $0.14/h | exists |
| `oci-s3-ad1` | `VM.Standard3.Flex` | us-ashburn-1, availability domain 1 | 3 OCPU, 6 vCPU, 6 GB | `ORA-S3` | $0.129/h | exists |

* **`oci-e5-ad1`:** A stopped node still holds its share of the trial credit. Made by cluster/ops/oci_burst.sh (oracle-small-3). Created held.

* **`oci-e3-ad2`:** A stopped node still holds its share of the trial credit and bills until deleted. The third node of the small group, made by cluster/ops/oci_burst.sh with BURST_ADS="2". Availability domain 1 had no E3 capacity on 2026-12-24 or 2026-12-25. 5 OCPU is the most that fits under the trial cap.

* **`oci-s3-ad1`:** A stopped node still holds its share of the trial credit. Made by cluster/ops/oci_burst.sh (oracle-small-3). Created held.


## Oracle big group

Either this node or the small group, never both (see "The Oracle rule" above). One node, as much compute as the allowance fits.

| Node | Shape | Place | Size | Dashboard | Cost | State |
|---|---|---|---|---|---|---|
| `oci-big-1` | `VM.Standard.E5.Flex` | us-ashburn-1 | 12 OCPU, 24 vCPU, 24 GB | `ORA-BIG` | $0.408/h | terminated |

* **`oci-big-1`:** Deleted. 12 OCPU is the most the trial account accepted for E5. Made by cluster/ops/oci_burst.sh with BURST_GROUP=big. Cannot exist while the small group does.


## Oracle Always Free Arm

Always Free allowance: 2 OCPU and 12 GB of A1 in total.
Oracle's Always Free documentation (checked 2026-12-25): 2 OCPU and 12 GB of A1 in total, cut from 4 OCPU and 24 GB around August 2026. Up to 2 free x86 micro machines.

| Node | Shape | Place | Size | Dashboard | Cost | State |
|---|---|---|---|---|---|---|
| `oci-free-a1` | `VM.Standard.A1.Flex` | us-ashburn-1 | 2 OCPU, 2 vCPU, 12 GB | none | $0.04/h | planned |

* **`oci-free-a1`:** Not created. On 2026-12-25 Oracle rejected 2 OCPU/12 GB and 1 OCPU/6 GB with LimitExceeded in availability domain 1 (domains 2 and 3 not tried). The A1 quota shows 41 cores free and 0 used. The likely cause is the trial credit cap (about $0.412 to $0.43 an hour in all, an inference): a free machine seems to count at list price, about $0.019/h for 1 OCPU/6 GB, and the three stopped nodes leave less room than that. The free micro node was accepted because its list price is $0. Arm: test runs only until the parity test passes (docs/ORACLE.md). The orchestrator is meant to live on this allowance too (docs/ORCHESTRATOR.md), so the role of this node is not decided. Not on the dashboard yet. Its feed, status_oci_free_a1.json, is not in DEFAULT_ORA_LIST in docs/dashboard.html.


## Oracle Always Free x86 micro

Oracle lets a tenancy keep up to 2 free x86 micro machines (about 1/8 of a core and 1 GB each). Too small to run the search; useful as a monitor or spare.

| Node | Shape | Place | Size | Dashboard | Cost | State |
|---|---|---|---|---|---|---|
| `oci-free-micro` | `VM.Standard.E2.1.Micro` | us-ashburn-1, availability domain 2 | 1 OCPU, 2 vCPU, 1 GB | `ORCH` | $0 | exists |

* **`oci-free-micro`:** Created 2026-12-25. Held: no search runs on it. Its power-on self-test (fast, t=8..9) passed in 1082 s, about 18 minutes, and its status feed object exists. Oracle lists it as 1 OCPU and 1 GB, but it is about 1/8 of a core, too small to run the search. Made with cluster/ops/deploy.sh from a local cluster file (not in the repo). A second free micro machine is allowed. Orchestrator test, 2026-12-25: cluster/orchestrator/setup.sh installed the gcloud and oci CLIs (aws was already there, version 1), and watchdog.py --once --dry-run ran in 0.24 s using 21 MB. Memory peaked at 724 of 952 MB with the node agent running and no swap. No cloud credentials were given, so it never read real node states. The orchestrator service is installed but disabled. First-boot updates held the package lock for over 40 minutes, so installs on this machine are slow. Orchestrator live since 2026-12-25 07:27 UTC: the pisot-orchestrator service runs in watch-only mode every 120 s (a round takes about 65 s on this machine) and publishes status_orchestrator.json. It reads AWS (IAM user pisot-orchestrator) and Oracle (instance principal, dynamic group pisot-orchestrator) correctly. The start permissions exist but every node is listed as `:watch`, so it starts nothing. Google is watched without a key file: the project blocks service-account key creation, so the orchestrator signs in through workload identity federation (pool pisot-orchestrator, which trusts only its AWS user). The live feed listed gcs-cent1 as provider gcp, mode watch (read 2026-12-26). CPU measured through Oracle on 2026-12-25 (steady state, 40 minutes): median 28%, 95th percentile 99%, 60% of minutes at or over 20%, so the orchestrator alone keeps it above Oracle's idle line. cluster/orchestrator/keepalive.py (off by default) only measures this; it queues nothing, because this machine takes no jobs.


## Local


| Node | Shape | Place | Size | Dashboard | Cost | State |
|---|---|---|---|---|---|---|
| `local-pc` | `local` | the laptop, under WSL | 2 workers | `LOCAL` | $0 | exists |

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
| `oci-e3-ad2` | 50 | 50 | 30,720 | yes |
| `oci-s3-ad1` | 50 | 50 | 30,720 | yes |
| `oci-big-1` | 50 | 50 | 30,720 | no |
| `oci-free-a1` | 50 | 50 | 200 | no |
| `oci-free-micro` | 50 | 50 | 30,720 | yes |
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

| Cloud | Frozen disks | Their size (GB) | Nodes that exist | Their disks (GB) |
|---|---|---|---|---|
| AWS | 7 | 350 | 3 | 300 |
| Google | 1 | 30 | 1 | 100 |
| Oracle | 0 | 0 | 4 | 200 |

| Alias | Kind | Cloud | Place | Size (GB) | Made | From node |
|---|---|---|---|---|---|---|
| `aws-e1-unwind` | snapshot | AWS | us-east-1 | 30 | 2026-12-20 | `aws-east1` |
| `aws-e1-archive` | snapshot | AWS | us-east-1 | 100 | 2026-12-21 | `aws-east1` |
| `aws-e2-copy-of-e1-unwind` | snapshot | AWS | us-east-2 | 30 | 2026-12-20 | `aws-east1` |
| `aws-e2-copy-of-w2-unwind` | snapshot | AWS | us-east-2 | 30 | 2026-12-20 | `aws-west2` |
| `aws-e2-old-final` | snapshot | AWS | us-east-2 | 30 | 2026-12-21 | `aws-east2` |
| `aws-w2-unwind` | snapshot | AWS | us-west-2 | 30 | 2026-12-20 | `aws-west2` |
| `aws-w2-archive` | snapshot | AWS | us-west-2 | 100 | 2026-12-21 | `aws-west2` |
| `gcp-t12-final` | snapshot | Google | us | 30 | 2026-12-20 | `gcs-cent1` |

* **`aws-e1-unwind`:** Copy of the E1 disk taken when the old E1 machine was unwound. It holds 8.83 GB of data (read 2026-12-25), at most $0.44 a month. Keep until: The redeployed E1 is verified (docs/CONTROL_SUMMARY.md).
* **`aws-e1-archive`:** Copy of the E1 disk kept for a read-only check of its checkpoints. It holds 10.99 GB of data (read 2026-12-25), at most $0.55 a month. Keep until: undecided.
* **`aws-e2-copy-of-e1-unwind`:** The E1 unwind snapshot copied to us-east-2, so it can be read next to the E2 machine. It holds 8.83 GB of data (read 2026-12-25), at most $0.44 a month. Keep until: The redeployed E1 is verified (docs/CONTROL_SUMMARY.md).
* **`aws-e2-copy-of-w2-unwind`:** The W2 unwind snapshot copied to us-east-2, so it can be read next to the E2 machine. It holds 8.75 GB of data (read 2026-12-25), at most $0.44 a month. Keep until: The redeployed W2 is verified (docs/CONTROL_SUMMARY.md).
* **`aws-e2-old-final`:** Final copy of the old E2 disk, taken just before that machine was retired. It holds 8.8 GB of data (read 2026-12-25), at most $0.44 a month. Keep until: undecided.
* **`aws-w2-unwind`:** Copy of the W2 disk taken when the old W2 machine was unwound. It holds 8.75 GB of data (read 2026-12-25), at most $0.44 a month. Keep until: The redeployed W2 is verified (docs/CONTROL_SUMMARY.md).
* **`aws-w2-archive`:** Copy of the W2 disk taken before its Spot request was cancelled. It holds 10.97 GB of data (read 2026-12-25), at most $0.55 a month. Keep until: undecided.
* **`gcp-t12-final`:** Backup of the retired pisot-t12 machine's disk, taken before it was replaced by gcs-cent1. It holds 1.67 GB of data (read 2026-12-25), about $0.14 a month. Keep until: undecided.

What a stored GB costs a month, used for the figures above and on the dashboard.
Gigabytes here are the clouds' own: 1 GB is 2^30 bytes.

* **AWS:** $0.05 per GB-month (read 2026-12-25). Standard-tier EBS snapshot storage, $0.05 per GB-month in us-east-1, us-east-2 and us-west-2, read from the AWS Pricing API. AWS bills only the blocks a snapshot adds to its chain, so a cost worked out from the size each snapshot reports is at most the bill.
* **Google:** $0.083 per GB-month (read 2026-12-25). Multi-regional standard snapshot storage: Google's disk and image pricing page lists $0.000113699 per GB-hour, times 730 hours. The snapshot's storage location is `us` (multi-regional), so this rate applies and not the $0.05 regional one.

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
* **Not checked:** the live clouds. This file is only as new as `verified_on`; it warns after 30 days. `--refresh` reads the clouds and prints the differences, and changes nothing.
