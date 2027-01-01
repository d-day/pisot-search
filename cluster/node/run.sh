#!/usr/bin/env bash
# Node entry point (systemd ExecStart). The same on every node; behaviour comes
# from /etc/pisot/node.env. Starts the worker plus its status feed and cost guard,
# forwards stop signals so the worker can drain cleanly, and reports how it ended:
#   worker exit 0   whole job finished -> mark done, power off after the grace
#                   period (PISOT_POWEROFF_WHEN_DONE=1, the default)
#   worker exit 75  stopped on request, work remains -> resume at next start
#                   (a budget-cap stop powers off at once: no grace at the cap)
#   worker exit 76  idle, remaining cells leased by other nodes -> NOT done;
#                   power off after the grace period (PISOT_POWEROFF_WHEN_IDLE=1)
#   worker exit 79  nothing left to do, but cells were dropped after three errors each (the
#                   worker's quarantine): NOT done, no job_done, never announced as done
#   worker exit 78  a program job's program ran to its end but did not pass (it exited 3
#                   or 4): NOT done, and not a crash; the job loop does not retry it
#   run.sh exit 77  a job node found another copy of the test run started by hand: it
#                   starts nothing, and the job loop tries again later (stray guard)
#   anything else   crash -> exit non-zero so systemd restarts it; a crash loop
#                   systemd would give up on powers off after the grace period
# The grace period (PISOT_IDLE_GRACE_SEC, default 45) keeps an out-of-work node up for
# a moment, test or not, so a restarted job lands on it. wind_down.py sends one notice with the poweroff time
# and the cost of the wait; `touch $DATA/stay_up` keeps the node up. Notices:
# docs/NOTIFICATIONS.md.
set -u
SELF="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/run.sh"   # the self-test starts it again
[ -z "${PISOT_NODE_NAME:-}" ] && [ -r /etc/pisot/node.env ] && { set -a; . /etc/pisot/node.env; set +a; }

SRC="${PISOT_SRC:-/opt/pisot/src}"
DATA="${PISOT_DATA:-/var/lib/pisot/data}"
PIPE="$SRC/muse-resume/pipeline"
NAME="${PISOT_NODE_NAME:-node}"
# Recheck evidence written by the worker's recertify; watch_status reads it.
export PISOT_RECERT_RESULTS="${PISOT_RECERT_RESULTS:-$DATA/recert_results.jsonl}"
# Worker appends the shadow ledger beside its results file ($DATA);
# watch_status must tail that path, not the repo copy, or the dashboard
# action counts stay zero while work runs.
export PISOT_SHADOW_LEDGER_PATH="${PISOT_SHADOW_LEDGER_PATH:-$DATA/shadow_ledger.jsonl}"
cd "$PIPE" || exit 1
mkdir -p "$DATA"
# All mutable state lives in $DATA so code updates never touch it.
if [ ! -e "$PIPE/q_search_checkpoint" ]; then ln -s "$DATA/q_search_checkpoint" "$PIPE/q_search_checkpoint"; fi
mkdir -p "$DATA/q_search_checkpoint" 2>/dev/null || true

log() { echo "[node $NAME] $*"; }
_now_ms() { date +%s%3N 2>/dev/null || echo "$(( $(date +%s) * 1000 ))"; }
startup_log() {  # startup_log phase start_ms note
  local _dt=$(( $(_now_ms) - $2 ))
  echo "[startup] phase=$1 sec=$(printf '%d.%03d' $((_dt / 1000)) $((_dt % 1000))) note=$3"
}
# Bark notices from this node are deleted by the orchestrator after it verifies
# them, never by a local child: that child dies with this service's cgroup or
# the poweroff (docs/NOTIFICATIONS.md). Every sidecar below inherits this.
export PISOT_BARK_SENDER=node
export PISOT_BARK_LOG="${PISOT_BARK_LOG:-$DATA/bark.log}"
notify() {  # KIND key=value ...: a notice from the catalog in pisot_ntfy.py
  [ -n "${PISOT_NTFY_TOPIC:-}${PISOT_BARK_KEY:-}" ] || return 0
  # Failures go to a file, never /dev/null: a delete that silently did not
  # happen is the failure the orchestrator-verified design exists to show.
  python3 "$PIPE/pisot_ntfy.py" "$@" </dev/null >>"$PISOT_BARK_LOG" 2>&1 || true
}
# What this machine is doing now, for the cost ledger (cluster/cost.py watch reads it). Does
# nothing unless the ledger is on (PISOT_COST_LEDGER).
act() { [ -n "${PISOT_COST_LEDGER:-}" ] || return 0; printf '%s\n' "$1" > "$DATA/activity.tmp" 2>/dev/null && mv -f "$DATA/activity.tmp" "$DATA/activity"; return 0; }
# A setting changed from the bucket (cluster/live_settings.py, docs/LIVE_SETTINGS.md): the live value if one applies
# on this node, else the default given. Nothing is printed when the helper is missing or fails.
live_get() {  # NAME DEFAULT
  local v=""; v="$(PISOT_DATA="$DATA" python3 "$SRC/cluster/live_settings.py" get "$1" 2>/dev/null)" || v=""
  printf '%s' "${v:-$2}"
}
GRACE="${PISOT_IDLE_GRACE_SEC:-45}"     # seconds
case "$GRACE" in ''|*[!0-9]*) GRACE=45 ;; esac
# The old setting was in minutes. A node.env still carries it (the example file used to), so it is ignored on purpose.
[ -z "${PISOT_IDLE_GRACE_MIN:-}" ] || log "PISOT_IDLE_GRACE_MIN=$PISOT_IDLE_GRACE_MIN is no longer read; the grace period is PISOT_IDLE_GRACE_SEC (default 45, now $GRACE)"
STAY="$DATA/stay_up"
# While the node waits out its grace period, wind_down.py keeps $GRACE_FILE up to date (cluster/grace_state.py),
# so the status feed, the job report and the dashboard can show `grace` and its countdown. A file left by a
# crash or a power cut is removed here, so it never reads as a grace period.
GRACE_FILE="$DATA/grace_until"
rm -f "$GRACE_FILE"

# Lifetime spend lives in $DATA/cost_state.json. A flex node (PISOT_RESTORE_SPEND=1, set by deploy.sh) is made again
# on a FRESH disk, where that file is missing: it starts from cum_usd and cum_elapsed_sec in the node's own last status
# feed, read BEFORE the status sidecar below overwrites it (cluster/node/restore_cost_state.py). A node that has the
# file reads nothing and is unchanged. A feed that cannot be read is not "$0": the read is retried for
# PISOT_RESTORE_WAIT_SEC (default 600 s, every PISOT_RESTORE_RETRY_SEC = 30 s). If it still fails, the node sends the usual
# alert and powers off through the normal path (power_off_after_grace, cloud_stop) rather than run unseen: it starts no
# worker, publishes no status feed (so the old feed, the only record of the spend, is not overwritten with a smaller
# one), and its budget guard counts in a side file. An operator's own PISOT_HOLD=1 and the stay_up file keep their meaning.
COST_STATE="$DATA/cost_state.json"; COST_UNRESTORED=0
if [ "${PISOT_RESTORE_SPEND:-0}" = 1 ] && [ ! -f "$COST_STATE" ]; then
  RS_END=$(( $(date +%s) + ${PISOT_RESTORE_WAIT_SEC:-600} )); RS_RETRY="${PISOT_RESTORE_RETRY_SEC:-30}"
  while :; do
    RS_OUT="$(python3 "$SRC/cluster/node/restore_cost_state.py" --uri "${PISOT_STATUS_S3_URI:-}" --cost-state "$COST_STATE" 2>&1)"; RS_RC=$?
    log "$RS_OUT"
    [ "$RS_RC" = 0 ] && break
    if [ $(( $(date +%s) + RS_RETRY )) -gt "$RS_END" ]; then
      log "its earlier spending could not be read for ${PISOT_RESTORE_WAIT_SEC:-600} s; it will say so and power off instead of running unseen"
      COST_STATE="$DATA/cost_state.unrestored.json"; COST_UNRESTORED=1
      break
    fi
    sleep "$RS_RETRY"
  done
fi

