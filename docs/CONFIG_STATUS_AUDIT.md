# Configuration and status audit

This audit says where each fact about the nodes and jobs lives, who can read it, and how long a status question takes.\
It was asked for after a job queued for `oci-s3-ad1` was never claimed, because every tool said the node was running when it was off.\
Dated 2026-12-26. Nothing here has been built or deployed; the proposals at the end need Drew's approval.

## Goal

These are the three aims, as given:

- **Store on the orchestrator** as much information as possible, except secrets.
- **Answer status questions very fast.**
- **Run as few commands as possible** to get node information and to get jobs run.

## Summary

An agent that asks "which nodes are available?" today runs a command that takes about 19 seconds and works only on a machine that holds the real cluster files.\
The same answer is already half-published: the orchestrator's feed is public and reads in 0.7 seconds, but it carries six fields per node and no jobs.\
The cheapest big gain is to publish a richer, secret-free fleet document from the orchestrator and make it the first thing every tool reads.\
Writes (start a node, queue a job) stay where the cloud credentials are.

## What a status question costs today

Measured from the WSL laptop on 2026-12-26.

| Question | Time | Needs |
|---|---|---|
| `job.py fleet` | 19.3 s | cluster files, cloud CLIs |
| `job.py list` | 8.9 s | `aws` credentials |
| `aws s3 cp` of the orchestrator feed | 2.7 s | `aws` credentials |
| HTTPS read of the orchestrator feed | 0.7 s | nothing |

- **Why `fleet` is slow:** it starts one `bash` per node, and each calls a cloud CLI (`aws`, `oci`, `gcloud`) to ask the cloud for the state. They run eight at a time, so the slowest CLI sets the time.
- **Why `list` is slow:** it reads the job list and every node report from S3 one object at a time.
- **Why the feed is fast:** one small object (2,995 bytes), public, no tool start-up.

Commands an agent runs to get a test going, as the docs describe them (inferred, not timed end to end):

1. `job.py fleet` for node state.
2. `job.py list` for what is queued.
3. `job.py start ...` to queue the job, with `--wake N` to start nodes.
4. `job.py wait` or `results` for the outcome.

## Where each fact lives today

Each row is one kind of fact. "Public" means readable over plain HTTPS with no credentials (checked).

| Fact | Where | Public |
|---|---|---|
| Node settings | `cluster/ops/clusters/*.env` in WSL `~/pisot-ops-main` | no |
| Node shape, price, disks | `docs/fleet.json` in the repo | yes |
| Machine state, spend, hold reason | `status_orchestrator.json` | yes |
| A node's own meters | `status_<node>.json` (33 KB each) | yes |
| Costs | `status_cost.json` | yes |
| Jobs and node reports | job list under `queue/jobs/` | no (403) |
| Parked markers | `parked/<node>.json` | no (403) |

- **Cluster files:** 9 files, 10.7 KB in all. They are the only place that holds a node's `WAKE` flag, budget, idle grace, job list address and queue.
- **Node feeds:** already hold `vcpus`, `hourly_usd`, `budget_cap_usd`, `disk`, `cum_usd` and `run_mode`, but only as of the node's last run.
- **Orchestrator feed row:** has only `name`, `mode`, `provider`, `state`, `spend_usd`, `hold`.
- **Orchestrator host:** `oci-free-micro`, a 1 GB machine. It checks the nodes every 120 s and uploads every 30 s. It watches 7 nodes, not the PC's local node.

## What is secret and what is not

The 53 distinct keys in the cluster files fall into three groups.\
The repository and the status bucket are public, so the first two groups must never reach either.

**Secrets, never stored in a feed or a document:**

- `PISOT_PULSE_TOKEN`
- `PISOT_NTFY_TOPIC` (a private topic name)
- `OCI_AWS_CREDENTIALS_FILE`, `GCP_AWS_CREDENTIALS_FILE`, `PISOT_AWS_LIB` (paths to credentials)
- `OCI_SSH_KEY`, `AWS_SSH_KEY` (paths to keys)

**Account and instance identifiers, kept only in a private store:**

- `OCI_COMPARTMENT_ID`, `OCI_SUBNET_ID`, `OCI_AD`
- `AWS_SECURITY_GROUP`, `AWS_INSTANCE_PROFILE`, `AWS_KEY_NAME`
- `GCP_PROJECT`, `GCP_INSTANCE`

