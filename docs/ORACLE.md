# Oracle Cloud (OCI)

*Future home: `pisot-fleet`*

Oracle is the third cloud (`PROVIDER=oci` in a cluster file), managed with `deploy.sh`, `start.sh`, `stop.sh`, `test.sh`, and `teardown.sh`.
Always Free Arm handles small always-on jobs; paid x86 Flex shapes run production work from 1 to 126 OCPU.

## What to run where

Choose the Oracle shape family to match the workload.

| Family | Specs | Role |
|---|---|---|
| Always Free A1 | Arm, 2 OCPU, 12 GB | Orchestrator, smoke/quick tests |
| E5 / E6 Flex | x86, paid (16 OCPU) | Proof and large tests |
| Bare metal | E5.192, E6.256, A1.160 | Burst after quota increase |

- **Links:** orchestrator setup in [ORCHESTRATOR.md](ORCHESTRATOR.md); 16 OCPU E5/E6 matches AWS `c7i.8xlarge`.

## Shapes

On x86, 1 OCPU = 2 vCPU; on Ampere A1, 1 OCPU = 1 core; on A2, 1 OCPU = 2 cores.
Flex shapes choose OCPU and memory separately.

| Shape | CPU | Max OCPU |
|---|---|---|
| `VM.Standard.E6.Flex` | AMD, x86 | 126 |
| `VM.Standard.E5.Flex` | AMD, x86 | 126 |
| `VM.Standard.E4.Flex` | AMD, x86 | 64 |
| `VM.Standard.A1.Flex` | Ampere, Arm | 76 |
| `VM.Standard.A2.Flex` | Ampere, Arm | 78 |
| `VM.Standard.A4.Flex` | Ampere, Arm | 45 |

- **Notes:** `E6` is newest x86; `E5` is default in `oci-prod.env.example`; `E4` is older/cheaper; `A1` is Always Free up to 2 OCPU / 12 GB.
- **Pay-as-you-go defaults:** 16 cores/96 GB A1, 8 OCPU A2, 6 OCPU A4, 6 OCPU each E4/E5/E6. Request increases under Governance > Limits before planning 32–96 cores.

## Prices

These Oracle list prices are **not verified** (price pages refused automated reads). Check before spending.

| Shape | Per OCPU-hr | Per GB-hr |
|---|---|---|
| A1 | $0.01 | $0.0015 |
| E4 | $0.025 | $0.0015 |
| E5, E6 | $0.03 | $0.002 |

- **16 OCPU, 32 GB estimates:** A1 `$0.21/h`, E4 `$0.45/h`, E5/E6 `$0.54/h`.
- **Preemptible:** half price, but it cannot be stopped, only deleted. See "Preemptible nodes".
- **Stopped nodes:** pay only for the boot volume.
- **Guest poweroff stays `RUNNING`:** observed 2026-12-26 on `oci-s3-ad1`, `oci-e5-ad1`, `oci-e3-ad2` (billed 6 h). `node_state` (`cluster/ops/lib.sh`) reports `stopped` when the node's parked marker exists and feed has not updated since (`guest_parked_off`). `start.sh` stops then starts; `stop.sh` stops to end billing; `ORCH_STOP_OFF_GUESTS=1` stops within ~4 min ([ORCHESTRATOR.md](ORCHESTRATOR.md)). Unreadable counts as running. Nodes also call `SOFTSTOP` themselves (`PISOT_CLOUD_STOP`, [node README](../cluster/node/README.md), "Cloud stop").
- **Node self-stop policy (since 2026-12-28, `oci-e3-ad2` only):** dynamic group `pisot-nodes` (`instance.id = '<OCID>'`), tag `pisot-ops.node-stop = allowed`, tenancy policy:

  ```
  Allow dynamic-group pisot-nodes to read instances in compartment pisot where target.resource.tag.pisot-ops.node-stop = 'allowed'
  Allow dynamic-group pisot-nodes to use instances in compartment pisot where all {request.permission = 'INSTANCE_POWER_ACTIONS', target.resource.tag.pisot-ops.node-stop = 'allowed'}
  ```

  Oracle cannot restrict a stop to "only itself", so any node in `pisot-nodes` can stop any tagged instance (orchestrator is untagged). Undo: delete policy, group, tag.