# PISOT_JOBS: this node takes jobs from a shared list (job_loop.py, docs/JOBS.md). What to
# search comes with each job, so the mode and range in node.env are not used.
JOBS="${PISOT_JOBS:-}"; [ "${PISOT_HOLD:-0}" = 1 ] && JOBS=""
MODE="${PISOT_MODE:-proof}"
[ -n "$JOBS" ] && MODE=proof
# Set only below, for a speculative run; never inherited from node.env.
unset PISOT_TEST_DIR PISOT_TEST_RUN_ID PISOT_TEST_SEARCHER_LABEL PISOT_TEST_VERIFIER_LABEL PISOT_TEST_GIT_SHA PISOT_CRASH_AFTER_SEC PISOT_FAIL_CELL
[ -z "${PISOT_WALK_ENGINE:-}" ] || log "PISOT_WALK_ENGINE=$PISOT_WALK_ENGINE was inherited and is dropped; only PISOT_TEST_WALK sets it, in a test run"
unset PISOT_WALK_ENGINE
WORKER=worker.py
JOB_DONE="$DATA/job_done"
case "$MODE" in
  proof)
    # The label follows the mode: proof work is never tagged as a test, or the reverse.
    export PISOT_RUN_MODE=proof
    # enum_q's long double bounds are 80-bit on x86-64 and differ elsewhere (Arm: 128-bit
    # software). Until a parity test passes, proof work runs on x86-64 only. A held node
    # starts no worker, so it may stay up (docs/ORACLE.md). Nor does a node that takes jobs:
    # it asks here again for each job, so it runs test jobs and refuses proof jobs.
    if [ "$(uname -m)" != x86_64 ] && [ "${PISOT_ALLOW_ARM_PROOF:-0}" != 1 ] && [ "${PISOT_HOLD:-0}" != 1 ] &&
       [ -z "$JOBS" ] && [ "${PISOT_JOB_IDLE:-0}" != 1 ]; then
      log "proof work on $(uname -m) needs the parity test first (docs/ORACLE.md); use a test run, or PISOT_ALLOW_ARM_PROOF=1 after it passes"
      exit 2
    fi ;;
  speculative)
    RUN_ID="${PISOT_SPECULATIVE_RUN_ID:-}"
    [ -n "$RUN_ID" ] || { log "PISOT_MODE=speculative needs PISOT_SPECULATIVE_RUN_ID (its output namespace)"; exit 2; }
    case "$RUN_ID" in
      [!A-Za-z0-9]*|*[!A-Za-z0-9._-]*) BAD_ID=1 ;;
      *) BAD_ID=0 ;;
    esac
    if [ "$BAD_ID" = 1 ] || [ "${#RUN_ID}" -gt 64 ]; then
      log "bad PISOT_SPECULATIVE_RUN_ID: use 1-64 letters, digits, . _ or -, starting with a letter or digit"; exit 2
    fi
    # Everything the run writes goes in its own folder: results, checkpoints,
    # event ledger, job_done. Nodes with the same run id share one test queue
    # under that id (never the proof queue); PISOT_TEST_SHARED=0 runs alone.
    SPEC_DIR="$DATA/speculative/$RUN_ID"
    mkdir -p "$SPEC_DIR/ckpt"
    JOB_DONE="$SPEC_DIR/job_done"
    rm -f "$SPEC_DIR/ended"
    TEST_QUEUE=""
    if [ "${PISOT_TEST_SHARED:-1}" = 1 ]; then
      TEST_QUEUE="${PISOT_TEST_QUEUE:-${PISOT_S3_QUEUE:+${PISOT_S3_QUEUE%/}/test-runs/$RUN_ID}}"
    fi
    export PISOT_RUN_MODE=speculative PISOT_TEST_RUN_ID="$RUN_ID" PISOT_TEST_DIR="$SPEC_DIR" PISOT_TEST_QUEUE="$TEST_QUEUE"
    export PISOT_SHADOW_LEDGER_PATH="$SPEC_DIR/shadow_ledger.jsonl"
    unset PISOT_ACTION_FEED_STATE
    # Which Astra walk proof work uses. Test work never gets it: a checker run has PISOT_TEST_WALK.
    [ -z "${PISOT_ASTRA_WALK:-}" ] || log "PISOT_ASTRA_WALK=$PISOT_ASTRA_WALK is for proof work; this test run does not get it"
    unset PISOT_ASTRA_WALK
    # The node's spend when the run began, for its report (a resumed run keeps the first).
    [ -f "$SPEC_DIR/cost_start.json" ] || cp "$DATA/cost_state.json" "$SPEC_DIR/cost_start.json" 2>/dev/null
    # Another searcher or verifier for this run only, in its own copy of the code.
    if [ -n "${PISOT_TEST_SEARCHER:-}${PISOT_TEST_VERIFIER:-}" ]; then
      CODE="$SPEC_DIR/code"
      if ! bash "$(dirname "$SELF")/test_code.sh" "$SRC" "$CODE" "${PISOT_TEST_SEARCHER:-}" "${PISOT_TEST_VERIFIER:-}" >>"$DATA/worker.log" 2>&1; then
        log "could not prepare the swapped searcher/verifier (see $DATA/worker.log)"; exit 2
      fi
      set -a; . "$CODE/swap.env"; set +a
      WORKER="$CODE/muse-resume/pipeline/worker.py"
      log "searcher ${PISOT_TEST_SEARCHER_LABEL:-as checked out}, verifier ${PISOT_TEST_VERIFIER_LABEL:-as checked out}"
    fi
    # Only some cells (PISOT_TEST_CELLS=B13.1.7,B13.1.8): the worker is given a list that
    # excludes every other cell of the range, so the run plans, shows and finishes just
    # these. Test runs only; a proof worker with such a list would skip the rest of the
    # search and still look finished.
    if [ -n "${PISOT_TEST_CELLS:-}" ] && [ -z "${PISOT_TEST_SURVIVORS:-}${PISOT_TEST_CERTS:-}" ]; then
      case "$PISOT_TEST_CELLS" in *[!AB0-9.,]*) log "bad PISOT_TEST_CELLS: write cells as B13.1.7,B13.1.8"; exit 2 ;; esac
      case "${PISOT_CAPS_MODE:-certified}" in
        certified|claimed) ;;
        *) log "PISOT_TEST_CELLS needs PISOT_CAPS_MODE certified or claimed; ${PISOT_CAPS_MODE} would search every cell"; exit 2 ;;
      esac
      # shellcheck disable=SC2086  # the list is split on purpose; its characters were checked above
      if ! python3 "$SRC/analysis/only_cells.py" --t-min "${PISOT_T_MIN:-1}" --t-max "${PISOT_T_MAX:-0}" \
             ${PISOT_TEST_CELLS//,/ } > "$SPEC_DIR/only_cells.json.tmp" 2>>"$DATA/worker.log"; then
        log "could not make the list for PISOT_TEST_CELLS=$PISOT_TEST_CELLS (see $DATA/worker.log)"; exit 2
      fi
      mv -f "$SPEC_DIR/only_cells.json.tmp" "$SPEC_DIR/only_cells.json"
      export PISOT_EXCLUSIONS="$SPEC_DIR/only_cells.json"
      log "only these cells: ${PISOT_TEST_CELLS//,/ }"
    fi
    # A checker run: survivors from a file go to the verifier, no search. One node.
    if [ -n "${PISOT_TEST_SURVIVORS:-}" ]; then
      WORKER="${WORKER%worker.py}check_run.py"
      TEST_QUEUE=""; export PISOT_TEST_QUEUE="" PISOT_TEST_KIND="${PISOT_TEST_KIND:-verification}"
    fi
    # A certificate-check run: a folder of certificates on this node goes to the Rust checker,
    # built here from this commit (rust/build.sh). No search, one node.
    if [ -n "${PISOT_TEST_CERTS:-}" ]; then
      [ -z "${PISOT_TEST_SURVIVORS:-}" ] || { log "PISOT_TEST_CERTS and PISOT_TEST_SURVIVORS: one checker run at a time"; exit 2; }
      WORKER="$SRC/muse-resume/pipeline/certcheck_run.py"
      TEST_QUEUE=""; export PISOT_TEST_QUEUE="" PISOT_TEST_KIND="${PISOT_TEST_KIND:-verification}"
    fi
    # A recheck run: saved certificates under $DATA/recheck_inputs/ go to the exact checker
    # (analysis/root_coordinate_cuts/recheck.py), no search. One node, nothing shared. It
    # cannot be mixed with the other test kinds, and it counts toward nothing.
    if [ -n "${PISOT_TEST_RECHECK:-}" ]; then
      case "$PISOT_TEST_RECHECK" in
        /*|*..*|*[!A-Za-z0-9._/-]*) log "bad PISOT_TEST_RECHECK: a folder under recheck_inputs, like t14cuts2/out/root"; exit 2 ;;
      esac
      if [ -n "${PISOT_TEST_SURVIVORS:-}${PISOT_TEST_CERTS:-}${PISOT_TEST_PROGRAM:-}${PISOT_TEST_CELLS:-}${PISOT_TEST_SEARCHER:-}${PISOT_TEST_VERIFIER:-}" ]; then
        log "PISOT_TEST_RECHECK cannot be combined with PISOT_TEST_SURVIVORS, _CERTS, _PROGRAM, _CELLS, _SEARCHER or _VERIFIER"; exit 2
      fi
      WORKER="${WORKER%worker.py}recheck_run.py"
      TEST_QUEUE=""; export PISOT_TEST_QUEUE="" PISOT_TEST_KIND="${PISOT_TEST_KIND:-verification}"
    fi
    # A program job: a program from a commit of the repository, no search. One node.
    if [ -n "${PISOT_TEST_PROGRAM:-}" ]; then
      if [ -n "${PISOT_TEST_SEARCHER:-}${PISOT_TEST_VERIFIER:-}${PISOT_TEST_SURVIVORS:-}${PISOT_TEST_CELLS:-}${PISOT_TEST_CERTS:-}${PISOT_TEST_RECHECK:-}" ]; then
        log "a program job cannot also swap code, name cells, check survivors check certificates or recheck them"; exit 2
      fi
      WORKER="$(dirname "$SELF")/program_job.py"
      TEST_QUEUE=""; export PISOT_TEST_QUEUE="" PISOT_TEST_KIND="${PISOT_TEST_KIND:-program}"
    fi ;;
  *) log "unknown PISOT_MODE=$MODE (expected proof or speculative)"; exit 2 ;;
esac

SIG="${PISOT_T_MIN:-1}-${PISOT_T_MAX:-0}|${PISOT_S3_QUEUE:-}|${PISOT_SHARD:-}|${PISOT_CAPS_MODE:-certified}|mode=$MODE"
[ -n "${PISOT_JOB_ID:-}" ] && SIG="$SIG|job=${PISOT_JOB_ID}"
[ -n "${PISOT_JOB_STARTED:-}" ] && SIG="$SIG|started=${PISOT_JOB_STARTED}"
[ "$MODE" = speculative ] && SIG="$SIG|run=${PISOT_SPECULATIVE_RUN_ID}"
[ "$MODE" = speculative ] && [ -n "${PISOT_TEST_CELLS:-}" ] && SIG="$SIG|cells=${PISOT_TEST_CELLS}"
[ "$MODE" = speculative ] && [ -n "${PISOT_TEST_RECHECK:-}" ] && SIG="$SIG|recheck=${PISOT_TEST_RECHECK}"
[ "$MODE" = speculative ] && [ -n "${PISOT_TEST_PROGRAM:-}" ] && SIG="$SIG|program=${PISOT_TEST_CODE:-}"
# Proof work on some cells only is not the whole range done: it gets its own mark.
[ "$MODE" = proof ] && [ -n "${PISOT_ONLY_CELLS:-}" ] && SIG="$SIG|only=${PISOT_ONLY_CELLS}"
ALREADY_DONE=0
[ -f "$JOB_DONE" ] && [ "$(cat "$JOB_DONE")" = "$SIG" ] && ALREADY_DONE=1

WORKERS="${PISOT_WORKERS:-$(nproc)}"
WINDOW="${PISOT_WINDOW:-$((WORKERS + 2))}"
if [ "$MODE" = speculative ] && [ -n "${PISOT_TEST_WINDOW:-}" ]; then
  case "$PISOT_TEST_WINDOW" in
    ''|*[!0-9]*|0) log "bad PISOT_TEST_WINDOW=$PISOT_TEST_WINDOW (expected 1 to 128)"; exit 2 ;;
  esac
  if [ "$PISOT_TEST_WINDOW" -gt 128 ]; then
    log "bad PISOT_TEST_WINDOW=$PISOT_TEST_WINDOW (expected 1 to 128)"; exit 2
  fi
  WINDOW="$PISOT_TEST_WINDOW"
fi
# Flowline umbrella flag: turn on all binary / non-sweep Flowline defaults for one test run
# without fixing the two tuning knobs (CHECK_CHUNK_LINES, SPLIT_BIAS_PCT). Proof work never reads it.
# Individual PISOT_TEST_* settings still override any single default left unset here.
if [ "$MODE" = speculative ] && [ -n "${PISOT_TEST_FLOWLINE_ENABLED:-}" ]; then
  case "$PISOT_TEST_FLOWLINE_ENABLED" in
    0)
      export PISOT_FLOWLINE_ENABLED=0
      [ -z "${PISOT_TEST_SHARE_LONG_SEC:-}" ] && export PISOT_SHARE_LONG_SEC=0
      [ -z "${PISOT_TEST_SHARE_FANOUT:-}" ] && export PISOT_SHARE_FANOUT=0
      [ -z "${PISOT_TEST_SHARE_LOW_WATER:-}" ] && export PISOT_SHARE_LOW_WATER=0
      [ -z "${PISOT_TEST_DECOUPLE_CHECK:-}" ] && export PISOT_DECOUPLE_CHECK=0
      [ -z "${PISOT_TEST_INIT_E2_GEO:-}" ] && export PISOT_INIT_E2_GEO=0
      [ -z "${PISOT_TEST_SPLIT_BIAS_PCT:-}" ] && export PISOT_SPLIT_BIAS_PCT=50
      ;;
    1)
      export PISOT_FLOWLINE_ENABLED=1
      [ -z "${PISOT_TEST_SHARE_LONG_SEC:-}" ] && export PISOT_SHARE_LONG_SEC=5
      [ -z "${PISOT_TEST_SHARE_FANOUT:-}" ] && export PISOT_SHARE_FANOUT=4
      [ -z "${PISOT_TEST_SHARE_LOW_WATER:-}" ] && export PISOT_SHARE_LOW_WATER=0
      [ -z "${PISOT_TEST_DECOUPLE_CHECK:-}" ] && export PISOT_DECOUPLE_CHECK=1
      [ -z "${PISOT_TEST_INIT_E2_GEO:-}" ] && export PISOT_INIT_E2_GEO=1
      if [ "${PISOT_TEST_PIECE_QUEUE:-}" = dynamo ]; then
        [ -z "${PISOT_TEST_PIECE_QUEUE_SHARE_SEC:-}" ] && export PISOT_TEST_PIECE_QUEUE_SHARE_SEC=5
        [ -z "${PISOT_TEST_PIECE_QUEUE_FANOUT:-}" ] && export PISOT_TEST_PIECE_QUEUE_FANOUT=4
        [ -z "${PISOT_TEST_PIECE_QUEUE_SPLIT_DEPTH:-}" ] && export PISOT_TEST_PIECE_QUEUE_SPLIT_DEPTH=4
        [ -z "${PISOT_TEST_PIECE_QUEUE_IO_WORKERS:-}" ] && export PISOT_TEST_PIECE_QUEUE_IO_WORKERS=4
        [ -z "${PISOT_TEST_PIECE_QUEUE_BURST_SEC:-}" ] && export PISOT_TEST_PIECE_QUEUE_BURST_SEC=60
      fi
      log "flowline enabled: share_long_sec=${PISOT_SHARE_LONG_SEC:-override} fanout=${PISOT_SHARE_FANOUT:-override} low_water=${PISOT_SHARE_LOW_WATER:-override} decouple_check=${PISOT_DECOUPLE_CHECK:-override} init_e2_geo=${PISOT_INIT_E2_GEO:-override} pq_share_sec=${PISOT_TEST_PIECE_QUEUE_SHARE_SEC:-n/a} pq_fanout=${PISOT_TEST_PIECE_QUEUE_FANOUT:-n/a} pq_split_depth=${PISOT_TEST_PIECE_QUEUE_SPLIT_DEPTH:-n/a} pq_burst_sec=${PISOT_TEST_PIECE_QUEUE_BURST_SEC:-n/a} io_workers=${PISOT_TEST_PIECE_QUEUE_IO_WORKERS:-n/a}"
      ;;
    *) log "bad PISOT_TEST_FLOWLINE_ENABLED=$PISOT_TEST_FLOWLINE_ENABLED (expected 0 or 1)"; exit 2 ;;
  esac
fi
# Proof-mode Flowline + DynamoDB piece-queue defaults (never reads PISOT_TEST_*).
# Opt out on a proof run with PISOT_FLOWLINE_ENABLED=0 and/or PISOT_PIECE_QUEUE=0.
if [ "$MODE" = proof ] && [ "${PISOT_FLOWLINE_ENABLED:-0}" = 1 ]; then
  [ -z "${PISOT_SHARE_LONG_SEC:-}" ] && export PISOT_SHARE_LONG_SEC=5
  [ -z "${PISOT_SHARE_FANOUT:-}" ] && export PISOT_SHARE_FANOUT=4
  [ -z "${PISOT_SHARE_LOW_WATER:-}" ] && export PISOT_SHARE_LOW_WATER=0
  [ -z "${PISOT_DECOUPLE_CHECK:-}" ] && export PISOT_DECOUPLE_CHECK=1
  [ -z "${PISOT_INIT_E2_GEO:-}" ] && export PISOT_INIT_E2_GEO=1
  if [ "${PISOT_PIECE_QUEUE:-}" = dynamo ]; then
    [ -z "${PISOT_PIECE_QUEUE_SHARE_SEC:-}" ] && export PISOT_PIECE_QUEUE_SHARE_SEC=5
    [ -z "${PISOT_PIECE_QUEUE_FANOUT:-}" ] && export PISOT_PIECE_QUEUE_FANOUT=4
    [ -z "${PISOT_PIECE_QUEUE_SPLIT_DEPTH:-}" ] && export PISOT_PIECE_QUEUE_SPLIT_DEPTH=4
    [ -z "${PISOT_PIECE_QUEUE_IO_WORKERS:-}" ] && export PISOT_PIECE_QUEUE_IO_WORKERS=4
    [ -z "${PISOT_PIECE_QUEUE_BURST_SEC:-}" ] && export PISOT_PIECE_QUEUE_BURST_SEC=60
  fi
  log "proof flowline enabled: share_long_sec=${PISOT_SHARE_LONG_SEC:-override} fanout=${PISOT_SHARE_FANOUT:-override} low_water=${PISOT_SHARE_LOW_WATER:-override} decouple_check=${PISOT_DECOUPLE_CHECK:-override} init_e2_geo=${PISOT_INIT_E2_GEO:-override} pq=${PISOT_PIECE_QUEUE:-off} pq_share_sec=${PISOT_PIECE_QUEUE_SHARE_SEC:-n/a} pq_fanout=${PISOT_PIECE_QUEUE_FANOUT:-n/a} pq_split_depth=${PISOT_PIECE_QUEUE_SPLIT_DEPTH:-n/a} pq_burst_sec=${PISOT_PIECE_QUEUE_BURST_SEC:-n/a} io_workers=${PISOT_PIECE_QUEUE_IO_WORKERS:-n/a}"
fi
# Proof-mode fast Astra walk default (approved 2026-12-28, docs/ASTRA_WALK_FAST.md).
# Test runs unset PISOT_ASTRA_WALK above; roll back on a proof node with PISOT_ASTRA_WALK=python.
if [ "$MODE" = proof ]; then
  [ -z "${PISOT_ASTRA_WALK:-}" ] && export PISOT_ASTRA_WALK=fast
  log "proof astra walk: $PISOT_ASTRA_WALK"
fi
# A test run can switch sharing of long pieces on or off for itself (0 = off, up to 600 s); it replaces the
# node's own PISOT_SHARE_LONG_SEC. Proof work never reads it. worker.py prints "sharing pieces older than ..."
# and writes a pieces_shared event for every request, so a run shows whether it did anything.
if [ "$MODE" = speculative ] && [ -n "${PISOT_TEST_SHARE_LONG_SEC:-}" ]; then
  case "$PISOT_TEST_SHARE_LONG_SEC" in
    ''|*[!0-9.]*|*.*.*|.*|*.) log "bad PISOT_TEST_SHARE_LONG_SEC=$PISOT_TEST_SHARE_LONG_SEC (expected 0 to 600 seconds)"; exit 2 ;;
  esac
  if [ "$(awk -v v="$PISOT_TEST_SHARE_LONG_SEC" 'BEGIN { print (v + 0 > 600) ? 1 : 0 }')" = 1 ]; then
    log "bad PISOT_TEST_SHARE_LONG_SEC=$PISOT_TEST_SHARE_LONG_SEC (expected 0 to 600 seconds)"; exit 2
  fi
  export PISOT_SHARE_LONG_SEC="$PISOT_TEST_SHARE_LONG_SEC"
fi
# Faults for a test run (muse-resume/pipeline/fault_hooks.py): crash the worker once after N seconds, and make one
# cell fail. Test runs only: the worker refuses them outside a test run, and the unset above clears a stray copy
# in a node's own settings. worker.py prints a "fault hook:" line for each, so a run shows they were on.
if [ "$MODE" = speculative ]; then
  if [ -n "${PISOT_TEST_CRASH_AFTER_SEC:-}" ]; then
    case "$PISOT_TEST_CRASH_AFTER_SEC" in
      ''|*[!0-9]*|0*) log "bad PISOT_TEST_CRASH_AFTER_SEC=$PISOT_TEST_CRASH_AFTER_SEC (expected 1 to 3600 seconds)"; exit 2 ;;
    esac
    if [ "$PISOT_TEST_CRASH_AFTER_SEC" -gt 3600 ]; then
      log "bad PISOT_TEST_CRASH_AFTER_SEC=$PISOT_TEST_CRASH_AFTER_SEC (expected 1 to 3600 seconds)"; exit 2
    fi
    export PISOT_CRASH_AFTER_SEC="$PISOT_TEST_CRASH_AFTER_SEC"
  fi
  if [ -n "${PISOT_TEST_FAIL_CELL:-}" ]; then
    printf '%s' "$PISOT_TEST_FAIL_CELL" | grep -Eq '^[AB][1-9][0-9]?\.[01]\.[1-9][0-9]?$' ||
      { log "bad PISOT_TEST_FAIL_CELL=$PISOT_TEST_FAIL_CELL (expected one cell such as B12.1.4)"; exit 2; }
    export PISOT_FAIL_CELL="$PISOT_TEST_FAIL_CELL"
  fi
fi
# Flowline 1/4: in-memory fan-out (0..16) and low-water trigger (0..128) for the plain worker.
# Test runs only; proof work never reads them.
if [ "$MODE" = speculative ] && [ -n "${PISOT_TEST_SHARE_FANOUT:-}" ]; then
  case "$PISOT_TEST_SHARE_FANOUT" in
    ''|*[!0-9]*) log "bad PISOT_TEST_SHARE_FANOUT=$PISOT_TEST_SHARE_FANOUT (expected 0 to 16)"; exit 2 ;;
  esac
  if [ "$PISOT_TEST_SHARE_FANOUT" -gt 16 ]; then
    log "bad PISOT_TEST_SHARE_FANOUT=$PISOT_TEST_SHARE_FANOUT (expected 0 to 16)"; exit 2
  fi
  export PISOT_SHARE_FANOUT="$PISOT_TEST_SHARE_FANOUT"
fi
if [ "$MODE" = speculative ] && [ -n "${PISOT_TEST_SHARE_LOW_WATER:-}" ]; then
  case "$PISOT_TEST_SHARE_LOW_WATER" in
    ''|*[!0-9]*) log "bad PISOT_TEST_SHARE_LOW_WATER=$PISOT_TEST_SHARE_LOW_WATER (expected 0 to 128)"; exit 2 ;;
  esac
  if [ "$PISOT_TEST_SHARE_LOW_WATER" -gt 128 ]; then
    log "bad PISOT_TEST_SHARE_LOW_WATER=$PISOT_TEST_SHARE_LOW_WATER (expected 0 to 128)"; exit 2
  fi
  export PISOT_SHARE_LOW_WATER="$PISOT_TEST_SHARE_LOW_WATER"
fi
# Flowline 2/4: decouple enum_q from filter_lines and check candidate lines in parallel chunks.
# Test runs only; proof work never reads them.
if [ "$MODE" = speculative ] && [ -n "${PISOT_TEST_DECOUPLE_CHECK:-}" ]; then
  case "$PISOT_TEST_DECOUPLE_CHECK" in
    0|1) ;;
    *) log "bad PISOT_TEST_DECOUPLE_CHECK=$PISOT_TEST_DECOUPLE_CHECK (expected 0 or 1)"; exit 2 ;;
  esac
  export PISOT_DECOUPLE_CHECK="$PISOT_TEST_DECOUPLE_CHECK"
fi
if [ "$MODE" = speculative ] && [ -n "${PISOT_TEST_CHECK_CHUNK_LINES:-}" ]; then
  case "$PISOT_TEST_CHECK_CHUNK_LINES" in
    ''|*[!0-9]*|0) log "bad PISOT_TEST_CHECK_CHUNK_LINES=$PISOT_TEST_CHECK_CHUNK_LINES (expected 1 to 100000)"; exit 2 ;;
  esac
  if [ "$PISOT_TEST_CHECK_CHUNK_LINES" -gt 100000 ]; then
    log "bad PISOT_TEST_CHECK_CHUNK_LINES=$PISOT_TEST_CHECK_CHUNK_LINES (expected 1 to 100000)"; exit 2
  fi
  export PISOT_CHECK_CHUNK_LINES="$PISOT_TEST_CHECK_CHUNK_LINES"
fi
# Flowline 3/4: biased _split_spec cut point (10..90, default 50) and geometric initial E2 chunks (0|1).
# Test runs only; proof work never reads them.
if [ "$MODE" = speculative ] && [ -n "${PISOT_TEST_CLAIM_ORDER:-}" ]; then
  case "$PISOT_TEST_CLAIM_ORDER" in
    list|longest|balanced|random) ;;
    *) log "bad PISOT_TEST_CLAIM_ORDER=$PISOT_TEST_CLAIM_ORDER (expected list, longest, balanced or random)"; exit 2 ;;
  esac
  export PISOT_CLAIM_ORDER="$PISOT_TEST_CLAIM_ORDER"
fi
if [ "$MODE" = speculative ] && [ -n "${PISOT_TEST_SPLIT_DEPTH:-}" ]; then
  case "$PISOT_TEST_SPLIT_DEPTH" in
    ''|*[!0-9]*) log "bad PISOT_TEST_SPLIT_DEPTH=$PISOT_TEST_SPLIT_DEPTH (expected 0 to 99)"; exit 2 ;;
  esac
  if [ "$PISOT_TEST_SPLIT_DEPTH" -gt 99 ]; then
    log "bad PISOT_TEST_SPLIT_DEPTH=$PISOT_TEST_SPLIT_DEPTH (expected 0 to 99)"; exit 2
  fi
  export PISOT_SPLIT_DEPTH="$PISOT_TEST_SPLIT_DEPTH"
fi
if [ "$MODE" = speculative ] && [ -n "${PISOT_TEST_LAZY_CLAIM:-}" ]; then
  case "$PISOT_TEST_LAZY_CLAIM" in
    0|1) ;;
    *) log "bad PISOT_TEST_LAZY_CLAIM=$PISOT_TEST_LAZY_CLAIM (expected 0 or 1)"; exit 2 ;;
  esac
  export PISOT_LAZY_CLAIM="$PISOT_TEST_LAZY_CLAIM"
fi
# 0 stops A1 and B0 from using the shared A1B0 Q-cache in place of enumerating (muse-resume/pipeline/qcache_reuse.py).
# Test runs only: a proof run never reads PISOT_TEST_*, and one asked for it at the node keeps its own PISOT_QCACHE_REUSE.
if [ "$MODE" = speculative ] && [ -n "${PISOT_TEST_QCACHE_REUSE:-}" ]; then
  case "$PISOT_TEST_QCACHE_REUSE" in
    0|1) ;;
    *) log "bad PISOT_TEST_QCACHE_REUSE=$PISOT_TEST_QCACHE_REUSE (expected 0 or 1)"; exit 2 ;;
  esac
  # Said at start so a log shows which of node.env, the bucket (job_loop's "live settings" line) or this test setting decided.
  log "PISOT_QCACHE_REUSE=$PISOT_TEST_QCACHE_REUSE from PISOT_TEST_QCACHE_REUSE (replaces the node.env and bucket value for this test run)"
  export PISOT_QCACHE_REUSE="$PISOT_TEST_QCACHE_REUSE"
fi
if [ "$MODE" = speculative ] && [ -n "${PISOT_TEST_WALK:-}" ]; then
  case "$PISOT_TEST_WALK" in
    python|fast) ;;
    *) log "bad PISOT_TEST_WALK=$PISOT_TEST_WALK (expected python or fast)"; exit 2 ;;
  esac
  export PISOT_WALK_ENGINE="$PISOT_TEST_WALK"
fi
if [ "$MODE" = speculative ] && [ -n "${PISOT_TEST_SPLIT_BIAS_PCT:-}" ]; then
  case "$PISOT_TEST_SPLIT_BIAS_PCT" in
    ''|*[!0-9]*) log "bad PISOT_TEST_SPLIT_BIAS_PCT=$PISOT_TEST_SPLIT_BIAS_PCT (expected 10 to 90)"; exit 2 ;;
  esac
  if [ "$PISOT_TEST_SPLIT_BIAS_PCT" -lt 10 ] || [ "$PISOT_TEST_SPLIT_BIAS_PCT" -gt 90 ]; then
    log "bad PISOT_TEST_SPLIT_BIAS_PCT=$PISOT_TEST_SPLIT_BIAS_PCT (expected 10 to 90)"; exit 2
  fi
  export PISOT_SPLIT_BIAS_PCT="$PISOT_TEST_SPLIT_BIAS_PCT"
fi
if [ "$MODE" = speculative ] && [ -n "${PISOT_TEST_INIT_E2_GEO:-}" ]; then
  case "$PISOT_TEST_INIT_E2_GEO" in
    0|1) ;;
    *) log "bad PISOT_TEST_INIT_E2_GEO=$PISOT_TEST_INIT_E2_GEO (expected 0 or 1)"; exit 2 ;;
  esac
  export PISOT_INIT_E2_GEO="$PISOT_TEST_INIT_E2_GEO"
fi
ARGS=(--t-min "${PISOT_T_MIN:-1}" --t-max "${PISOT_T_MAX:-0}" --caps-mode "${PISOT_CAPS_MODE:-certified}"
      --workers "$WORKERS" --window "$WINDOW" --sub-timeout "${PISOT_SUB_TIMEOUT:-120}"
      --results-file "$DATA/q_search_results.jsonl")
if [ "$MODE" = speculative ]; then
  # Quarantine by namespace: own checkpoints and results, own test queue, no
  # shard, no proof ledger. worker.py --test-run enforces the same refusals,
  # so a speculative run cannot reach proof state by accident.
  ARGS=(--t-min "${PISOT_T_MIN:-1}" --t-max "${PISOT_T_MAX:-0}" --caps-mode "${PISOT_CAPS_MODE:-certified}"
        --workers "$WORKERS" --window "$WINDOW" --sub-timeout "${PISOT_SUB_TIMEOUT:-120}"
        --results-file "$SPEC_DIR/results.jsonl" --ckpt-dir "$SPEC_DIR/ckpt" --test-run "$RUN_ID")
  # PISOT_TEST_LEASE_TTL: seconds a claim lasts without a heartbeat before another node may
  # take it. Test runs only; the proof queue always uses the worker's own default (1800).
  case "${PISOT_TEST_LEASE_TTL:-1800}" in ''|*[!0-9]*|0) log "bad PISOT_TEST_LEASE_TTL: use whole seconds"; exit 2 ;; esac
  [ -n "$TEST_QUEUE" ] && ARGS+=(--s3-queue "$TEST_QUEUE" --lease-ttl "${PISOT_TEST_LEASE_TTL:-1800}")
  if [ -n "${PISOT_TEST_SURVIVORS:-}" ]; then
    ARGS=(--test-run "$RUN_ID" --run-dir "$SPEC_DIR" --survivors "$PISOT_TEST_SURVIVORS" --workers "$WORKERS"
          --t-min "${PISOT_T_MIN:-1}" --t-max "${PISOT_T_MAX:-0}" --per-cell "${PISOT_TEST_PER_CELL:-0}")
  fi
  if [ -n "${PISOT_TEST_CERTS:-}" ]; then
    ARGS=(--test-run "$RUN_ID" --run-dir "$SPEC_DIR" --certs "$PISOT_TEST_CERTS" --workers "$WORKERS")
  fi
  if [ -n "${PISOT_TEST_RECHECK:-}" ]; then
    ARGS=(--test-run "$RUN_ID" --run-dir "$SPEC_DIR" --dir "$DATA/recheck_inputs/$PISOT_TEST_RECHECK" --workers "$WORKERS")
  fi
  [ -n "${PISOT_TEST_PROGRAM:-}" ] && ARGS=(--run-dir "$SPEC_DIR" --src "$SRC" --workers "$WORKERS")
  [ -n "${PISOT_TEST_FOREIGN:-}" ] && ARGS=(--run-dir "$SPEC_DIR")
elif [ -n "${PISOT_S3_QUEUE:-}" ]; then ARGS+=(--s3-queue "$PISOT_S3_QUEUE")
elif [ -n "${PISOT_SHARD:-}" ]; then ARGS+=(--shard "$PISOT_SHARD"); fi
# Only some cells of the proof (PISOT_ONLY_CELLS=B13.1.7,B13.1.8): the worker claims just
# these. Every other cell stays as it is in the queue, pending for other nodes; nothing is
# marked excluded or done on its behalf. (A test run names its cells with PISOT_TEST_CELLS.)
if [ "$MODE" = proof ] && [ -n "${PISOT_ONLY_CELLS:-}" ]; then
  case "$PISOT_ONLY_CELLS" in *[!AB0-9.,]*) log "bad PISOT_ONLY_CELLS: write cells as B13.1.7,B13.1.8"; exit 2 ;; esac
  ARGS+=(--only-cells "$PISOT_ONLY_CELLS")
  log "proof work on these cells only: ${PISOT_ONLY_CELLS//,/ }"
fi
export PISOT_DRAIN_SECONDS="${PISOT_DRAIN_SECONDS:-30}" PISOT_PATIENT_DRAIN_SECONDS="${PISOT_PATIENT_DRAIN_SECONDS:-180}"
export PATH="$HOME/.local/bin:/usr/local/bin:$PATH"
# PISOT_AWS_LIB=1 (default): S3 calls run inside the worker with the pinned library that
# aws_lib.py installs, instead of starting the aws command for each one. Set =0 to disable.
# A test run can choose for itself (test.sh --set PISOT_TEST_AWS_LIB=1, or 0). Without the library: as before.
unset PISOT_AWS_LIB_DIR
AWS_LIB="${PISOT_AWS_LIB:-1}"; [ "$MODE" = speculative ] && AWS_LIB="${PISOT_TEST_AWS_LIB:-$AWS_LIB}"
_t_aws="$(_now_ms)"
if [ "$AWS_LIB" = 1 ]; then
  PISOT_AWS_LIB_DIR="$(python3 "$SRC/cluster/node/aws_lib.py" --root "$DATA/../aws_lib" </dev/null 2>>"$DATA/aws_lib.log")" \
    && export PISOT_AWS_LIB_DIR || unset PISOT_AWS_LIB_DIR
  log "aws library: ${PISOT_AWS_LIB_DIR:-not available, using the aws command (see $DATA/aws_lib.log)}"
  if [ -n "${PISOT_AWS_LIB_DIR:-}" ]; then
    [ $(( $(_now_ms) - _t_aws )) -ge 2000 ] && startup_log aws_lib "$_t_aws" installed || startup_log aws_lib "$_t_aws" ready_hit
  else
    startup_log aws_lib "$_t_aws" failed
  fi
else
  startup_log aws_lib "$_t_aws" off
fi

COMMIT=$(git -C "$SRC" rev-parse --short HEAD 2>/dev/null)

# Tell the laptop this boot is up: one tiny object, s3://<bucket>/queue/up/<node>.json, written
# once per boot, in the background, best effort (like park_self). ops/start.sh with
# START_WAIT=node reads it instead of probing over SSH. PISOT_UP_MARKER=0 turns it off.
# It lives under queue/ because node roles may write only status_*.json (public), queue/*,
# shadow/* and cost/*; an up/ key was refused on aws-west2 (2026-12-25).
up_marker() {
  [ "${PISOT_UP_MARKER:-1}" = 0 ] && return 0
  case "${PISOT_STATUS_S3_URI:-}" in s3://*) ;; *) return 0 ;; esac
  local b="${PISOT_STATUS_S3_URI#s3://}" boot; b="${b%%/*}"
  boot="$(cat /proc/sys/kernel/random/boot_id 2>/dev/null || echo noboot)"
  [ "$(cat "$DATA/up_marked" 2>/dev/null)" = "$boot" ] && { startup_log up_marker "$(_now_ms)" cached; return 0; }
  ( printf '{"cluster":"%s","boot_id":"%s","up_ts":%s,"commit":"%s"}\n' "$NAME" "$boot" "$(date -u +%s)" "$COMMIT" \
      | timeout 10 aws s3 cp - "s3://$b/queue/up/$NAME.json" --content-type application/json --only-show-errors >/dev/null 2>&1 \
      && echo "$boot" > "$DATA/up_marked" \
      || log "up marker not written (S3 refused it or timed out); START_WAIT=node falls back to SSH" ) &
  startup_log up_marker "$(_now_ms)" queued
}
up_marker

# Same fact as a push, for START_PUSH=1 on the laptop (ops/start.sh): one tiny ntfy message to
# the topic "<PISOT_NTFY_TOPIC>-up", which is not the phone's topic, so nothing buzzes. Off
# unless PISOT_UP_PUSH=1 and PISOT_NTFY_TOPIC are set. Once per boot, background, best effort.
up_push() {
  [ "${PISOT_UP_PUSH:-0}" = 1 ] && [ -n "${PISOT_NTFY_TOPIC:-}" ] || return 0
  command -v curl >/dev/null 2>&1 || { startup_log up_push "$(_now_ms)" no_curl; return 0; }
  local boot; boot="$(cat /proc/sys/kernel/random/boot_id 2>/dev/null || echo noboot)"
  [ "$(cat "$DATA/up_pushed" 2>/dev/null)" = "$boot" ] && { startup_log up_push "$(_now_ms)" cached; return 0; }
  ( curl -sf -m 10 -H "Title: $NAME" -H "Priority: min" \
      -d "up node=$NAME boot=$boot ts=$(date -u +%s) commit=$COMMIT" \
      "https://ntfy.sh/${PISOT_NTFY_TOPIC}-up" >/dev/null 2>&1 \
      && echo "$boot" > "$DATA/up_pushed" ) &
  startup_log up_push "$(_now_ms)" queued
}
up_push

# Power-on self-test (PISOT_POST=fast|long|off; fast for proof nodes, off for a node
# started for a test run, unless node.env says otherwise): once per boot and code
# version, before any other work. It is this same script as a private one-node test
# run, so it shows on the dashboard like any test, under the same budget guard. Its
# answers are then compared with the committed ledger. A node that fails does no work.
#   fast  t=8-9, the cells the search covers
#   long  t=8-10, the excluded cells too
# PISOT_POST_T_MAX (8-11) stops either at another line.
POST_FAIL=""
self_test() {
  local kind="$1" key id dir t0 rc pid stop=0 tmax caps timer
  case "$kind" in
    fast) tmax=9; caps=certified; timer=2 ;;
    long) tmax=10; caps=none; timer=10 ;;
    *) log "unknown PISOT_POST=$kind (expected fast, long or off)"; exit 2 ;;
  esac
  case "${PISOT_POST_T_MAX:-}" in
    '') ;;
    8|9|10|11) tmax=$PISOT_POST_T_MAX ;;
    *) log "bad PISOT_POST_T_MAX=$PISOT_POST_T_MAX (expected 8 to 11)"; exit 2 ;;
  esac
  key="$(cat /proc/sys/kernel/random/boot_id 2>/dev/null || echo noboot)|$COMMIT|$kind|$tmax"
  if [ "$(cat "$DATA/post_passed" 2>/dev/null)" = "$key" ]; then
    startup_log self_test "$(_now_ms)" cache_hit
    return 0
  fi
  for dir in "$DATA"/speculative/post-*/; do   # keep only failed ones, as evidence
    [ -f "$dir/passed" ] && rm -rf "$dir"
  done
  t0=$(date +%s)
  id="post-$kind-$(printf %s "$NAME" | tr -c 'A-Za-z0-9._-' - | cut -c1-32)-$t0"
  dir="$DATA/speculative/$id"
  log "self-test ($kind): t=8..$tmax, run $id"
  env PISOT_JOBS= PISOT_JOB_ID= PISOT_POST=off PISOT_MODE=speculative PISOT_SPECULATIVE_RUN_ID="$id" PISOT_TEST_SHARED=0 \
    PISOT_TEST_KIND="post-$kind" PISOT_TEST_BY="$(printf %s "$NAME" | cut -c1-24)" \
    PISOT_T_MIN=8 PISOT_T_MAX="$tmax" PISOT_CAPS_MODE="$caps" PISOT_SUB_TIMEOUT="$timer" \
    PISOT_HOLD=0 PISOT_POWEROFF_WHEN_DONE=0 PISOT_NTFY_TOPIC= PISOT_BARK_KEY= PISOT_TEST_SEARCHER= PISOT_TEST_VERIFIER= \
    PISOT_TEST_SURVIVORS= PISOT_TEST_CERTS= PISOT_TEST_PROGRAM= PISOT_TEST_FOREIGN= PISOT_TEST_RECHECK= PISOT_TEST_ABOUT= \
    bash "$SELF" >>"$DATA/post.log" 2>&1 &
  pid=$!
  trap 'stop=1; kill -TERM "$pid" 2>/dev/null' TERM INT
  trap 'stop=1; kill -USR1 "$pid" 2>/dev/null' USR1
  while :; do wait "$pid"; rc=$?; kill -0 "$pid" 2>/dev/null || break; done
  trap - TERM INT USR1
  # Stopped on request, or by the budget guard: not a verdict on the node.
  if [ "$stop" = 1 ] || [ "$rc" = 75 ]; then log "self-test stopped"; exit 75; fi
  if [ "$rc" != 0 ]; then POST_FAIL="the search exited with status $rc"
  elif ! python3 "$SRC/analysis/check_test_run.py" --run-dir "$dir" >"$dir/check.txt" 2>&1; then
    POST_FAIL="$(grep -m1 DIFFERENCE "$dir/check.txt" 2>/dev/null || echo 'the check did not run')"
  fi
  if [ -n "$POST_FAIL" ]; then log "self-test FAILED: $POST_FAIL (see $dir)"; startup_log self_test "$((t0 * 1000))" failed; return 0; fi
  touch "$dir/passed"; echo "$key" > "$DATA/post_passed"
  log "self-test ($kind) passed in $(( $(date +%s) - t0 )) s"
  startup_log self_test "$((t0 * 1000))" "ran,$kind"
}
if [ -z "${PISOT_POST:-}" ]; then
  PISOT_POST=off
