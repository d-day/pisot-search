<!-- Generated from docs/fleet.json by `python3 checks/check_fleet.py --write`. Do not edit by hand. -->

# Fleet

This page lists every machine the search can use, which ones can exist together, and what storage bills while idle.\
Last verified against the clouds on `2026-12-25` (state reflects that check, not a live feed).

## Terms

These cloud terms appear in the node and disk tables below.

| Term | Meaning |
| :--- | :--- |
| `OCPU` | One Oracle physical CPU core (2 hardware threads / vCPUs on x86, 1 on Arm). |
| `vCPU` | One virtual CPU thread allocated to a machine. |
| `Spot` / `Preemptible` | Discounted spare cloud capacity that the provider can reclaim on short notice. |
| `held` | Running machine paused from proof work so it can take test runs or act as a monitor. |
| Frozen disk | Snapshot or unattached volume that keeps billing while no machine runs. |

## Which cloud first

This priority order spends expiring credits before lower-cap clouds.

1. **Oracle.** Its $300 trial credit lasts only 30 days from signup (docs/ORACLE.md), so it runs out soonest. Spend it first.
2. **Google.** Second: its cap is higher than AWS ($300 against $200, docs/BILLED_COST.md).
3. **AWS.** Third: the lowest cap ($200), but the strongest cluster (three c7i.8xlarge nodes, 96 vCPU in all).

**Other credits:** The end dates of the Google and AWS credits are not recorded here.\
Check each cloud's billing page and add them.

## The Oracle rule

You can have **either** the Oracle small group **or** the Oracle big node, **but not both**.\
Switch groups by deleting the active group before creating the other.

| Rule | Detail |
| :--- | :--- |
| Small group | `oci-e5-ad1`, `oci-e3-ad2`, `oci-s3-ad1` (3 nodes) |
| Big node | `oci-big-1` (1 node) |
| Why exclusive | The trial credit fits one group at a time, because a stopped node still holds its share. Switch by deleting one group, then creating the other (docs/ORACLE.md, Small group and big node). |
| Free nodes | Outside this rule, though each still has to fit inside the trial credit cap. |
| Enforcement | `make check` fails if any node of the inactive group exists. |

## The plan

These counts define the intended fleet size per group.\
`make check` fails if `docs/fleet.json`, cluster example files, or `docs/dashboard.html` disagree.

| Group | Nodes | Key in `docs/fleet.json` |
| :--- | :--- | :--- |
| Google cluster | 1 | `gcp` |
| AWS cluster | 3 | `aws` |
| Oracle, small group | 3 | `oracle-small` |
| Oracle, big group | 1 | `oracle-big` |
| Oracle, Always Free Arm | 1 | `oracle-free` |
| Oracle, Always Free x86 micro | 1 | `oracle-free-micro` |
| Local | 1 | `local` |

Active Oracle group: `small`.

## Google

Google Cloud Spot node running a fixed shard until S3 queue access is added.

| Node | Shape | Place | Size | Dashboard | Cost | State |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `gcs-cent1` | `c4-highcpu-32` | `us-central1-a` | 32 vCPU | `GCP` | $0.45/h | `stopped` |

| Node | Notes |
| :--- | :--- |
| `gcs-cent1` | Google reports this as TERMINATED, which is its word for stopped. The machine and its disk still exist. Has no S3 access yet, so it takes a fixed slice (PISOT_SHARD) instead of the shared queue. |

## AWS

Three regional AWS Spot nodes forming the primary high-core search cluster.

| Node | Shape | Place | Size | Dashboard | Cost | State |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `aws-east1` | `c7i.8xlarge` | `us-east-1` | 32 vCPU | `AWS-E1` | $0.63/h | `running` |
| `aws-east2` | `c7i.8xlarge` | `us-east-2` | 32 vCPU | `AWS-E2` | $0.39/h | `stopped` |
| `aws-west2` | `c7i.8xlarge` | `us-west-2` | 32 vCPU | `AWS-W2` | $0.52/h | `stopped` |

| Node | Notes |
| :--- | :--- |
| `aws-east1` | Running when read at 07:26 UTC on 2026-12-25 (launched 07:10 UTC); it was stopped earlier that day. Not started by the orchestrator or by this session. A Spot instance. |
| `aws-east2` | A Spot instance that exists and is stopped. |
| `aws-west2` | A Spot instance that exists and is stopped. |

## Oracle small group

Three smaller Oracle Flex nodes that fit together under the trial cap.\
Either this group or the big node may exist, never both (see "The Oracle rule").

