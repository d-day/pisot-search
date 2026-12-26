# Dated checks

These are things nobody can look at yet, because the data is still being collected.\
Each has a time. On or after that time, whoever starts a session runs the check, tells Drew what it showed, and marks it done here.

| Due (UTC) | Check | State |
|---|---|---|
| 2026-12-28 00:00 | `orch-cpu-first-look` | open |
| 2027-01-03 00:00 | `orch-cpu-week` | open |

The CPU minute log was turned on at 2026-12-26 01:39 UTC (its first full minute is the line with `ts` 1798249140).\
The dates are about 2 days and 7 days after that, rounded to the nearest midnight.\
If the log has gaps (the watchdog was down), do not count the missed time toward the 7 days.

## `orch-cpu-first-look`

Does the free micro (`oci-free-micro`) look idle by Oracle's rule?\
Two days of one-minute CPU means will not settle it, but they show whether the 20% line is anywhere near.

* **Why:** the earlier note that the orchestrator keeps the micro at or over 20% in 60% of minutes had no data behind it ([ORACLE.md](ORACLE.md#always-free)).\
  The [CPU minute log](ORCHESTRATOR.md#cpu-minute-log) is the first real record.
* **Read it:** the `cpu_minutes` field of the orchestrator's `status_orchestrator.json`, or `tail -n 60 ~/.cache/pisot/cpu_minutes.jsonl` on the micro.
* **Check it is running:** `written` is above 0 and rising, `errors` is 0, and `last_ts` is within a few minutes of now.
* **Report:** `minutes`, `coverage`, `median`, `pct`, `share_over` against `need_share`, and the verdict.
* **If it is not recording:** find out why before anything else; a week of nothing is the worst outcome.

## `orch-cpu-week`

The 7-day answer: does the micro's 95th percentile reach 20%?\
This is the window Oracle's rule uses.

* **Read it:** the same fields as above, now with `coverage` near 1.
* **If `verdict` is `above`:** the orchestrator alone keeps the micro busy enough.\
  Write the measured numbers into [ORACLE.md](ORACLE.md#always-free) and [ORCHESTRATOR.md](ORCHESTRATOR.md#keep-alive-for-the-free-micro), and ask Drew whether to leave the log on.
* **If `verdict` is `below`:** the micro risks being reclaimed.\
  Ask Drew to choose between approving the metrics-read policy for `keepalive.py`, upgrading the account to pay-as-you-go, and accepting the risk. Do not queue jobs on the micro without that choice.
* **If `coverage` is under about 0.9:** the log has gaps (the watchdog was down, or the file failed).\
  Say so, and extend the check by a week rather than deciding.
* **Not covered:** Oracle's rule also looks at network and memory; this log is CPU only.