fi
case "$PISOT_POST" in
  off|0) startup_log self_test "$(_now_ms)" off ;;
  *) if [ "$ALREADY_DONE" = 0 ] || [ "${PISOT_HOLD:-0}" = 1 ] || [ -n "$JOBS" ]; then self_test "$PISOT_POST"; fi ;;
esac

# The job loop starts this script again for each job, and once without work while there
# is none. Those runs have PISOT_JOB_ID set and PISOT_JOBS empty.
if [ -n "$JOBS" ] && [ -z "$POST_FAIL" ]; then
  exec python3 -u "$(dirname "$SELF")/job_loop.py"
fi

SIDECARS=()
# The job loop may stop this run at any moment and start another at once, so nothing it
# started may be left behind. Replaced below once there is a worker or a grace period.
[ -n "${PISOT_JOB_ID:-}" ] && trap 'kill $(jobs -p) 2>/dev/null; wait; exit 75' TERM INT USR1
if [ -n "${PISOT_STATUS_S3_URI:-}${PISOT_STATUS_GCS_URI:-}" ] && [ "$COST_UNRESTORED" = 0 ]; then
  FEED=(--s3-uri "${PISOT_STATUS_S3_URI:-}"); [ -n "${PISOT_STATUS_GCS_URI:-}" ] && FEED=(--gcs-uri "$PISOT_STATUS_GCS_URI")
  # --ntfy-alerts-only unconditionally: periodic status snapshots are off
  # entirely, and an old watch_status sidecar must not bring them back.
  python3 -u watch_status.py -i "${PISOT_STATUS_INTERVAL:-1}" "${FEED[@]}" --cost-state "$COST_STATE" \
    --grace-file "$GRACE_FILE" --hourly-usd "${PISOT_HOURLY_USD:-0}" --ntfy-topic "${PISOT_NTFY_TOPIC:-}" --ntfy-alerts-only \
    </dev/null >>"$DATA/status.log" 2>&1 &
  SIDECARS+=($!)
