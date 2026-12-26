# Running the certificate search on fleet nodes

> **Archived 2026-12-26.**
> Historical record, not current truth.
> See `docs/INDEX.md` for the current map.

Status: working notes from the runs of 2026-12-22 and 23. These jobs are **not** fleet jobs: they do not
use the queue, the worker or the dashboard. They run as the admin user in `~/t14run` on a node,
next to the node's own service, and touch nothing under `/opt/pisot`.

## What is here

| file | purpose |
|---|---|
| `node_do.sh` | state / start / stay / upload / run / fetch for one node, through the ops library |
| `make_bundle.sh` | packs checker, generators and data files as `bundle.tgz` |
| `setup_node.sh` | first script on a node: private numpy/scipy, folders, stay-up marker |
| `fin.sh` | on the node, for one t: retry passes, claims, exact re-check |
| `fin2.sh` | on the node, for one t and a list of L: level 2, its claims, exact re-check |
| `close.sh` | on the node, for one t: the time-boxed ending. Stops the search, turns unfinished jobs into per-A_1 retries, runs them for a fixed number of minutes, removes cut-off files, writes claims, runs the exact re-check |
| `small.sh` | on the node: prints tables, claims and logs (no certificates) as one compressed JSON; `gen/summarise.py` unpacks it and `gen/heatmap.py` draws the picture |
| `finish_node.sh` | from WSL, the ending for one node: small bundle, archive on the node, verified copy, and only then the stay-up marker is removed |
| `archive.sh`, `getfile.sh`, `unstay.sh` | the three steps of `finish_node.sh`: pack result folders with zstd, copy one file with resume and sha256, remove the marker |
| `PORT_BRIEF.md` | hand-over brief for a Rust port of the checker and then the search |
| `q.sh`, `put.sh` | lighter variants of `node_do.sh`: run a script / copy the code over plain ssh with a cached address |
| `jobs.md` | the command for each step |
| `../gen/engine.py` | the one place that picks the search engine (`T14CUTS_ENGINE`, Rust by default, Python when asked); `fin.sh`, `fin2.sh`, `close.sh` and `redo_errors.py` ask it; stops if the engine cannot be used, never falls back |

## One run, start to finish

```bash
# from WSL, in this folder
./make_bundle.sh ../data/root_t14_windows.json ../data/units1.json
./node_do.sh gcs-cent1 start
./node_do.sh gcs-cent1 up setup_node.sh
# write a script with the job (see jobs.md), then:
./node_do.sh gcs-cent1 cmd my_job.sh
# ... later
./node_do.sh gcs-cent1 fetch '~/t14run/t14cuts2/out/root/claims_t14.jsonl' ../certs/
```

## Ending a run

```bash
# from WSL, in this folder: fetch tables and logs, archive the certificates, copy, verify, release
./finish_node.sh gcs-cent1 gcs_t14_root ~/pisot-archives/t14cuts2-DATE ../fetched out/root
~/pisot-ops-main/cluster/ops/stop.sh gcs-cent1 --yes      # drains, powers off, parks; start.sh brings it back
python ../gen/summarise.py ../fetched ../certs            # then gen/report.py and gen/heatmap.py
```

`finish_node.sh` removes the stay-up marker only after the copied archive has the same sha256 as
the one on the node. It does not stop the node. A held node (`PISOT_HOLD=1`) did **not** power
off by itself after the marker was removed (aws-east2 was still up 18 minutes later), so stop it
with `stop.sh`. The certificates also stay on the node's disk under `~/t14run/t14cuts2/out/`.

## Things that bit me

- **Idle power-off.** A held node with no fleet work powers itself off after
  `PISOT_IDLE_GRACE_MIN` (5 minutes by default), whatever else is running on it.
  aws-east1 went down this way 10 minutes into a leaf run. The documented switch is
  `touch /var/lib/pisot/data/stay_up` (`cluster/node/README.md`, "Running out of work");
  `setup_node.sh` sets it and `node_do.sh <cluster> unstay` removes it. **Remove it when done,
  or the node stays on and keeps billing.**
