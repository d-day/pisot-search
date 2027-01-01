#!/usr/bin/env bash
# Tests for run.sh mode selection (proof vs speculative), using stub
# python3/git/nproc so no search, cloud or systemd is involved.
set -u
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
mkdir -p "$TMP/bin" "$TMP/src/muse-resume/pipeline" "$TMP/data"
export STUB_ARGS_LOG="$TMP/args.log"

cat > "$TMP/bin/python3" <<'EOF'
#!/usr/bin/env bash
printf '%s\n' "$@" >> "$STUB_ARGS_LOG"
case " $* " in *worker.py*|*check_run.py*|*recheck_run.py*)
  echo "worker_start" >> "$STUB_ARGS_LOG.order"
  env | grep '^PISOT_' | sort > "$STUB_ARGS_LOG.env"
  echo "$PISOT_RUN_MODE t=$PISOT_T_MIN-$PISOT_T_MAX caps=${PISOT_CAPS_MODE:-} kind=${PISOT_TEST_KIND:-} queue=${PISOT_TEST_QUEUE:-}" >> "$STUB_ARGS_LOG.runs"
  [ "$PISOT_RUN_MODE" = speculative ] && exit "${STUB_TEST_RC:-${STUB_WORKER_RC:-0}}"
  exit "${STUB_WORKER_RC:-0}" ;;
*check_test_run.py*)
  [ -n "${STUB_WRONG:-}" ] && { echo "DIFFERENCE: B9 d1 L4: wrong"; exit 1; }
  exit 0 ;;
*strays.py*)
  # The stray guard's check. STUB_STRAYS=N: the first N checks find a copy of the run.
  echo "check $*" >> "$STUB_ARGS_LOG.strays"
  n=$(grep -c '^check ' "$STUB_ARGS_LOG.strays")
  if [ -n "${STUB_STRAYS:-}" ] && [ "$n" -le "$STUB_STRAYS" ]; then
    echo "pid=99 uid=1 worker.py --test-run ${PISOT_SPECULATIVE_RUN_ID:-x}"; exit 1
  fi
  exit "${STUB_STRAYS_RC:-0}" ;;
*restore_cost_state.py*) echo "restore $*" >> "$STUB_ARGS_LOG.restore"; echo "[restore-spend] stub"
  # STUB_RESTORE_SEQ: a file with one exit code per call, taken in order; then STUB_RESTORE_RC.
  if [ -s "${STUB_RESTORE_SEQ:-/nonexistent}" ]; then rc="$(head -n 1 "$STUB_RESTORE_SEQ")"; sed -i 1d "$STUB_RESTORE_SEQ"; exit "$rc"; fi
  exit "${STUB_RESTORE_RC:-0}" ;;
*aws_lib.py*) echo "$*" >> "$STUB_ARGS_LOG.awslib"; [ -n "${STUB_LIB:-}" ] || exit 1; echo "$STUB_LIB" ;;
*wind_down.py*) echo "wind_down $*" >> "$STUB_ARGS_LOG.runs" ;;
*startup_bench.py*) echo "bench $*" >> "$STUB_ARGS_LOG.bench"; echo "Bench: 1.0M nodes/s" ;;
*pisot_ntfy.py*)
  echo "notice $*" >> "$STUB_ARGS_LOG.runs"
  if [ -n "${STUB_NTFY_DELAY:-}" ] && [[ " $* " == *" started "* ]]; then
    /bin/sleep "$STUB_NTFY_DELAY"
    echo "notice_done" >> "$STUB_ARGS_LOG.order"
  fi ;;
esac
exit 0
EOF
cat > "$TMP/bin/git" <<'EOF'
#!/usr/bin/env bash
echo deadbee
exit 0
EOF
cat > "$TMP/bin/nproc" <<'EOF'
#!/usr/bin/env bash
echo 2
EOF
printf '#!/bin/sh\necho "sudo $*" >> "$STUB_ARGS_LOG.runs"\n' > "$TMP/bin/sudo"   # never the real one
cat > "$TMP/bin/sleep" <<'EOF'
#!/usr/bin/env bash
# Shortened sleeps (flag 4): run.sh's dead waits dominated this test (traced 42 s of
# ~64 s: the 5 s before `sudo poweroff` in power_off_after_grace, the 1 s restore and
# stray-guard retries). Record every call in $STUB_ARGS_LOG.sleep, then sleep a token
# 0.05 s for requests of 1-5 s. Sub-second polls (wait_up/wait_push here) and long
# sleeps (the 60 s hold loop) keep their real duration. The loops shortened here are
# bounded by a counter (grace steps, stray `waited`), by a stub sequence (restore
# retries), or by a deadline checked in run.sh itself, so they still iterate the same
# number of times and every assertion sees the same calls.
echo "sleep $*" >> "$STUB_ARGS_LOG.sleep"
case "$1" in
  ''|*[!0-9]*) exec /bin/sleep "$@" ;;
  *) if [ "$1" -ge 1 ] && [ "$1" -le 5 ]; then exec /bin/sleep 0.05; else exec /bin/sleep "$@"; fi ;;
esac
EOF
chmod +x "$TMP/bin/"*
export PATH="$TMP/bin:$PATH"
export PISOT_NODE_NAME=test PISOT_SRC="$TMP/src" PISOT_DATA="$TMP/data"
export PISOT_POST=off   # section 5 tests it
export PISOT_POWEROFF_WHEN_DONE=0 PISOT_T_MIN=12 PISOT_T_MAX=12
export PISOT_S3_QUEUE="s3://bucket/queue/t12-13" PISOT_SHARD=""

run_node() { # extra env assignments...
  : > "$STUB_ARGS_LOG"; rm -f "$TMP/data/job_done" "$TMP/data/speculative/"*/job_done "$STUB_ARGS_LOG.strays"
  env "$@" bash "$ROOT/cluster/node/run.sh" >"$TMP/run.log" 2>&1
  echo "exit=$?"
}

fail() { echo "FAIL: $*" >&2; cat "$TMP/run.log" >&2; cat "$STUB_ARGS_LOG" >&2; exit 1; }

# Helpers of section 5, used by sections 5 to 13 (so by parts 2 and 3).
RUNS="$STUB_ARGS_LOG.runs"
post_node() { rm -f "$RUNS"; run_node PISOT_NTFY_TOPIC=on PISOT_STARTUP_BENCH=0 PISOT_IDLE_GRACE_SEC=60 "$@"; }
starts() { grep -c "^$1 " "$RUNS" 2>/dev/null || true; }
fresh() { rm -rf "$TMP/data/post_passed" "$TMP/data/speculative/"post-*; }

# The sections run in three parts so CI can put them in different jobs (the dead `sleep`s in
# run.sh are shortened by the sleep stub above): `bash test_run.sh 1` runs sections 1 to 3h,
# `2` runs sections 4 to 6, `3` runs sections 7 to 13, and no argument (or `all`) runs all of them,
# in this order, as before. Nothing is left out: a part is only a function wrapped around its sections.

