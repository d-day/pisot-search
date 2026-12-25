# Running the certificate search on fleet nodes

These working notes document how the `2026-12-22` and `2026-12-23` certificate searches ran on fleet nodes.\
They are **not** fleet jobs: they run outside the queue and dashboard under `~/t14run` as the admin user and leave `/opt/pisot` untouched.

## Terms

These short names appear in the scripts and operational pitfalls below.

| Term | Meaning |
| :--- | :--- |
| Stay-up marker | `/var/lib/pisot/data/stay_up`, which stops a held node from powering off after its idle grace period. |
| Parked node | Stopped node marked so the watchdog will not restart it after a Spot reclaim. |
| Cut-off file | Truncated `.jsonl` certificate file left when a job is killed mid-write (no matching `.res.json`). |
| `T14CUTS_ENGINE` | Environment switch in `gen/engine.py` picking `rust` (default) or `python` with fail-closed checks. |

## Scripts in this folder

This table summarizes every helper in `analysis/root_coordinate_cuts/ops/`.

| File | Purpose |
| :--- | :--- |
| `node_do.sh` | Runs `state`, `start`, `stay`, `upload`, `run`, and `fetch` for one node through the ops library. |
| `make_bundle.sh` | Packs checker, generators, and data files into `bundle.tgz`. |
| `setup_node.sh` | First-time node setup: private `numpy`/`scipy`, folders, and `stay_up` marker. |
| `fin.sh` | On-node post-search for one `t`: retries, claims, and exact recheck. |
| `fin2.sh` | On-node level-2 pass for one `t` and list of `L`: search, claims, and exact recheck. |
| `close.sh` | Time-boxed ending for one `t`: stops search, splits unfinished jobs per `A_1`, retries for `MINUTES`, cleans cut-offs, writes claims, and rechecks. |
| `small.sh` | Bundles tables, claims, and logs (no certs) into one compressed JSON for `gen/summarise.py` and `gen/heatmap.py`. |
| `finish_node.sh` | WSL end-of-run driver: fetches small bundle, archives certs on node, copies with SHA-256 check, then removes `stay_up`. |
| `archive.sh`, `getfile.sh`, `unstay.sh` | Three steps of `finish_node.sh`: `zstd` archive, resumable SHA-256 copy, and marker removal. |
| `PORT_BRIEF.md` | Handoff brief for the Rust checker and search ports. |
| `q.sh`, `put.sh` | Lightweight plain-SSH variants of `node_do.sh` using a cached node IP address. |
| `jobs.md` | Exact command recipes for every step. |
| `../gen/engine.py` | Single place resolving `T14CUTS_ENGINE` (`rust` default, `python` explicit); stops with error if unavailable, never falls back. |

## One run, start to finish

Run these commands from WSL inside `analysis/root_coordinate_cuts/ops/`.

```bash
./make_bundle.sh ../data/root_t14_windows.json ../data/units1.json
./node_do.sh gcs-cent1 start
./node_do.sh gcs-cent1 up setup_node.sh
# write a script with the job (see jobs.md), then:
./node_do.sh gcs-cent1 cmd my_job.sh
# ... later
./node_do.sh gcs-cent1 fetch '~/t14run/t14cuts2/out/root/claims_t14.jsonl' ../certs/
```

## Ending a run

`finish_node.sh` removes `stay_up` only after the local archive SHA-256 matches the node.\
Because a held node (`PISOT_HOLD=1`) did not auto-poweroff (e.g. `aws-east2` stayed up 18 min later), always finish with `stop.sh`; certificates also stay on disk in `~/t14run/t14cuts2/out/`.

```bash
./finish_node.sh gcs-cent1 gcs_t14_root ~/pisot-archives/t14cuts2-DATE ../fetched out/root
~/pisot-ops-main/cluster/ops/stop.sh gcs-cent1 --yes      # drains, powers off, parks; start.sh brings it back
python ../gen/summarise.py ../fetched ../certs            # then gen/report.py and gen/heatmap.py
```

## Operational lessons learned

Every trap below cost time or compute during the `2026-12-22..23` runs.