| Node | Shape | Place | Size | Dashboard | Cost | State |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `oci-e5-ad1` | `VM.Standard.E5.Flex` | `us-ashburn-1, availability domain 1` | 4 OCPU, 8 vCPU, 8 GB | `ORA-E5` | $0.136/h | `stopped` |
| `oci-e3-ad2` | `VM.Standard.E3.Flex` | `us-ashburn-1, availability domain 2` | 5 OCPU, 10 vCPU, 10 GB | `ORA-E3` | $0.14/h | `stopped` |
| `oci-s3-ad1` | `VM.Standard3.Flex` | `us-ashburn-1, availability domain 1` | 3 OCPU, 6 vCPU, 6 GB | `ORA-S3` | $0.129/h | `stopped` |

| Node | Notes |
| :--- | :--- |
| `oci-e5-ad1` | A stopped node still holds its share of the trial credit. Made by cluster/ops/oci_burst.sh (oracle-small-3). Created held. |
| `oci-e3-ad2` | Stopped and parked on 2026-12-25 (the orchestrator leaves it off until start.sh). A stopped node still holds its share of the trial credit and bills until deleted. The third node of the small group, made by cluster/ops/oci_burst.sh with BURST_ADS="2". Availability domain 1 had no E3 capacity on 2026-12-24 or 2026-12-25. 5 OCPU is the most that fits under the trial cap. |
| `oci-s3-ad1` | A stopped node still holds its share of the trial credit. Made by cluster/ops/oci_burst.sh (oracle-small-3). Created held. |

## Oracle big group

Single large Oracle Flex node packing the trial allowance into one machine.\
Either this node or the small group may exist, never both (see "The Oracle rule").

| Node | Shape | Place | Size | Dashboard | Cost | State |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `oci-big-1` | `VM.Standard.E5.Flex` | `us-ashburn-1` | 12 OCPU, 24 vCPU, 24 GB | `ORA-BIG` | $0.408/h | `terminated` |

| Node | Notes |
| :--- | :--- |
| `oci-big-1` | Deleted. 12 OCPU is the most the trial account accepted for E5. Made by cluster/ops/oci_burst.sh with BURST_GROUP=big. Cannot exist while the small group does. |

## Oracle Always Free Arm

Always Free Arm allowance: 2 OCPU and 12 GB of `A1` in total.\
Oracle's Always Free documentation (checked 2026-12-25): 2 OCPU and 12 GB of A1 in total, cut from 4 OCPU and 24 GB around August 2026.\
Up to 2 free x86 micro machines.

| Node | Shape | Place | Size | Dashboard | Cost | State |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `oci-free-a1` | `VM.Standard.A1.Flex` | `us-ashburn-1` | 2 OCPU, 2 vCPU, 12 GB | none | $0.04/h | `planned` |

| Node | Notes |
| :--- | :--- |
| `oci-free-a1` | Not created. On 2026-12-25 Oracle rejected 2 OCPU/12 GB and 1 OCPU/6 GB with LimitExceeded in availability domain 1 (domains 2 and 3 not tried). The A1 quota shows 41 cores free and 0 used. The likely cause is the trial credit cap (about $0.412 to $0.43 an hour in all, an inference): a free machine seems to count at list price, about $0.019/h for 1 OCPU/6 GB, and the three stopped nodes leave less room than that. The free micro node was accepted because its list price is $0. Arm: test runs only until the parity test passes (docs/ORACLE.md). The orchestrator is meant to live on this allowance too (docs/ORCHESTRATOR.md), so the role of this node is not decided. Not on the dashboard yet. Its feed, status_oci_free_a1.json, is not in DEFAULT_ORA_LIST in docs/dashboard.html. |

## Oracle Always Free x86 micro

Oracle allows up to 2 free x86 micro machines (~1/8 core, 1 GB each).\
Too small for search work; used for the always-on orchestrator or as a spare.

| Node | Shape | Place | Size | Dashboard | Cost | State |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `oci-free-micro` | `VM.Standard.E2.1.Micro` | `us-ashburn-1, availability domain 2` | 1 OCPU, 2 vCPU, 1 GB | none | $0 | `held` |