part1() {
# 1. Default is proof: queue is passed, no isolation.
run_node | grep -q 'exit=0' || fail "proof run did not exit 0"
grep -q -- '--s3-queue' "$STUB_ARGS_LOG" || fail "proof run lost --s3-queue"
grep -q -- '--ckpt-dir' "$STUB_ARGS_LOG" && fail "proof run must not use --ckpt-dir"
grep -q -- "$TMP/data/q_search_results.jsonl" "$STUB_ARGS_LOG" || fail "proof results file wrong"

# 2. Speculative without a run id is refused.
run_node PISOT_MODE=speculative | grep -q 'exit=2' || fail "speculative without run id must exit 2"

# 3. Speculative is isolated: its own folder, and its own queue under the run id.
run_node PISOT_MODE=speculative PISOT_SPECULATIVE_RUN_ID=bench-a | grep -q 'exit=0' || fail "speculative run did not exit 0"
grep -qx -- 's3://bucket/queue/t12-13/test-runs/bench-a' "$STUB_ARGS_LOG" || fail "speculative run is not on its test queue"
grep -qx -- 's3://bucket/queue/t12-13' "$STUB_ARGS_LOG" && fail "speculative run must not use the proof queue"
grep -qx -- '--test-run' "$STUB_ARGS_LOG" || fail "speculative run lost --test-run"
grep -q -- "--ckpt-dir" "$STUB_ARGS_LOG" || fail "speculative run lost --ckpt-dir"
grep -q -- "$TMP/data/speculative/bench-a/ckpt" "$STUB_ARGS_LOG" || fail "speculative ckpt namespace wrong"
grep -q -- "$TMP/data/speculative/bench-a/results.jsonl" "$STUB_ARGS_LOG" || fail "speculative results namespace wrong"
[ -d "$TMP/data/speculative/bench-a/ckpt" ] || fail "speculative ckpt dir not created"

SPEC="$TMP/data/speculative/bench-a"
[ -f "$SPEC/job_done" ] || fail "speculative job_done is not in the run's folder"
[ -f "$TMP/data/job_done" ] && fail "speculative run marked the proof job done"
# The environment the worker and the status feed get.
has_env() { grep -qxF -- "$1" "$STUB_ARGS_LOG.env" || fail "worker environment lacks $1"; }
has_env PISOT_RUN_MODE=speculative
has_env PISOT_TEST_RUN_ID=bench-a
has_env "PISOT_TEST_DIR=$SPEC"
has_env PISOT_TEST_QUEUE=s3://bucket/queue/t12-13/test-runs/bench-a
has_env "PISOT_SHADOW_LEDGER_PATH=$SPEC/shadow_ledger.jsonl"

# 3b. PISOT_TEST_SHARED=0 runs alone, with no queue at all.
run_node PISOT_MODE=speculative PISOT_SPECULATIVE_RUN_ID=solo PISOT_TEST_SHARED=0 | grep -q 'exit=0' || fail "solo run did not exit 0"
grep -q -- '--s3-queue' "$STUB_ARGS_LOG" && fail "solo run must have no queue"

# 3c. The mode decides the label: proof work is never tagged as a test, and
# leftover test settings in node.env do not reach a proof run.
run_node PISOT_RUN_MODE=test PISOT_TEST_DIR=/x PISOT_TEST_RUN_ID=x | grep -q 'exit=0' || fail "proof run did not exit 0"
has_env PISOT_RUN_MODE=proof
grep -q '^PISOT_TEST_' "$STUB_ARGS_LOG.env" && fail "test settings leaked into a proof run"

# 3d. A run id that could leave its folder or queue is refused.
for bad in ../x a/b .hidden 'a b' "$(printf 'x%.0s' $(seq 65))"; do
  run_node PISOT_MODE=speculative PISOT_SPECULATIVE_RUN_ID="$bad" | grep -q 'exit=2' || fail "run id '$bad' must exit 2"
done

# 3e. A run that fails, is stopped or goes idle says so in its folder, so the
# dashboard can drop its row; starting again clears that. Proof runs never do.
for pair in 1:failed 75:stopped 76:idle; do
  run_node PISOT_MODE=speculative PISOT_SPECULATIVE_RUN_ID=bench-a STUB_WORKER_RC="${pair%%:*}" \
    PISOT_POWEROFF_WHEN_IDLE=0 >/dev/null
  [ "$(cat "$SPEC/ended" 2>/dev/null)" = "${pair##*:}" ] || fail "worker exit ${pair%%:*} did not end the test run"
done
run_node PISOT_MODE=speculative PISOT_SPECULATIVE_RUN_ID=bench-a >/dev/null
[ -f "$SPEC/ended" ] && fail "a restarted test run still says it ended"
run_node STUB_WORKER_RC=75 >/dev/null
[ -n "$(find "$TMP/data" -name ended)" ] && fail "a proof run wrote a test run's end marker"

# 3e2. Worker exit 79: cells were dropped after repeated errors, so the job is not finished. No job_done mark,
# and not announced as done. On its own the node ends as stopped (75), as a job it says 79 so the loop leaves it alone.
run_node STUB_WORKER_RC=79 PISOT_POWEROFF_WHEN_IDLE=0 | grep -q 'exit=75' || fail "worker exit 79 must end as stopped (75) on a node of its own"
[ -f "$TMP/data/job_done" ] && fail "cells were dropped but the node marked the job done"
run_node STUB_WORKER_RC=79 PISOT_POWEROFF_WHEN_IDLE=0 PISOT_JOB_ID=q1 | grep -q 'exit=79' || fail "worker exit 79 must reach the job loop as 79"
[ -f "$TMP/data/job_done" ] && fail "cells were dropped but the job was marked done"
run_node STUB_WORKER_RC=79 PISOT_POWEROFF_WHEN_IDLE=1 PISOT_IDLE_GRACE_SEC=0 | grep -q 'exit=0' || fail "worker exit 79 with the power-off on must end after the grace period"
[ -f "$TMP/data/job_done" ] && fail "cells were dropped but the node marked the job done before powering off"

# 3f. A checker run: survivors go to the verifier, no search and no queue. Proof runs ignore it.
run_node PISOT_MODE=speculative PISOT_SPECULATIVE_RUN_ID=chk PISOT_TEST_SURVIVORS=a/b.jsonl PISOT_T_MAX=0 |
  grep -q 'exit=0' || fail "checker run did not exit 0"
for want in check_run.py a/b.jsonl "$TMP/data/speculative/chk"; do
  grep -qx -- "$want" "$STUB_ARGS_LOG" || fail "checker run lacks $want"
done
grep -q -- 'worker.py\|--s3-queue' "$STUB_ARGS_LOG" && fail "a checker run must not search or use a queue"
has_env PISOT_TEST_KIND=verification
run_node PISOT_TEST_SURVIVORS=a/b.jsonl | grep -q 'exit=0' || fail "proof run did not exit 0"
grep -q 'check_run.py' "$STUB_ARGS_LOG" && fail "a proof run became a checker run"
rm -f "$STUB_ARGS_LOG.runs"
run_node PISOT_MODE=speculative PISOT_SPECULATIVE_RUN_ID=chk2 PISOT_TEST_SURVIVORS=a/b.jsonl PISOT_POWEROFF_WHEN_DONE=1 \
  PISOT_IDLE_GRACE_SEC=60 PISOT_NTFY_TOPIC=on >/dev/null
grep -q 'survivors from b.jsonl checked' "$STUB_ARGS_LOG.runs" || fail "a checker run's notice must not speak of lines"

# 3f1. PISOT_ASTRA_WALK belongs to proof work: defaults to fast in proof mode, honours python rollback, and never reaches a test run.
run_node | grep -q 'exit=0' || fail "proof run with default PISOT_ASTRA_WALK did not exit 0"
has_env PISOT_ASTRA_WALK=fast
run_node PISOT_ASTRA_WALK=python | grep -q 'exit=0' || fail "proof run with PISOT_ASTRA_WALK=python did not exit 0"
has_env PISOT_ASTRA_WALK=python
run_node PISOT_ASTRA_WALK=fast | grep -q 'exit=0' || fail "proof run with PISOT_ASTRA_WALK=fast did not exit 0"
has_env PISOT_ASTRA_WALK=fast
run_node PISOT_ASTRA_WALK=fast PISOT_MODE=speculative PISOT_SPECULATIVE_RUN_ID=aw | grep -q 'exit=0' || fail "test run with PISOT_ASTRA_WALK in node.env did not exit 0"
grep -q '^PISOT_ASTRA_WALK=' "$STUB_ARGS_LOG.env" && fail "a test run got the proof path's walk setting"

# 3f2. A recheck run: saved certificates go to the exact checker, no search, no queue, one node.
# Off unless PISOT_TEST_RECHECK is set; a proof run ignores it; it cannot be mixed with other test kinds.
run_node PISOT_MODE=speculative PISOT_SPECULATIVE_RUN_ID=rck PISOT_TEST_RECHECK=t14cuts2/out/root |
  grep -q 'exit=0' || fail "recheck run did not exit 0"
for want in recheck_run.py "$TMP/data/recheck_inputs/t14cuts2/out/root" "$TMP/data/speculative/rck"; do
  grep -qx -- "$want" "$STUB_ARGS_LOG" || fail "recheck run lacks $want"
done
grep -qxE -- 'worker.py|check_run.py|--s3-queue|--survivors' "$STUB_ARGS_LOG" && fail "a recheck run must not search, check survivors or use a queue"
has_env PISOT_TEST_KIND=verification
for bad in PISOT_TEST_RECHECK=/etc PISOT_TEST_RECHECK=a/../b 'PISOT_TEST_RECHECK=a;b'; do
  rm -f "$STUB_ARGS_LOG"
  run_node PISOT_MODE=speculative PISOT_SPECULATIVE_RUN_ID=rck-bad "$bad" | grep -q 'exit=2' || fail "recheck run took $bad"
  grep -q 'recheck_run.py' "$STUB_ARGS_LOG" 2>/dev/null && fail "recheck run started with $bad"
done
for other in PISOT_TEST_SURVIVORS=a/b.jsonl PISOT_TEST_CERTS=/home/me/x PISOT_TEST_PROGRAM=analysis/x.py PISOT_TEST_CELLS=B13.1.7 PISOT_TEST_VERIFIER=main; do
  rm -f "$STUB_ARGS_LOG"
  run_node PISOT_MODE=speculative PISOT_SPECULATIVE_RUN_ID=rck-mix PISOT_TEST_RECHECK=t14cuts2/out/root "$other" | grep -q 'exit=2' \
    || fail "recheck run mixed with $other"
  grep -q 'recheck_run.py' "$STUB_ARGS_LOG" 2>/dev/null && fail "recheck run started together with $other"
done
rm -f "$STUB_ARGS_LOG"
run_node PISOT_TEST_RECHECK=t14cuts2/out/root | grep -q 'exit=0' || fail "proof run with a recheck setting did not exit 0"
grep -q 'recheck_run.py' "$STUB_ARGS_LOG" && fail "a proof run became a recheck run"
rm -f "$STUB_ARGS_LOG.runs"
run_node PISOT_MODE=speculative PISOT_SPECULATIVE_RUN_ID=rck2 PISOT_TEST_RECHECK=t14cuts2/out/root PISOT_POWEROFF_WHEN_DONE=1 \
  PISOT_IDLE_GRACE_SEC=60 PISOT_NTFY_TOPIC=on >/dev/null
grep -q 'certificates in root rechecked' "$STUB_ARGS_LOG.runs" || fail "a recheck run's notice must not speak of lines"

# 3g. A test run ends with a report in its folder. Test settings from test.sh
# (PISOT_TEST_OVERLAY) go away before the machine powers off, so it starts normally.
OVL="$TMP/test.env"; echo x > "$OVL"; echo '{"cum_usd": 0.5}' > "$TMP/data/cost_state.json"
run_node PISOT_MODE=speculative PISOT_SPECULATIVE_RUN_ID=rep PISOT_TEST_OVERLAY="$OVL" \
  PISOT_POWEROFF_WHEN_DONE=1 PISOT_IDLE_GRACE_SEC=0 | grep -q 'exit=0' || fail "test run with power-off did not exit 0"
grep -q 'test_run_report.py' "$STUB_ARGS_LOG" || fail "no report for a finished test run"
[ -f "$TMP/data/speculative/rep/report.md" ] || fail "the report is not in the run's folder"
grep -qx 'sudo poweroff' "$STUB_ARGS_LOG.runs" || fail "the finished test run did not power off"
[ -e "$OVL" ] && fail "test settings were left for the next start"
[ -f "$TMP/data/speculative/rep/test.env.used" ] || fail "the used test settings are not kept with the run"
grep -q 0.5 "$TMP/data/speculative/rep/cost_start.json" 2>/dev/null || fail "no starting cost for the report"
echo x > "$OVL"; rm -f "$STUB_ARGS_LOG.runs"
run_node PISOT_MODE=speculative PISOT_SPECULATIVE_RUN_ID=rep2 PISOT_TEST_OVERLAY="$OVL" STUB_WORKER_RC=75 >/dev/null
[ -e "$OVL" ] || fail "a stopped test run must keep its settings, to resume"
grep -q 'test_run_report.py' "$STUB_ARGS_LOG" || fail "no report for a stopped test run"
run_node STUB_WORKER_RC=0 >/dev/null
grep -q 'test_run_report.py' "$STUB_ARGS_LOG" && fail "a proof run wrote a test report"
rm -f "$OVL"

}