- **`start.sh` unparks.** Starting a node removes its parked marker, so the watchdog may start it
  again after a preemption. Stop it with `stop.sh` at the end to park it again.
- **Hold.** A node with `PISOT_HOLD=0` in `/etc/pisot/node.env` resumes production work when it
  starts. During these runs all four nodes were set to `PISOT_HOLD=1` (aws-east1 normally runs
  with 0; backups `node.env.bak-hold*` are on the disks).
- **Budget guard.** Each node's own cap (`PISOT_BUDGET_USD` on its disk) still applies and powers
  the node off at 95% of its own estimate, which counts 1.35 times the hourly rate.
- **Not dashboard-visible.** Progress is only in `~/t14run/t14cuts2/logs/*.log` on the node.
- **Background jobs and ssh.** Start a background job as
  `nohup setsid CMD > LOG 2>&1 < /dev/null &`. Without `< /dev/null`, or with the job behind
  `A || B &`, the ssh call does not return until the job ends.
- **The laptop.** `gcloud` and `aws` under WSL are slow Python programs and every transfer fills
  the WSL page cache (it held 6.6 GB of 16 GB). `q.sh` and `put.sh` use plain ssh with the address
  cached in a file; after a large fetch run
  `wsl -d Ubuntu -u root -- sh -c "sync; echo 3 > /proc/sys/vm/drop_caches"`.
- **Long tails.** `drive2.py` ends with a few very long jobs (cells with real survivors). The
  retry passes, the claims and the re-check do not need them: run `fin.sh` on what is finished
  and again at the end; everything is resumable from its `*.res.json` files.
- **Long tails, second lesson.** One root job covers a whole A_1 window in one process, so a
  window with a few hard A_1 holds a core for hours while the other cores idle. `close.sh` is
  the fix that worked: stop the search, let `gen/split_unfinished.py` mark the unfinished jobs,
  and `fallback.py` retries each A_1 of those windows on its own across all cores. It runs a
  quick sweep first (two polynomial sets, 1,500 nodes; 2,915 retries took about 3 minutes on 30
  processes at t = 17 and excluded 2,849 of them) and spends the rest of the time box on the
  hard remainder. Without the quick sweep the hard values at the low end of each window held
  every core while hundreds of easy ones waited. A future driver should split by A_1 from the
  start.
- **Cut-off files.** A stopped root or level-2 job leaves a certificate file that ends in the
  middle of a line, and the re-check then fails loudly on it. `gen/clean_partial.py` removes
  the files that have no `.res.json`; never run the re-check while a driver writes into the
  same folder.
- **An unfinished mask is alive.** `collect.py` counts a mask as untouched unless every parity
  class of it has a finished job, and prints "NOT FINISHED". An early version skipped such masks
  and showed a block as closed too soon.
- **Crashes.** A numerical failure inside the search (a NaN from the solver) used to lose the
  whole job. The search now records the interval as undecided; `gen/redo_errors.py` re-runs jobs
  whose result file records a crash.
- Spot nodes can be reclaimed: every driver is resumable. aws-east2 was reclaimed twice during
  these runs (the second time just before its claims step); the disk was intact both times and
  the chain was continued from its result files after `start.sh`.
- **The re-check has a serial tail too.** `recheck.py` gives one (t, case, L, mask) to one
  process. With level-2 files a single group reached 407 MB (t = 14, A1, L = 5, mask 0), and
  the last groups ran alone for a long time after the other 27 processes had finished. Splitting
  a group by A_1 would fix it; the checker's coverage step needs the whole group, the
  certificate step does not.
- **Long ssh sessions get reset.** Two waits of more than 20 minutes on one connection ended
  with "Connection reset by peer", and one archive copy was cut off at 175 of 385 MB. Poll with
  short calls, and copy with `getfile.sh`, which resumes and compares sha256.
