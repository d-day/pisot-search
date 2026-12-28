# Oracle Cloud (OCI)

Oracle is the third cloud for the search, next to GCP and AWS.\
The ops scripts treat it like the others: `PROVIDER=oci` in a cluster file, then `deploy.sh`, `start.sh`, `stop.sh`, `test.sh` and `teardown.sh` as usual.

Its Always Free Arm allowance suits the small, always-on jobs.\
The paid x86 shapes run production work at any size from 1 to 126 OCPU.

## What to run where

Different Oracle machine types suit different jobs.

* **Always Free A1 (Arm, 2 OCPU, 12 GB):** the orchestrator (watchdog, status feed, data copies), smoke tests and quick test runs.\
  See [ORCHESTRATOR.md](ORCHESTRATOR.md).
* **E5/E6 Flex (x86, paid):** proof work and large test runs. 16 OCPU is 32 vCPU, about the size of an AWS `c7i.8xlarge`.
* **Bare metal (E5.192, E6.256, A1.160):** only after a quota increase, and only if a large burst pays for itself.

## Shapes

On x86 one OCPU is two vCPU (one core with two threads).\
On Ampere A1 one OCPU is one core.\
Flex shapes take any OCPU count up to the maximum, with memory chosen separately.

| Shape | CPU | Max OCPU | Notes |
|---|---|---|---|
| `VM.Standard.E6.Flex` | AMD, x86 | 126 | Newest x86. |
| `VM.Standard.E5.Flex` | AMD, x86 | 126 | The default in `oci-prod.env.example`. |
| `VM.Standard.E4.Flex` | AMD, x86 | 64 | Older, a little cheaper. |
| `VM.Standard.A1.Flex` | Ampere, Arm | 76 | Always Free up to 2 OCPU and 12 GB. |
| `VM.Standard.A2.Flex` | Ampere, Arm | 78 | 1 OCPU = 2 cores. |
| `VM.Standard.A4.Flex` | Ampere, Arm | 45 | |

Default limits on a pay-as-you-go account: 16 cores and 96 GB of A1, 8 OCPU of A2, 6 of A4, and 6 OCPU each of E4, E5 and E6.\
Ask for more under Governance > Limits before planning 32, 64 or 96 cores.

## Prices

These are list prices from Oracle's price list.\
They are **not verified**, because the price pages refused automated reads, so check them before spending.

| Shape | Per OCPU-hour | Per GB-hour | 16 OCPU, 32 GB |
|---|---|---|---|
| A1 | $0.01 | $0.0015 | $0.21/h |
| E4 | $0.025 | $0.0015 | $0.45/h |
| E5, E6 | $0.03 | $0.002 | $0.54/h |

* **Preemptible:** about half price.\
  Oracle **deletes** a preemptible node when it takes it back; it is never stopped.\
  `deploy.sh` allows `OCI_PREEMPTIBLE=1` only with `PISOT_S3_QUEUE`, so the node's work goes back to the shared queue.
* **Stopped nodes:** a stopped x86 node pays only for its boot volume.
* **A node that powers itself off stays `RUNNING`:** observed 2026-12-26 on `oci-s3-ad1`, `oci-e5-ad1` and `oci-e3-ad2`.\
  After `sudo poweroff` from inside, Oracle kept the instance `RUNNING` for six hours (still billed), while AWS and Google moved theirs to stopped.\
  `node_state` (`cluster/ops/lib.sh`) now reports `stopped` when the node's own parked marker exists and its status feed has not updated since (`guest_parked_off`).\
  `start.sh` then stops the instance first and starts it; `stop.sh` stops it so billing ends.\
  With `ORCH_STOP_OFF_GUESTS=1` the orchestrator sends that `STOP` itself within about four minutes ([ORCHESTRATOR.md](ORCHESTRATOR.md)); both scripts skip the `STOP` when Oracle already says `STOPPED`.\
  Anything unreadable counts as running, so a working node is never reported stopped.\
  The node also asks for the `STOP` itself just before it powers off (`PISOT_CLOUD_STOP`, [node README](../cluster/node/README.md), "Cloud stop").\
  Oracle refuses that call unless a policy allows it, so only the nodes in the next bullet can do it; on every other node the orchestrator's `STOP` is the one that works.
