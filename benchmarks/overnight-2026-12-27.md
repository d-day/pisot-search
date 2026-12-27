# Overnight runs, 2026-12-27

This file explains the 63 rows `n2w-*`, `n2e-*`, `n4-*`, `n5-*`, `n6-*` and `n7-*` in `history.jsonl`.
The rows do not record job settings, so `overnight-2026-12-27.tsv` lists them, with the table counters.

## What the runs are

Each series varied one or two settings, one run at a time, so the piece-queue runs never shared the table with another run.

- **`n2w-*`, `n2e-*`:** 22 piece-queue runs on `aws-west2` and `aws-east1`, one free table, fan-out always on.
- **`n4-*`:** 14 plain-worker runs on `oci-e3-ad2` (10 cores): slice limit 30, 60 or 120 s, and idle cores taking over slices older than off, 5, 10 or 20 s.
- **`n5-*`:** 7 plain-worker runs on `oci-e5-ad1` (8 cores): 4, 8 or 16 workers, take-over off or 10 s.
- **`n6-*`:** 6 piece-queue runs on `aws-west2` comparing one table with two (`PISOT_TEST_PIECE_QUEUE_TABLE2=1`); stopped after run 6 and replaced.
- **`n7-*`, runs 1 to 9:** one node, `aws-east1`, settings `b` and `z`, cap 25 or 100 (`PISOT_TEST_PIECE_QUEUE_TABLE_UNITS`), one table or two. The tables were raised to 100 units for these.
- **`n7-*`, runs 10 to 14:** three Oracle nodes (`oci-e3-ad2`, `oci-s3-ad1`, `oci-e5-ad1`) on cell `B12.1.4`: no fan-out at cap 25, fan-out 4 at cap 25 twice and at cap 100 twice.

## How to read the columns

The `.tsv` has one line per run, with the counters the history rows leave out.

- **`paced_sec`:** seconds the queue's threads waited for table budget, summed over threads and nodes. Near the table (`aws-east1`) at cap 25 it was 60 to 210 s a run; far from it (`aws-west2`) 2 to 11 s.
- **`units_written`, `units_read`:** table units the run used, summed over nodes.
- **`units_written_t1`, `units_written_t2`:** the split on two tables; empty with one table.
- **`throttled`:** 0 in every run, because the runs were serial.
- **`wall_sec`:** in a shared run, the longest node wall time.

## Notes on the data

Runs 1 to 9 of `n7-*` and every other series used cell `A12.0.5`; `n7-10` to `n7-14` used `B12.1.4`. Every answer matched the committed ledger.

In `n7-13` one node's report said it had no result. That node did not assemble the cell, and the other two reports match.

Noise between repeats was about ±20 s, so only gaps larger than that mean anything.