| Issue | What happened / how to avoid it |
| :--- | :--- |
| Idle poweroff | Held nodes power off after `PISOT_IDLE_GRACE_MIN` (5–10 min; `aws-east1` died 10 min into a leaf run). `setup_node.sh` creates `/var/lib/pisot/data/stay_up`; always remove with `node_do.sh <cluster> unstay` when done or billing continues. |
| `start.sh` unparks | Starting a node clears its parked marker so the watchdog may restart it after preemption; always park again via `stop.sh`. |
| `PISOT_HOLD` | Nodes with `PISOT_HOLD=0` resume proof work on boot; all 4 nodes used `PISOT_HOLD=1` (`aws-east1` normally `0`; backups in `node.env.bak-hold*`). |
| Budget guard | Per-node `PISOT_BUDGET_USD` still powers off at 95% of its estimate (1.35× hourly rate). |
| No dashboard view | Progress lives only in `~/t14run/t14cuts2/logs/*.log` on the node. |
| SSH backgrounding | Always launch with `nohup setsid CMD > LOG 2>&1 < /dev/null &`; missing `< /dev/null` or `A \|\| B &` hangs SSH until completion. |
| WSL overhead | `gcloud`/`aws` are slow in WSL and large fetches fill page cache (6.6 / 16 GB). Use `q.sh`/`put.sh` (cached IP) and clear cache with `wsl -d Ubuntu -u root -- sh -c "sync; echo 3 > /proc/sys/vm/drop_caches"`. |
| Long tails (1) | `drive2.py` ends on a few hard survivor windows; `fin.sh` can run early and rerun at the end because every step resumes from `*.res.json`. |
| Long tails (2) | One root job holds a whole `A_1` window on one core; `close.sh` stops it, runs `gen/split_unfinished.py`, runs a quick 1,500-node sweep first (2,915 retries in ~3 min on 30 procs at `t=17`, excluding 2,849), then spends remaining time on hard `A_1`. Future drivers should split by `A_1` up front. |
| Cut-off files | Stopped jobs leave mid-line `.jsonl` files that fail recheck loudly; run `gen/clean_partial.py` before rechecking and never recheck while a driver is writing. |
| Unfinished masks & crashes | `collect.py` marks any incomplete mask `NOT FINISHED` (alive); solver NaNs record undecided intervals and `gen/redo_errors.py` retries them. |
| Spot reclaims | `aws-east2` was reclaimed twice (once right before claims); disks stayed intact and `start.sh` resumed cleanly. |
| Recheck serial tail | `recheck.py` assigns one `(t, case, L, mask)` per process (up to 407 MB on `t=14 A1 L=5 m0`); splitting certificate checks by `A_1` would fix it. |
| Long SSH resets | Sessions over 20 min hit `Connection reset by peer` (cut a 385 MB copy at 175 MB); poll with short calls and transfer with `getfile.sh`. |
| Shared-node check | Stopping `gcs-cent1` interrupted another session's `certcheck`; `unstay.sh` now prints busiest processes before `stop.sh`. GCP IPs change on restart: run `q.sh <cluster> <script> refresh`. |
| Duplicate retry files | `collect_l2.py` and `drive_l2.py` now treat one successful retry file for a `(mask, A_1, class)` as enough. |

## Measured sizes and timings

Making these real fleet jobs (queue, leases, dashboard) would require adding a job type to `cluster/jobs.py` (production code, not done here).

| Job | Node | Wall time | Output |
| :--- | :--- | :--- | :--- |
| Root `t=14`, `L=8..2` baseline windows (530 jobs, `q5,q7`) | `gcs-cent1`, 29 procs | ~25 min (30,931 CPU-s) | 1,141,642 certs, 936 MB |
| Exact recheck `t=14`, `L=8,7` (39,855 certs) | `gcs-cent1`, 8 procs | 173 s (348 CPU-s) | — |
| Leaf test (200,956 stored survivors) | `gcs-cent1`, 22 procs | 682 s | 216 MB |
| Root `t=15`, `L=9..7` full `A_1` (360 jobs) | `aws-west2`, 30 procs | ~25 min + serial tail | 297 MB |
| Level 2 one cell (`t=14 B1 L=6 A_1=32`, 162 `A_2`) | `gcs-cent1`, 1 proc | 106 s | 3,083 records |
| Root + close `t=16`, `L=11,10` | `aws-east1` | Hours (serial tails) | 205,249 certs |
| Root + close `t=17`, `L=11,10,9` | `aws-east2` | Hours (2 Spot reclaims) | 582,965 certs |
| Exact recheck `t=16`, `L=9,8,7` (979,764 certs) | `aws-west2`, 16 procs | 1,088 s (8,255 CPU-s) | — |
| Exact recheck `t=17`, `L=8` (674,317 certs) | `aws-east1`, 30 procs | 1,869 s | — |
| Archive one node's results | On node (`zstd -12`) | 9 s (1.2 GB → 385 MB) | Copy to WSL: 2–5 min |

## Staging a folder for a recheck run

`cluster/ops/test.sh <node> start --recheck FOLDER` ([`docs/TEST_RUNS.md`](../../../docs/TEST_RUNS.md)) reads `$DATA/recheck_inputs/FOLDER` on the node.\
Because staging transfers ~1 GB to a cloud node, get Drew's approval before running these steps.

1. **Verify local archive:** check SHA-256 in WSL `~/pisot-archives/t14cuts2-2026-12-23/` against `SHA256SUMS` and [`../README.md`](../README.md) §4.
2. **Copy and re-hash:** upload via `scp` (or node helper) and confirm the SHA-256 on the node.
3. **Unpack cleanly:** extract with `tar --zstd -xf` into `$DATA/recheck_inputs/t14cuts2/` (`out/root`, `out/leaf`, `out/hard`); do not reuse older `~/t14run/t14cuts2/out/` copies not tied to the archive hash.
4. **Run recheck:** run `--recheck t14cuts2/out/root` (reproduces `certs/recheck_expected.json`), then `--recheck t14cuts2/out/hard` (no prior exact answer; report notes this).
5. **Pin input hash:** commit the printed `inputs_sha256` so later runs can enforce it via `--set PISOT_TEST_RECHECK_SHA256=<hash>` (nothing enforces it automatically).

Note on leaf/`hard_*` files: each file's cell is read from its first record (`t`, `case`, `L`) and refused if missing; tested with synthetic files only, not the real `out/hard`.