* **Node self-stop policy (since 2026-12-28, `oci-e3-ad2` only):** dynamic group `pisot-nodes` (rule `instance.id = '<the node's OCID>'`), tag `pisot-ops.node-stop = allowed` on the same instance, and policy `pisot-nodes` in the tenancy:

  ```
  Allow dynamic-group pisot-nodes to read instances in compartment pisot where target.resource.tag.pisot-ops.node-stop = 'allowed'
  Allow dynamic-group pisot-nodes to use instances in compartment pisot where all {request.permission = 'INSTANCE_POWER_ACTIONS', target.resource.tag.pisot-ops.node-stop = 'allowed'}
  ```

  * **Not "only itself":** Oracle has no policy variable for the id of the instance being stopped, so that cannot be written.
  * **The limit:** only nodes in the group can ask, and only tagged instances can be stopped.\
    The orchestrator's machine is untagged, so it is out of reach.
  * **To add a node:** add its `instance.id` to the group rule and tag it.\
    Every tagged node can then stop every other tagged node.
  * **To undo:** delete the policy, then the group, then the tag.
* **Budget guard:** set `PISOT_HOURLY_USD` in the cluster file.\
  Without it the guard assumes $1.50/h for an Oracle shape name.
* **`deploy.sh`:** prints the estimate from these rates and labels it unverified.

## Always Free

Oracle gives a small machine at no cost, with conditions.

* **Allowance:** 2 OCPU and 12 GB of A1 in total (1,500 OCPU-hours and 9,000 GB-hours a month), 200 GB of block storage and 20 GB of object storage.
* **Shared:** if the orchestrator uses the whole A1 allowance, any other A1 node is billed.
* **Idle reclamation:** on a free-tier account Oracle may stop an Always Free machine that stays idle for 7 days.\
  Idle means CPU, network and memory all under 20% at the 95th percentile.\
  Upgrading the account to pay-as-you-go keeps the free allowance and ends reclamation.