- **Budget guard:** set `PISOT_HOURLY_USD` in the cluster file (default assumption is `$1.50/h`). `deploy.sh` labels estimates unverified.

## Preemptible nodes

A preemptible machine costs half as much, and Oracle can take it back at any time.
Oracle [does not let it be stopped, started or rebooted](https://docs.oracle.com/en-us/iaas/Content/Compute/Concepts/preemptible.htm): it can only be deleted.
The scripts handle that when a cluster file has `OCI_PREEMPTIBLE=1` (default off; needs `PISOT_S3_QUEUE`).

- **`stop.sh`:** drains the node, deletes the machine and keeps its boot disk.
- **`start.sh`:** makes a new machine from the newest kept disk, in the same availability domain. The data, code and settings are the old machine's; the address and SSH host key are new.
- **`teardown.sh`:** archives the data, then deletes the machine and its disk. It does not delete disks kept by earlier stops.
- **`oci_disks.sh <cluster>`:** lists kept disks. `--delete` removes them. A disk in use is never listed or deleted.
- **`OCI_KEEP_DISK`:** `1` (default) keeps the disk on a stop or a reclaim; `0` deletes it too. A kept disk is billed until it is deleted.
- **Safety check:** the scripts delete a machine on a stop only if Oracle itself says it is preemptible.

### What the live test showed

`oci-pre1` ran on 2026-12-31 (UTC) as a `VM.Standard.E4.Flex` with 16 OCPU, at a list price of $0.224/h. It is gone, and so is its disk.

| Step | Result |
|---|---|
| `stop.sh` mid-job | 2 min 42 s, disk kept |
| `start.sh` | working in 49 s |
| Data on disk | all there |
| Job `oci-pre-1` | 34 of 34 cells match |

- **Not tested:** a reclaim by Oracle. Nothing can trigger one, so the test used our own delete.
- **Resuming:** finished cells were not redone, and half-finished cells carried on from their saved pieces (`resumed queue=` lines in `worker_excerpt.log`).

### Capacity

Capacity for preemptible machines is separate from capacity for ordinary ones, and `AVAILABLE` in a capacity report is about ordinary ones.
Tried on 2026-12-31, about 01:00 to 01:18 UTC, in `us-ashburn-1`:

| Shape | Preemptible launches |
|---|---|
| E6, 2 to 16 OCPU | refused, all 3 domains |
| E5, 8 and 16 OCPU | refused, all 3 domains |
| E4, 16 OCPU | accepted in AD-3 |

- **Not a quota problem:** the account may use 83 E5, 83 E6 and 100 E4 OCPUs per domain. Oracle has no free host that large.
- **Largest free sizes at full price (01:52 UTC, sizes tried):** E6 16 (AD-3 only), E5 48 (all three), E4 64 (AD-1, AD-2) and 16 (AD-3). Preemptible launches can still be refused.
- **A refused launch** changes nothing and costs nothing; `deploy.sh` reports it in seconds.

### Known gaps

One thing works but is young, and one still needs work.

- **A node that shuts itself off is billed until its machine is deleted.** Oracle keeps saying `RUNNING` after the guest powers off, so two layers delete it. Both cover only machines tagged through `OCI_DELETE_TAG`.
  - **The node (`PISOT_CLOUD_STOP`):** deletes itself through the dynamic group and policy `pisot-preemptible`, whose permissions match the orchestrator's delete. Worked in one live test on 2026-12-31.
  - **The orchestrator (`ORCH_STOP_OFF_GUESTS`):** deletes it if the node did not ([ORCHESTRATOR.md](ORCHESTRATOR.md)). Also worked in one live test on 2026-12-31, about 5 minutes after the node powered off.
- **The two-minute warning is not used.** Oracle sends it only through its Events service, not to the machine. Work since the last copy to the bucket (`PISOT_CKPT_SYNC_SEC`, 600 s) is then only on the kept disk.

## Always Free

Oracle provides a free tier with specific limits and reclamation rules.

* **Allowance:** 2 OCPU and 12 GB A1 (1,500 OCPU-hours, 9,000 GB-hours/month), 200 GB block storage, 20 GB object storage. Shared across all A1 nodes. Oracle cut it from 4 OCPU and 24 GB around August 2026 (its Always Free page, checked 2026-12-25). Up to 2 free x86 micro machines as well; we use one.
* **Idle reclamation:** on a free-tier account, Oracle may stop an Always Free machine idle for 7 days (CPU, network, and memory all under 20% at the 95th percentile). Upgrading to pay-as-you-go keeps the allowance and ends reclamation.
* **Not measured yet:** enable the CPU minute log ([ORCHESTRATOR.md](ORCHESTRATOR.md#cpu-minute-log)) and check with `cluster/orchestrator/keepalive.py` ([ORCHESTRATOR.md](ORCHESTRATOR.md#keep-alive-check-for-the-free-micro)).
* **Jobs:** the micro takes none. **Trial:** $300 credit lasts 30 days.

### Which cloud to spend first

Use the credit that ends soonest first.

1. **Oracle:** its $300 trial credit lasts 30 days from signup.
2. **Google:** its cap is $300 ([BILLED_COST.md](BILLED_COST.md)).
3. **AWS:** the lowest cap, $200, but the strongest cluster: three `c7i.8xlarge` nodes, 96 vCPU in all.

The end dates of the Google and AWS credits are not recorded here.

## Arm and the proof

`enum_q.c` uses `long double` in Verblunsky bounds (80-bit on x86-64 vs 128-bit software on Arm).
Until a parity test confirms identical pruning, Arm nodes run **test runs only**.

- **`deploy.sh`:** refuses Arm for proof unless held (`PISOT_HOLD=1`), using `PISOT_JOBS`, or test (`PISOT_MODE=speculative`).
- **`run.sh`:** non-x86-64 refuses proof work and skips proof jobs.
- **After parity test:** `PISOT_ALLOW_ARM_PROOF=1` lifts both (proof-path change; requires Drew's approval).
- **Planned parity test:** run t=9..11 on A1 and x86 as test runs; compare with `analysis/check_test_run.py`.

## Setup

Follow these steps to configure an Oracle node.

1. **CLI:** install `oci` where ops scripts run; sign in with `oci setup config`.
2. **Network:** VCN with public subnet, internet gateway, inbound SSH (port 22).
3. **Cluster file:** copy `cluster/ops/clusters/oci-prod.env.example` to `.env` and fill OCIDs/keys.
4. **Status key:** narrow AWS key for the status bucket (`OCI_AWS_CREDENTIALS_FILE`). Add new feeds outside the three burst feeds to `DEFAULT_ORA_LIST`.
5. **Deploy:** `./deploy.sh oci-prod` (shows plan/price, asks first).

## Burst: use the quota the account has

`cluster/ops/oci_burst.sh` plans x86 nodes from live quota inside a budget (default 50 GB disk).
Prices are unverified list prices (E3 and Standard3 least certain).

- **Config:** copy `cluster/ops/oci-burst.conf.example` to `oci-burst.conf` (gitignored); set `BURST_TEMPLATE` to a cluster file whose `PISOT_*` settings burst nodes copy.
- **Order:** `BURST_PREFS` (default E5, E3, Standard3), across ADs up to `BURST_MAX_NODES`. `BURST_ADS="2 3"` restricts ADs.
- **Plan / Go:** `bash cluster/ops/oci_burst.sh` (dry plan). `oci_burst.sh go` asks you to type `burst`, then runs `deploy.sh`. Skips "out of host capacity"; stops on other errors.
- **Shrink & stop:** `BURST_SHRINK_STEPS` (default on) retries smaller sizes on `LimitExceeded`. `BURST_FAMILY_STOP=1` (default on) skips remaining nodes in a family after any shrink or failure.
- **Held & budget:** `PISOT_JOBS` nodes start ready for jobs (`PISOT_HOLD=0`); non-job nodes are created held (`PISOT_HOLD=1`, billing from creation) and `release.sh <node>` starts work. Each gets its share as `PISOT_BUDGET_USD` and sets `PISOT_COST_LEDGER` to `<status bucket>/cost` ([COST_LEDGER.md](COST_LEDGER.md)).
- **Status / teardown:** `oci_burst.sh status`, `oci_burst.sh teardown` (archives data first).

### What the trial account actually allowed

Quota (`oci limits resource-availability get`) showed 13 E5, 16 E3, 10 Standard3 OCPUs free per AD, but launches hit `LimitExceeded` on 2026-12-23/24.

| Tried | Result |
|---|---|
| E5 13 / 12 OCPU | rejected / accepted |
| Std3 10 / 8 OCPU | rejected / accepted |
| E3 16 / 14 OCPU | rejected / no capacity (AD1) |
| E5 1 OCPU preemptible | no capacity |
| E5 4 / 2 (Std3 8) | rejected / accepted |
| E3 1 (with both) | rejected |

- **Inferred cap (2026-12-24 and 2026-12-25 only):** ~$0.41–$0.43/h total list price (~$300 / 30 days = $0.4167/h), including stopped nodes. It no longer held on 2026-12-31: Oracle accepted a preemptible 32 OCPU E3 machine beside the three small nodes (44 OCPU in all). A second 32 OCPU launch was refused with `LimitExceeded`, so there is still some limit; its size is not known.
- **Do not run 9-node default:** `oci-burst.conf.example` needs ~$2/h (requires pay-as-you-go upgrade). Use `oracle-small-3` below.

### Small group and big node

**Any mix of Oracle nodes is allowed** (Drew, 2026-12-31). The old "small or big, never both" rule is gone; only Oracle's own limits decide what fits, and stopped nodes count toward them. These are two burst-script settings. The dashboard calls every one of these nodes one group, `oracle` (ORA).

- **Small group (`oci-burst.conf`, no `BURST_GROUP`):** `oci-<family>-ad<N>`, `status_oci_<family>_ad<N>.json`, dashboard `ORA-<FAMILY>`.
- **Big node (`oci-burst.big.conf`, `BURST_GROUP=big`):** `oci-big-1`, `status_oci_big_1.json`, dashboard `ORA-E5-12` ([example](../cluster/ops/oci-burst.big.conf.example)).
- **Replacing the small group with the big node (optional):** `bash cluster/ops/oci_burst.sh teardown`, then `bash cluster/ops/oci_burst.sh --conf cluster/ops/oci-burst.big.conf go`. Teardown archives only `/var/lib/pisot/data` to `~/pisot-archives`, then deletes machine and boot disk (`--preserve-boot-volume false`). Other disk files (e.g. `/var/lib/p1kit`) must be rebuilt.
- **Hint file:** `go` and `teardown` write `status_oci_config.json` (`group`, `nodes`, `updated_ts`) from generated cluster files. Dashboard starts ORA on from the Oracle machines in `status_fleet.json` instead ([DASHBOARD.md](DASHBOARD.md), "Provider switches").

### `oracle-small-3`

Three on-demand, held nodes (E5, E3, Standard3), sized for the trial cap seen on 2026-12-24 and 2026-12-25.
Create one settings file per shape (`BURST_PREFS`, `BURST_MAX_NODES=1`, `BURST_PREEMPTIBLE=0`, single `BURST_SHRINK_STEPS`), and run `oci_burst.sh --conf <file> go` with pauses to avoid `TooManyRequests`.

- **2026-12-24:** `oci-e5-ad1` (E5 4 OCPU, 8 vCPU, 8 GB, ~$0.136/h) and `oci-s3-ad1` (Std3 3 OCPU, 6 vCPU, 6 GB, ~$0.129/h) created. `oci-e3-ad1` (E3 4 OCPU) hit "out of host capacity" in AD1.
- **2026-12-25:** `oci-e3-ad1` hit capacity again; `oci-e3-ad2` (E3 5 OCPU, 10 vCPU, 10 GB, ~$0.14/h) created with `BURST_ADS="2"` and `--yes` (Oracle rejected 16, accepted 5).
- **Group total:** ~$0.405/h at unverified list price, billed while running. Stopped through the API they bill no compute, and their disks fit the 200 GB of free storage (Oracle billing records, 2026-12-31). Release with `release.sh <node>`.

## Dashboard

One Oracle box, ORA, appears in the dashboard Providers bar for every Oracle node (a show/hide switch only; it switches back on while a node runs).

- **Nodes:** pills `E5`, `E3`, `S3` reading `status_oci_e5_ad1.json`, `status_oci_e3_ad2.json`, `status_oci_s3_ad1.json`. Add new nodes to `DEFAULT_ORA_LIST` in `docs/dashboard.html`.
- **`ORA-E5-12`:** the 12-OCPU E5 node, reading `status_oci_big_1.json`.
- **Colors:** E5 rose (`#fb7185`), E3 fuchsia (`#e879f9`), Standard3 crimson (`#e11d48`), `ORA-E5-12` pale rose (`#fecdd3`).
- **Markers & cost:** up to 4 per row (5 narrower, 6–8 wrap to two rows of four). Cost is modelled from hourly rate. Orchestrator bar sits above provider columns.

## Flex nodes

`cluster/ops/node.sh` treats every provider the same way: `describe`, `acquire`, `release`.

- **Fixed (default):** the node is made once. `acquire` is `start.sh` and `release` is `stop.sh`, unchanged.
- **Flex (`NODE_SHAPE=flex`, off by default):** `acquire` may also make a new machine, one choice at a time (the shape finder, below). Needs `OCI_PREEMPTIBLE=1` and `FLEX_MAX_HOURLY_USD`; other providers refuse the setting for now. With no `NODE_SHAPE=flex` in a cluster file nothing here applies.
- **Kept disk:** a flex `acquire` never boots an old disk and never deletes one. It makes the machine on a fresh disk and says that the old disks were left alone. A fixed preemptible node still boots its kept disk (`start.sh`), as before.
- **Safety:** if Oracle does not answer, or the old machine is still being deleted, a flex `acquire` creates nothing. A failed launch that is not a clear refusal stops the search: it asks Oracle whether a machine exists and says the answer; it never starts a second launch for one node.
- **`describe`:** one JSON line per node with state, size, price and what `acquire` and `release` would do. For a flex node that exists, `shape`, `vcpus`, `memory_gb` and `hourly_usd` are read from the live machine (null when Oracle does not answer), and `flex_vcpus`, `flex_memory_gb` and `max_hourly_usd` show the file's settings. For AWS and Google, `none` can also mean the question failed.

### The shape finder

Cluster file settings (all optional except the price limit):

| Setting | Meaning |
|---|---|
| `FLEX_SHAPES` | shapes in the order to try, e.g. `"VM.Standard.E4.Flex VM.Standard.E5.Flex"` (Arm shapes are left out) |
| `FLEX_VCPUS` | sizes in vCPU in the order to try, e.g. `"64 32"` (1 OCPU = 2 vCPU) |
| `FLEX_MEMORY_GB` | memory; at least 1 GB per OCPU and at most 64 GB per OCPU (E3 to E6; not checked against Oracle's live docs) |
| `FLEX_MAX_HOURLY_USD` | **required**; anything dearer is never tried |
| `FLEX_ADS` | domain numbers to try; empty means all, in Oracle's order |

`node.sh acquire <cluster> --yes --no-wait [--memory-gb N] [--vcpus "64 32"] [--max-hourly USD]` narrows the file: `--vcpus` keeps only sizes the file lists, `--memory-gb` can raise the memory, `--max-hourly` can only lower the limit. A fixed node ignores all three and says so.

Order: size, then shape, then domain. A choice over the price limit, over the memory a shape allows, or with free quota known to be too low is skipped. An unreadable quota is "unknown", never zero.

| Exit | Meaning |
|---|---|
| 0 | machine running, already running, or created |
| 3 | every choice was refused for capacity or quota; nothing created |
| 4 | the account limit refused even the smallest size in every domain tried; nothing created |
| 1 | anything else, including "could not tell" (a machine may exist: use `describe`) |

Only a clear refusal goes on to the next choice (`launch-result: capacity|limit|account_limit` from `deploy.sh`). The account limit is two Oracle messages, matched by text before any code: `You have reached your daily resource creation limit` and `Your resource creation has been temporarily reduced`. After one at size S, every choice of S or larger is skipped; at the smallest size each domain not yet tried gets one try with the first shape, then the search stops. Live launches showed a smaller size can be accepted after larger ones were refused (E4, 32 OCPU / 128 GB preemptible, domain 3, 2026-12-31), and quota reads did not predict the refusals. The best guess, unproven, is a cap on the account's total OCPU.

### What the node sees

`deploy.sh` sets `PISOT_MACHINE_TYPE`, `PISOT_HOURLY_USD` (and `PISOT_WORKERS` if the file set it) to the machine that was made; the cluster file is not rewritten. A fresh disk has no `cost_state.json`, so `PISOT_RESTORE_SPEND=1` makes `run.sh` copy `cum_usd` and `cum_elapsed_sec` from the node's own last status feed first (`cluster/node/restore_cost_state.py`). Nodes that already have the file are unchanged.

- **No feed at all:** spend 0.
- **403 on a missing feed:** the node may not list the bucket. It tries `aws s3api put-object --if-none-match '*'` with a zero feed, which S3 accepts only when no object is there. Accepted means spend 0.
- **Feed that cannot be read:** not 0. The node retries for 600 s, then powers off and leaves the feed alone.

### Public status file

`status_flex_<cluster>.json` sits next to the node's own status object (`cluster/ops/flex_status.py`): `v`, `cluster`, `state` (`searching`, `created`, `no_capacity`, `account_limit`, `released`, `error`), `updated_ts`, `shape`, `vcpus`, `memory_gb`, `market`, `hourly_usd` (null with no machine) and up to 20 `attempts` (`ts`, `shape`, `vcpus`, `memory_gb`, `ad`, `hourly_usd`, `outcome`: `created`, `no_capacity`, `limit`, `account_limit`, `error`). It holds no cloud IDs and no domain names, only the domain number. A failed write only warns.

### Rules that stay fixed

- After an unclear launch failure the finder stops (exit 1), even when Oracle then says "no machine": that answer can lag behind a launch in progress. It never goes on to the next choice.
- A flex node needs `PISOT_STATUS_S3_URI` (its old spend is read back from that feed); without it `acquire` creates nothing.
- `start.sh` never starts a flex node that has no machine; it names `node.sh acquire`. `node_state_checked` (`cluster/ops/lib.sh`) is the state read to trust: `none` means no machine, a failed read or a machine the first read missed is `unknown`.
- A node that cannot read its old spend retries for `PISOT_RESTORE_WAIT_SEC` (600 s), then sends one alert and powers off through the normal path (the machine is ended at Oracle). It starts no worker and does not overwrite its old status feed. An operator's `PISOT_HOLD=1` and the `stay_up` file keep their meaning.
- `--dry-run` only lists the choices ("would try 1: ..."); it launches nothing and writes no status file.

### Unverified until the live trial

- The Oracle error texts the finder reads (`out of host capacity`, `LimitExceeded`, the two account-limit messages).
- The quota limit names (`standard-e4-core-count` and so on) and whether preemptible machines draw on the same quota. A wrong quota reading could skip a choice Oracle would accept, so each skip prints a `skipped ... quota` line, and `FLEX_QUOTA_CHECK=0` turns the quota skip off (quota reads have not predicted Oracle's answers so far).
- The limit of 64 GB per OCPU on the E-series, and the `--connection-timeout` and `--read-timeout` options.
- The lock against two acquires covers one host only; other hosts are covered by the "no machine" check before every launch.

```
./node.sh describe all
./node.sh acquire oci-flex-1     # asks before it creates
./node.sh release oci-flex-1     # deletes the machine, keeps its disk
```

## Tests

Run these without an Oracle account.

- `bash cluster/ops/test_ops.sh` (stub `oci`).
- `bash cluster/ops/test_node.sh` (`node.sh`, with stub clouds; the shape finder, exit codes, status file).
- `python3 -m unittest cluster.node.test_restore_cost_state cluster.ops.test_flex_status`.
- `bash cluster/ops/test_oci_burst.sh` (stub quota, capacity failures, teardown).
- `cluster/node/test_run.sh` (Arm refusal with stub `uname`).
