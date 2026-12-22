#!/usr/bin/env bash
# Offline tests for how run.sh ends: budget stop, operator stop, job done, idle,
# the grace period before poweroff, crashes and crash loops.
# python3, sudo and sleep are stubs; nothing real is touched or sent.
#   bash cluster/node/test_run_budget.sh
set -u
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
T="$(mktemp -d)"; trap 'rm -rf "$T"' EXIT
mkdir -p "$T/src/muse-resume/pipeline" "$T/src/cluster/node" "$T/bin"
cp "$HERE/run.sh" "$T/src/cluster/node/"
cat > "$T/bin/python3" <<'STUB'
#!/bin/bash
case "$*" in
  *gcp_budget_guard.py*)
    if [ "$SCENARIO" = budget ]; then
      while [ $# -gt 0 ]; do [ "$1" = --hit-file ] && echo "14.30 of 15.00" > "$2"; shift; done
      touch "$T/worker_stop"
    fi
    exec /bin/sleep 30 ;;
  *wind_down.py*)
    echo "wind_down $*" >> "$T/calls.log"
    if [ "$SCENARIO" = grace_stop ]; then touch "$T/grace_up"; exec /bin/sleep 30; fi
    exit 0 ;;
  *pisot_ntfy.py*)
    echo "ntfy $*" >> "$T/calls.log"; exit 0 ;;
  *worker.py*)
    [ -n "${WORKER_RC:-}" ] && exit "$WORKER_RC"
    trap 'exit 75' TERM
    touch "$T/worker_up"
    for _ in $(seq 100); do [ -f "$T/worker_stop" ] && exit 75; /bin/sleep 0.1; done; exit 9 ;;
esac
STUB
printf '#!/bin/bash\necho "$*" >> "$T/sudo.log"\n' > "$T/bin/sudo"
printf '#!/bin/bash\nexit 0\n' > "$T/bin/sleep"
chmod +x "$T"/bin/*
export T HOME="$T/home" PISOT_SRC="$T/src" PISOT_BUDGET_USD=15 PISOT_MACHINE_TYPE=x PISOT_WORKERS=1
export PISOT_NTFY_TOPIC=on PISOT_NODE_NAME=test   # any non-empty topic; the stub sends nothing
FAIL=0
check() { if [ "$2" = "$3" ]; then echo "ok   $1"; else echo "FAIL $1: got '$2', want '$3'"; FAIL=1; fi; }
has() { grep -c -- "$1" "$T/calls.log" 2>/dev/null || true; }
run() { # scenario [data-dir-name] [VAR=value ...]
  export SCENARIO=$1 PISOT_DATA="$T/data_${2:-$1}"; mkdir -p "$PISOT_DATA"; shift; shift || true
  rm -f "$T/sudo.log" "$T/worker_stop" "$T/worker_up" "$T/grace_up" "$T/calls.log"
  : > "$T/sudo.log"; : > "$T/calls.log"
  echo stale > "$PISOT_DATA/budget_hit"   # left by an earlier run: must be ignored
  env "$@" PATH="$T/bin:$PATH" bash "$T/src/cluster/node/run.sh" > "$T/out" 2>&1 & P=$!
  if [ "$SCENARIO" = operator ] || [ "$SCENARIO" = grace_stop ]; then
    local flag=worker_up; [ "$SCENARIO" = grace_stop ] && flag=grace_up
    for _ in $(seq 50); do [ -f "$T/$flag" ] && break; /bin/sleep 0.1; done
    kill -TERM $P
  fi
  wait $P; RC=$?
}

run budget
check "budget stop exits 75" "$RC" 75
check "budget stop powers off" "$(cat "$T/sudo.log")" poweroff
check "budget stop has no grace period" "$(has wind_down)" 0
check "budget stop never marks the job done" "$([ -f "$PISOT_DATA/job_done" ] && echo yes)" ""

run operator
check "operator stop exits 75" "$RC" 75
check "operator stop does not power off" "$(cat "$T/sudo.log")" ""

run done done WORKER_RC=0
check "job done exits 0" "$RC" 0
check "job done is marked" "$([ -f "$PISOT_DATA/job_done" ] && echo yes)" yes
check "job done waits out the grace period" "$(has '--headline job done --detail')" 1
check "grace period is 30 min by default" "$(has '--grace-min 30 ')" 1
check "job done then powers off" "$(cat "$T/sudo.log")" poweroff
check "one notice, not two (grace notice doubles as job done)" "$(has '--title job done')" 0
check "startup notice sent" "$(has '--title started')" 1

run done done
check "restarted done node exits 0" "$RC" 0
check "restarted done node waits out a grace period" "$(has '--headline job done earlier')" 1
check "restarted done node powers off" "$(cat "$T/sudo.log")" poweroff
check "no second startup notice" "$(has '--title started')" 0

run done done_nopower WORKER_RC=0 PISOT_POWEROFF_WHEN_DONE=0
check "done without poweroff exits 0" "$RC" 0
check "done without poweroff sends job done" "$(has '--title job done ')" 1
check "done without poweroff stays up" "$(cat "$T/sudo.log")" ""

run done done_nograce WORKER_RC=0 PISOT_IDLE_GRACE_MIN=0
check "grace 0 skips the wait" "$(has wind_down)" 0
check "grace 0 says off now" "$(has '--title job done, off now')" 1
check "grace 0 powers off" "$(cat "$T/sudo.log")" poweroff

run idle idle WORKER_RC=76
check "idle exits 0 after the grace period" "$RC" 0
check "idle waits out the grace period" "$(has '--headline idle --detail Others hold')" 1
check "idle powers off" "$(cat "$T/sudo.log")" poweroff
check "idle never marks the job done" "$([ -f "$PISOT_DATA/job_done" ] && echo yes)" ""

run idle idle_keep WORKER_RC=76 PISOT_POWEROFF_WHEN_IDLE=0
check "idle without poweroff exits 76" "$RC" 76
check "idle without poweroff has no grace period" "$(has wind_down)" 0
check "idle without poweroff stays up" "$(cat "$T/sudo.log")" ""

run grace_stop grace_stop WORKER_RC=0
check "stop during the grace period exits 0" "$RC" 0
check "stop during the grace period does not power off" "$(cat "$T/sudo.log")" ""

run crash crash WORKER_RC=9
check "crash exits with the worker's status" "$RC" 9
check "crash sends a notice" "$(has '--title worker crashed')" 1
check "crash does not power off" "$(cat "$T/sudo.log")" ""
run crash crash WORKER_RC=9
check "second crash within 30 min sends no notice" "$(has '--title worker crashed')" 0

mkdir -p "$T/data_loop"; now=$(date +%s)
for _ in 1 2 3 4 5 6 7 8; do echo "$now 9"; done > "$T/data_loop/crashes.log"   # 8 recent crashes
run crash loop WORKER_RC=9
check "crash loop waits out the grace period" "$(has '--headline crash loop')" 1
check "crash loop powers off" "$(cat "$T/sudo.log")" poweroff

[ $FAIL = 0 ] && echo "all passed" || { cat "$T/out"; exit 1; }