* **Whether the micro is idle is not measured yet:** nothing recorded its CPU over days.\
  An earlier note here said the orchestrator kept `oci-free-micro` at or over 20% in about 60% of minutes; no data backed that, and the dashboard's CPU line looks low with short spikes.\
  The orchestrator's CPU minute log now records it, off until turned on ([ORCHESTRATOR.md](ORCHESTRATOR.md#cpu-minute-log)).\
  `cluster/orchestrator/keepalive.py` reports whether the numbers fall short ([ORCHESTRATOR.md](ORCHESTRATOR.md#keep-alive-check-for-the-free-micro)).
* **Jobs:** the micro takes none.
* **Trial:** the $300 trial credit lasts 30 days.

## Arm and the proof

`enum_q.c` uses `long double` in its Verblunsky bounds.\
On x86-64 that is 80-bit extended precision, but on Arm it is 128-bit and done in software.\
The bounds then come out slightly different, so an Arm node could prune differently from the nodes that made the proof's ledger.

Until a parity test shows identical results, Arm nodes take **test runs only**:

* **`deploy.sh`:** refuses an Arm shape for proof work unless the node stays held (`PISOT_HOLD=1`, the default) or runs tests (`PISOT_MODE=speculative`).
* **`run.sh`:** on any machine that is not x86-64, refuses to start proof work.\
  Such a node may take jobs: it runs the test jobs and leaves each proof job alone.
* **After the parity test:** `PISOT_ALLOW_ARM_PROOF=1` lifts both refusals.\
  It changes the proof path, so Drew decides.

The parity test is still to be proposed.\
It would run the same small rows (t = 9 to 11) on an A1 node and on an x86 node as test runs, then compare them cell by cell with `analysis/check_test_run.py`.

## Setup

These steps get an Oracle machine ready.

1. **CLI:** install the `oci` CLI on the machine that runs the ops scripts, then sign in with `oci setup config`.
2. **Network:** make a VCN with a public subnet and an internet gateway.\
   Only SSH (port 22) needs to be open inbound.
3. **Cluster file:** copy `cluster/ops/clusters/oci-prod.env.example` to a `.env` beside it and fill in the OCIDs and key paths.
4. **Status key:** give the node a narrowly scoped AWS key for the status bucket (`OCI_AWS_CREDENTIALS_FILE`), so it can publish its status.\
   The dashboard reads only the three burst feeds below; a node from the example files shows once its feed is added to `DEFAULT_ORA_LIST`.
5. **Deploy:** run `./deploy.sh oci-prod`.\
   It shows the plan and the price, and asks first.

The credentials checklist PR has each step in detail, with a check script.

## Burst: use the quota the account has

A one-time burst spends a fixed credit, such as the $300 trial, on as many x86 nodes as the account's quota allows. `cluster/ops/oci_burst.sh` reads the live quota, plans nodes in a preference order and keeps the total inside a dollar budget.

* **Settings:** copy `cluster/ops/oci-burst.conf.example` to `oci-burst.conf` (gitignored) and fill in the compartment, subnet, key and AWS key file. `BURST_TEMPLATE` names an existing cluster file whose `PISOT_*` work settings (queue, rows, repo ref) every burst node copies.
* **Preference order:** `BURST_PREFS` lists shapes, newest first by default (E5, E3, Standard3). Each shape takes the free quota of every availability domain, up to `BURST_MAX_NODES`.
* **Plan:** `bash cluster/ops/oci_burst.sh` prints the nodes, the list-price cost per hour and how long the budget lasts. It creates nothing and writes no files.
* **Go:** `oci_burst.sh go` asks you to type `burst`, then runs the ordinary `deploy.sh` for each node. A node Oracle has no capacity for is skipped and reported. Any other launch error stops the run.
* **Smaller sizes:** an account that is not on pay-as-you-go can get `LimitExceeded` for a size the limits list shows as free. `go` then retries the node smaller (`BURST_SHRINK_STEPS`, on by default) until Oracle accepts one, and reports the planned and accepted sizes. A rejected launch creates nothing and costs nothing.
* **Availability domains:** `BURST_ADS="2 3"` limits the plan to those domains, by number. Empty means all, starting at 1. Use it when Oracle has no capacity in one domain.
* **Held nodes:** burst nodes are created held (`PISOT_HOLD=1`) and bill from creation. `release.sh <node>` starts the work.
* **Budget guard:** each node gets its share of the budget as `PISOT_BUDGET_USD`, so the node's own guard stops it at that point.
* **Status and teardown:** `oci_burst.sh status` estimates the spend from creation times, and `oci_burst.sh teardown` deletes every burst node, saving each one's data first.

* **One node per limited family:** once a shape family has a node smaller than planned, or no size was accepted, `go` skips that family's other nodes (`BURST_FAMILY_STOP=1`, on by default). Trying them would only repeat the same rejections.
* **Cost ledger:** every generated cluster file sets `PISOT_COST_LEDGER` to `<status bucket>/cost`, so each node records its minutes and dollars ([COST_LEDGER.md](COST_LEDGER.md)).

The default disk is 50 GB per node, not the usual 100 GB, because the node's working files are small. The prices are the unverified list prices above, and the E3 and Standard3 rates are the least certain.

### What the trial account actually allowed

The quota list (`oci limits resource-availability get`) showed 13 E5, 16 E3 and 10 Standard3 OCPUs free in each of three availability domains. A trial account could not use that. Oracle answered `LimitExceeded` ("upgrade to Pay As You Go") for the larger sizes, on 2026-12-23 and 2026-12-24.

| What was tried (nothing else running) | Result |
|---|---|
| E5, 13 OCPU | rejected |
| E5, 12 OCPU | accepted |
| Standard3, 10 OCPU | rejected |
| Standard3, 8 OCPU | accepted |
| E3, 16 OCPU | rejected |
| E3, 14 OCPU | passed the limit, then "out of host capacity" in AD1 |
| E5, 1 OCPU, preemptible | "out of host capacity" |
| E5, 4 OCPU, with a stopped 8 OCPU Standard3 node | rejected |
| E5, 2 OCPU, with the same node | accepted |
| E3, 1 OCPU, with those two nodes | rejected |

* **What this fits:** one cap on the total hourly list price of everything created in the account, about $0.41 to $0.43 an hour. That is $300 spread over 30 days ($0.4167 an hour).
* **How sure:** this is an inference from the table above, not something Oracle states. The numbers use this repo's list prices, which are unverified.
* **Stopped nodes count:** a stopped node still holds its share. Deleting it frees the share.
* **What it means:** the trial can run roughly one 24 vCPU E5 node, or an equivalent mix, not nine nodes. More needs a pay-as-you-go upgrade.
* **The default 9-node plan is impossible on this account:** `oci-burst.conf.example` plans nine nodes (three shapes in three availability domains) at about $2 an hour.\
  That needs the pay-as-you-go upgrade, and the account's payment card could not be set up.\
  Do not run `oci_burst.sh go` with the example settings. Use `oracle-small-3` below.
* **What was checked:** each node booted and passed the power-on self-test. Preemptible nodes were only tried once.

### Small group and big node

The allowance can be spent two ways: several smaller nodes, or one big node.
Some days you want more nodes, and some days you want more compute in one place.
Each way is a group of nodes with its own settings file.

* **Small group:** `oci-burst.conf`, with no `BURST_GROUP`. Nodes are named `oci-<family>-ad<N>` and publish `status_oci_<family>_ad<N>.json`. The dashboard shows them as ORA-SMALL.
* **Big node:** `oci-burst.big.conf` ([example](../cluster/ops/oci-burst.big.conf.example)), with `BURST_GROUP=big`. One E5 node named `oci-big-1`, publishing `status_oci_big_1.json`. The dashboard shows it as ORA-BIG.
* **Group scope:** `plan`, `status` and `teardown` see only the group of the settings file they are given. `--conf` picks the file.
* **Switching:** the allowance fits one group at a time, because stopped nodes still hold their share.\
  Switch by deleting one group and creating the other.\
  `bash cluster/ops/oci_burst.sh teardown` removes the small group, then `bash cluster/ops/oci_burst.sh --conf cluster/ops/oci-burst.big.conf go` creates the big node.\
  `go` warns when nodes of another group still exist.
* **What switching loses:** teardown saves only the node's `/var/lib/pisot/data` folder (results, cost state, checkpoints, logs) to `~/pisot-archives`.\
  It then deletes the machine and its boot disk (`--preserve-boot-volume false`).\
  Anything else on the disk, such as compiled build files under `/var/lib/p1kit`, is gone and must be rebuilt.\
  The work itself lives in the shared queue.
* **Dashboard switch:** the ORA-SMALL and ORA-BIG switches only show or hide a box. They do not power machines.
* **Which group is in use:** `go` and `teardown` write a small hint, `status_oci_config.json`, next to the status feeds.\
  It reads `{"group": "small" | "big" | "none" | "both", "nodes": [...], "updated_ts": N}` and is made from the generated cluster files, so it says what exists now.\
  Any group other than `big` counts as small.\
  `go` writes it on every way out, including a stop part-way.\
  A failed write only warns.\
  It holds node names and a time, nothing else.
* **What the dashboard does with it:** nothing any more.\
  The Oracle box for the configured group (`oracle.active_group` in `docs/fleet.json`) starts on, the other starts off, and a box also switches itself on once one of its nodes runs ([DASHBOARD.md](DASHBOARD.md), "Provider switches").\
  The file is still written, for scripts and people who want to know which group exists.

### `oracle-small-3`

`oracle-small-3` is the small group that fits this trial account: three nodes, one each of E5, E3 and Standard3.
It exists because the 9-node default cannot be created here.
It is the small group, so the dashboard shows it as ORA-SMALL.

* **Plan:** one node per shape, in the first availability domain, on demand (not preemptible), each created held.
* **Sizes asked for:** E5 4 OCPU, E3 4 OCPU, Standard3 3 OCPU, about $0.38 an hour in all at list price (unverified).
* **How it is made:** one settings file per shape, copied from `oci-burst.conf`.\
  Each sets `BURST_PREFS` to that shape, `BURST_MAX_NODES=1`, `BURST_PREEMPTIBLE=0` and `BURST_SHRINK_STEPS` to the one size wanted.\
  Run `oci_burst.sh --conf <file> go` for each shape in turn, with a pause between, because Oracle answers `TooManyRequests` to launches in quick succession.

#### What happened on 2026-12-24

Only two of the three nodes were created.
The third, E3, was created the next day in availability domain 2 (see "What happened on 2026-12-25").

| Node | Asked for | Result |
|---|---|---|
| `oci-e5-ad1` | E5, 4 OCPU | created (8 vCPU, 8 GB, about $0.136/h) |
| `oci-s3-ad1` | Standard3, 3 OCPU | created (6 vCPU, 6 GB, about $0.129/h) |
| `oci-e3-ad1` | E3, 4 OCPU | not created: "out of host capacity" in the first availability domain |

* **E3 was only tried in the first domain:** `oci_burst.sh` used the first availability domain that has quota. `BURST_ADS` (below) now picks another.
* **Capacity is the cause, not the quota:** the quota check passed and Oracle then refused on capacity, the same as the `E3, 14 OCPU` row above.
* **A skip does not stop the run:** `go` treats "out of host capacity" as a skip, not an error, so a run of three settings files carries on to the next shape.
* **Spend while held:** the two nodes bill from creation until deleted, about $0.265 an hour at list price.
* **Not claimed on 2026-12-24:** the group was not complete that day. The next section says what changed.

#### What happened on 2026-12-25

The E3 node was created, so the group has its three nodes.

| Node | Asked for | Result |
|---|---|---|
| `oci-e3-ad1` | E3, 5 OCPU, availability domain 1 | not created: "out of host capacity" again |
| `oci-e3-ad2` | E3, 5 OCPU, availability domain 2 | created (10 vCPU, 10 GB, about $0.14/h) |

* **Why 5 OCPU:** the group's list price must stay under the trial cap, between about $0.412 and $0.43 an hour (an inference, see above). The E5 and Standard3 nodes cost about $0.265 an hour, so E3 can add about $0.147 to $0.165. At $0.028 per OCPU-hour (2 GB each), 5 OCPU is $0.14 and 6 would be $0.168.
* **How:** `BURST_ADS="2"` in the E3 settings file, then `oci_burst.sh --conf <file> go --yes`. Oracle first rejected 16 OCPU with `LimitExceeded` (the planner starts at the quota), then accepted 5.
* **Total for the group:** about $0.405 an hour at list price (unverified), billed from creation until deleted, even while stopped.
* **Name and feed:** the node is `oci-e3-ad2` and publishes `status_oci_e3_ad2.json`. The dashboard's `ORA-E3` pill reads that feed.
* **Held:** like the others, it does no work until `release.sh oci-e3-ad2`.

## Dashboard

This is how Oracle machines appear on the dashboard.

* **Two boxes:** Oracle has two boxes on the dashboard, because there are two ways to spend the same allowance.\
  **ORA-SMALL** is the group of several nodes (more nodes, less compute each).\
  **ORA-BIG** is the one big node (one node, as much compute as the allowance fits).
* **ORA-SMALL:** shows three pills: `E5`, `E3` and `S3` (the burst nodes).\
  The burst feeds are `status_oci_e5_ad1.json`, `status_oci_e3_ad2.json` and `status_oci_s3_ad1.json`.\
  The trial account has room for about one node of each family, so only availability domain 1 is listed.\
  A node in another domain, or a new node, needs its feed added to `DEFAULT_ORA_LIST` in `docs/dashboard.html`.
* **ORA-BIG:** shows one pill, `BIG`, and reads `status_oci_big_1.json`.\
  That is the feed of the node `oci_burst.sh` creates with `BURST_GROUP=big`.
* **Switch:** each box has an on/off switch in the Providers bar, remembered on that device.\
  It only shows or hides the box, as the other provider switches do, and the work still counts in the totals.\
  It does not start or stop machines: the page holds no Oracle credentials.
* **Running boxes stay shown:** a box that is running cannot stay hidden.\
  The page switches it back on and warns, as it does for every provider.
* **Pill:** a pill reads `off` until its node publishes, then shows its vCPUs and CPU, for example `E5 4c 100%`.
* **Heat-map markers:** each heat-map row shows one small marker for every node that is working now, and none for a node that is off.\
  Up to four markers sit in one row and five sit a little narrower.\
  Six to eight wrap onto two rows of four.\
  Hover a marker to see its node.
* **Marker colors:** each Oracle node has its own.\
  E5 is rose (`#fb7185`), E3 fuchsia (`#e879f9`) and Standard3 crimson (`#e11d48`).\
  The big node is pale rose (`#fecdd3`).
* **Cost:** the column's cost figure is modelled from each node's hourly rate.
* **Orchestrator bar:** shows the orchestrator itself, above the provider columns.

## Tests

The Oracle commands can be tested without an account.

`bash cluster/ops/test_ops.sh` drives every Oracle command against a stub `oci`.\
`bash cluster/ops/test_oci_burst.sh` does the same for the burst planner, with a stub quota, capacity failures and teardown.\
`cluster/node/test_run.sh` checks the Arm refusal with a stub `uname`.