fi
BUDGET_HIT="$DATA/budget_hit"; rm -f "$BUDGET_HIT"
if [ -n "${PISOT_BUDGET_USD:-}" ] && [ -n "${PISOT_MACHINE_TYPE:-}" ]; then
  # A held node has no worker on purpose: keep the budget cap, drop the idle poweroff.
  # Otherwise the idle poweroff is only a backstop: it fires after the grace period
  # in case run.sh itself fails to power an idle node off.
  IDLE=$((GRACE / 60 + 10)); [ "${PISOT_HOLD:-0}" = 1 ] && IDLE=0
  python3 -u "$SRC/cluster/gcp_budget_guard.py" --watch --machine-type "$PISOT_MACHINE_TYPE" --idle-kill-min "$IDLE" \
    --hourly-usd "${PISOT_HOURLY_USD:-0}" --budget-usd "$PISOT_BUDGET_USD" \
    --ntfy-topic "${PISOT_NTFY_TOPIC:-}" --cost-state "$COST_STATE" --hit-file "$BUDGET_HIT" \
    --alert-state "$DATA/budget_alerts.json" --est-file "$DATA/budget_est.json" --stay-file "$STAY" \
    </dev/null >>"$DATA/budget.log" 2>&1 &
  SIDECARS+=($!)