- **Look before stopping a shared node.** On 2026-12-23 I stopped gcs-cent1 after my last run
  while another session's Rust checker (`certcheck`, started by `~/t14port/run_final.sh`) was
  23 minutes into a run on the same node. I had to start the node again and start that run
  again. `unstay.sh` now prints the busiest processes; read that list before `stop.sh`. A
  Google node also comes back with a new address: refresh the cache with
  `q.sh <cluster> <script> refresh`, or every helper keeps calling the old one.
- **Two retry files for one class.** A pushed retry and a later retry can both exist for the
  same (mask, A_1, class), one of them without success. `collect_l2.py` and `drive_l2.py` now
  take one success as enough; an earlier version counted such a class as alive (it could only
  over-count survivors).

## Sizes

| job | node | wall time | output |
|---|---|---|---|
| root search t = 14, L = 8..2, baseline windows, 530 jobs, q5,q7 | gcs-cent1, 29 processes | about 25 min (30,931 CPU-s) | 1,141,642 certificates, 936 MB |
| exact re-check of t = 14, L = 8 and 7 (39,855 certificates) | gcs-cent1, 8 processes | 173 s (348 CPU-s) | – |
| leaf test, 200,956 stored survivors | gcs-cent1, 22 processes | 682 s | 216 MB |
| root search t = 15, L = 9..7, full A_1 range, 360 jobs | aws-west2, 30 processes | about 25 min + a tail of long jobs | 297 MB |
| level 2, one cell (t = 14, B1, L = 6, A_1 = 32, 162 values of A_2) | gcs-cent1, 1 process | 106 s | 3,083 records |
| root search + close, t = 16, L = 11 and 10 | aws-east1 | hours, most of it serial tails (not timed) | 205,249 certificates |
| root search + close, t = 17, L = 11, 10, 9 | aws-east2 | hours, with two Spot reclaims (not timed) | 582,965 certificates |
| exact re-check, t = 16, L = 9, 8, 7 (979,764 certificates) | aws-west2, 16 processes | 1,088 s (8,255 CPU-s) | – |
| exact re-check, t = 17, L = 8 (674,317 certificates) | aws-east1, 30 processes | 1,869 s | – |
| archive of one node's results | on the node, zstd -12 | 9 s for 1.2 GB → 385 MB | copy to WSL 2 to 5 minutes |

To make these real fleet jobs (queue, leases, dashboard) they would need a job type in
`cluster/jobs.py`; I did not write one, because that is production code.

## Staging a folder for a recheck run

`cluster/ops/test.sh <node> start --recheck FOLDER` (docs/TEST_RUNS.md) reads `$DATA/recheck_inputs/FOLDER` on
the node. Nothing puts the files there. Each step below is something Drew approves first, because it moves
about 1 GB to a cloud node.

1. **Archive and hash:** the archives and `SHA256SUMS` are in WSL `~/pisot-archives/t14cuts2-2026-12-23/`
   (README section 4). Check the archive's sha256 against the table there before copying.
2. **Copy** the archive to the node (`scp` or the node's usual helper), check the sha256 again on the node.
3. **Unpack** into `$DATA/recheck_inputs/t14cuts2/` (`tar --zstd -xf`). It gives `out/root`, `out/leaf`, `out/hard`.
   Use this copy, not the older `~/t14run/t14cuts2/out/` on the node: nothing ties that one to the archive hash.
4. **Run** `--recheck t14cuts2/out/root`. It reproduces the counts in `certs/recheck_expected.json`
   (done on 2026-12-24, see README section 4). **`out/hard` cannot be rechecked:** it holds leaf-test outputs
   (t = 12 and 13), not certificates, and the runner refuses it because the records name no cell.
5. **After the first run,** commit the `inputs_sha256` it printed. A later run can then be held to it with `--set PISOT_TEST_RECHECK_SHA256=<hash>`. Nothing reads the committed value by itself.

- **Leaf and `hard_*` files:** each is read for its cell from its first record (`t`, `case`, `L`). A file that does not say is refused, not guessed.
- **Tested with made-up files only,** not with the real `out/hard`.
