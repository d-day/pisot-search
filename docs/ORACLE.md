# Oracle Cloud (OCI)

Oracle Cloud is the third provider alongside GCP and AWS, managed through the same `cluster/ops/` scripts (`PROVIDER=oci`).\
Always Free Arm handles lightweight always-on tasks, while paid x86 Flex shapes handle production search and test bursts.

## Terms

These Oracle terms appear in the shape, quota, and burst tables below.

| Term | Meaning |
| :--- | :--- |
| `OCPU` | Oracle CPU unit: 2 vCPUs (1 physical core with 2 threads) on x86 and `A2`, or 1 core on `A1`. |
| Flex shape | VM family where you choose OCPU and GB RAM independently up to shape limits. |
| Availability domain (`AD`) | Physically isolated data center inside a region (e.g. `us-ashburn-1` AD 1, 2, 3). |
| Burst group (`ORA-SMALL` / `ORA-BIG`) | Mutually exclusive trial layouts: either 3 smaller nodes or 1 big node (never both). |

## Workloads, shapes, and unverified prices

Default pay-as-you-go limits start at 16 `A1` cores / 96 GB, 8 `A2`, 6 `A4`, and 6 OCPU each for `E4`/`E5`/`E6` (request increases under Governance → Limits before larger bursts).\
List prices below are **unverified** (Oracle price pages refused automated reads); check before spending.

| Shape | CPU | Max OCPU | Role | Per OCPU-h | Per GB-h | 16 OCPU / 32 GB |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `VM.Standard.E6.Flex` | AMD x86 | 126 | Paid proof & big tests (`16 OCPU = 32 vCPU`) | `$0.03` | `$0.002` | `$0.54/h` |
| `VM.Standard.E5.Flex` | AMD x86 | 126 | Default in `oci-prod.env.example` | `$0.03` | `$0.002` | `$0.54/h` |
| `VM.Standard.E4.Flex` | AMD x86 | 64 | Older, slightly cheaper x86 | `$0.025` | `$0.0015` | `$0.45/h` |
| `VM.Standard.A1.Flex` | Ampere Arm | 76 | Always Free up to 2 OCPU / 12 GB ([`docs/ORCHESTRATOR.md`](ORCHESTRATOR.md)) | `$0.01` | `$0.0015` | `$0.21/h` |
| `VM.Standard.A2.Flex` | Ampere Arm | 78 | Arm (`1 OCPU = 2 cores`) | — | — | — |
| `VM.Standard.A4.Flex` | Ampere Arm | 45 | Arm | — | — | — |

Bare metal (`E5.192`, `E6.256`, `A1.160`) applies only after quota increases if a burst justifies the cost.

| Billing / market rule | Detail |
| :--- | :--- |
| Preemptible (`OCI_PREEMPTIBLE=1`) | Half price, but Oracle **deletes** (never stops) reclaimed nodes; `deploy.sh` requires `PISOT_S3_QUEUE`. |
| Stopped x86 nodes | Bill boot volume only (on trial accounts, stopped nodes still hold trial hourly-cap share). |
| Budget guard & `deploy.sh` | Set `PISOT_HOURLY_USD` in cluster file (default fallback is `$1.50/h`); `deploy.sh` labels estimates unverified. |
| Always Free allowance | 2 OCPU / 12 GB `A1` (1,500 OCPU-h + 9,000 GB-h/mo), 200 GB block storage, 20 GB object storage; shared across all `A1` VMs. Upgrade to pay-as-you-go to prevent 7-day idle reclamation (`< 20%` p95 CPU/net/RAM). `$300` trial lasts 30 days. |

## Arm and the proof

`enum_q.c` uses `long double` in Verblunsky bounds (80-bit extended on x86-64 vs 128-bit software float on Arm), which can prune slightly differently.\
Until a proposed `t=9..11` Arm-vs-x86 parity test passes via `analysis/check_test_run.py`, Arm nodes run **test work only**.