fi
# Cost ledger (docs/COST_LEDGER.md): off unless PISOT_COST_LEDGER is "local" or an s3:// address.
if [ -n "${PISOT_COST_LEDGER:-}" ]; then
  ACT=proof${PISOT_JOB_ID:+:$PISOT_JOB_ID}
  if [ "$MODE" = speculative ]; then
    case "$RUN_ID" in post-*) ACT="selftest:$RUN_ID" ;; *) ACT="test:$RUN_ID" ;; esac
  fi
  [ "${PISOT_JOB_IDLE:-0}" = 1 ] && ACT=idle
  [ "${PISOT_HOLD:-0}" = 1 ] && ACT=hold
  act "$ACT"
  python3 -u "$SRC/cluster/cost.py" watch --data "$DATA" --node "$NAME" --hourly-usd "${PISOT_HOURLY_USD:-0}" \
    --uri "$PISOT_COST_LEDGER" </dev/null >>"$DATA/cost.log" 2>&1 &
  SIDECARS+=($!)
fi
# Spot interruption and disk space notices; only useful with a notice channel.
if [ -n "${PISOT_NTFY_TOPIC:-}${PISOT_BARK_KEY:-}" ]; then
  python3 -u "$SRC/cluster/node/node_watch.py" --data "$DATA" </dev/null >>"$DATA/node_watch.log" 2>&1 &
  SIDECARS+=($!)