**Safe to publish:**

- `PROVIDER`, `WAKE`, `PISOT_HOLD`, `PISOT_NODE_NAME`
- `PISOT_T_MIN`, `PISOT_T_MAX`, `PISOT_WINDOW`, `PISOT_REF`
- `PISOT_BUDGET_USD`, `PISOT_HOURLY_USD`, `PISOT_IDLE_GRACE_MIN`
- `PISOT_MACHINE_TYPE`, `OCI_SHAPE`, `OCI_OCPUS`, `OCI_MEMORY_GB`, `AWS_INSTANCE_TYPE`, `GCP_MACHINE_TYPE`
- `AWS_VOLUME_GB`, `OCI_BOOT_GB`, `GCP_DISK_GB`, the spot and preemptible flags
- `PISOT_JOBS` and `PISOT_S3_QUEUE` as on or off (the addresses carry the bucket name)

## Findings

Each finding says what is wrong and how sure the evidence is.

1. **The truth about a node can be wrong.**\
   Oracle kept three powered-off nodes `RUNNING` for six hours.\
   Fixed and merged in pull request #442; it was verified read-only against the real nodes, but the stop-then-start path has not run on a real instance.
2. **The real cluster files exist in one place.**\
   They live only in `~/pisot-ops-main` in WSL.\
   Fixed for reads by #440 (look there, then fall back to the orchestrator feed). A lost laptop loses the only copy of the node settings; the orchestrator host probably holds a subset, which was not checked.
3. **The fast source is too thin.**\
   The orchestrator feed answers state, but not cores, price, budget, `WAKE`, disk or jobs.\
   That is why `fleet` needs the slow path.
4. **Jobs and reports are private.**\
   Any job question needs `aws` credentials and about 9 seconds.
5. **Three sources can drift.**\
   `docs/fleet.json`, the cluster files and the feeds each hold prices and sizes.\
   Only `docs/fleet.json` is checked (`make check`).
6. **The orchestrator host is small.**\
   1 GB of memory limits what it can compute each round.\
   Publishing one more small document is cheap; adding heavy work is not.

## Proposals

None of these is built.\
Each is its own pull request, and 1 and 2 change a running machine, so each needs Drew's approval before deploying.

1. **Publish `status_fleet.json` from the orchestrator.**\
   One public document, rewritten every 30 s with the feed, holding for each node:
   - `name`, `provider`, `state` (with the guest-off correction from #442), `hold`
   - `vcpus`, `hourly_usd`, `budget_usd`, `spend_usd`, `wake`
   - `disk_free_gb`, last report time and age, current job
   - an `age_sec` for the whole document, so a reader can tell it is stale

   It is about 5 KB and no secrets, so it reads in under one second over HTTPS.
2. **Publish a job summary beside it.**\
   `status_jobs.json`: each job's id, state, nodes, and the plain-English `what`, `learn` and `series` the dashboard already shows.\
   It carries no queue contents and no addresses.
3. **Keep the identifiers in a private store on the orchestrator.**\
   One private S3 object per node (`config/<node>.json`) holding the identifiers above, so the cluster files can be rebuilt on any machine.\
   Secrets stay out of it, in each machine's own files.
4. **Make tools read the document first.**\
   `job.py fleet` reads `status_fleet.json` (0.7 s), and falls back to cluster files, then to the cloud, if it is missing or older than 5 minutes.\
   Add one command, `job.py status`, that prints nodes and jobs together from the two documents, so a proposal needs one command instead of two.
5. **Point agents at the one address.**\
   Put the document's address in `AGENTS.md` so an agent does not have to find the cluster files.

Recommendation: 1 and 4 first.\
Together they cut the status question from about 19 s and two commands to under 1 s and one, and they change nothing that starts or stops a machine.\
2 and 3 follow.

## Not covered

- **Whether the orchestrator already holds copies of the cluster files:** its setup says to copy them, but the host was not logged into.
- **A timed end-to-end run of the four-command flow:** the timings above are per command.
- **The cost of the extra S3 writes:** a 5 KB object every 30 s is about 2,900 writes a day, which is small, but the bill was not checked.
- **The dashboard:** how it reads these feeds was not changed or measured.
