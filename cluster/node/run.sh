#!/usr/bin/env bash
# Node entry point (systemd ExecStart). The same on every node; behaviour comes
# from /etc/pisot/node.env. Starts the worker plus its status feed and cost guard,
# forwards stop signals so the worker can drain cleanly, and reports how it ended:
#   worker exit 0   whole job finished -> mark done, optionally power off
#   worker exit 75  stopped on request, work remains -> resume at next start
#   worker exit 76  idle, remaining cells leased by other nodes -> NOT done
#                   (power off if PISOT_POWEROFF_WHEN_IDLE=1, the default)
#   anything else   crash -> exit non-zero so systemd restarts it
set -u
[ -z "${PISOT_NODE_NAME:-}" ] && [ -r /etc/pisot/node.env ] && { set -a; . /etc/pisot/node.env; set +a; }

SRC="${PISOT_SRC:-/opt/pisot/src}"
DATA="${PISOT_DATA:-/var/lib/pisot/data}"
PIPE="$SRC/muse-resume/pipeline"
NAME="${PISOT_NODE_NAME:-node}"
export PISOT_RUN_MODE="${PISOT_RUN_MODE:-proof}"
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
notify() {  # title body
  [ -n "${PISOT_NTFY_TOPIC:-}" ] || return 0
  python3 -c "import sys,urllib.request as u; u.urlopen(u.Request('https://ntfy.sh/'+sys.argv[1], data=sys.argv[3].encode(), headers={'Title': sys.argv[2]}, method='POST'), timeout=15).read()" \
    "$PISOT_NTFY_TOPIC" "$1" "$2" >/dev/null 2>&1 || true
}

MODE="${PISOT_MODE:-proof}"
case "$MODE" in
  proof) ;;
  speculative)
    [ -n "${PISOT_SPECULATIVE_RUN_ID:-}" ] || { log "PISOT_MODE=speculative needs PISOT_SPECULATIVE_RUN_ID (its output namespace)"; exit 2; }
    ;;
  *) log "unknown PISOT_MODE=$MODE (expected proof or speculative)"; exit 2 ;;
esac

SIG="${PISOT_T_MIN:-1}-${PISOT_T_MAX:-0}|${PISOT_S3_QUEUE:-}|${PISOT_SHARD:-}|${PISOT_CAPS_MODE:-certified}|mode=$MODE"
[ "$MODE" = speculative ] && SIG="$SIG|run=${PISOT_SPECULATIVE_RUN_ID}"
if [ -f "$DATA/job_done" ] && [ "$(cat "$DATA/job_done")" = "$SIG" ]; then
  log "job already finished for this configuration; nothing to do"
  exit 0
fi

WORKERS="${PISOT_WORKERS:-$(nproc)}"
WINDOW="${PISOT_WINDOW:-$((WORKERS + 2))}"
ARGS=(--t-min "${PISOT_T_MIN:-1}" --t-max "${PISOT_T_MAX:-0}" --caps-mode "${PISOT_CAPS_MODE:-certified}"
      --workers "$WORKERS" --window "$WINDOW" --sub-timeout "${PISOT_SUB_TIMEOUT:-120}"
      --results-file "$DATA/q_search_results.jsonl")
if [ "$MODE" = speculative ]; then
  # Quarantine by namespace: own checkpoints and results, no queue claims,
  # no shard, no proof ledger. worker.py --ckpt-dir enforces the same
  # refusals, so a speculative run cannot reach proof state by accident.
  SPEC_DIR="$DATA/speculative/${PISOT_SPECULATIVE_RUN_ID}"
  mkdir -p "$SPEC_DIR/ckpt"
  ARGS=(--t-min "${PISOT_T_MIN:-1}" --t-max "${PISOT_T_MAX:-0}" --caps-mode "${PISOT_CAPS_MODE:-certified}"
        --workers "$WORKERS" --window "$WINDOW" --sub-timeout "${PISOT_SUB_TIMEOUT:-120}"
        --results-file "$SPEC_DIR/results.jsonl" --ckpt-dir "$SPEC_DIR/ckpt")
elif [ -n "${PISOT_S3_QUEUE:-}" ]; then ARGS+=(--s3-queue "$PISOT_S3_QUEUE")
elif [ -n "${PISOT_SHARD:-}" ]; then ARGS+=(--shard "$PISOT_SHARD"); fi
export PISOT_DRAIN_SECONDS="${PISOT_DRAIN_SECONDS:-30}" PISOT_PATIENT_DRAIN_SECONDS="${PISOT_PATIENT_DRAIN_SECONDS:-180}"
export PATH="$HOME/.local/bin:/usr/local/bin:$PATH"