fi
stop_sidecars() { [ "${#SIDECARS[@]}" -gt 0 ] && kill "${SIDECARS[@]}" 2>/dev/null; return 0; }
final_status() {  # [powering-off]: one last status upload, so the dashboard shows how the node ended
  [ -n "${PISOT_STATUS_S3_URI:-}${PISOT_STATUS_GCS_URI:-}" ] && [ "$COST_UNRESTORED" = 0 ] || return 0
  # `final_status powering-off` marks the upload as the last before the machine powers itself off; the dashboard then
  # shows "powering off" at once instead of the cloud's "running", which can lag by minutes.
  local off=(); [ "${1:-}" = powering-off ] && off=(--powering-off)
  python3 -u watch_status.py --once ${off[@]+"${off[@]}"} "${FEED[@]}" --cost-state "$COST_STATE" \
    --hourly-usd "${PISOT_HOURLY_USD:-0}" </dev/null >/dev/null 2>&1
  return 0
}
# A test run is over on this node (failed, stopped, idle): say so in one last
# status upload, so the dashboard drops the test row and goes back to normal.
# Call it after stop_sidecars. A finished run needs no call: the feed sees it.
end_test() {  # reason
  [ "$MODE" = speculative ] || return 0
  echo "$1" > "$SPEC_DIR/ended"
  final_status
}
# A test run's report (analysis/test_run_report.py) in its folder, when it ends.
test_report() {
  [ "$MODE" = speculative ] || return 0
  timeout 120 python3 "$SRC/analysis/test_run_report.py" --run-dir "$SPEC_DIR" --cost-now "$COST_STATE" \
    </dev/null > "$SPEC_DIR/report.md.tmp" 2>>"$DATA/worker.log" && mv "$SPEC_DIR/report.md.tmp" "$SPEC_DIR/report.md"
  return 0
}
# Test settings that cluster/ops/test.sh put on top of node.env (PISOT_TEST_OVERLAY names
# the file) go away before the machine powers off, so its next start is a normal one.
drop_test_overlay() {
  [ -n "${PISOT_TEST_OVERLAY:-}" ] && [ -f "$PISOT_TEST_OVERLAY" ] || return 0
  if [ -n "${SPEC_DIR:-}" ]; then mv -f "$PISOT_TEST_OVERLAY" "$SPEC_DIR/test.env.used"; else rm -f "$PISOT_TEST_OVERLAY"; fi
  log "test settings removed; the next start uses node.env alone"
}
# True when the machine itself is shutting down (spot interruption, a stop from the
# cloud or ops/stop.sh, poweroff), not just this service being stopped.
shutting_down() { [ "$(systemctl is-system-running 2>/dev/null)" = stopping ]; }
off_notice() {  # reason [headline] [priority] [tags]: the last notice before the machine goes off
  notify powered_off reason="$1" headline="${2:-powered off}" priority="${3:-default}" tags="${4:-zzz}" \
    data="$DATA" budget="${PISOT_BUDGET_USD:-}"
}

# Ends the cloud's billing before the poweroff, on clouds that go on billing a machine whose guest powered
# itself off (Oracle). A no-op on the others and when PISOT_CLOUD_STOP=0. It prints one line, never fails and
# never takes longer than 40 s, and the poweroff after it happens whatever it printed (cloud_stop.py).
cloud_stop() {
  [ "${PISOT_CLOUD_STOP:-1}" = 1 ] || return 0
  local out; out="$(timeout 40 python3 "$SRC/cluster/node/cloud_stop.py" 2>&1 | tail -n 1)" || true
  [ -n "$out" ] || out="cloud_stop: no answer"
  log "$out"; echo "$(date -u +%FT%TZ) $out" >> "$DATA/cloud_stop.log" 2>/dev/null || true
  return 0
}
# A poweroff on purpose leaves a marker beside the status file, s3://<bucket>/parked/<node>.json,
# so the orchestrator's watchdog (cluster/orchestrator) does not start the node again; a
# preemption leaves none. ops/start.sh removes it. Best effort: without S3 access, the
# watchdog still reads "finished" or "budget" from the status file.
park_self() {  # park_self "why"
  case "${PISOT_STATUS_S3_URI:-}" in s3://*) ;; *) return 0 ;; esac
  local b="${PISOT_STATUS_S3_URI#s3://}" why="${1//[^A-Za-z0-9 ._-]/}"; b="${b%%/*}"
  printf '{"cluster":"%s","parked_ts":%s,"reason":"%s","by":"node"}\n' "$NAME" "$(date -u +%s)" "powered itself off: $why" \
    | timeout 20 aws s3 cp - "s3://$b/parked/$NAME.json" --content-type application/json --only-show-errors >/dev/null 2>&1 || true
}

