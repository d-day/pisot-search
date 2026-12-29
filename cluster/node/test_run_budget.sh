#!/usr/bin/env bash
# Offline tests for how run.sh ends: budget stop, operator stop, job done, idle,
# fleet done, the grace period before poweroff, "powered off" notices, crashes and
# crash loops. python3, sudo, sleep and systemctl are stubs; nothing real is touched
# or sent.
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
    [ "$SCENARIO" = grace_cap ] && exit 3   # budget cap hit during the grace period
    [ "$SCENARIO" = grace_fail ] && exit 2  # wind_down.py itself failed (bad setting, crash)
    exit 0 ;;
  *fleet_done.py*)
    [ "${FLEET:-}" = won ] && { echo 263; exit 0; }; exit 1 ;;
  *pisot_ntfy.py*)
    echo "ntfy $*" >> "$T/calls.log"; exit 0 ;;
  *worker.py*)
    [ -n "${WORKER_RC:-}" ] && exit "$WORKER_RC"
    trap 'exit 75' TERM
    touch "$T/worker_up"
    for _ in $(seq 100); do [ -f "$T/worker_stop" ] && exit 75; /bin/sleep 0.1; done; exit 9 ;;
esac
STUB
printf '#!/bin/bash\necho "$*" >> "$T/sudo.log"; echo "sudo $*" >> "$T/calls.log"\n' > "$T/bin/sudo"
printf '#!/bin/bash\necho "sleep $*" >> "$T/calls.log"\nexit 0\n' > "$T/bin/sleep"
printf '#!/bin/bash\necho "${SYSTEM_STATE:-running}"\n' > "$T/bin/systemctl"
chmod +x "$T"/bin/*
export T HOME="$T/home" PISOT_SRC="$T/src" PISOT_BUDGET_USD=15 PISOT_MACHINE_TYPE=x PISOT_WORKERS=1
export PISOT_POST=off   # tested in test_run.sh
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
check "budget stop: the guard's notice is the last word" "$(has 'pisot_ntfy.py powered_off')" 0
check "budget stop never marks the job done" "$([ -f "$PISOT_DATA/job_done" ] && echo yes)" ""

run operator
check "operator stop exits 75" "$RC" 75
check "operator stop does not power off" "$(cat "$T/sudo.log")" ""
check "operator stop sends no powered-off notice" "$(has 'pisot_ntfy.py powered_off')" 0

run operator op_shutdown SYSTEM_STATE=stopping
check "machine shutdown exits 75" "$RC" 75
check "machine shutdown sends powered off" "$(has 'pisot_ntfy.py powered_off')" 1
check "it says why" "$(has 'reason=machine shut down headline=powered off')" 1
check "with the spend and budget" "$(has "data=$PISOT_DATA budget=15")" 1

run done done WORKER_RC=0
check "job done exits 0" "$RC" 0
check "job done is marked" "$([ -f "$PISOT_DATA/job_done" ] && echo yes)" yes
check "job done waits out the grace period" "$(has '--headline job done --detail')" 1
check "grace period is 45 s by default" "$(has '--grace-sec 45 ')" 1
check "job done then powers off" "$(cat "$T/sudo.log")" poweroff
check "one notice, not two (grace notice doubles as job done)" "$(has 'pisot_ntfy.py job_done')" 0
check "powered off after the grace period" "$(has 'pisot_ntfy.py powered_off')" 1
check "it says the grace period is over" "$(has 'reason=grace period over')" 1
check "no fleet claim without a queue" "$(has 'FLEET DONE')" 0
check "startup notice sent" "$(has 'pisot_ntfy.py started commit=')" 1
check "startup notice: range, workers, budget" "$(has 'tmin=1 tmax=0 workers=1 machine=x rate= budget=15')" 1

run done done
check "restarted done node exits 0" "$RC" 0
check "restarted done node waits out a grace period" "$(has '--headline job done earlier')" 1
check "restarted done node powers off" "$(cat "$T/sudo.log")" poweroff
check "no second startup notice" "$(has 'pisot_ntfy.py started')" 0

run done done_nopower WORKER_RC=0 PISOT_POWEROFF_WHEN_DONE=0
check "done without poweroff exits 0" "$RC" 0
check "done without poweroff sends job done" "$(has 'pisot_ntfy.py job_done detail=t=1..0 finished fleet=0')" 1
check "done without poweroff stays up" "$(cat "$T/sudo.log")" ""

run done done_nograce WORKER_RC=0 PISOT_IDLE_GRACE_SEC=0
check "grace 0 skips the wait" "$(has wind_down)" 0
check "grace 0 says off now" "$(has 'reason=t=1..0 finished headline=job done, off now priority=default')" 1
check "grace 0 powers off" "$(cat "$T/sudo.log")" poweroff
check "grace 0: one notice" "$(grep -c -- 'pisot_ntfy.py' "$T/calls.log")" 2   # started + off now

run done fleet WORKER_RC=0 PISOT_S3_QUEUE=s3://b/q FLEET=won
check "first node to finish announces the fleet" \
  "$(has '--headline FLEET DONE --detail 263 cells finished (t=1..0) --grace-sec 45 --priority high --tags tada')" 1
run done fleet_lost WORKER_RC=0 PISOT_S3_QUEUE=s3://b/q
check "other nodes just say job done" \
  "$(has '--headline job done --detail t=1..0 finished --grace-sec 45 --priority default')" 1

# The commitment: a node stays up PISOT_IDLE_GRACE_SEC after running out of work, always.
# Whatever the setting, every ending that powers off waits first (wind_down.py), then powers off.
order() { # first-line-pattern, then "sudo poweroff": did the wait come first?
  local a b
  a=$(grep -n -- "$1" "$T/calls.log" | head -1 | cut -d: -f1)
  b=$(grep -n -- 'sudo poweroff' "$T/calls.log" | head -1 | cut -d: -f1)
  if [ -n "$a" ] && [ -n "$b" ] && [ "$a" -lt "$b" ]; then echo before; else echo "a=$a b=$b"; fi
}
run done commit_done WORKER_RC=0 PISOT_IDLE_GRACE_SEC=1500
check "commitment: job done honours a custom grace" "$(has '--headline job done --detail t=1..0 finished --grace-sec 1500 ')" 1
check "commitment: job done waits before it powers off" "$(order wind_down)" before
run done commit_fleet WORKER_RC=0 PISOT_S3_QUEUE=s3://b/q FLEET=won PISOT_IDLE_GRACE_SEC=1500
check "commitment: fleet done honours a custom grace" "$(has '--headline FLEET DONE --detail 263 cells finished (t=1..0) --grace-sec 1500 ')" 1
check "commitment: fleet done waits before it powers off" "$(order wind_down)" before
run idle commit_idle WORKER_RC=76 PISOT_IDLE_GRACE_SEC=1500
check "commitment: idle honours a custom grace" "$(has '--headline idle --detail other nodes hold the remaining cells --grace-sec 1500 ')" 1
check "commitment: idle waits before it powers off" "$(order wind_down)" before
run done commit_junk WORKER_RC=0 PISOT_IDLE_GRACE_SEC=abc
check "commitment: a junk setting falls back to 45 seconds" "$(has '--grace-sec 45 ')" 1
run done commit_default WORKER_RC=0 PISOT_IDLE_GRACE_SEC=
check "commitment: an empty setting falls back to 45 seconds" "$(has '--grace-sec 45 ')" 1
run budget commit_cap
check "commitment: only the budget cap powers off with no wait" "$(has wind_down)" 0

# wind_down.py failing must not end the wait: the node waits the grace period out itself.
run done grace_fail WORKER_RC=0 PISOT_IDLE_GRACE_SEC=120 SCENARIO=grace_fail
check "failed wind_down: waits the grace period out (24 steps of 5 s, then 5 s before poweroff)" "$(has 'sleep 5')" 25
check "failed wind_down: says so" "$(grep -c 'wind_down.py ended with status 2' "$T/out")" 1
check "failed wind_down: then powers off" "$(cat "$T/sudo.log")" poweroff
check "failed wind_down: poweroff comes after the waiting" "$(order 'sleep 5')" before

run grace_cap grace_cap WORKER_RC=0
check "budget cap during the grace period powers off" "$(cat "$T/sudo.log")" poweroff
check "budget cap during the grace period: no extra notice" "$(has 'pisot_ntfy.py powered_off')" 0

run idle idle WORKER_RC=76
check "idle exits 0 after the grace period" "$RC" 0
check "idle waits out the grace period" \
  "$(has '--headline idle --detail other nodes hold the remaining cells --grace-sec 45 --priority default --tags zzz')" 1
check "idle powers off" "$(cat "$T/sudo.log")" poweroff
check "idle never marks the job done" "$([ -f "$PISOT_DATA/job_done" ] && echo yes)" ""

mkdir -p "$T/data_idle3"
echo "idle 600s: remaining cells are leased by other nodes ['A13 d1 L7', 'B13 d1 L4', 'B13 d1 L5']; job NOT finished" \
  > "$T/data_idle3/worker.log"
run idle idle3 WORKER_RC=76
check "idle says how many cells others hold" "$(has '--detail 3 cells still held by other nodes')" 1

run idle idle_keep WORKER_RC=76 PISOT_POWEROFF_WHEN_IDLE=0
check "idle without poweroff exits 76" "$RC" 76
check "idle without poweroff has no grace period" "$(has wind_down)" 0
check "idle without poweroff stays up" "$(cat "$T/sudo.log")" ""

run grace_stop grace_stop WORKER_RC=0
check "stop during the grace period exits 0" "$RC" 0
check "stop during the grace period does not power off" "$(cat "$T/sudo.log")" ""
check "service stop during the grace period: no off notice" "$(has 'pisot_ntfy.py powered_off')" 0
run grace_stop grace_shutdown WORKER_RC=0 SYSTEM_STATE=stopping
check "machine shutdown during the grace period sends powered off" "$(has 'pisot_ntfy.py powered_off reason=machine shut down')" 1

run crash crash WORKER_RC=9
check "crash exits with the worker's status" "$RC" 9
check "crash sends a notice" "$(has "pisot_ntfy.py worker_crashed rc=9 recent=1 log=$PISOT_DATA/worker.log")" 1
check "crash does not power off" "$(cat "$T/sudo.log")" ""
run crash crash WORKER_RC=9
check "second crash within 30 min sends no notice" "$(has 'pisot_ntfy.py worker_crashed')" 0

mkdir -p "$T/data_loop"; now=$(date +%s)
for _ in 1 2 3 4 5 6 7 8; do echo "$now 9"; done > "$T/data_loop/crashes.log"   # 8 recent crashes
run crash loop WORKER_RC=9
check "crash loop waits out the grace period" "$(has '--headline crash loop --detail 9 crashes in the last 15 min')" 1
check "crash loop powers off" "$(cat "$T/sudo.log")" poweroff

[ $FAIL = 0 ] && echo "all passed" || { cat "$T/out"; exit 1; }