| Guard | Behaviour |
| :--- | :--- |
| `deploy.sh` | Refuses Arm proof deploys unless held (`PISOT_HOLD=1`, default) or `PISOT_MODE=speculative`. |
| `run.sh` | Refuses proof work on non-x86-64 hosts; job nodes take test jobs and skip proof jobs. |
| Override | `PISOT_ALLOW_ARM_PROOF=1` lifts both guards (proof-path change; requires Drew's approval). |

## Setup

Follow these five steps to bring up an Oracle node (detailed checks live in the credentials checklist PR).

1. **Install CLI:** install `oci` on the ops host and authenticate with `oci setup config`.
2. **Create network:** provision a VCN with a public subnet, internet gateway, and inbound port `22` (SSH) only.
3. **Write cluster file:** copy `cluster/ops/clusters/oci-prod.env.example` or `oci-free-a1.env.example` to `.env` and set OCIDs and SSH key paths.
4. **Add status key:** provide a narrowly scoped AWS key (`OCI_AWS_CREDENTIALS_FILE`) for status uploads (dashboard reads the burst feeds by default; add custom feeds to `DEFAULT_ORA_LIST`).
5. **Deploy:** run `./deploy.sh oci-prod` (prints plan and unverified price, prompts first).

## Burst planner (`cluster/ops/oci_burst.sh`)

`oci_burst.sh` reads live quotas and plans/deploys x86 burst nodes inside a dollar budget (50 GB default boot disk; `E3` and `Standard3` rates are least certain).

| Setting / command | Behaviour |
| :--- | :--- |
| Config (`oci-burst.conf`) | Copied from `oci-burst.conf.example` (gitignored); `BURST_TEMPLATE` copies `PISOT_*` settings; `BURST_PREFS` orders shapes (`E5`, `E3`, `Standard3`); `BURST_ADS="2 3"` filters domains. |
| `oci_burst.sh` (plan) | Dry plan printing nodes, list `$/h`, and budget duration; writes nothing. |
| `oci_burst.sh go` | Requires typing `burst`; skips out-of-capacity nodes; shrinks on trial `LimitExceeded` (`BURST_SHRINK_STEPS`, default on) and stops repeating limited families (`BURST_FAMILY_STOP=1`). |
| Lifecycle & cost | Creates nodes held (`PISOT_HOLD=1`, billing from creation; start via `release.sh`), divides `PISOT_BUDGET_USD`, sets `PISOT_COST_LEDGER` ([`docs/COST_LEDGER.md`](COST_LEDGER.md)); `status` estimates spend; `teardown` archives `data/` then deletes. |

### Measured trial-account ceiling (`2026-12-23..24`)

Although `oci limits resource-availability get` showed 13 `E5`, 16 `E3`, and 10 `Standard3` OCPUs free per AD, trial launches hit `LimitExceeded` ("upgrade to Pay As You Go") consistent with a single ~$0.41–$0.43/h cap (`$300 / 30 days = $0.4167/h`, inference from unverified list prices; stopped nodes still hold their share).

| Launch attempt (nothing else running unless noted) | Result |
| :--- | :--- |
| `E5`, 13 OCPU | Rejected (`LimitExceeded`) |
| `E5`, 12 OCPU | Accepted (booted & passed self-test) |
| `Standard3`, 10 OCPU | Rejected |
| `Standard3`, 8 OCPU | Accepted |
| `E3`, 16 OCPU | Rejected |
| `E3`, 14 OCPU | Passed limit, then out of host capacity in AD1 |
| `E5`, 1 OCPU preemptible | Out of host capacity (tried once) |
| `E5`, 4 OCPU (with stopped 8-OCPU `Standard3`) | Rejected |
| `E5`, 2 OCPU (with same stopped node) | Accepted |
| `E3`, 1 OCPU (with both nodes) | Rejected |

Because the example 9-node plan (~`$2/h`) requires pay-as-you-go (payment card could not be set up), **do not** run `oci_burst.sh go` with the example defaults — use `oracle-small-3` below.

### Small group vs big node

Trial capacity fits **either** `ORA-SMALL` **or** `ORA-BIG`, never both.

| Group | Config & nodes | Status feed & dashboard |
| :--- | :--- | :--- |
| Small group (`ORA-SMALL`) | `oci-burst.conf` (no `BURST_GROUP`): `oci-<family>-ad<N>` | `status_oci_<family>_ad<N>.json` (`ORA-SMALL`) |
| Big node (`ORA-BIG`) | `oci-burst.big.conf` ([example](../cluster/ops/oci-burst.big.conf.example), `BURST_GROUP=big`): `oci-big-1` | `status_oci_big_1.json` (`ORA-BIG`) |

Switch groups by tearing down one (`oci_burst.sh teardown`, which archives `/var/lib/pisot/data` to `~/pisot-archives` and deletes `--preserve-boot-volume false`, discarding extra builds like `/var/lib/p1kit`) before creating the other (`oci_burst.sh --conf cluster/ops/oci-burst.big.conf go`).\
`go` and `teardown` also write `status_oci_config.json` (`{"group": "small"|"big"|"none"|"both", "nodes": [...], "updated_ts": N}`) for scripts; the dashboard ignores it and shows boxes automatically when nodes run ([`docs/DASHBOARD.md`](DASHBOARD.md)).

### `oracle-small-3` build log

Three on-demand held nodes — one per shape (`E5`, `E3`, `Standard3`) — created with per-shape configs (`BURST_MAX_NODES=1`, `BURST_PREEMPTIBLE=0`, pinned `BURST_SHRINK_STEPS`, spaced apart to avoid `TooManyRequests`).

| Date | Node | Request | Outcome |
| :--- | :--- | :--- | :--- |
| `2026-12-24` | `oci-e5-ad1` | `E5`, 4 OCPU, AD1 | Created (8 vCPU, 8 GB, `~$0.136/h`) |
| `2026-12-24` | `oci-s3-ad1` | `Standard3`, 3 OCPU, AD1 | Created (6 vCPU, 6 GB, `~$0.129/h`) |
| `2026-12-24` | `oci-e3-ad1` | `E3`, 4 OCPU, AD1 | Skipped (out of host capacity; two nodes billed `~$0.265/h`) |
| `2026-12-25` | `oci-e3-ad1` | `E3`, 5 OCPU, AD1 | Skipped again (out of host capacity) |
| `2026-12-25` | `oci-e3-ad2` | `E3`, 5 OCPU, AD2 (`BURST_ADS="2"`) | Created (10 vCPU, 10 GB, `~$0.14/h`; group total `~$0.405/h`, under `~$0.412–$0.43/h` trial cap; feed `status_oci_e3_ad2.json` → `ORA-E3`; held until `release.sh oci-e3-ad2`) |

## Dashboard display

Oracle renders as two provider boxes (`ORA-SMALL` and `ORA-BIG`), both defaulting off and auto-showing when running (switches never power machines).

| Box / element | Detail |
| :--- | :--- |
| `ORA-SMALL` | Pills `E5` (`status_oci_e5_ad1.json`), `E3` (`status_oci_e3_ad2.json`), `S3` (`status_oci_s3_ad1.json`); new domains/nodes need adding to `DEFAULT_ORA_LIST` in `docs/dashboard.html`. |
| `ORA-BIG` | Pill `BIG` (`status_oci_big_1.json`). |
| Marker colours | `E5` rose (`#fb7185`), `E3` fuchsia (`#e879f9`), `Standard3` crimson (`#e11d48`), `BIG` pale rose (`#fecdd3`); 1–4 per row, 5 narrower, 6–8 wrap to two rows of 4. |
| Cost & header | Column cost is modelled from `PISOT_HOURLY_USD`; orchestrator bar sits above provider columns. |

## Tests

Run all Oracle logic offline with stub binaries (zero cloud account or cost):
- `bash cluster/ops/test_ops.sh` (Oracle CLI commands)
- `bash cluster/ops/test_oci_burst.sh` (burst planner, shrinking, capacity skips, teardown)
- `cluster/node/test_run.sh` (Arm proof refusal with stub `uname`)