# wind_down.py failed (a bad setting, a crash, a kill): the grace period is a commitment, so
# it is waited out here, in 5-second steps. A stay_up file starts the count again, a budget
# cap ends it (GRC=3: the guard powers off itself), and a stop request ends it too.
grace_fallback_wait() {
  local n=0 total=$(( (GRACE + 4) / 5 ))      # steps of 5 s
  trap 'STOP_ASKED=1' TERM INT USR1
  while [ "$n" -lt "$total" ] && [ "$STOP_ASKED" = 0 ]; do
    if [ -f "$BUDGET_HIT" ]; then GRC=3; break; fi
    [ -f "$STAY" ] && n=0
    # the same file wind_down.py writes (cluster/grace_state.py), so the node still shows `grace`
    if [ -f "$STAY" ]; then printf '{"until": null, "stay": true}\n' > "$GRACE_FILE"
    else printf '{"until": %d, "stay": false}\n' "$(( $(date +%s) + (total - n) * 5 ))" > "$GRACE_FILE"; fi
    sleep 5; n=$((n + 1))
  done
  rm -f "$GRACE_FILE"
  trap - TERM INT USR1
}

# Out of work: keep the node up for the grace period (wind_down.py sends the notice
# with the poweroff time and the cost of the wait), then power off. The sidecars keep
# running meanwhile, so the budget cap still applies. Returns 1, without powering
# off, if a stop request arrives during the grace period.
power_off_after_grace() {  # headline detail [priority] [tags]
  act "grace:$(printf %s "$1" | tr 'A-Z ' 'a-z-')"
  # The grace period can be changed from the bucket (45 to 480 s, so the guard's idle backstop below still waits it out).
  GRACE="$(live_get PISOT_IDLE_GRACE_SEC "$GRACE")"
  case "$GRACE" in ''|*[!0-9]*) GRACE=45 ;; esac
  if [ "$GRACE" -gt 0 ]; then
    python3 -u "$SRC/cluster/node/wind_down.py" --headline "$1" --detail "$2" --grace-sec "$GRACE" \
      --priority "${3:-default}" --tags "${4:-hourglass}" \
      --hourly-usd "${PISOT_HOURLY_USD:-0}" --budget-usd "${PISOT_BUDGET_USD:-0}" \
      --budget-est "$DATA/budget_est.json" --cost-state "$COST_STATE" \
      --stay-file "$STAY" --hit-file "$BUDGET_HIT" --until-file "$GRACE_FILE" </dev/null >>"$DATA/wind_down.log" 2>&1 &
    GPID=$!; STOP_ASKED=0; GRC=0
    trap 'STOP_ASKED=1; kill -TERM "$GPID" 2>/dev/null' TERM INT USR1
    while :; do
      wait "$GPID"; GRC=$?
      kill -0 "$GPID" 2>/dev/null || break
    done
    trap - TERM INT USR1
    rm -f "$GRACE_FILE"      # wind_down.py removes it itself; this covers a wind_down.py that was killed
    if [ "$STOP_ASKED" = 0 ] && [ "$GRC" != 0 ] && [ "$GRC" != 3 ]; then
      log "wind_down.py ended with status $GRC; waiting out the grace period here"
      grace_fallback_wait
    fi
    if [ "$STOP_ASKED" = 1 ]; then
      log "stopped during the grace period; not powering off"
      stop_sidecars
      shutting_down && off_notice "machine shut down"
      return 1
    fi
    # Point of no return: ignore late preemption signals while parking and powering off.
    trap '' TERM INT USR1
    stop_sidecars; final_status powering-off
    # wind_down exit 3: the budget guard hit its cap, said so, and powers off itself.
    [ "$GRC" = 3 ] || off_notice "grace period over"
  else
    trap '' TERM INT USR1
    stop_sidecars; final_status powering-off
    off_notice "$2" "$1, off now" "${3:-default}" "${4:-zzz}"
  fi
  local park_reason="$1"
  [ "${GRC:-0}" = 3 ] && park_reason="budget cap"
  log "powering off ($park_reason)"
  drop_test_overlay
  park_self "$park_reason"
  cloud_stop
  sleep 5; sudo poweroff
  return 0
}

# Worker crash: notify at most every 30 min. systemd restarts run.sh, but after 10
# starts in 15 min (pisot-node.service) it gives up, and the node would sit idle and
# billing with no budget guard. So the 9th crash in 15 min ends in the grace period.
CRASH_LOOP=9
handle_crash() {  # rc
  local now recent last
  now=$(date +%s)
  echo "$now $1" >> "$DATA/crashes.log"
  tail -n 50 "$DATA/crashes.log" > "$DATA/crashes.log.tmp" && mv "$DATA/crashes.log.tmp" "$DATA/crashes.log"
  recent=$(awk -v t=$((now - 900)) '$1 >= t' "$DATA/crashes.log" | wc -l)
  # The job loop counts crashes per job itself and moves on to another job.
  if [ -z "${PISOT_JOB_ID:-}" ] && [ "$recent" -ge "$CRASH_LOOP" ]; then
    log "crash loop: $recent crashes in 15 min"
    [ "$MODE" = speculative ] && echo failed > "$SPEC_DIR/ended"  # the feed still runs
    power_off_after_grace "crash loop" "$recent crashes in the last 15 min" high warning
    return 0
  fi
  stop_sidecars; end_test failed
  last=$(cat "$DATA/crash_notified" 2>/dev/null); case "$last" in ''|*[!0-9]*) last=0 ;; esac
  if [ $((now - last)) -ge 1800 ]; then
    echo "$now" > "$DATA/crash_notified"
    notify worker_crashed rc="$1" recent="$recent" log="$DATA/worker.log"
  fi
}

# One "started" notice per boot and configuration, with the optional startup benchmark.
NOTIFY_PID=""
wait_notify() { [ -n "${NOTIFY_PID:-}" ] && wait "$NOTIFY_PID" 2>/dev/null || true; }
trap 'wait_notify' EXIT
startup_notice() {
  local _t_ntfy _t_bench _bench_on
  _bench_on="${PISOT_STARTUP_BENCH:-0}"
  [ "$MODE" = speculative ] && [ -n "${PISOT_TEST_STARTUP_BENCH:-}" ] && _bench_on="$PISOT_TEST_STARTUP_BENCH"
  [ -n "${PISOT_NTFY_TOPIC:-}${PISOT_BARK_KEY:-}" ] || { startup_log notify_started "$(_now_ms)" off; return 0; }
  local key bench=""
  key="$(cat /proc/sys/kernel/random/boot_id 2>/dev/null || echo noboot)|$SIG"
  [ "$(cat "$DATA/started_notified" 2>/dev/null)" = "$key" ] && { startup_log notify_started "$(_now_ms)" cached; return 0; }
  echo "$key" > "$DATA/started_notified"
  _t_bench="$(_now_ms)"
  if [ "$_bench_on" = 1 ] && [ "$(basename "$WORKER")" = worker.py ] && [ -x "$PIPE/enum_q" ]; then
    # Only the measured speed is reported; the bench's own time and cost guesses
    # assume this node does every cell alone, so they are left out.
    bench=$(timeout 180 python3 -u "$SRC/cluster/startup_bench.py" --workers "$WORKERS" \
      --t-min "${PISOT_T_MIN:-1}" --t-max "${PISOT_T_MAX:-0}" 2>/dev/null) || bench=failed
    startup_log startup_bench "$_t_bench" "$([ "$bench" = failed ] && echo failed || echo ran)"
  else
    startup_log startup_bench "$_t_bench" off
  fi
  _t_ntfy="$(_now_ms)"
  notify started commit="$COMMIT" mode="$MODE" tmin="${PISOT_T_MIN:-1}" tmax="${PISOT_T_MAX:-0}" \
    workers="$WORKERS" machine="${PISOT_MACHINE_TYPE:-}" rate="${PISOT_HOURLY_USD:-}" \
    budget="${PISOT_BUDGET_USD:-}" data="$DATA" bench="$bench" &
  NOTIFY_PID=$!
  startup_log notify_started "$_t_ntfy" queued
}

# The spend of the old machine could not be read (above): no paid work, one alert, then the normal power-off.
if [ "$COST_UNRESTORED" = 1 ]; then
  power_off_after_grace "spend unreadable" "its earlier spending could not be read, so it is powering off instead of running unseen" high warning || exit 75
  exit 0
fi

if [ -n "$POST_FAIL" ]; then
  if [ "${PISOT_HOLD:-0}" = 1 ]; then
    notify self_test_failed kind="$PISOT_POST" why="$POST_FAIL"
  else   # the grace notice doubles as the failure notice
    power_off_after_grace "self-test failed" "$POST_FAIL" high warning
    exit 0
  fi
fi

# PISOT_HOLD=1: keep the status feed and cost guard running, but start no worker
# (for testing deploy and teardown). Off by default. Stop requests end it cleanly.
if [ "${PISOT_HOLD:-0}" = 1 ]; then
  log "PISOT_HOLD=1: idle, status feed running, no search will start"
  trap 'stop_sidecars; shutting_down && off_notice "machine shut down"; exit 0' TERM INT USR1
  while :; do sleep 60 & wait $!; done
fi
# The job loop has no job for this node: the usual grace period, then off.
if [ "${PISOT_JOB_IDLE:-0}" = 1 ]; then
  log "no job: status feed and budget guard only"
  power_off_after_grace "out of work" "${PISOT_JOB_IDLE_WHY:-no job}" default zzz || exit 75
  exit 0
