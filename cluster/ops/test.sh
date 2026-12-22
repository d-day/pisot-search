#!/usr/bin/env bash
# Start, follow and end a test run on this machine's own node (PROVIDER=local).
#   test.sh <cluster> start --t N[-M] [--run-id ID] [--kind KIND] [--by NAME]
#                     [--workers N] [--sub-timeout SEC] [--shared] [--dry-run]
#   test.sh <cluster> wait    print progress until the node stops working on the run
#   test.sh <cluster> end     drain if still working, then put the node back as it was
# KIND: smoke, benchmark, verification (default) or eta. Counts toward nothing: see
# docs/TEST_RUNS.md. The node must be stopped. Its own settings (~/.pisot/node.env) are
# never edited: the run's settings go in ~/.pisot/test.env, which overrides them until
# `end` removes it. The same --run-id resumes that run. --shared joins the run's S3 test
# queue; without it the node runs alone and writes nothing to a queue.
# In WSL keep `wait` running: WSL stops the node when its last window closes.
set -uo pipefail
. "$(dirname "${BASH_SOURCE[0]}")/lib.sh"
usage() { sed -n '2,13p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; }

NODE="$HOME/.pisot"
OVERLAY="$NODE/test.env"
run_dir() { echo "$NODE/data/speculative/$1"; }
overlay_id() { sed -n 's/^PISOT_SPECULATIVE_RUN_ID=//p' "$OVERLAY" 2>/dev/null; }

# "<done> <total>" cells, from the worker's own files.
progress() {
  python3 - "$(run_dir "$1")" <<'PY' 2>/dev/null || echo "0 0"
import json, os, sys
d = sys.argv[1]
cells = {tuple(c) for c in json.load(open(os.path.join(d, 'run.json')))['cells']}
done = set()
try:
    for line in open(os.path.join(d, 'results.jsonl')):
        try:
            r = json.loads(line)
            done.add((r['case'], r['t'], r['delta'], r['L']))
        except (ValueError, KeyError):
            pass
except OSError:
    pass
print(len(done & cells), len(cells))
PY
}

do_start() {
  [[ "$T_RANGE" =~ ^([0-9]+)(-([0-9]+))?$ ]] || die "say which half-degrees: --t 11 or --t 10-11"
  local lo="${BASH_REMATCH[1]}" hi="${BASH_REMATCH[3]:-${BASH_REMATCH[1]}}" id="$RUN_ID" st end src="$NODE/src"
  [ "$lo" -le "$hi" ] || die "--t $T_RANGE: the first number must not be the larger"
  case "$KIND" in smoke|benchmark|verification|eta) ;; *) die "--kind must be smoke, benchmark, verification or eta" ;; esac
  [ -n "$id" ] || id="t$T_RANGE-$KIND-$(date -u +%Y%m%d-%H%M)"
  [[ "$id" =~ ^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$ ]] || die "bad --run-id: 1-64 letters, digits, . _ or -"
  [ -z "$BY" ] || [[ "$BY" =~ ^[A-Za-z0-9._-]{1,24}$ ]] || die "bad --by: letters, digits, . _ or -"
  local n; for n in "$WORKERS" "$SUB_TIMEOUT"; do [[ "$n" =~ ^([1-9][0-9]*)?$ ]] || die "not a whole number: $n"; done
  [ -e "$OVERLAY" ] && die "$CLUSTER: test run $(overlay_id) is still set up; resume it with start.sh $CLUSTER, or: test.sh $CLUSTER end"
  st="$(node_state)"
  case "$st" in
    stopped) ;;
    none) die "$CLUSTER: no node (deploy.sh $CLUSTER first)" ;;
    *) die "$CLUSTER: the node is $st; stop it first (stop.sh $CLUSTER)" ;;
  esac

  # The run's settings, on top of the cluster file's.
  PISOT_MODE=speculative PISOT_SPECULATIVE_RUN_ID="$id" PISOT_TEST_KIND="$KIND" PISOT_TEST_SHARED="$SHARED"
  PISOT_T_MIN="$lo" PISOT_T_MAX="$hi" PISOT_HOLD=0 PISOT_POWEROFF_WHEN_DONE=0 PISOT_POWEROFF_WHEN_IDLE=0
  [ -n "$BY" ] && PISOT_TEST_BY="$BY"
  [ -n "$WORKERS" ] && PISOT_WORKERS="$WORKERS"
  [ -n "$SUB_TIMEOUT" ] && PISOT_SUB_TIMEOUT="$SUB_TIMEOUT"
  local envtext; envtext="$(render_local_env)" || exit 1
  say "$CLUSTER: test run $id ($KIND), t=$lo..$hi, $(sed -n 's/^PISOT_WORKERS=//p' <<<"$envtext") workers"
  [ -n "${PISOT_STATUS_S3_URI:-}" ] || warn "PISOT_STATUS_S3_URI is not in the cluster file: the dashboard will not show this run"
  if [ "$DRY_RUN" = 1 ]; then echo "[dry-run] update $src, write $OVERLAY, start pisot-node"; return 0; fi

  # Update with this checkout's updater: an old installed one can be stuck. Then make
  # sure the node's code knows test runs. Code from before them ignores PISOT_MODE and
  # would do these cells as proof work.
  PISOT_SRC="$src" PISOT_DATA="$NODE/data" PISOT_REF="$PISOT_REF" PISOT_NTFY_TOPIC="" \
    bash "$OPS_DIR/../node/update.sh"
  grep -q PISOT_SPECULATIVE_RUN_ID "$src/cluster/node/run.sh" && grep -q -- --test-run "$src/muse-resume/pipeline/worker.py" \
    || die "$CLUSTER: the node's code is too old for test runs and did not update (see above); nothing started"
  [ -x "$src/muse-resume/pipeline/enum_q" ] || die "$CLUSTER: enum_q is not built; see /tmp/pisot-build.log"

  ( umask 077; echo "$envtext" > "$OVERLAY" ) || die "cannot write $OVERLAY"
  mkdir -p "$LOCAL_DROPIN"
  printf '# Written by cluster/ops/test.sh; removed by `test.sh <cluster> end`.\n[Service]\nEnvironmentFile=%s\n' "$OVERLAY" \
    > "$LOCAL_DROPIN/test-run.conf"
  systemctl --user daemon-reload
  node_start
  end=$(( SECONDS + 900 ))
  until [ -s "$(run_dir "$id")/run.json" ]; do
    sleep "$POLL"
    case "$(node_state)" in
      stopped) die "$CLUSTER: the node stopped before the run began; see $JOURNAL and $NODE/data/worker.log" ;;
    esac
    [ "$SECONDS" -lt "$end" ] || die "$CLUSTER: the run did not begin in 15 minutes; see $NODE/data/worker.log"
  done
  say "$CLUSTER: working at $(git -C "$src" rev-parse --short HEAD). Results: $(run_dir "$id")"
  say "Follow it: test.sh $CLUSTER wait     Finish: test.sh $CLUSTER end"
}