| Node | Notes |
| :--- | :--- |
| `oci-free-micro` | Created 2026-12-25 and running, held: no search runs on it. Booted, reachable over SSH, agent active at repo 4e333c7. Its power-on self-test (fast, t=8..9) passed in 1082 s, about 18 minutes, and its status feed object exists. Oracle lists it as 1 OCPU and 1 GB, but it is about 1/8 of a core, too small to run the search. Made with cluster/ops/deploy.sh from a local cluster file (not in the repo). A second free micro machine is allowed. Orchestrator test, 2026-12-25: cluster/orchestrator/setup.sh installed the gcloud and oci CLIs (aws was already there, version 1), and watchdog.py --once --dry-run ran in 0.24 s using 21 MB. Memory peaked at 724 of 952 MB with the node agent running and no swap. No cloud credentials were given, so it never read real node states. The orchestrator service is installed but disabled. First-boot updates held the package lock for over 40 minutes, so installs on this machine are slow. Orchestrator live since 2026-12-25 07:27 UTC: the pisot-orchestrator service runs in watch-only mode every 120 s (a round takes about 65 s on this machine) and publishes status_orchestrator.json. It reads AWS (IAM user pisot-orchestrator) and Oracle (instance principal, dynamic group pisot-orchestrator) correctly. The start permissions exist but every node is listed as `:watch`, so it starts nothing. Google is not watched: the project blocks service-account key creation, so gcs-cent1 cannot be read from here. Not on the dashboard: status_oci_free_micro.json is published but is not listed in DEFAULT_ORA_LIST in docs/dashboard.html. |

## Local

The operator laptop running under WSL as a zero-cost local node for quick test runs.

| Node | Shape | Place | Size | Dashboard | Cost | State |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `local-pc` | `local` | the laptop, under WSL | 2 workers | `LOCAL` | $0 | `stopped` |

| Node | Notes |
| :--- | :--- |
| `local-pc` | Off most of the time. The dashboard shows it only while a run is going. |

## Disk sizes

A disk is where a machine keeps its files, sized in gigabytes (GB).\
`Now` is the existing or planned size, `Smallest` is the image minimum, and `Largest` is the current account ceiling.

| Node | Now (GB) | Smallest (GB) | Largest (GB) | Billed while off |
| :--- | :--- | :--- | :--- | :--- |
| `gcs-cent1` | 100 | 10 | 4,096 | yes |
| `aws-east1` | 100 | 8 | 16,384 | no |
| `aws-east2` | 100 | 8 | 16,384 | yes |
| `aws-west2` | 100 | 8 | 16,384 | yes |
| `oci-e5-ad1` | 50 | 50 | 30,720 | yes |
| `oci-e3-ad2` | 50 | 50 | 30,720 | yes |
| `oci-s3-ad1` | 50 | 50 | 30,720 | yes |
| `oci-big-1` | 50 | 50 | 30,720 | no |
| `oci-free-a1` | 50 | 50 | 200 | no |
| `oci-free-micro` | 50 | 50 | 30,720 | yes |
| `local-pc` | n/a | n/a | 60 | n/a |

Limits were read on `2026-12-25`.\
Size a disk above the minimum only when a planned job requires the room (`docs/JOBS.md`, "Disk size").

| Cloud / node | Limit basis |
| :--- | :--- |
| AWS | Minimum: the Ubuntu 24.04 image used by the three nodes has an 8 GB root volume (read from the image). Maximum: AWS's documented limit of 16 TiB for one gp3 volume, not read from the API. The regional gp3 quota read in all three regions is 50 TiB, so the one-volume limit is the tighter one. |
| Google | Minimum: the Ubuntu 24.04 image is 10 GB (read). Maximum: the regional DISKS_TOTAL_GB quota in us-central1, 4096 GB (read). The node's Hyperdisk is not counted in that quota (usage reads 0), so the real Hyperdisk limit was not found; 4096 is a cautious cap. |
| Oracle | Minimum: Oracle's documented 50 GB boot-volume minimum, not read from the API. Maximum: the block-storage limit in availability domain 1, 30,620 GB free plus 100 GB used. Every disk in that domain shares it. |
| Laptop | No minimum is set. Maximum: free space on the laptop's C: drive, 60 GB. The WSL disk is a file that grows into it, so the laptop's own 1 TB virtual disk is not the limit. |
| `oci-free-a1` | Always Free block storage is 200 GB in total (limit total-free-storage-gb, read on 2026-12-25); more is billed. |

## Frozen disks

A frozen disk is storage (usually a snapshot) that keeps billing while no machine uses it.\
Snapshots bill on stored data rather than full volume size, so the size below is an upper bound.\
Last listed from the clouds: `2026-12-25`.