fi
DETAIL_DONE="t=${PISOT_T_MIN:-1}..${PISOT_T_MAX:-0} finished"
[ "$MODE" = proof ] && [ -n "${PISOT_ONLY_CELLS:-}" ] && DETAIL_DONE="cells ${PISOT_ONLY_CELLS//,/ } finished; the other cells were not this job's"
[ "$MODE" = speculative ] && [ -n "${PISOT_TEST_SURVIVORS:-}" ] && DETAIL_DONE="survivors from $(basename "$PISOT_TEST_SURVIVORS") checked"
[ "$MODE" = speculative ] && [ -n "${PISOT_TEST_CERTS:-}" ] && DETAIL_DONE="certificates in $(basename "$PISOT_TEST_CERTS") checked"
[ "$MODE" = speculative ] && [ -n "${PISOT_TEST_RECHECK:-}" ] && DETAIL_DONE="certificates in $(basename "$PISOT_TEST_RECHECK") rechecked"
[ "$MODE" = speculative ] && [ -n "${PISOT_TEST_PROGRAM:-}" ] && DETAIL_DONE="program finished"
[ "$MODE" = speculative ] && [ -n "${PISOT_TEST_FOREIGN:-}" ] && DETAIL_DONE="watched program ended"
if [ "$ALREADY_DONE" = 1 ]; then
  log "job already finished for this configuration; nothing to do"
  if [ "${PISOT_POWEROFF_WHEN_DONE:-1}" = 1 ]; then
    power_off_after_grace "job done earlier" "$DETAIL_DONE"
    exit 0
  fi
  stop_sidecars; exit 0
fi

# Stray guard (on by default; PISOT_STRAY_GUARD=0 turns it off, cluster/node/README.md).
# A test run must not start a second worker on top of one somebody started by hand, since
# the two would write the same run folder. strays.py reads /proc and signals nothing.
#   job node (PISOT_JOB_ID set): stop with 77; the job loop leaves the job alone for a
#                                minute and tries again.
#   service start:               wait here, so systemd does not restart us into its start
#                                limit. A stop request ends the wait with 75.
# A check that itself fails lets the run start: the guard must never keep a node idle.
stray_guard() {
  [ "$MODE" = speculative ] && [ "${PISOT_STRAY_GUARD:-1}" != 0 ] || return 0
  local _t_sg; _t_sg="$(_now_ms)"
  local out rc waited=0 told=-300 poll="${PISOT_STRAY_POLL:-30}"   # PISOT_STRAY_POLL: for tests
  case "$poll" in ''|*[!0-9]*|0) poll=30 ;; esac
  [ -z "${PISOT_JOB_ID:-}" ] &&
    trap 'stop_sidecars; shutting_down && off_notice "machine shut down"; exit 75' TERM INT USR1
  while :; do
    out=$(python3 "$SRC/cluster/node/strays.py" --run-id "$RUN_ID" --where run \
          --log "$DATA/stray_guard.log" </dev/null 2>/dev/null); rc=$?
    if [ "$rc" != 1 ]; then
      if [ "$rc" != 0 ]; then log "stray guard: could not check (status $rc); starting anyway"
      elif [ "$waited" -gt 0 ]; then log "stray guard: the other copy of $RUN_ID ended after ${waited}s; starting"
      else log "stray guard: no other copy of $RUN_ID is running"; fi
      startup_log stray_guard "$_t_sg" "rc=$rc,waited=${waited}s"
      [ -z "${PISOT_JOB_ID:-}" ] && trap - TERM INT USR1
      return 0
    fi
    if [ -n "${PISOT_JOB_ID:-}" ]; then
      log "stray guard: another copy of $RUN_ID is running, started outside the harness (${out//$'\n'/; }); not starting a second one"
      stop_sidecars; exit 77
    fi
    if [ $((waited - told)) -ge 300 ]; then
      log "stray guard: another copy of $RUN_ID is running, started outside the harness (${out//$'\n'/; }); waiting for it to end (${waited}s so far)"
      told=$waited
    fi
    sleep "$poll" & wait $!
    waited=$((waited + poll))
  done
}
stray_guard
startup_notice
if [ -n "${PISOT_TEST_PROGRAM:-}" ]; then
  log "starting a program job at $COMMIT: $WORKERS workers, code ${PISOT_TEST_CODE:-?}"
else
  log "starting at $COMMIT: $WORKERS workers, t=${PISOT_T_MIN:-1}..${PISOT_T_MAX:-0}, mode=$MODE"
fi
python3 -u "$WORKER" "${ARGS[@]}" >>"$DATA/worker.log" 2>&1 &
WPID=$!
# Forward stop requests; the worker drains and exits 75.
STOP_ASKED=0
trap 'STOP_ASKED=1; act drain; kill -TERM "$WPID" 2>/dev/null' TERM INT
trap 'STOP_ASKED=1; act drain; kill -USR1 "$WPID" 2>/dev/null' USR1
rc=0
while :; do
  wait "$WPID"; rc=$?
  kill -0 "$WPID" 2>/dev/null || break   # interrupted by a trapped signal: keep waiting
done
# Keep sidecars cleaned up if a preemption signal lands during post-worker reporting.
trap 'STOP_ASKED=1; stop_sidecars; exit 75' TERM INT USR1
# A stop that lands before the worker has installed its signal handlers kills it with
# the default action (130/143/138). Nothing was lost; treat it as a stop on request.
if [ "$STOP_ASKED" = 1 ] && { [ "$rc" = 143 ] || [ "$rc" = 130 ] || [ "$rc" = 138 ]; }; then rc=75; fi

# The sidecars keep running through a grace period; each branch stops them.
case "$rc" in
  0)  log "job finished"
      echo "$SIG" > "$JOB_DONE"
      HEAD_DONE="job done"; PRIO=default; TAGS=white_check_mark; FLEET_DONE=0
      [ "$MODE" = speculative ] && HEAD_DONE="test run done" && DETAIL_DONE="$RUN_ID: $DETAIL_DONE"
      test_report
      # Exit 0 means every cell in the queue is done, so several nodes can get here.
      # The first to claim <queue>/fleet/finished.json announces the whole fleet.
      # Not with PISOT_ONLY_CELLS: this node finished its cells, not the queue.
      if [ -n "${PISOT_NTFY_TOPIC:-}${PISOT_BARK_KEY:-}" ] && [ "$MODE" = proof ] && [ -n "${PISOT_S3_QUEUE:-}" ] && [ -z "${PISOT_ONLY_CELLS:-}" ] &&
         CELLS=$(timeout 60 python3 "$SRC/cluster/node/fleet_done.py" --s3-queue "$PISOT_S3_QUEUE" \
                 </dev/null 2>>"$DATA/worker.log"); then
        HEAD_DONE="FLEET DONE"; PRIO=high; TAGS=tada; FLEET_DONE=1
        DETAIL_DONE="${CELLS:-all} cells finished (t=${PISOT_T_MIN:-1}..${PISOT_T_MAX:-0})"
      fi
      if [ "${PISOT_POWEROFF_WHEN_DONE:-1}" = 1 ]; then
        # The grace notice doubles as the "job done" notice: one ping, not two.
        power_off_after_grace "$HEAD_DONE" "$DETAIL_DONE" "$PRIO" "$TAGS"
        exit 0
      fi
      stop_sidecars; final_status
      notify job_done detail="$DETAIL_DONE" fleet="$FLEET_DONE" test="$([ "$MODE" = speculative ] && echo 1)"
      exit 0 ;;
  75) stop_sidecars; end_test stopped; test_report
      if [ "$STOP_ASKED" = 0 ] && [ -f "$BUDGET_HIT" ]; then
        # The budget guard stopped the worker. It was just killed with the other
        # sidecars, so power off here or the node idles and keeps billing. No grace
        # period: the cap is the cap (the guard already sent the notice).
        log "budget cap reached ($(cat "$BUDGET_HIT")); progress is checkpointed; powering off"
        test_report; drop_test_overlay; final_status powering-off
        park_self "budget cap"
        cloud_stop
        sleep 5; sudo poweroff; exit 75
      fi
      log "stopped on request; progress is checkpointed and resumes at next start"
      shutting_down && off_notice "machine shut down"
      exit 75 ;;
  76) # Idle, but the job is NOT finished: every remaining cell is leased by
      # another node. Never write job_done here. Checkpoints were uploaded before
      # leases were released, so whoever runs a cell resumes from the furthest copy.
      # This is the queue's version of a shard imbalance: this node is out of work
      # while others still have some. The notice says how many cells they hold.
      log "idle: remaining cells are leased by other nodes; job not finished"
      [ "$MODE" = speculative ] && echo idle > "$SPEC_DIR/ended"  # other nodes carry the run on
      HELD=$(grep 'remaining cells are leased by other nodes' "$DATA/worker.log" 2>/dev/null | tail -n 1 |
             grep -o "'[^']*'" | wc -l)
      if [ "${PISOT_POWEROFF_WHEN_IDLE:-1}" = 1 ]; then
        case "${HELD:-0}" in
          0) IDLE_DETAIL="other nodes hold the remaining cells" ;;
          1) IDLE_DETAIL="1 cell still held by another node" ;;
          *) IDLE_DETAIL="$HELD cells still held by other nodes" ;;
        esac
        power_off_after_grace "idle" "$IDLE_DETAIL" default zzz || exit 75
        exit 0
      fi
      stop_sidecars; [ "$MODE" = speculative ] && final_status
      exit 76 ;;   # systemd Restart=on-failure retries the claims in 30 s
  79) # The worker has nothing left to do, but cells were dropped after three errors each (its quarantine):
      # they have no result, so the job is NOT finished. Never write job_done here, and never announce the
      # fleet as done. As a job the loop leaves it alone (79); on its own the node powers off after the grace
      # period, or ends as stopped (75) so systemd does not run the same failing cells again every 30 s.
      log "cells were dropped after repeated errors; job not finished (see worker.log)"
      end_test failed; test_report
      if [ "${PISOT_POWEROFF_WHEN_IDLE:-1}" = 1 ]; then
        power_off_after_grace "cells dropped" "cells dropped after repeated errors; job not finished" high warning || exit 75
        exit 0
      fi
      stop_sidecars
      [ -n "${PISOT_JOB_ID:-}" ] && exit 79
      exit 75 ;;
  78) # A program job's program ended with a failed or incomplete result (exit 3 or 4, or items skipped in a work list).
      # Not done, and not a crash: no crash count, no crash notice. The output was uploaded.
      log "the program ended without a pass; job not finished, not tried again by itself"
      stop_sidecars; end_test failed; test_report
      exit 78 ;;
  *)  log "worker exited with status $rc"
      handle_crash "$rc"
      exit "$rc" ;;
esac
