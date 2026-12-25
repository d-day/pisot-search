<!-- Generated from docs/fleet.json by `python3 checks/check_fleet.py --write`. Do not edit by hand. -->

# Fleet

This page lists every machine the search can use, and which ones can exist together.
It is the one place that says how many nodes each cloud has.

Last looked at the clouds: `2026-12-25`.
The state column is what a person saw on that day, not a live feed.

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

Either this group or the big node, never both (see "The Oracle rule" above).

| Node | Shape | Place | Size | Dashboard | Cost | State |
|---|---|---|---|---|---|---|
| `oci-e5-ad1` | `VM.Standard.E5.Flex` | us-ashburn-1, availability domain 1 | 4 OCPU, 8 vCPU, 8 GB | `ORA-E5` | $0.136/h | stopped |
| `oci-e3-ad2` | `VM.Standard.E3.Flex` | us-ashburn-1, availability domain 2 | 5 OCPU, 10 vCPU, 10 GB | `ORA-E3` | $0.14/h | stopped |
| `oci-s3-ad1` | `VM.Standard3.Flex` | us-ashburn-1, availability domain 1 | 3 OCPU, 6 vCPU, 6 GB | `ORA-S3` | $0.129/h | stopped |

* **`oci-e5-ad1`:** A stopped node still holds its share of the trial credit. Made by cluster/ops/oci_burst.sh (oracle-small-3). Created held.

* **`oci-e3-ad2`:** Stopped and parked on 2026-12-25 (the orchestrator leaves it off until start.sh). A stopped node still holds its share of the trial credit and bills until deleted. The third node of the small group, made by cluster/ops/oci_burst.sh with BURST_ADS="2". Availability domain 1 had no E3 capacity on 2026-12-24 or 2026-12-25. 5 OCPU is the most that fits under the trial cap.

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
| `oci-free-micro` | `VM.Standard.E2.1.Micro` | us-ashburn-1, availability domain 2 | 1 OCPU, 2 vCPU, 1 GB | none | $0 | held (unproven) |

* **`oci-free-micro`:** Created 2026-12-25 and running, held: no search runs on it. Booted, reachable over SSH, 952 MB of RAM, agent service active at repo 4e333c7. Unproven: its power-on self-test had started but not finished, and no status feed had appeared, about 3 minutes after the agent started. Oracle lists it as 1 OCPU and 1 GB, but it is about 1/8 of a core, too small to run the search. Made with cluster/ops/deploy.sh from a local cluster file (not in the repo). A second free micro machine is allowed. Not on the dashboard. No feed is published yet and none is listed in DEFAULT_ORA_LIST in docs/dashboard.html.


## Local


| Node | Shape | Place | Size | Dashboard | Cost | State |
|---|---|---|---|---|---|---|
| `local-pc` | `local` | the laptop, under WSL | 2 workers | `LOCAL` | $0 | stopped |

* **`local-pc`:** Off most of the time. The dashboard shows it only while a run is going.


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
* **Not checked:** the live clouds. This file is only as new as `verified_on`; it warns after 30 days.