| Cloud | Frozen disks | Frozen size (GB) | Stopped nodes | Stopped node disks (GB) |
| :--- | :--- | :--- | :--- | :--- |
| AWS | 7 | 350 | 2 | 200 |
| Google | 1 | 30 | 1 | 100 |
| Oracle | 0 | 0 | 4 | 200 |

| Alias | Kind | Cloud | Place | Size (GB) | Made | From node |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `aws-e1-unwind` | `snapshot` | AWS | `us-east-1` | 30 | `2026-12-20` | `aws-east1` |
| `aws-e1-archive` | `snapshot` | AWS | `us-east-1` | 100 | `2026-12-21` | `aws-east1` |
| `aws-e2-copy-of-e1-unwind` | `snapshot` | AWS | `us-east-2` | 30 | `2026-12-20` | `aws-east1` |
| `aws-e2-copy-of-w2-unwind` | `snapshot` | AWS | `us-east-2` | 30 | `2026-12-20` | `aws-west2` |
| `aws-e2-old-final` | `snapshot` | AWS | `us-east-2` | 30 | `2026-12-21` | `aws-east2` |
| `aws-w2-unwind` | `snapshot` | AWS | `us-west-2` | 30 | `2026-12-20` | `aws-west2` |
| `aws-w2-archive` | `snapshot` | AWS | `us-west-2` | 100 | `2026-12-21` | `aws-west2` |
| `gcp-t12-final` | `snapshot` | Google | `us-central1` | 30 | `2026-12-20` | `gcs-cent1` |

| Alias | Purpose | Stored | Keep until |
| :--- | :--- | :--- | :--- |
| `aws-e1-unwind` | Copy of the E1 disk taken when the old E1 machine was unwound. | — | The redeployed E1 is verified (docs/CONTROL_SUMMARY.md). |
| `aws-e1-archive` | Copy of the E1 disk kept for a read-only check of its checkpoints. | — | undecided |
| `aws-e2-copy-of-e1-unwind` | The E1 unwind snapshot copied to us-east-2, so it can be read next to the E2 machine. | — | The redeployed E1 is verified (docs/CONTROL_SUMMARY.md). |
| `aws-e2-copy-of-w2-unwind` | The W2 unwind snapshot copied to us-east-2, so it can be read next to the E2 machine. | — | The redeployed W2 is verified (docs/CONTROL_SUMMARY.md). |
| `aws-e2-old-final` | Final copy of the old E2 disk, taken just before that machine was retired. | — | undecided |
| `aws-w2-unwind` | Copy of the W2 disk taken when the old W2 machine was unwound. | — | The redeployed W2 is verified (docs/CONTROL_SUMMARY.md). |
| `aws-w2-archive` | Copy of the W2 disk taken before its Spot request was cancelled. | — | undecided |
| `gcp-t12-final` | Backup of the retired pisot-t12 machine's disk, taken before it was replaced by gcs-cent1. | 1.79 GB | undecided |

Each alias maps to one cloud ID in `docs/disk_ids.local.json` on the laptop (gitignored).\
This repository is public, so no cloud id is written anywhere in it.\
Each node disk ID also lives there under `disk:<node>`.

## Templates

Example cluster files that are starting templates rather than fleet nodes.

| Template | Description |
| :--- | :--- |
| `oci-prod` | Example cluster file for one Oracle x86 node. It is a starting point, not a node in the fleet. |

## How this is kept right

Update `docs/fleet.json` in the same pull request that deploys, resizes, or deletes any node or disk.\
Then run `python3 checks/check_fleet.py --write` and commit the regenerated `docs/FLEET.md`.

| Check | Enforced rule |
| :--- | :--- |
| Counts | `plan` must match the number of listed nodes in every group. |
| Cluster files | Every `cluster/ops/clusters/*.env.example` must be a node or template with matching shape, place, disk, workers, and cost. |
| Dashboard | Every dashboard tag and status feed in `docs/dashboard.html` must match `docs/fleet.json` in both directions. |
| Exclusive groups | Oracle small and big groups cannot both have existing nodes. |
| Free allowances | Always Free `A1` and micro totals must stay within Oracle limits. |
| Disk sizes | Every node disk must sit between provider min and max; any per-node override needs a reason. |
| Frozen disks | Each entry needs alias, kind, size, date, source node, and keep-until; no raw cloud IDs allowed. |
| Private IDs | On the laptop (`docs/disk_ids.local.json`), every frozen disk needs an ID and extra IDs warn; skipped in CI. |
| Freshness | Never calls live clouds; `verified_on` older than 30 days warns. |
