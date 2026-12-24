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
* **Budget guard:** set `PISOT_HOURLY_USD` in the cluster file.\
  Without it the guard assumes $1.50/h for an Oracle shape name.
* **`deploy.sh`:** prints the estimate from these rates and labels it unverified.

## Always Free

Oracle gives a small machine at no cost, with conditions.

* **Allowance:** 2 OCPU and 12 GB of A1 in total (1,500 OCPU-hours and 9,000 GB-hours a month), 200 GB of block storage and 20 GB of object storage.
* **Shared:** if the orchestrator uses the whole A1 allowance, any other A1 node is billed.
* **Idle reclamation:** on a free-tier account Oracle may stop an Always Free machine that stays idle for 7 days.\
  Idle means CPU, network and memory all under 20% at the 95th percentile.\
  The orchestrator is that idle, so upgrade the account to pay-as-you-go, which keeps the free allowance and ends reclamation.
* **Trial:** the $300 trial credit lasts 30 days.

## Arm and the proof

`enum_q.c` uses `long double` in its Verblunsky bounds.\
On x86-64 that is 80-bit extended precision, but on Arm it is 128-bit and done in software.\
The bounds then come out slightly different, so an Arm node could prune differently from the nodes that made the proof's ledger.

Until a parity test shows identical results, Arm nodes take **test runs only**:

* **`deploy.sh`:** refuses an Arm shape for proof work unless the node stays held (`PISOT_HOLD=1`, the default) or runs tests (`PISOT_MODE=speculative`).
* **`run.sh`:** on any machine that is not x86-64, refuses to start proof work.
* **After the parity test:** `PISOT_ALLOW_ARM_PROOF=1` lifts both refusals.\
  It changes the proof path, so Drew decides.

The parity test is still to be proposed.\
It would run the same small rows (t = 9 to 11) on an A1 node and on an x86 node as test runs, then compare them cell by cell with `analysis/check_test_run.py`.

## Setup

These steps get an Oracle machine ready.

1. **CLI:** install the `oci` CLI on the machine that runs the ops scripts, then sign in with `oci setup config`.
2. **Network:** make a VCN with a public subnet and an internet gateway.\
   Only SSH (port 22) needs to be open inbound.
3. **Cluster file:** copy `cluster/ops/clusters/oci-prod.env.example` or `oci-free-a1.env.example` to a `.env` beside it and fill in the OCIDs and key paths.
4. **Status key:** give the node a narrowly scoped AWS key for the status bucket (`OCI_AWS_CREDENTIALS_FILE`), so it shows on the dashboard.
5. **Deploy:** run `./deploy.sh oci-prod`.\
   It shows the plan and the price, and asks first.

The credentials checklist PR has each step in detail, with a check script.

## Dashboard

This is how Oracle machines appear on the dashboard.

* **Two boxes:** Oracle has two boxes on the dashboard, because there are two ways to spend the same allowance.\
  **ORA-SMALL** is the group of several nodes (more nodes, less compute each).\
  **ORA-BIG** is the one big node (one node, as much compute as the allowance fits).
* **ORA-SMALL:** shows five pills: `E5`, `E3` and `S3` (the burst nodes) and `1` and `A1` (the two example files).\
  The burst feeds are `status_oci_e5_ad1.json`, `status_oci_e3_ad1.json` and `status_oci_s3_ad1.json`.\
  The trial account has room for about one node of each family, so only availability domain 1 is listed.\
  A node in another domain, or a new node, needs its feed added to `DEFAULT_ORA_LIST` in `docs/dashboard.html`.
* **ORA-BIG:** shows one pill, `BIG`, and reads `status_oci_big_1.json`.\
  That is the feed of the node `oci_burst.sh` creates with `BURST_GROUP=big`.
* **Switch:** each box has an on/off switch in the Providers bar, remembered on that device.\
  It only shows or hides the box, as the other provider switches do, and the work still counts in the totals.\
  It does not start or stop machines: the page holds no Oracle credentials.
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
`cluster/node/test_run.sh` checks the Arm refusal with a stub `uname`.