do_wait() {
  local id p last=""; id="$(overlay_id)"
  [ -n "$id" ] || die "$CLUSTER: no test run is set up"
  while :; do
    local st; st="$(node_state)"
    p="$(progress "$id")"
    [ "$p" = "$last" ] || say "$(date +%H:%M:%S) $id: ${p% *}/${p#* } cells"
    last="$p"
    [ "$st" = stopped ] && break
    sleep "$POLL"
  done
  [ "${p#* }" -gt 0 ] && [ "${p% *}" = "${p#* }" ] || die "$id: the node stopped before the run was complete; see $NODE/data/worker.log"
  say "$id: complete"
}

do_end() {
  local id p; id="$(overlay_id)"
  [ -n "$id" ] || { say "$CLUSTER: no test run is set up; nothing to end"; return 0; }
  if [ "$DRY_RUN" = 1 ]; then echo "[dry-run] drain and stop pisot-node, remove $OVERLAY"; return 0; fi
  if [ "$(node_state)" != stopped ]; then
    say "$CLUSTER: draining $id"
    drain_node patient
    wait_state stopped 300 || die "$CLUSTER: did not stop; the test settings are still in place"
  fi
  rm -f "$OVERLAY" "$LOCAL_DROPIN/test-run.conf"; rmdir "$LOCAL_DROPIN" 2>/dev/null
  systemctl --user daemon-reload
  p="$(progress "$id")"
  say "$CLUSTER: ended $id at ${p% *}/${p#* } cells. The node is stopped, with its own settings again."
  say "Check it: python3 analysis/check_test_run.py --run-dir $(run_dir "$id")"
}

[ "${1:-}" = -h ] || [ "${1:-}" = --help ] && { usage; exit 0; }
[ $# -ge 2 ] || { usage >&2; exit 2; }
NAME="$1" ACTION="$2"; shift 2
T_RANGE="" RUN_ID="" KIND=verification BY="" WORKERS="" SUB_TIMEOUT="" SHARED=0
while [ $# -gt 0 ]; do
  case "$1" in
    --t|--run-id|--kind|--by|--workers|--sub-timeout) [ $# -ge 2 ] || die "$1 needs a value" ;;
  esac
  case "$1" in
    --t) T_RANGE="$2"; shift ;;       --run-id) RUN_ID="$2"; shift ;;
    --kind) KIND="$2"; shift ;;       --by) BY="$2"; shift ;;
    --workers) WORKERS="$2"; shift ;; --sub-timeout) SUB_TIMEOUT="$2"; shift ;;
    --shared) SHARED=1 ;;             --dry-run) DRY_RUN=1 ;;
    *) usage >&2; die "unknown option $1" ;;
  esac
  shift
done
load_cluster "$NAME"
[ "$PROVIDER" = local ] || die "$CLUSTER is a $PROVIDER node; test.sh only runs on this machine's own node (docs/TEST_RUNS.md has the settings for others)"
case "$ACTION" in
  start) do_start ;; wait) do_wait ;; end) do_end ;;
  *) usage >&2; die "unknown action $ACTION" ;;
esac