SIDECARS=()
if [ -n "${PISOT_STATUS_S3_URI:-}${PISOT_STATUS_GCS_URI:-}" ]; then
  FEED=(--s3-uri "${PISOT_STATUS_S3_URI:-}"); [ -n "${PISOT_STATUS_GCS_URI:-}" ] && FEED=(--gcs-uri "$PISOT_STATUS_GCS_URI")
  python3 -u watch_status.py -i "${PISOT_STATUS_INTERVAL:-1}" "${FEED[@]}" --cost-state "$DATA/cost_state.json" \
    --hourly-usd "${PISOT_HOURLY_USD:-0}" ${PISOT_NTFY_TOPIC:+--ntfy-topic "$PISOT_NTFY_TOPIC" --ntfy-alerts-only} \
    </dev/null >>"$DATA/status.log" 2>&1 &
  SIDECARS+=($!)
fi
BUDGET_HIT="$DATA/budget_hit"; rm -f "$BUDGET_HIT"
if [ -n "${PISOT_BUDGET_USD:-}" ] && [ -n "${PISOT_MACHINE_TYPE:-}" ]; then
  # A held node has no worker on purpose: keep the budget cap, drop the idle poweroff.
  IDLE=10; [ "${PISOT_HOLD:-0}" = 1 ] && IDLE=0
  python3 -u "$SRC/cluster/gcp_budget_guard.py" --watch --machine-type "$PISOT_MACHINE_TYPE" --idle-kill-min "$IDLE" \
    --hourly-usd "${PISOT_HOURLY_USD:-0}" --budget-usd "$PISOT_BUDGET_USD" \
    --ntfy-topic "${PISOT_NTFY_TOPIC:-}" --cost-state "$DATA/cost_state.json" --hit-file "$BUDGET_HIT" \
    </dev/null >>"$DATA/budget.log" 2>&1 &
  SIDECARS+=($!)
fi
stop_sidecars() { [ "${#SIDECARS[@]}" -gt 0 ] && kill "${SIDECARS[@]}" 2>/dev/null; return 0; }

# PISOT_HOLD=1: keep the status feed and cost guard running, but start no worker
# (for testing deploy and teardown). Off by default. Stop requests end it cleanly.
if [ "${PISOT_HOLD:-0}" = 1 ]; then
  log "PISOT_HOLD=1: idle, status feed running, no search will start"
  trap 'stop_sidecars; exit 0' TERM INT USR1
  while :; do sleep 60 & wait $!; done
fi
log "starting at $(git -C "$SRC" rev-parse --short HEAD): $WORKERS workers, t=${PISOT_T_MIN:-1}..${PISOT_T_MAX:-0}, mode=$MODE"
python3 -u worker.py "${ARGS[@]}" >>"$DATA/worker.log" 2>&1 &
WPID=$!
# Forward stop requests; the worker drains and exits 75.
STOP_ASKED=0
trap 'STOP_ASKED=1; kill -TERM "$WPID" 2>/dev/null' TERM INT
trap 'STOP_ASKED=1; kill -USR1 "$WPID" 2>/dev/null' USR1
rc=0
while :; do
  wait "$WPID"; rc=$?
  kill -0 "$WPID" 2>/dev/null || break   # interrupted by a trapped signal: keep waiting
done
trap - TERM INT USR1
stop_sidecars
# A stop that lands before the worker has installed its signal handlers kills it with
# the default action (130/143/138). Nothing was lost; treat it as a stop on request.
if [ "$STOP_ASKED" = 1 ] && { [ "$rc" = 143 ] || [ "$rc" = 130 ] || [ "$rc" = 138 ]; }; then rc=75; fi

case "$rc" in
  0)  log "job finished"
      echo "$SIG" > "$DATA/job_done"
      [ -n "${PISOT_STATUS_S3_URI:-}${PISOT_STATUS_GCS_URI:-}" ] &&
        python3 -u watch_status.py --once "${FEED[@]}" --cost-state "$DATA/cost_state.json" \
          --hourly-usd "${PISOT_HOURLY_USD:-0}" >/dev/null 2>&1
      notify "Pisot $NAME: job done" "t=${PISOT_T_MIN:-1}..${PISOT_T_MAX:-0} finished on $NAME."
      if [ "${PISOT_POWEROFF_WHEN_DONE:-1}" = 1 ]; then sleep 5; sudo poweroff; fi
      exit 0 ;;
  75) if [ "$STOP_ASKED" = 0 ] && [ -f "$BUDGET_HIT" ]; then
        # The budget guard stopped the worker. It was just killed with the other
        # sidecars, so power off here or the node idles and keeps billing.
        log "budget cap reached ($(cat "$BUDGET_HIT")); progress is checkpointed; powering off"
        sleep 5; sudo poweroff; exit 75
      fi
      log "stopped on request; progress is checkpointed and resumes at next start"; exit 75 ;;
  76) # Idle, but the job is NOT finished: every remaining cell is leased by
      # another node. Never write job_done here. Checkpoints were uploaded before
      # leases were released, so whoever runs a cell resumes from the furthest copy.
      log "idle: remaining cells are leased by other nodes; job not finished"
      if [ "${PISOT_POWEROFF_WHEN_IDLE:-1}" = 1 ]; then sleep 5; sudo poweroff; exit 0; fi
      exit 76 ;;   # systemd Restart=on-failure retries the claims in 30 s
  *)  log "worker exited with status $rc"; exit "$rc" ;;
esac