part2() {
# 4. Unknown mode is refused.
run_node PISOT_MODE=bogus | grep -q 'exit=2' || fail "unknown mode must exit 2"

# 5. Power-on self-test: fast by default on proof nodes; once per boot and version, before the
# work, as a private test run; a wrong answer or a crash means no work at all.
post_node >/dev/null
[ "$(starts speculative)" = 0 ] || fail "a self-test ran with PISOT_POST=off"
post_node PISOT_POST= >/dev/null
[ "$(starts speculative)" = 0 ] || fail "PISOT_POST unset must default to off"
fresh; post_node PISOT_POST= PISOT_MODE=speculative PISOT_SPECULATIVE_RUN_ID=bench-a >/dev/null
[ "$(grep -c 'kind=post-' "$RUNS")" = 0 ] || fail "a test-run node must not self-test unless asked"
post_node PISOT_POST=fast | grep -q 'exit=0' || fail "fast self-test: node did not finish"
[ "$(grep -E '^(proof|speculative) ' "$RUNS")" = "speculative t=8-9 caps=certified kind=post-fast queue=
proof t=12-12 caps= kind= queue=" ] || fail "fast self-test must run t=8-9 alone, then the proof work"
ls "$TMP/data/speculative/"post-fast-test-*/passed >/dev/null 2>&1 || fail "passed self-test left no marker"
grep -q self_test "$RUNS" && fail "a passed self-test must send no failure notice"
post_node PISOT_POST=fast >/dev/null
[ "$(starts speculative)" = 0 ] || fail "self-test ran twice in one boot"
post_node PISOT_POST=long >/dev/null
grep -qx 'speculative t=8-10 caps=none kind=post-long queue=' "$RUNS" || fail "long self-test must cover every cell of t=8-10"
[ "$(ls -d "$TMP/data/speculative/"post-* | wc -l)" = 1 ] || fail "older passed self-tests were not cleaned up"
post_node PISOT_POST=long PISOT_POST_T_MAX=9 >/dev/null
grep -qx 'speculative t=8-9 caps=none kind=post-long queue=' "$RUNS" || fail "PISOT_POST_T_MAX was ignored"
post_node PISOT_POST=long PISOT_POST_T_MAX=x | grep -q 'exit=2' || fail "bad PISOT_POST_T_MAX must exit 2"
for bad in STUB_WRONG=1 STUB_TEST_RC=1; do
  fresh; post_node PISOT_POST=fast "$bad" | grep -q 'exit=0' || fail "$bad: failed self-test must end in the grace period"
  [ "$(starts proof)" = 0 ] || fail "$bad: proof work started after a failed self-test"
  [ -f "$TMP/data/post_passed" ] && fail "$bad: a failed self-test was recorded as passed"
  grep -q 'headline self-test failed' "$RUNS" || fail "$bad: no failure notice"
  grep -qx 'sudo poweroff' "$RUNS" || fail "$bad: the node did not power off after the grace period"
done
fresh; post_node PISOT_POST=fast STUB_TEST_RC=75 | grep -q 'exit=75' || fail "a stopped self-test must exit 75"
[ "$(starts proof)" = 0 ] || fail "proof work started after a stop request"
grep -q 'headline self-test failed' "$RUNS" && fail "a stopped self-test is not a failed one"
fresh; post_node PISOT_POST=bogus | grep -q 'exit=2' || fail "unknown PISOT_POST must exit 2"

# 6. Off x86-64 (Oracle Arm) proof work waits for the parity test; test runs go ahead.
printf '#!/bin/sh\necho "${STUB_UNAME:-x86_64}"\n' > "$TMP/bin/uname"; chmod +x "$TMP/bin/uname"
fresh; run_node PISOT_POST=off STUB_UNAME=aarch64 | grep -q 'exit=2' || fail "proof on aarch64 must exit 2"
grep -q 'parity test' "$TMP/run.log" || fail "the Arm refusal does not say why"
grep -q -- '--s3-queue' "$STUB_ARGS_LOG" && fail "a refused Arm node still started the worker"
fresh; run_node PISOT_POST=off STUB_UNAME=aarch64 PISOT_ALLOW_ARM_PROOF=1 | grep -q 'exit=0' || fail "PISOT_ALLOW_ARM_PROOF=1 must allow proof on aarch64"
fresh; run_node PISOT_POST=off STUB_UNAME=aarch64 PISOT_MODE=speculative PISOT_SPECULATIVE_RUN_ID=arm-a | grep -q 'exit=0' \
  || fail "a test run on aarch64 must go ahead"
fresh; run_node PISOT_POST=off STUB_UNAME=aarch64 PISOT_JOBS=s3://bucket/queue/jobs | grep -q 'exit=0' || fail "an Arm node must be able to take jobs"
grep -q 'job_loop.py$' "$STUB_ARGS_LOG" || fail "an Arm node with PISOT_JOBS did not start the job loop"
fresh; run_node PISOT_POST=off STUB_UNAME=aarch64 PISOT_JOB_ID=p1 | grep -q 'exit=2' || fail "a proof job on aarch64 must exit 2"
grep -q -- '--s3-queue' "$STUB_ARGS_LOG" && fail "a refused proof job still started the worker"
fresh; run_node PISOT_POST=off | grep -q 'exit=0' || fail "proof on x86_64 must still run"

}

part3() {
# Section 6 makes this stub; part 3 may run alone, so it makes it again (the same line).
printf '#!/bin/sh\necho "${STUB_UNAME:-x86_64}"\n' > "$TMP/bin/uname"; chmod +x "$TMP/bin/uname"
# 7. Cost ledger: off unless PISOT_COST_LEDGER is set; when on, the sidecar starts and the
#    activity file says what the machine is doing.
fresh; run_node PISOT_POST=off | grep -q 'exit=0' || fail "ledger off: node did not finish"
grep -q 'cost.py' "$STUB_ARGS_LOG" && fail "the cost ledger started without PISOT_COST_LEDGER"
[ -e "$TMP/data/activity" ] && fail "an activity file was written with the ledger off"
fresh; run_node PISOT_POST=off PISOT_COST_LEDGER=local PISOT_HOURLY_USD=0.5 | grep -q 'exit=0' || fail "ledger on: node did not finish"
grep -qx 'watch' "$STUB_ARGS_LOG" && grep -qx -- '--hourly-usd' "$STUB_ARGS_LOG" || fail "the ledger sidecar was not started with its arguments"
[ "$(cat "$TMP/data/activity")" = "proof" ] || fail "a plain proof run must be labelled proof, not $(cat "$TMP/data/activity")"
fresh; run_node PISOT_POST=off PISOT_COST_LEDGER=local PISOT_JOB_ID=bench-1 | grep -q 'exit=0' || fail "ledger on, job: node did not finish"
[ "$(cat "$TMP/data/activity")" = "proof:bench-1" ] || fail "a proof job must be labelled proof:<job>"
fresh; run_node PISOT_POST=off PISOT_COST_LEDGER=local PISOT_MODE=speculative PISOT_SPECULATIVE_RUN_ID=run-a | grep -q 'exit=0' || fail "ledger on, test: node did not finish"
[ "$(cat "$TMP/data/activity")" = "test:run-a" ] || fail "a test run must be labelled test:<run>, not $(cat "$TMP/data/activity")"

# 7b. Spend on a fresh disk (docs/ORACLE.md, "Flex nodes"): only with PISOT_RESTORE_SPEND=1 and no cost_state.json is the
#     node's own last status feed read, BEFORE the status sidecar starts. A node that has the file, or is not flex, reads nothing.
URI=s3://bucket/status_x.json; CS="$TMP/data/cost_state.json"; REST="$STUB_ARGS_LOG.restore"
fresh; rm -f "$CS" "$REST"; run_node PISOT_POST=off PISOT_STATUS_S3_URI=$URI | grep -q 'exit=0' || fail "restore off: node did not finish"
[ -e "$REST" ] && fail "the spend was looked up without PISOT_RESTORE_SPEND"
fresh; echo '{"cum_usd": 3}' > "$CS"; rm -f "$REST"; run_node PISOT_POST=off PISOT_STATUS_S3_URI=$URI PISOT_RESTORE_SPEND=1 | grep -q 'exit=0' || fail "restore, file there: node did not finish"
[ -e "$REST" ] && fail "a node that has cost_state.json looked up its spend again"
fresh; rm -f "$CS" "$REST"; run_node PISOT_POST=off PISOT_STATUS_S3_URI=$URI PISOT_RESTORE_SPEND=1 | grep -q 'exit=0' || fail "restore, file missing: node did not finish"
grep -q -- "--uri $URI --cost-state $CS" "$REST" || fail "the spend was not looked up from the node's own feed: $(cat "$REST" 2>/dev/null)"
grep -q 'watch_status.py' "$STUB_ARGS_LOG" || fail "after a restored spend the status feed must start"
# the feed cannot be read at first, then can: retried, then it goes on as a node that restored its spend
RUNS="$STUB_ARGS_LOG.runs"; SEQ="$TMP/restore.seq"
fresh; rm -f "$CS" "$REST"; printf '4\n4\n0\n' > "$SEQ"
run_node PISOT_POST=off PISOT_STATUS_S3_URI=$URI PISOT_RESTORE_SPEND=1 PISOT_RESTORE_RETRY_SEC=1 PISOT_RESTORE_WAIT_SEC=20 STUB_RESTORE_SEQ="$SEQ" | grep -q 'exit=0' || fail "restore, readable on the 3rd try: node did not finish"
[ "$(grep -c . "$REST")" = 3 ] || fail "the spend should be asked for 3 times, not $(grep -c . "$REST")"
grep -q 'watch_status.py' "$STUB_ARGS_LOG" || fail "after a later successful read the status feed must start"
grep -q 'spend unreadable' "$RUNS" 2>/dev/null && fail "a node that could read its spend on a later try was powered off"
# never readable: after the bounded wait, one alert and the normal power-off; no worker, no feed over the old one, no cost file
fresh; rm -f "$CS" "$REST" "$TMP/data/cost_state.unrestored.json"; : > "$RUNS"; rm -f "$STUB_ARGS_LOG.order"
run_node PISOT_POST=off PISOT_STATUS_S3_URI=$URI PISOT_RESTORE_SPEND=1 PISOT_RESTORE_RETRY_SEC=1 PISOT_RESTORE_WAIT_SEC=3 PISOT_BUDGET_USD=5 PISOT_MACHINE_TYPE=x STUB_RESTORE_RC=4 | grep -q 'exit=0' || fail "unreadable spend: the node did not end by itself"
grep -q 'could not be read' "$TMP/run.log" || fail "an unreadable feed was not reported"
[ "$(grep -c . "$REST")" -ge 2 ] || fail "an unreadable feed was not retried"
grep -q 'headline spend unreadable' "$RUNS" || fail "an unreadable feed sent no alert"
grep -qx 'sudo poweroff' "$RUNS" || fail "a node whose spend could not be read did not power off"
grep -q 'worker_start' "$STUB_ARGS_LOG.order" 2>/dev/null && fail "a node whose spend could not be read started a worker"
grep -q 'watch_status.py' "$STUB_ARGS_LOG" && fail "a node whose spend could not be read published a status feed over the old one"
[ -e "$CS" ] && fail "the real cost file was written although the spend was unknown"
grep -q -- 'cost_state.unrestored.json' "$STUB_ARGS_LOG" || fail "the budget guard must use the side file while the spend is unknown"

# 8. Stray guard: a test run does not start a second worker on top of a copy started by hand.
#    Test runs only; on by default; PISOT_STRAY_GUARD=0 turns it off. A check that fails lets
#    the run start. A job node stops with 77; a service start waits for the other copy to end.
SPEC_ARGS=(PISOT_POST=off PISOT_MODE=speculative PISOT_SPECULATIVE_RUN_ID=bench-a PISOT_STRAY_POLL=1)
started() { grep -qx -- '--test-run' "$STUB_ARGS_LOG"; }
fresh; run_node "${SPEC_ARGS[@]}" | grep -q 'exit=0' || fail "no stray: the run did not finish"
started || fail "no stray: the worker did not start"
grep -q 'stray guard: no other copy of bench-a' "$TMP/run.log" || fail "the guard did not say it checked"
grep -q -- '--run-id bench-a' "$STUB_ARGS_LOG.strays" || fail "the guard did not look for this run id"
fresh; run_node "${SPEC_ARGS[@]}" PISOT_JOB_ID=job-1 STUB_STRAYS=9999 | grep -q 'exit=77' || fail "a job node with a stray must exit 77"
started && fail "a job node started a second worker on top of a stray"
grep -q 'another copy of bench-a is running, started outside the harness' "$TMP/run.log" || fail "the refusal did not say why"
[ -f "$TMP/data/speculative/bench-a/ended" ] && fail "a refused start must not mark the stray's run as ended"
fresh; run_node "${SPEC_ARGS[@]}" STUB_STRAYS=2 | grep -q 'exit=0' || fail "a service start did not go on once the stray ended"
started || fail "the worker did not start after the stray ended"
grep -q 'waiting for it to end' "$TMP/run.log" || grep -q 'the other copy of bench-a ended after' "$TMP/run.log" || fail "the wait was not reported"
[ "$(grep -c '^check ' "$STUB_ARGS_LOG.strays")" = 3 ] || fail "expected 2 checks that found it and 1 that did not"
fresh; run_node "${SPEC_ARGS[@]}" STUB_STRAYS=9999 PISOT_STRAY_GUARD=0 | grep -q 'exit=0' || fail "PISOT_STRAY_GUARD=0 must start anyway"
started || fail "PISOT_STRAY_GUARD=0 did not start the worker"
[ -e "$STUB_ARGS_LOG.strays" ] && fail "the guard looked for strays while switched off"
fresh; run_node "${SPEC_ARGS[@]}" STUB_STRAYS_RC=3 | grep -q 'exit=0' || fail "a failing check must let the run start"
grep -q 'could not check (status 3); starting anyway' "$TMP/run.log" || fail "a failing check was not reported"
fresh; run_node PISOT_POST=off STUB_STRAYS=9999 | grep -q 'exit=0' || fail "the guard held back a proof run"
[ -e "$STUB_ARGS_LOG.strays" ] && fail "the guard looked for strays on a proof run"

# 9. AWS library: on by default; PISOT_AWS_LIB=0 turns it off. The worker gets the folder the
#    installer names. A test run can choose for itself, and a failed install goes on with the aws command.
lib_run() { rm -f "$STUB_ARGS_LOG.awslib" "$STUB_ARGS_LOG.env"; fresh; run_node PISOT_POST=off "$@" | grep -q 'exit=0' || fail "library run ($*) did not exit 0"; }
got_lib() { grep -qx 'PISOT_AWS_LIB_DIR=/lib/x' "$STUB_ARGS_LOG.env"; }
lib_run STUB_LIB=/lib/x PISOT_AWS_LIB=0 PISOT_AWS_LIB_DIR=/stale
[ -e "$STUB_ARGS_LOG.awslib" ] && fail "the library was installed while switched off"
grep -q 'PISOT_AWS_LIB_DIR' "$STUB_ARGS_LOG.env" && fail "the worker got a library folder while switched off"
lib_run STUB_LIB=/lib/x
got_lib || fail "default PISOT_AWS_LIB=1: the worker did not get the folder"
grep -q -- "--root $TMP/data/../aws_lib" "$STUB_ARGS_LOG.awslib" || fail "the library is not beside the data folder"
grep -q 'aws library: /lib/x' "$TMP/run.log" || fail "the library in use was not logged"
lib_run PISOT_AWS_LIB=1
grep -q 'PISOT_AWS_LIB_DIR' "$STUB_ARGS_LOG.env" && fail "a failed install still named a folder"
grep -q 'aws library: not available, using the aws command' "$TMP/run.log" || fail "a failed install was not logged"
SPEC_LIB=(STUB_LIB=/lib/x PISOT_MODE=speculative PISOT_SPECULATIVE_RUN_ID=bench-a)
lib_run "${SPEC_LIB[@]}" PISOT_AWS_LIB=0 PISOT_TEST_AWS_LIB=1
got_lib || fail "PISOT_TEST_AWS_LIB=1 did not turn the library on for a test run"
lib_run "${SPEC_LIB[@]}" PISOT_AWS_LIB=1 PISOT_TEST_AWS_LIB=0
got_lib && fail "PISOT_TEST_AWS_LIB=0 did not turn the library off for a test run"
lib_run STUB_LIB=/lib/x PISOT_AWS_LIB=0 PISOT_TEST_AWS_LIB=1
got_lib && fail "PISOT_TEST_AWS_LIB must not change proof work"

# 10. Startup notice: benchmark defaults off, only runs for worker.py when enabled, and the
#     started HTTP post runs in the background without blocking worker launch.
fresh
touch "$TMP/src/muse-resume/pipeline/enum_q"; chmod +x "$TMP/src/muse-resume/pipeline/enum_q"
rm -f "$STUB_ARGS_LOG.bench" "$STUB_ARGS_LOG.order" "$STUB_ARGS_LOG.runs" "$TMP/data/started_notified"
run_node PISOT_POST=off PISOT_NTFY_TOPIC=on | grep -q 'exit=0' || fail "notice default: did not exit 0"
[ -e "$STUB_ARGS_LOG.bench" ] && fail "startup_bench.py ran with PISOT_STARTUP_BENCH unset"
grep -q 'pisot_ntfy.py started ' "$STUB_ARGS_LOG.runs" || fail "started notice missing with bench off"
rm -f "$STUB_ARGS_LOG.bench" "$STUB_ARGS_LOG.order" "$STUB_ARGS_LOG.runs" "$TMP/data/started_notified"
run_node PISOT_POST=off PISOT_NTFY_TOPIC=on PISOT_STARTUP_BENCH=1 | grep -q 'exit=0' || fail "notice bench=1: did not exit 0"
[ -s "$STUB_ARGS_LOG.bench" ] || fail "startup_bench.py did not run for worker.py when PISOT_STARTUP_BENCH=1"
rm -f "$STUB_ARGS_LOG.bench" "$STUB_ARGS_LOG.order" "$STUB_ARGS_LOG.runs" "$TMP/data/started_notified"
run_node PISOT_POST=off PISOT_NTFY_TOPIC=on PISOT_STARTUP_BENCH=1 PISOT_MODE=speculative PISOT_SPECULATIVE_RUN_ID=chk-1 PISOT_TEST_SURVIVORS=s.jsonl | grep -q 'exit=0' || fail "notice check_run: did not exit 0"
[ -e "$STUB_ARGS_LOG.bench" ] && fail "startup_bench.py must not run for check_run.py"
rm -f "$STUB_ARGS_LOG.bench" "$STUB_ARGS_LOG.order" "$STUB_ARGS_LOG.runs" "$TMP/data/started_notified"
run_node PISOT_POST=off PISOT_NTFY_TOPIC=on STUB_NTFY_DELAY=0.4 | grep -q 'exit=0' || fail "notice async: did not exit 0"
[ "$(head -n 1 "$STUB_ARGS_LOG.order")" = "worker_start" ] || fail "worker waited for slow started notice"
grep -qx 'notice_done' "$STUB_ARGS_LOG.order" || fail "run.sh exited without waiting for started notice"

# 11. Startup tracing and test-only toggles (PISOT_TEST_WINDOW, PISOT_TEST_STARTUP_BENCH).
fresh; run_node PISOT_POST=off PISOT_MODE=speculative PISOT_SPECULATIVE_RUN_ID=win-a PISOT_TEST_WINDOW=8 | grep -q 'exit=0' || fail "PISOT_TEST_WINDOW=8 did not exit 0"
grep -qx '8' "$STUB_ARGS_LOG" || fail "worker did not receive --window 8"
grep -q '\[startup\] phase=aws_lib sec=' "$TMP/run.log" || fail "missing [startup] aws_lib marker"
grep -q '\[startup\] phase=self_test sec=.* note=off' "$TMP/run.log" || fail "missing [startup] self_test marker"
fresh; run_node PISOT_POST=off PISOT_MODE=speculative PISOT_SPECULATIVE_RUN_ID=win-bad PISOT_TEST_WINDOW=999 | grep -q 'exit=2' || fail "out-of-range PISOT_TEST_WINDOW must exit 2"
fresh; run_node PISOT_POST=off PISOT_WINDOW=4 PISOT_TEST_WINDOW=8 | grep -q 'exit=0' || fail "proof run with PISOT_TEST_WINDOW failed"
grep -qx '8' "$STUB_ARGS_LOG" && fail "PISOT_TEST_WINDOW must not change proof work"

# 11b. PISOT_TEST_SHARE_LONG_SEC: a test run sets the worker's PISOT_SHARE_LONG_SEC; proof work never does.
fresh; run_node PISOT_POST=off PISOT_MODE=speculative PISOT_SPECULATIVE_RUN_ID=sl-a PISOT_TEST_SHARE_LONG_SEC=10 | grep -q 'exit=0' || fail "PISOT_TEST_SHARE_LONG_SEC=10 did not exit 0"
grep -qx 'PISOT_SHARE_LONG_SEC=10' "$STUB_ARGS_LOG.env" || fail "worker did not receive PISOT_SHARE_LONG_SEC=10"
fresh; run_node PISOT_POST=off PISOT_MODE=speculative PISOT_SPECULATIVE_RUN_ID=sl-b PISOT_SHARE_LONG_SEC=30 PISOT_TEST_SHARE_LONG_SEC=0 | grep -q 'exit=0' || fail "PISOT_TEST_SHARE_LONG_SEC=0 did not exit 0"
grep -qx 'PISOT_SHARE_LONG_SEC=0' "$STUB_ARGS_LOG.env" || fail "a test value of 0 must replace the node's own setting"
fresh; run_node PISOT_POST=off PISOT_MODE=speculative PISOT_SPECULATIVE_RUN_ID=sl-c PISOT_TEST_SHARE_LONG_SEC=2.5 | grep -q 'exit=0' || fail "PISOT_TEST_SHARE_LONG_SEC=2.5 did not exit 0"
grep -qx 'PISOT_SHARE_LONG_SEC=2.5' "$STUB_ARGS_LOG.env" || fail "worker did not receive PISOT_SHARE_LONG_SEC=2.5"
for bad in 601 abc -3 1.2.3 .5; do
  fresh; run_node PISOT_POST=off PISOT_MODE=speculative PISOT_SPECULATIVE_RUN_ID=sl-bad PISOT_TEST_SHARE_LONG_SEC=$bad | grep -q 'exit=2' || fail "PISOT_TEST_SHARE_LONG_SEC=$bad must exit 2"
done
fresh; run_node PISOT_POST=off PISOT_TEST_SHARE_LONG_SEC=10 | grep -q 'exit=0' || fail "proof run with PISOT_TEST_SHARE_LONG_SEC failed"
grep -q '^PISOT_SHARE_LONG_SEC=' "$STUB_ARGS_LOG.env" && fail "PISOT_TEST_SHARE_LONG_SEC must not change proof work"

# 11c. Flowline 1/4: PISOT_TEST_SHARE_FANOUT and PISOT_TEST_SHARE_LOW_WATER (test runs only).
fresh; run_node PISOT_POST=off PISOT_MODE=speculative PISOT_SPECULATIVE_RUN_ID=fl1-a PISOT_TEST_SHARE_FANOUT=4 PISOT_TEST_SHARE_LOW_WATER=16 | grep -q 'exit=0' || fail "Flowline 1 settings did not exit 0"
grep -qx 'PISOT_SHARE_FANOUT=4' "$STUB_ARGS_LOG.env" || fail "worker did not receive PISOT_SHARE_FANOUT=4"
grep -qx 'PISOT_SHARE_LOW_WATER=16' "$STUB_ARGS_LOG.env" || fail "worker did not receive PISOT_SHARE_LOW_WATER=16"
fresh; run_node PISOT_POST=off PISOT_MODE=speculative PISOT_SPECULATIVE_RUN_ID=fl1-bad1 PISOT_TEST_SHARE_FANOUT=17 | grep -q 'exit=2' || fail "PISOT_TEST_SHARE_FANOUT=17 must exit 2"
fresh; run_node PISOT_POST=off PISOT_MODE=speculative PISOT_SPECULATIVE_RUN_ID=fl1-bad2 PISOT_TEST_SHARE_LOW_WATER=129 | grep -q 'exit=2' || fail "PISOT_TEST_SHARE_LOW_WATER=129 must exit 2"
fresh; run_node PISOT_POST=off PISOT_TEST_SHARE_FANOUT=4 PISOT_TEST_SHARE_LOW_WATER=16 | grep -q 'exit=0' || fail "proof run with Flowline 1 settings failed"
grep -qE '^PISOT_SHARE_(FANOUT|LOW_WATER)=' "$STUB_ARGS_LOG.env" && fail "Flowline 1 test settings must not change proof work"

# 11d. Flowline 2/4: PISOT_TEST_DECOUPLE_CHECK and PISOT_TEST_CHECK_CHUNK_LINES (test runs only).
fresh; run_node PISOT_POST=off PISOT_MODE=speculative PISOT_SPECULATIVE_RUN_ID=fl2-a PISOT_TEST_DECOUPLE_CHECK=1 PISOT_TEST_CHECK_CHUNK_LINES=128 | grep -q 'exit=0' || fail "Flowline 2 settings did not exit 0"
grep -qx 'PISOT_DECOUPLE_CHECK=1' "$STUB_ARGS_LOG.env" || fail "worker did not receive PISOT_DECOUPLE_CHECK=1"
grep -qx 'PISOT_CHECK_CHUNK_LINES=128' "$STUB_ARGS_LOG.env" || fail "worker did not receive PISOT_CHECK_CHUNK_LINES=128"
fresh; run_node PISOT_POST=off PISOT_MODE=speculative PISOT_SPECULATIVE_RUN_ID=fl2-bad1 PISOT_TEST_DECOUPLE_CHECK=2 | grep -q 'exit=2' || fail "PISOT_TEST_DECOUPLE_CHECK=2 must exit 2"
fresh; run_node PISOT_POST=off PISOT_MODE=speculative PISOT_SPECULATIVE_RUN_ID=fl2-bad2 PISOT_TEST_CHECK_CHUNK_LINES=0 | grep -q 'exit=2' || fail "PISOT_TEST_CHECK_CHUNK_LINES=0 must exit 2"
fresh; run_node PISOT_POST=off PISOT_TEST_DECOUPLE_CHECK=1 PISOT_TEST_CHECK_CHUNK_LINES=128 | grep -q 'exit=0' || fail "proof run with Flowline 2 settings failed"
grep -qE '^PISOT_(DECOUPLE_CHECK|CHECK_CHUNK_LINES)=' "$STUB_ARGS_LOG.env" && fail "Flowline 2 test settings must not change proof work"

# 11e. Flowline 3/4: PISOT_TEST_SPLIT_BIAS_PCT and PISOT_TEST_INIT_E2_GEO (test runs only).
fresh; run_node PISOT_POST=off PISOT_MODE=speculative PISOT_SPECULATIVE_RUN_ID=fl3-a PISOT_TEST_SPLIT_BIAS_PCT=25 PISOT_TEST_INIT_E2_GEO=1 | grep -q 'exit=0' || fail "Flowline 3 settings did not exit 0"
grep -qx 'PISOT_SPLIT_BIAS_PCT=25' "$STUB_ARGS_LOG.env" || fail "worker did not receive PISOT_SPLIT_BIAS_PCT=25"
grep -qx 'PISOT_INIT_E2_GEO=1' "$STUB_ARGS_LOG.env" || fail "worker did not receive PISOT_INIT_E2_GEO=1"
fresh; run_node PISOT_POST=off PISOT_MODE=speculative PISOT_SPECULATIVE_RUN_ID=fl3-bad1 PISOT_TEST_SPLIT_BIAS_PCT=9 | grep -q 'exit=2' || fail "PISOT_TEST_SPLIT_BIAS_PCT=9 must exit 2"
fresh; run_node PISOT_POST=off PISOT_MODE=speculative PISOT_SPECULATIVE_RUN_ID=fl3-bad2 PISOT_TEST_SPLIT_BIAS_PCT=91 | grep -q 'exit=2' || fail "PISOT_TEST_SPLIT_BIAS_PCT=91 must exit 2"
fresh; run_node PISOT_POST=off PISOT_MODE=speculative PISOT_SPECULATIVE_RUN_ID=fl3-bad3 PISOT_TEST_INIT_E2_GEO=2 | grep -q 'exit=2' || fail "PISOT_TEST_INIT_E2_GEO=2 must exit 2"
fresh; run_node PISOT_POST=off PISOT_TEST_SPLIT_BIAS_PCT=25 PISOT_TEST_INIT_E2_GEO=1 | grep -q 'exit=0' || fail "proof run with Flowline 3 settings failed"
grep -qE '^PISOT_(SPLIT_BIAS_PCT|INIT_E2_GEO)=' "$STUB_ARGS_LOG.env" && fail "Flowline 3 test settings must not change proof work"

# 11f. PISOT_TEST_FLOWLINE_ENABLED: umbrella flag for non-sweep Flowline defaults; test runs only.
fresh; run_node PISOT_POST=off PISOT_MODE=speculative PISOT_SPECULATIVE_RUN_ID=fl-on PISOT_WORKERS=32 PISOT_TEST_FLOWLINE_ENABLED=1 | grep -q 'exit=0' || fail "PISOT_TEST_FLOWLINE_ENABLED=1 did not exit 0"
grep -qx 'PISOT_FLOWLINE_ENABLED=1' "$STUB_ARGS_LOG.env" || fail "missing PISOT_FLOWLINE_ENABLED=1"
grep -qx 'PISOT_SHARE_LONG_SEC=5' "$STUB_ARGS_LOG.env" || fail "missing default PISOT_SHARE_LONG_SEC=5"
grep -qx 'PISOT_SHARE_FANOUT=4' "$STUB_ARGS_LOG.env" || fail "missing default PISOT_SHARE_FANOUT=4"
grep -qx 'PISOT_SHARE_LOW_WATER=0' "$STUB_ARGS_LOG.env" || fail "missing default PISOT_SHARE_LOW_WATER=0"
grep -qx 'PISOT_DECOUPLE_CHECK=1' "$STUB_ARGS_LOG.env" || fail "missing default PISOT_DECOUPLE_CHECK=1"
grep -qx 'PISOT_INIT_E2_GEO=1' "$STUB_ARGS_LOG.env" || fail "missing default PISOT_INIT_E2_GEO=1"
grep -q '^PISOT_TEST_PIECE_QUEUE_IO_WORKERS=' "$STUB_ARGS_LOG.env" && fail "plain run should not set piece-queue io workers"
grep -qE '^PISOT_(CHECK_CHUNK_LINES|SPLIT_BIAS_PCT)=' "$STUB_ARGS_LOG.env" && fail "umbrella flag must leave tuning knobs untouched"
grep -q 'flowline enabled:' "$TMP/run.log" || fail "missing flowline enabled startup log"
fresh; run_node PISOT_POST=off PISOT_MODE=speculative PISOT_SPECULATIVE_RUN_ID=fl-pq PISOT_WORKERS=10 PISOT_TEST_FLOWLINE_ENABLED=1 PISOT_TEST_PIECE_QUEUE=dynamo | grep -q 'exit=0' || fail "piece-queue flowline enabled failed"
grep -qx 'PISOT_SHARE_LOW_WATER=0' "$STUB_ARGS_LOG.env" || fail "low-water should default to 0"
grep -qx 'PISOT_TEST_PIECE_QUEUE_SHARE_SEC=5' "$STUB_ARGS_LOG.env" || fail "piece-queue run missing default pq_share_sec=5"
grep -qx 'PISOT_TEST_PIECE_QUEUE_FANOUT=4' "$STUB_ARGS_LOG.env" || fail "piece-queue run missing default pq_fanout=4"
grep -qx 'PISOT_TEST_PIECE_QUEUE_SPLIT_DEPTH=4' "$STUB_ARGS_LOG.env" || fail "piece-queue run missing default pq_split_depth=4"
grep -qx 'PISOT_TEST_PIECE_QUEUE_IO_WORKERS=4' "$STUB_ARGS_LOG.env" || fail "piece-queue run at cap<=25 missing default io_workers=4"
grep -qx 'PISOT_TEST_PIECE_QUEUE_BURST_SEC=60' "$STUB_ARGS_LOG.env" || fail "piece-queue run at cap<=25 missing default pq_burst_sec=60"
fresh; run_node PISOT_POST=off PISOT_MODE=speculative PISOT_SPECULATIVE_RUN_ID=fl-pq100 PISOT_WORKERS=32 PISOT_TEST_FLOWLINE_ENABLED=1 PISOT_TEST_PIECE_QUEUE=dynamo PISOT_TEST_PIECE_QUEUE_TABLE_UNITS=100 | grep -q 'exit=0' || fail "piece-queue cap=100 flowline enabled failed"
grep -qx 'PISOT_TEST_PIECE_QUEUE_IO_WORKERS=4' "$STUB_ARGS_LOG.env" || fail "piece-queue run at cap>=100 missing default io_workers=4"
grep -qx 'PISOT_TEST_PIECE_QUEUE_BURST_SEC=60' "$STUB_ARGS_LOG.env" || fail "piece-queue run at cap>=100 missing default pq_burst_sec=60"
fresh; run_node PISOT_POST=off PISOT_MODE=speculative PISOT_SPECULATIVE_RUN_ID=fl-ovr PISOT_WORKERS=32 PISOT_TEST_FLOWLINE_ENABLED=1 PISOT_TEST_SHARE_LONG_SEC=12 PISOT_TEST_SHARE_FANOUT=0 PISOT_TEST_PIECE_QUEUE=dynamo PISOT_TEST_PIECE_QUEUE_IO_WORKERS=4 | grep -q 'exit=0' || fail "flowline override run failed"
grep -qx 'PISOT_SHARE_LONG_SEC=12' "$STUB_ARGS_LOG.env" || fail "explicit SHARE_LONG_SEC override lost"
grep -qx 'PISOT_SHARE_FANOUT=4' "$STUB_ARGS_LOG.env" && fail "explicit SHARE_FANOUT override was clobbered"
grep -qx 'PISOT_TEST_PIECE_QUEUE_IO_WORKERS=4' "$STUB_ARGS_LOG.env" || fail "explicit IO_WORKERS override lost"
fresh; run_node PISOT_POST=off PISOT_MODE=speculative PISOT_SPECULATIVE_RUN_ID=fl-off PISOT_SHARE_LONG_SEC=30 PISOT_TEST_FLOWLINE_ENABLED=0 | grep -q 'exit=0' || fail "PISOT_TEST_FLOWLINE_ENABLED=0 failed"
grep -qx 'PISOT_FLOWLINE_ENABLED=0' "$STUB_ARGS_LOG.env" || fail "missing PISOT_FLOWLINE_ENABLED=0"
grep -qx 'PISOT_SHARE_LONG_SEC=0' "$STUB_ARGS_LOG.env" || fail "flowline=0 must reset stale PISOT_SHARE_LONG_SEC from node.env"
grep -qx 'PISOT_DECOUPLE_CHECK=0' "$STUB_ARGS_LOG.env" || fail "flowline=0 must reset PISOT_DECOUPLE_CHECK=0"
grep -qx 'PISOT_SPLIT_BIAS_PCT=50' "$STUB_ARGS_LOG.env" || fail "flowline=0 must reset PISOT_SPLIT_BIAS_PCT=50"
fresh; run_node PISOT_POST=off PISOT_MODE=speculative PISOT_SPECULATIVE_RUN_ID=fl-sched PISOT_TEST_CLAIM_ORDER=balanced PISOT_TEST_SPLIT_DEPTH=99 PISOT_TEST_LAZY_CLAIM=1 | grep -q 'exit=0' || fail "scheduling test settings failed"
grep -qx 'PISOT_CLAIM_ORDER=balanced' "$STUB_ARGS_LOG.env" || fail "missing PISOT_CLAIM_ORDER=balanced"
grep -qx 'PISOT_SPLIT_DEPTH=99' "$STUB_ARGS_LOG.env" || fail "missing PISOT_SPLIT_DEPTH=99"
grep -qx 'PISOT_LAZY_CLAIM=1' "$STUB_ARGS_LOG.env" || fail "missing PISOT_LAZY_CLAIM=1"
fresh; run_node PISOT_POST=off PISOT_MODE=speculative PISOT_SPECULATIVE_RUN_ID=fl-badco PISOT_TEST_CLAIM_ORDER=bogus | grep -q 'exit=2' || fail "bad PISOT_TEST_CLAIM_ORDER must exit 2"
fresh; run_node PISOT_POST=off PISOT_MODE=speculative PISOT_SPECULATIVE_RUN_ID=fl-badsd PISOT_TEST_SPLIT_DEPTH=100 | grep -q 'exit=2' || fail "bad PISOT_TEST_SPLIT_DEPTH must exit 2"
fresh; run_node PISOT_POST=off PISOT_TEST_CLAIM_ORDER=balanced PISOT_TEST_SPLIT_DEPTH=99 PISOT_TEST_LAZY_CLAIM=1 | grep -q 'exit=0' || fail "proof run with scheduling settings failed"
grep -qE '^PISOT_(CLAIM_ORDER|SPLIT_DEPTH|LAZY_CLAIM)=' "$STUB_ARGS_LOG.env" && fail "scheduling test settings must not change proof work"
fresh; run_node PISOT_POST=off PISOT_MODE=speculative PISOT_SPECULATIVE_RUN_ID=fl-qc0 PISOT_TEST_QCACHE_REUSE=0 | grep -q 'exit=0' || fail "PISOT_TEST_QCACHE_REUSE=0 failed"
grep -qx 'PISOT_QCACHE_REUSE=0' "$STUB_ARGS_LOG.env" || fail "missing PISOT_QCACHE_REUSE=0"
grep -q 'PISOT_QCACHE_REUSE=0 from PISOT_TEST_QCACHE_REUSE' "$TMP/run.log" || fail "a test run's reuse override must be said at start"
# Without the test setting, the node's own (or the job loop's live) value passes through and run.sh says nothing extra.
fresh; run_node PISOT_POST=off PISOT_MODE=speculative PISOT_SPECULATIVE_RUN_ID=fl-qcn PISOT_QCACHE_REUSE=0 | grep -q 'exit=0' || fail "node PISOT_QCACHE_REUSE=0 failed"
grep -qx 'PISOT_QCACHE_REUSE=0' "$STUB_ARGS_LOG.env" || fail "node's PISOT_QCACHE_REUSE=0 lost"
grep -q 'from PISOT_TEST_QCACHE_REUSE' "$TMP/run.log" && fail "no test setting, so no override line"
fresh; run_node PISOT_POST=off PISOT_MODE=speculative PISOT_SPECULATIVE_RUN_ID=fl-qc2 PISOT_TEST_QCACHE_REUSE=2 | grep -q 'exit=2' || fail "bad PISOT_TEST_QCACHE_REUSE must exit 2"
fresh; run_node PISOT_POST=off PISOT_TEST_QCACHE_REUSE=0 | grep -q 'exit=0' || fail "proof run with PISOT_TEST_QCACHE_REUSE failed"
grep -qE '^PISOT_QCACHE_REUSE=' "$STUB_ARGS_LOG.env" && fail "PISOT_TEST_QCACHE_REUSE must not change proof work"
fresh; run_node PISOT_POST=off PISOT_MODE=speculative PISOT_SPECULATIVE_RUN_ID=fl-walk PISOT_TEST_WALK=fast | grep -q 'exit=0' || fail "PISOT_TEST_WALK=fast failed"
grep -qx 'PISOT_WALK_ENGINE=fast' "$STUB_ARGS_LOG.env" || fail "missing PISOT_WALK_ENGINE=fast"
fresh; run_node PISOT_POST=off PISOT_MODE=speculative PISOT_SPECULATIVE_RUN_ID=fl-badw PISOT_TEST_WALK=bogus | grep -q 'exit=2' || fail "bad PISOT_TEST_WALK must exit 2"
fresh; run_node PISOT_POST=off PISOT_TEST_WALK=fast | grep -q 'exit=0' || fail "proof run with PISOT_TEST_WALK failed"
grep -q '^PISOT_WALK_ENGINE=' "$STUB_ARGS_LOG.env" && fail "PISOT_TEST_WALK must not change proof work"
# The variable it sets is never taken from node.env or a parent process, in proof work or in a test run.
for mode in PISOT_POST=off "PISOT_MODE=speculative PISOT_SPECULATIVE_RUN_ID=fl-inh"; do
  # shellcheck disable=SC2086  # the settings are split on purpose
  fresh; run_node PISOT_POST=off $mode PISOT_WALK_ENGINE=fast | grep -q 'exit=0' || fail "run with an inherited PISOT_WALK_ENGINE failed"
  grep -q '^PISOT_WALK_ENGINE=' "$STUB_ARGS_LOG.env" && fail "an inherited PISOT_WALK_ENGINE reached the worker ($mode)"
  grep -q 'PISOT_WALK_ENGINE=fast was inherited and is dropped' "$TMP/run.log" || fail "dropping PISOT_WALK_ENGINE was not logged"
done
fresh; run_node PISOT_POST=off PISOT_MODE=speculative PISOT_SPECULATIVE_RUN_ID=fl-bad PISOT_TEST_FLOWLINE_ENABLED=2 | grep -q 'exit=2' || fail "bad PISOT_TEST_FLOWLINE_ENABLED must exit 2"
fresh; run_node PISOT_POST=off PISOT_TEST_FLOWLINE_ENABLED=1 | grep -q 'exit=0' || fail "proof run with PISOT_TEST_FLOWLINE_ENABLED failed"
grep -qE '^PISOT_(FLOWLINE_ENABLED|SHARE_FANOUT|SHARE_LOW_WATER|DECOUPLE_CHECK|INIT_E2_GEO)=' "$STUB_ARGS_LOG.env" && fail "PISOT_TEST_FLOWLINE_ENABLED must not change proof work"

# 12. Up marker: with a status bucket, one tiny object per boot tells the laptop (ops/start.sh,
#     START_WAIT=node) that this boot is up. Written in the background; PISOT_UP_MARKER=0 turns it off.
printf '#!/bin/sh\necho "$*" >> "$STUB_ARGS_LOG.aws"\ncat >> "$STUB_ARGS_LOG.awsbody"\n' > "$TMP/bin/aws"; chmod +x "$TMP/bin/aws"
mkdir -p "$TMP/home/.local/bin"   # run.sh puts $HOME/.local/bin and /usr/local/bin first on PATH; a real aws
cp "$TMP/bin/aws" "$TMP/home/.local/bin/aws"   # there (GitHub runners) must not beat the stub
wait_up() { local i; for i in 1 2 3 4 5 6 7 8 9 10; do [ -s "$TMP/data/up_marked" ] && return 0; sleep 0.3; done; return 1; }
up_clean() { rm -f "$STUB_ARGS_LOG.aws" "$STUB_ARGS_LOG.awsbody" "$TMP/data/up_marked"; }
up_clean; run_node HOME="$TMP/home" PISOT_POST=off | grep -q 'exit=0' || fail "no status bucket: node did not finish"
[ -e "$STUB_ARGS_LOG.aws" ] && fail "the up marker was written without PISOT_STATUS_S3_URI"
up_clean; run_node HOME="$TMP/home" PISOT_POST=off PISOT_STATUS_S3_URI=s3://bkt/status_x.json | grep -q 'exit=0' || fail "up marker: node did not finish"
wait_up || fail "the up marker was never recorded as written"
grep -q 'cp - s3://bkt/queue/up/test.json' "$STUB_ARGS_LOG.aws" || fail "the up marker went to the wrong object: $(cat "$STUB_ARGS_LOG.aws")"
grep -q '"cluster":"test","boot_id":"[^"]*","up_ts":[0-9]*,"commit":"deadbee"' "$STUB_ARGS_LOG.awsbody" || fail "up marker body wrong: $(cat "$STUB_ARGS_LOG.awsbody")"
grep -q '\[startup\] phase=up_marker sec=.* note=queued' "$TMP/run.log" || fail "missing [startup] up_marker marker"
run_node HOME="$TMP/home" PISOT_POST=off PISOT_STATUS_S3_URI=s3://bkt/status_x.json | grep -q 'exit=0' || fail "up marker again: node did not finish"
[ "$(wc -l < "$STUB_ARGS_LOG.aws")" = 1 ] || fail "the up marker was written twice for one boot"
grep -q 'phase=up_marker sec=.* note=cached' "$TMP/run.log" || fail "a second start in one boot did not say cached"
up_clean; run_node HOME="$TMP/home" PISOT_POST=off PISOT_STATUS_S3_URI=s3://bkt/status_x.json PISOT_UP_MARKER=0 | grep -q 'exit=0' || fail "marker off: node did not finish"
[ -e "$STUB_ARGS_LOG.aws" ] && fail "PISOT_UP_MARKER=0 still wrote the marker"

# 13. Up push: with PISOT_UP_PUSH=1 and a topic, one tiny ntfy message per boot goes to
#     "<topic>-up" (ops/start.sh START_PUSH=1 listens). Off by default; never the phone's own topic.
printf '#!/bin/sh\necho "$*" >> "$STUB_ARGS_LOG.curl"\n' > "$TMP/bin/curl"; chmod +x "$TMP/bin/curl"
cp "$TMP/bin/curl" "$TMP/home/.local/bin/curl"
FAKE_TOPIC=sekrit   # a variable, so the secret scan sees no literal topic
wait_push() { local i; for i in 1 2 3 4 5 6 7 8 9 10; do [ -s "$TMP/data/up_pushed" ] && return 0; sleep 0.3; done; return 1; }
push_clean() { rm -f "$STUB_ARGS_LOG.curl" "$TMP/data/up_pushed"; }
push_clean; run_node HOME="$TMP/home" PISOT_POST=off PISOT_NTFY_TOPIC=$FAKE_TOPIC | grep -q 'exit=0' || fail "up push default: node did not finish"
[ -e "$STUB_ARGS_LOG.curl" ] && fail "the up push was sent without PISOT_UP_PUSH=1"
push_clean; run_node HOME="$TMP/home" PISOT_POST=off PISOT_UP_PUSH=1 | grep -q 'exit=0' || fail "up push, no topic: node did not finish"
[ -e "$STUB_ARGS_LOG.curl" ] && fail "the up push was sent without a topic"
push_clean; run_node HOME="$TMP/home" PISOT_POST=off PISOT_UP_PUSH=1 PISOT_NTFY_TOPIC=$FAKE_TOPIC | grep -q 'exit=0' || fail "up push: node did not finish"
wait_push || fail "the up push was never recorded as sent"
grep -q "https://ntfy.sh/$FAKE_TOPIC-up" "$STUB_ARGS_LOG.curl" || fail "the up push went to the wrong topic: $(cat "$STUB_ARGS_LOG.curl")"
grep -q -- '-d up node=test boot=[^ ]* ts=[0-9]* commit=deadbee' "$STUB_ARGS_LOG.curl" || fail "up push body wrong: $(cat "$STUB_ARGS_LOG.curl")"
grep -q '\[startup\] phase=up_push sec=.* note=queued' "$TMP/run.log" || fail "missing [startup] up_push marker"
run_node HOME="$TMP/home" PISOT_POST=off PISOT_UP_PUSH=1 PISOT_NTFY_TOPIC=$FAKE_TOPIC | grep -q 'exit=0' || fail "up push again: node did not finish"
[ "$(wc -l < "$STUB_ARGS_LOG.curl")" = 1 ] || fail "the up push was sent twice for one boot"
grep -q 'phase=up_push sec=.* note=cached' "$TMP/run.log" || fail "a second start in one boot did not say cached"

}

case "${1:-all}" in
  1) part1 ;;
  2) part2 ;;
  3) part3 ;;
  all) part1; part2; part3 ;;
  *) echo "usage: test_run.sh [1|2|3|all]" >&2; exit 2 ;;
esac
echo "test_run.sh ${1:-all}: all passed"
