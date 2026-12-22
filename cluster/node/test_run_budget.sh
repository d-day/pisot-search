#!/usr/bin/env bash
# Offline test: when the budget guard stops the worker, run.sh must power the node off
# (it used to kill the guard before the guard could, leaving the node idle and billing).
# An operator's stop must not. python3, sudo and sleep are stubs; nothing real is touched.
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
  *worker.py*)
    trap 'exit 75' TERM
    touch "$T/worker_up"
    for _ in $(seq 100); do [ -f "$T/worker_stop" ] && exit 75; /bin/sleep 0.1; done; exit 9 ;;
esac
STUB
printf '#!/bin/bash\necho "$*" >> "$T/sudo.log"\n' > "$T/bin/sudo"
printf '#!/bin/bash\nexit 0\n' > "$T/bin/sleep"
chmod +x "$T"/bin/*
export T HOME="$T/home" PISOT_SRC="$T/src" PISOT_BUDGET_USD=15 PISOT_MACHINE_TYPE=x PISOT_WORKERS=1
FAIL=0
check() { if [ "$2" = "$3" ]; then echo "ok   $1"; else echo "FAIL $1: got '$2', want '$3'"; FAIL=1; fi; }
run() { # scenario
  export SCENARIO=$1 PISOT_DATA="$T/data_$1"; mkdir -p "$PISOT_DATA"
  rm -f "$T/sudo.log" "$T/worker_stop" "$T/worker_up"; : > "$T/sudo.log"
  echo stale > "$PISOT_DATA/budget_hit"   # left by an earlier run: must be ignored
  PATH="$T/bin:$PATH" bash "$T/src/cluster/node/run.sh" > "$T/out" 2>&1 & P=$!
  if [ "$1" = operator ]; then
    for _ in $(seq 50); do [ -f "$T/worker_up" ] && break; /bin/sleep 0.1; done
    kill -TERM $P
  fi
  wait $P; RC=$?
}
run budget
check "budget stop exits 75" "$RC" 75
check "budget stop powers off" "$(cat "$T/sudo.log")" poweroff
check "budget stop never marks the job done" "$([ -f "$PISOT_DATA/job_done" ] && echo yes)" ""
run operator
check "operator stop exits 75" "$RC" 75
check "operator stop does not power off" "$(cat "$T/sudo.log")" ""
[ $FAIL = 0 ] && echo "all passed" || { cat "$T/out"; exit 1; }
