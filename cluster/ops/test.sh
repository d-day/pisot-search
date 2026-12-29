#!/usr/bin/env bash
# Start, follow and end a test run on a node: this machine's own (PROVIDER=local) or a
# cloud node (aws, gcp).
#   test.sh <cluster> start (--t N[-M] | --cells CELL[,CELL...] | --survivors FILE | --certs DIR | --recheck FOLDER)
#                     --what TEXT --learn TEXT --series TEXT [--run-id ID] [--kind KIND]
#                     [--by NAME] [--workers N] [--sub-timeout SEC] [--shared]
#                     [--per-cell N] [--set PISOT_X=value]... [--keep MIN] [--budget USD]
#                     [--dry-run]
#   test.sh <cloud node> start --watch-unit PATTERN [--watch-log PATH]
#                     --what TEXT --learn TEXT --series TEXT [--run-id ID] [--by NAME]
#   test.sh <cluster> wait    print progress until the run is over; for a cloud node,
#                             then copy its folder here and print its report
#   test.sh <cluster> end [--skip-grace]
#                             drain if still working, put the node back as it was;
#                             a cloud node is then powered off, unless it is in its grace period
#                             (it ran out of work and stays up so its data can be collected)
# --what, --learn, --series: what is going on, what we will learn, and the larger set of
#   tests this belongs to (or that it stands alone). Plain English, shown on the dashboard;
#   cluster/run_about.py refuses code words and jargon.
# KIND: smoke, benchmark, verification (default) or eta. Counts toward nothing: see
# docs/TEST_RUNS.md. --survivors gives saved survivors (a .jsonl or .csv.gz file in the repository)
# to the verifier instead of searching. --certs gives a folder of root-coordinate certificates
# on the node to the Rust checker, built there from the run's commit (pick the checker's mode
# with --set PISOT_TEST_CERTCHECK_MODE=fast|exact|both). --recheck FOLDER re-verifies saved
# certificates with the exact Python checker certify2.py (docs/TEST_RUNS.md): FOLDER is relative to
# $DATA/recheck_inputs/ on the node, e.g. t14cuts2/out/root; it cannot be combined with --t,
# --cells, --survivors, --certs or --per-cell. --set adds a setting: PISOT_TEST_*, PISOT_REF,
# PISOT_POST, PISOT_POST_T_MAX, PISOT_CAPS_MODE or PISOT_SUB_TIMEOUT.
# --watch-unit PATTERN: a watch-only run for a program somebody started outside the harness, found by
#   its systemd unit name, for example 'p1kit-runner@*.service' (docs/TEST_RUNS.md, "Watch a program
#   the harness did not start"). Nothing is started, signalled or stopped; the node keeps its own
#   budget cap and does not power off. It ends when the program has ended, and the node then goes
#   back to its own settings. --watch-log PATH is the program's log, for a [done/total] progress
#   count. Cloud nodes only. Not combined with --t, --cells, --survivors, --certs, --recheck.
# The node's own settings are never edited: the run's go in test.env, which overrides
# them until the run is over. The same --run-id resumes that run. --shared joins the
# run's S3 test queue; without it the node runs alone.
# Local node: it must be stopped. In WSL keep `wait` running: WSL stops the node when
#   its last window closes.
# Cloud node: it must be held (PISOT_HOLD=1), or still on after an earlier test. After
#   the run it stays on for --keep minutes (default 20), so another test starts at once;
#   then it drops the test settings and powers itself off. --budget (default 2) is what
#   this run may spend, in dollars. `wait` copies the run's folder to $TEST_RUNS_DIR
#   (default ~/pisot-test-runs)/<run id>/.
set -uo pipefail
. "$(dirname "${BASH_SOURCE[0]}")/lib.sh"
usage() { sed -n '2,44p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; }

NODE="$HOME/.pisot"
OVERLAY="$NODE/test.env"
run_dir() { echo "$NODE/data/speculative/$1"; }
overlay_id() { sed -n 's/^PISOT_SPECULATIVE_RUN_ID=//p' "$OVERLAY" 2>/dev/null; }
# On a cloud node: the service user's folder, where run.sh can remove the overlay itself.
C_DATA=/var/lib/pisot/data
C_OVERLAY="$C_DATA/test.env"
# The grace a node gives itself by default (cluster/node/run.sh); test_grace_commitment.py keeps the two equal.
# A node whose own node.env says otherwise keeps that wait after every run, so start says so.
DEFAULT_GRACE_SEC=45
C_DROPIN=/etc/systemd/system/pisot-node.service.d/test-run.conf
TEST_RUNS_DIR="${TEST_RUNS_DIR:-$HOME/pisot-test-runs}"
SET_OK='^PISOT_(TEST_[A-Z0-9_]+|REF|POST|POST_T_MAX|CAPS_MODE|SUB_TIMEOUT)$'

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

# Checks the options and puts the run's settings in the environment (PISOT_*), where
# the overlay is rendered from. Sets RUN, LO, HI.
prepare() {
  local n kv k v
  if [ -n "$WATCH_UNIT" ]; then
    [ "$PROVIDER" != local ] || die "--watch-unit is for cloud nodes; the PC's own node starts its own work"
    { [ -z "$SURVIVORS$CERTS$CELLS$PER_CELL$T_RANGE$RECHECK$WORKERS$SUB_TIMEOUT" ] && [ "$SHARED" = 0 ]; } \
      || die "--watch-unit cannot be combined with --t, --cells, --survivors, --certs, --recheck, --per-cell, --workers, --sub-timeout or --shared"
    [[ "$WATCH_UNIT" =~ ^[A-Za-z0-9][A-Za-z0-9@._:*?-]{0,78}\.service$ ]] \
      || die "--watch-unit: a systemd unit name pattern ending in .service, like 'p1kit-runner@*.service' (letters, digits, @ . _ : - and * ?)"
    [[ "$WATCH_UNIT" != pisot* && "$WATCH_UNIT" != [*?]* ]] || die "--watch-unit: not the node's own units (a pattern may not start with pisot, * or ?)"
    [ -z "$WATCH_LOG" ] || { [[ "$WATCH_LOG" =~ ^/[A-Za-z0-9._/-]+$ ]] && [[ "$WATCH_LOG" != *..* ]] \
      || die "--watch-log: an absolute path on the node (letters, digits, . _ / -; no ..)"; }
    T_RANGE="1-0"
  elif [ -n "$WATCH_LOG" ]; then die "--watch-log goes with --watch-unit"; fi
  if [ -n "$RECHECK" ]; then
    [ -z "$SURVIVORS$CERTS$CELLS$PER_CELL$T_RANGE" ] || die "--recheck cannot be combined with --t, --cells, --survivors, --certs or --per-cell"
    [[ "$RECHECK" =~ ^[A-Za-z0-9._/-]+$ ]] && [[ "$RECHECK" != /* ]] && [[ "$RECHECK" != *..* ]] \
      || die "--recheck: a folder under recheck_inputs on the node, like t14cuts2/out/root (letters, digits, . _ / -; no leading / and no ..)"
    T_RANGE="1-0"
  fi
  if [ -n "$CERTS" ]; then
    # A folder on the node itself (absolute, or under the node's home as ~/...).
    [ -z "$SURVIVORS" ] && [ -z "$CELLS" ] || die "--certs: a certificate-check run takes its cells from the folder (no --survivors or --cells)"
    [[ "$CERTS" =~ ^(/|~/)[A-Za-z0-9._/-]+$ ]] && [[ "$CERTS" != *..* ]] \
      || die "--certs: a folder on the node, like /home/me/t14run/out/root or ~/t14run/out/root"
    [ -n "$T_RANGE" ] || T_RANGE="1-0"
  fi
  if [ -n "$SURVIVORS" ]; then
    [[ "$SURVIVORS" =~ ^[A-Za-z0-9._/-]+\.(jsonl|csv\.gz)$ ]] && [[ "$SURVIVORS" != /* ]] && [[ "$SURVIVORS" != *..* ]] \
      || die "--survivors: a .jsonl or .csv.gz path inside the repository, like analysis/survivor_budgets/x.jsonl"
    [ -n "$T_RANGE" ] || T_RANGE="1-0"
  fi
  if [ -n "$CELLS" ]; then
    # Only these cells: B13.1.7 is case B, t=13, delta 1, L=7. Without --t they say which lines.
    [ -z "$SURVIVORS" ] || die "--cells and --survivors: a checker run takes its cells from the file"
    [[ "$CELLS" =~ ^[AB][1-9][0-9]?\.[01]\.[1-9][0-9]?(,[AB][1-9][0-9]?\.[01]\.[1-9][0-9]?)*$ ]] \
      || die "--cells: write cells as B13.1.7,B13.1.8 (case, t, delta, L)"
    if [ -z "$T_RANGE" ]; then
      n="$(tr ',' '\n' <<<"$CELLS" | sed -E 's/^[AB]([0-9]+)\..*/\1/' | sort -n)"
      T_RANGE="$(head -n 1 <<<"$n")"; k="$(tail -n 1 <<<"$n")"
      [ "$k" = "$T_RANGE" ] || T_RANGE="$T_RANGE-$k"
    fi
  fi
  [[ "$T_RANGE" =~ ^([0-9]+)(-([0-9]+))?$ ]] || die "say which half-degrees: --t 11 or --t 10-11 (or --cells B13.1.7, or --survivors FILE)"
  LO="${BASH_REMATCH[1]}" HI="${BASH_REMATCH[3]:-${BASH_REMATCH[1]}}"
  [ "$LO" -le "$HI" ] || [ -n "$SURVIVORS$CERTS$RECHECK$WATCH_UNIT" ] || die "--t $T_RANGE: the first number must not be the larger"
  for k in ${CELLS//,/ }; do
    k="${k#[AB]}"; k="${k%%.*}"
    [ "$k" -ge "$LO" ] && [ "$k" -le "$HI" ] || die "--cells: a cell with t=$k is outside --t $T_RANGE"
  done
  [ -n "$KIND" ] || { [ -n "$WATCH_UNIT" ] && KIND=watch || KIND=verification; }
  case "$KIND" in
    smoke|benchmark|verification|eta) ;;
    watch) [ -n "$WATCH_UNIT" ] || die "--kind watch is for --watch-unit" ;;
    *) die "--kind must be smoke, benchmark, verification or eta" ;;
  esac
  RUN="$RUN_ID"
  if [ -z "$RUN" ]; then
    if [ -n "$RECHECK" ]; then RUN="recheck-$(date -u +%Y%m%d-%H%M)"
    elif [ -n "$WATCH_UNIT" ]; then RUN="watch-$(date -u +%Y%m%d-%H%M)"
    elif [ -n "$CERTS" ]; then RUN="certs-$(date -u +%Y%m%d-%H%M)"
    elif [ -n "$SURVIVORS" ]; then RUN="check-$(date -u +%Y%m%d-%H%M)"; else RUN="t$T_RANGE-$KIND-$(date -u +%Y%m%d-%H%M)"; fi
  fi
  [[ "$RUN" =~ ^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$ ]] || die "bad --run-id: 1-64 letters, digits, . _ or -"
  [ -z "$BY" ] || [[ "$BY" =~ ^[A-Za-z0-9._-]{1,24}$ ]] || die "bad --by: letters, digits, . _ or -"
  for n in "$WORKERS" "$SUB_TIMEOUT" "$PER_CELL" "$KEEP"; do [[ "$n" =~ ^([1-9][0-9]*|0)?$ ]] || die "not a whole number: $n"; done
  [ "$WORKERS" != 0 ] || die "not a whole number: --workers 0"
  [[ "$BUDGET" =~ ^[0-9]+(\.[0-9]+)?$ ]] && awk -v b="$BUDGET" 'BEGIN { exit !(b > 0 && b <= 30) }' \
    || die "--budget: dollars, more than 0 and at most 30"
  PISOT_MODE=speculative PISOT_SPECULATIVE_RUN_ID="$RUN" PISOT_TEST_KIND="$KIND" PISOT_TEST_SHARED="$SHARED"
  PISOT_T_MIN="$LO" PISOT_T_MAX="$HI" PISOT_HOLD=0
  [ -n "$BY" ] && PISOT_TEST_BY="$BY"
  [ -n "$WORKERS" ] && PISOT_WORKERS="$WORKERS"
  [ -n "$SUB_TIMEOUT" ] && PISOT_SUB_TIMEOUT="$SUB_TIMEOUT"
  [ -n "$SURVIVORS" ] && PISOT_TEST_SURVIVORS="$SURVIVORS"
  [ -n "$CERTS" ] && PISOT_TEST_CERTS="$CERTS"
  [ -n "$PER_CELL" ] && PISOT_TEST_PER_CELL="$PER_CELL"
  [ -n "$CELLS" ] && PISOT_TEST_CELLS="$CELLS"
  [ -n "$RECHECK" ] && PISOT_TEST_RECHECK="$RECHECK"
  [ -n "$WATCH_UNIT" ] && PISOT_TEST_FOREIGN="$WATCH_UNIT"
  [ -n "$WATCH_LOG" ] && PISOT_TEST_FOREIGN_LOG="$WATCH_LOG"
  for kv in "${SETS[@]}"; do
    k="${kv%%=*}" v="${kv#*=}"
    [[ "$kv" == *=* ]] && [[ "$k" =~ $SET_OK ]] || die "--set $kv: use PISOT_TEST_*, PISOT_REF, PISOT_POST, PISOT_POST_T_MAX, PISOT_CAPS_MODE or PISOT_SUB_TIMEOUT"
    [[ "$v" =~ ^[A-Za-z0-9._/:-]*$ ]] || die "--set $kv: plain values only (letters, digits, . _ / : -)"
    [ "$k" = PISOT_TEST_ABOUT ] && die "--set: describe the test with --what, --learn and --series"
    [ "$k" = PISOT_TEST_OVERLAY ] && die "--set: PISOT_TEST_OVERLAY is set by test.sh"
    [ "$k" = PISOT_TEST_RECHECK ] && die "--set: use --recheck FOLDER"
    printf -v "$k" '%s' "$v"; export "$k"
  done
  PISOT_TEST_ABOUT="$(python3 "$OPS_DIR/../run_about.py" --id "$RUN" --what "$WHAT" --learn "$LEARN" --series "$SERIES")" || exit 1
  PISOT_TEST_ABOUT="${PISOT_TEST_ABOUT#*=}"
  export PISOT_TEST_ABOUT
  export PISOT_MODE PISOT_SPECULATIVE_RUN_ID PISOT_TEST_KIND PISOT_TEST_SHARED PISOT_T_MIN PISOT_T_MAX PISOT_HOLD
}

# ---- this machine's own node --------------------------------------------------
do_start() {
  local st end src="$NODE/src"
  [ -e "$OVERLAY" ] && die "$CLUSTER: test run $(overlay_id) is still set up; resume it with start.sh $CLUSTER, or: test.sh $CLUSTER end"
  st="$(node_state)"
  case "$st" in
    stopped) ;;
    none) die "$CLUSTER: no node (deploy.sh $CLUSTER first)" ;;
    *) die "$CLUSTER: the node is $st; stop it first (stop.sh $CLUSTER)" ;;
  esac
  PISOT_POWEROFF_WHEN_DONE=0 PISOT_POWEROFF_WHEN_IDLE=0
  export PISOT_POWEROFF_WHEN_DONE PISOT_POWEROFF_WHEN_IDLE
  local envtext; envtext="$(render_local_env)" || exit 1
  say "$CLUSTER: test run $RUN ($KIND), $(what), $(sed -n 's/^PISOT_WORKERS=//p' <<<"$envtext") workers"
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
  mkdir -p "$NODE/data"
  printf '%s %s\n' "$(date +%s)" "$(git -C "$src" rev-parse HEAD)" > "$NODE/data/update_skip_once"
  systemctl --user daemon-reload
  node_start
  local _rt0; _rt0="$(_trace_now_ms)"
  end=$(( SECONDS + 900 ))
  until [ -s "$(run_dir "$RUN")/run.json" ]; do
    sleep "$POLL"
    case "$(node_state)" in
      stopped) die "$CLUSTER: the node stopped before the run began; see $JOURNAL and $NODE/data/worker.log" ;;
    esac
    [ "$SECONDS" -lt "$end" ] || die "$CLUSTER: the run did not begin in 15 minutes; see $NODE/data/worker.log"
  done
  _trace_event run_json_ready "$(( $(_trace_now_ms) - _rt0 ))" "run=$RUN"
  say "$CLUSTER: working at $(git -C "$src" rev-parse --short HEAD). Results: $(run_dir "$RUN")"
  say "Follow it: test.sh $CLUSTER wait     Finish: test.sh $CLUSTER end"
}

# "1" or "0" for a finished recheck run's verdict (recheck_result.json "passed"), "none" for any other
# run or one that has not ended. For a recheck run this decides what `wait` says, not the cell count:
# a cell with a failed group stays open on purpose, and the cloud count of groups includes failed ones.
recheck_passed() {  # run folder
  python3 - "$1" <<'PY' 2>/dev/null || echo none
import json, os, sys
try:
    print(1 if json.load(open(os.path.join(sys.argv[1], 'recheck_result.json'))).get('passed') else 0)
except (OSError, ValueError, AttributeError):
    print('none')
PY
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
  local rv; rv="$(recheck_passed "$(run_dir "$id")")"
  if [ "$rv" != none ]; then
    [ -s "$(run_dir "$id")/report.md" ] && cat "$(run_dir "$id")/report.md"
    [ "$rv" = 1 ] || die "$id: the recheck did not pass or did not finish; see report.md and $NODE/data/worker.log"
    say "$id: complete"; return 0
  fi
  [ "${p#* }" -gt 0 ] && [ "${p% *}" = "${p#* }" ] || die "$id: the node stopped before the run was complete; see $NODE/data/worker.log"
  [ -s "$(run_dir "$id")/report.md" ] && cat "$(run_dir "$id")/report.md"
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

what() {
  if [ -n "$WATCH_UNIT" ]; then echo "watching $WATCH_UNIT"
  elif [ -n "$RECHECK" ]; then echo "certificate recheck of $RECHECK"
  elif [ -n "$CERTS" ]; then echo "certificates in $CERTS"
  elif [ -n "$SURVIVORS" ]; then echo "survivors from $SURVIVORS"; else echo "t=$LO..$HI"; fi
}

# ---- a cloud node ---------------------------------------------------------------
# "<hold>|<test run id or empty>|<1 if that run is over>|<spend so far, dollars>|<PISOT_JOBS>"
c_info() {
  node_ssh 'sudo bash -s' <<EOF
D=$C_DATA; O=$C_OVERLAY
hold=\$(sed -n 's/^PISOT_HOLD=//p' /etc/pisot/node.env | tail -n 1)
id=\$(sed -n 's/^PISOT_SPECULATIVE_RUN_ID=//p' "\$O" 2>/dev/null | tail -n 1)
over=0
if [ -n "\$id" ]; then
  R="\$D/speculative/\$id"
  { [ -e "\$R/finished" ] || [ -e "\$R/ended" ] || [ -e "\$R/job_done" ] || ! systemctl is-active --quiet pisot-node; } && over=1
fi
cum=\$(python3 -c "import json; print(json.load(open('\$D/cost_state.json')).get('cum_usd', 0))" 2>/dev/null || echo 0)
jobs=\$(sed -n 's/^PISOT_JOBS=//p' /etc/pisot/node.env | tail -n 1)
foreign=\$(sed -n 's/^PISOT_TEST_FOREIGN=//p' "\$O" 2>/dev/null | tail -n 1)
grace=\$(sed -n 's/^PISOT_IDLE_GRACE_SEC=//p' /etc/pisot/node.env | tail -n 1)
echo "\${hold:-0}|\$id|\$over|\$cum|\$jobs|\$foreign|\$grace"
EOF
}

# "<done> <total> <over: 0|1> <report: 0|1>" for the run on the node.
c_progress() {
  node_ssh 'sudo bash -s' <<EOF 2>/dev/null || echo "0 0 0 0"
R=$C_DATA/speculative/$1
over=0; { [ -e "\$R/finished" ] || [ -e "\$R/ended" ] || [ -e "\$R/job_done" ] || ! systemctl is-active --quiet pisot-node; } && over=1
rep=0; [ -s "\$R/report.md" ] && rep=1
python3 - "\$R" "\$over" "\$rep" <<'PY' || echo "0 0 \$over \$rep"
import json, os, sys
d, over, rep = sys.argv[1:]
try:
    s = json.load(open(os.path.join(d, 'stages.json')))
    print(s.get('done', 0), s.get('total', 0), over, rep)
    raise SystemExit
except (OSError, ValueError):
    pass
cells = {tuple(c) for c in json.load(open(os.path.join(d, 'run.json')))['cells']}
done = set()
for line in open(os.path.join(d, 'results.jsonl')) if os.path.exists(os.path.join(d, 'results.jsonl')) else ():
    try:
        r = json.loads(line)
        done.add((r['case'], r['t'], r['delta'], r['L']))
    except (ValueError, KeyError):
        pass
print(len(done & cells), len(cells), over, rep)
PY
EOF
}

c_collect() {  # id: copy the run's folder here, without code and checkpoints
  local to="$TEST_RUNS_DIR/$1"
  mkdir -p "$to"
  node_ssh "sudo tar -C $C_DATA/speculative/$1 --exclude=./code --exclude=./ckpt -cz ." > "$to/.run.tgz" \
    && tar -xzf "$to/.run.tgz" -C "$to" && rm -f "$to/.run.tgz" || { warn "$1: could not copy the run's folder"; return 1; }
  say "$1: results copied to $to"
}

c_start() {
  local st info hold oid over cum jobs cap text
  st="$(node_state)"
  case "$st" in
    none|terminated) die "$CLUSTER: no node (deploy.sh $CLUSTER first)" ;;
    stopped) [ -z "$WATCH_UNIT" ] || die "$CLUSTER: the node is stopped, so there is nothing running to watch"
             [ "$CLUSTER_HOLD" = 1 ] || die "$CLUSTER: its cluster file has PISOT_HOLD=0, so it starts proof work when it powers on; test runs use a held node" ;;
    running) ;;
    *) die "$CLUSTER: the node is $st; try again when it is running or stopped" ;;
  esac
  if [ -n "$WATCH_UNIT" ]; then
    say "$CLUSTER: watch-only run $RUN, $(what); nothing is started or stopped; the node keeps its own budget cap and stays on"
  else
    say "$CLUSTER: test run $RUN ($KIND), $(what); node is $st; stays on ${KEEP} min after; up to \$$BUDGET"
  fi
  if [ "$DRY_RUN" = 1 ]; then
    echo "[dry-run] $([ "$st" = stopped ] && echo 'power on, ')write $C_OVERLAY, restart pisot-node"; return 0
  fi
  if [ "$st" = stopped ]; then
    say "$CLUSTER: powering on"
    node_start || die "$CLUSTER: not started"; wait_state running 300 || die "$CLUSTER: did not start"
    wait_ssh || die "$CLUSTER: no SSH"
    wait_service 900 || warn "$CLUSTER: the service is not active yet"
  else
    wait_ssh || die "$CLUSTER: no SSH"
  fi
  info="$(c_info)" || die "$CLUSTER: could not read the node's state"
  IFS='|' read -r hold oid over cum jobs _ grace <<<"$info"
  # The test's own --keep wins while it runs (the overlay is removed at power-off); this value is what the
  # node falls back to afterwards, so a leftover from an earlier run (readiness, chain) shows up here.
  case "${grace:-$DEFAULT_GRACE_SEC}" in
    "$DEFAULT_GRACE_SEC") ;;
    *) warn "$CLUSTER: its node.env sets PISOT_IDLE_GRACE_SEC=$grace, not the default $DEFAULT_GRACE_SEC: after this test it will wait $grace s before powering off. Set it back in /etc/pisot/node.env." ;;
  esac
  # A node on the job list (docs/JOBS.md) would ignore these settings.
  [ -z "$jobs" ] || die "$CLUSTER: the node takes jobs (PISOT_JOBS); start a test job with cluster/ops/job.py instead"
  if [ -n "$oid" ] && [ "$over" != 1 ]; then
    die "$CLUSTER: test run $oid is still running; follow it with test.sh $CLUSTER wait, or stop it with test.sh $CLUSTER end"
  fi
  if [ -z "$oid" ] && [ "$hold" != 1 ]; then
    die "$CLUSTER: the node is doing its normal work (PISOT_HOLD=$hold in its node.env); stop it or hold it first"
  fi
  [ -n "$oid" ] && say "$CLUSTER: still on after $oid; using it for $RUN"
  cap="$(awk -v c="${cum:-0}" -v b="$BUDGET" 'BEGIN { printf "%.2f", c + b }')"
  PISOT_POWEROFF_WHEN_DONE=1 PISOT_POWEROFF_WHEN_IDLE=1 PISOT_IDLE_GRACE_SEC="$((KEEP * 60))" PISOT_BUDGET_USD="$cap"
  # A watch never powers the node off and adds no cap of its own: the node's own settings stand.
  [ -z "$WATCH_UNIT" ] || PISOT_POWEROFF_WHEN_DONE=0 PISOT_POWEROFF_WHEN_IDLE=0
  PISOT_STARTUP_BENCH=0 PISOT_TEST_OVERLAY="$C_OVERLAY"
  # The node's own POST setting applies to test runs too, unless --set says otherwise.
  text="$(for k in PISOT_MODE PISOT_SPECULATIVE_RUN_ID PISOT_TEST_KIND PISOT_TEST_SHARED PISOT_T_MIN PISOT_T_MAX \
                   PISOT_HOLD PISOT_POWEROFF_WHEN_DONE PISOT_POWEROFF_WHEN_IDLE PISOT_IDLE_GRACE_SEC \
                   PISOT_BUDGET_USD PISOT_STARTUP_BENCH PISOT_TEST_OVERLAY PISOT_TEST_ABOUT; do
            [ -n "$WATCH_UNIT" ] && [ "$k" = PISOT_BUDGET_USD ] && continue
            echo "$k=${!k}"
          done
          [ -n "$BY" ] && echo "PISOT_TEST_BY=$BY"
          [ -n "$WORKERS" ] && echo "PISOT_WORKERS=$WORKERS"
          [ -n "$SUB_TIMEOUT" ] && echo "PISOT_SUB_TIMEOUT=$SUB_TIMEOUT"
          [ -n "$SURVIVORS" ] && echo "PISOT_TEST_SURVIVORS=$SURVIVORS"
          [ -n "$CERTS" ] && echo "PISOT_TEST_CERTS=$CERTS"
          [ -n "$PER_CELL" ] && echo "PISOT_TEST_PER_CELL=$PER_CELL"
          [ -n "$CELLS" ] && echo "PISOT_TEST_CELLS=$CELLS"
          [ -n "$RECHECK" ] && echo "PISOT_TEST_RECHECK=$RECHECK"
          [ -n "$WATCH_UNIT" ] && echo "PISOT_TEST_FOREIGN=$WATCH_UNIT"
          [ -n "$WATCH_LOG" ] && echo "PISOT_TEST_FOREIGN_LOG=$WATCH_LOG"
          for kv in "${SETS[@]}"; do echo "$kv"; done)"
  node_ssh 'sudo bash -s' <<EOF || die "$CLUSTER: could not write the test settings"
set -e
umask 077
cat > $C_OVERLAY.tmp <<'PISOT_TEST_ENV'
# Written by cluster/ops/test.sh. run.sh removes it before the machine powers off.
$text
PISOT_TEST_ENV
chown pisot:pisot $C_OVERLAY.tmp; mv $C_OVERLAY.tmp $C_OVERLAY
mkdir -p $(dirname "$C_DROPIN")
printf '# Written by cluster/ops/test.sh.\n[Service]\nEnvironmentFile=-%s\n' $C_OVERLAY > $C_DROPIN
systemctl daemon-reload
systemctl restart --no-block pisot-node
EOF
  notify node_action action=restart by="$(ops_by)" detail="test run $RUN started"
  local end=$(( SECONDS + 900 )) _rt0; _rt0="$(_trace_now_ms)"
  until node_ssh "sudo test -s $C_DATA/speculative/$RUN/run.json" 2>/dev/null; do
    [ "$SECONDS" -lt "$end" ] || die "$CLUSTER: the run did not begin in 15 minutes; see $C_DATA/worker.log on the node"
    sleep "$POLL"
  done
  _trace_event run_json_ready "$(( $(_trace_now_ms) - _rt0 ))" "run=$RUN"
  if [ -n "$WATCH_UNIT" ]; then
    say "$CLUSTER: $RUN is watching; it is on the dashboard as a test box. The node's own budget cap is unchanged."
    say "Follow it: test.sh $CLUSTER wait     Stop watching, program untouched: test.sh $CLUSTER end (the node stays on, held)"
  else
    say "$CLUSTER: $RUN is running; it is on the dashboard as a test box. Budget cap \$$cap (spent so far \$${cum:-0})."
    say "Follow it: test.sh $CLUSTER wait     Stop it: test.sh $CLUSTER end (a node in its grace period is not powered off)"
  fi
}

c_wait() {
  local info hold id over cum jobs foreign p last="" n=0
  info="$(c_info)" || die "$CLUSTER: cannot reach the node"
  IFS='|' read -r hold id over cum jobs foreign <<<"$info"
  [ -n "$id" ] || die "$CLUSTER: no test run is set up"
  while :; do
    p="$(c_progress "$id")"
    read -r d t o r <<<"$p"
    [ "$d $t" = "$last" ] || say "$(date +%H:%M:%S) $id: $d/$t done"
    last="$d $t"
    if [ "$o" = 1 ]; then
      # The report is written as the run ends; give it a moment.
      [ "$r" = 1 ] || [ "$n" -ge 12 ] && break
      n=$((n + 1))
    fi
    sleep "$POLL"
  done
  local copied=1
  rm -f "$TEST_RUNS_DIR/$id/recheck_result.json"   # never judge by a verdict left from an earlier copy
  c_collect "$id" || copied=0
  [ -s "$TEST_RUNS_DIR/$id/report.md" ] && { echo; cat "$TEST_RUNS_DIR/$id/report.md"; echo; }
  if [ -n "$foreign" ]; then
    [ "$copied" = 1 ] || die "$id: the run's folder was not copied; run test.sh $CLUSTER wait again"
    say "$CLUSTER: the watch is over and the node is back on its own settings, still on. The program's own result is in the report; this run proves nothing about it."
    return 0
  fi
  say "$CLUSTER: stays on for the minutes --keep gave, so another test.sh $CLUSTER start begins at once; then it powers itself off with its own settings. To power it off now: test.sh $CLUSTER end"
  [ "$copied" = 1 ] || die "$id: the run's folder was not copied, so its answer was not read; run test.sh $CLUSTER wait again"
  local rv; rv="$(recheck_passed "$TEST_RUNS_DIR/$id")"
  if [ "$rv" != none ]; then
    [ "$rv" = 1 ] || die "$id: the recheck did not pass or did not finish ($d/$t groups ran); see report.md and worker.log"
    return 0
  fi
  [ "$d" -gt 0 ] && [ "$d" = "$t" ] || die "$id: the run ended before it was complete ($d/$t); see report.md and worker.log"
}

c_end() {
  local st info hold id over cum jobs foreign
  st="$(node_state)"
  case "$st" in
    none|terminated) say "$CLUSTER: no node"; return 0 ;;
    stopped) say "$CLUSTER: already stopped; nothing to end"; return 0 ;;
  esac
  if [ "$DRY_RUN" = 1 ]; then echo "[dry-run] drain, copy the results, remove $C_OVERLAY, power off"; return 0; fi
  info="$(c_info)" || die "$CLUSTER: cannot reach the node; nothing changed"
  IFS='|' read -r hold id over cum jobs foreign <<<"$info"
  [ -n "$foreign" ] || grace_guard "end the run and power it off"
  if [ -n "$id" ]; then
    say "$CLUSTER: draining $id"
    drain_node patient
    c_collect "$id"
  fi
  if [ -n "$foreign" ]; then
    # A watch ends without touching the program or the machine: the node goes back to its own
    # settings (held) and stays on.
    node_ssh "sudo rm -f $C_OVERLAY $C_DROPIN; sudo systemctl daemon-reload; sudo systemctl restart --no-block pisot-node" \
      || die "$CLUSTER: could not remove the watch settings"
    notify node_action action=restart by="$(ops_by)" detail="the watch ended"
    say "$CLUSTER: watch ended; the node is back on its own settings and still on; the watched program was not touched"
    return 0
  fi
  node_ssh "sudo rm -f $C_OVERLAY $C_DROPIN; sudo systemctl daemon-reload" || die "$CLUSTER: could not remove the test settings"
  say "$CLUSTER: powering off"
  node_stop_cloud
  park_node "stopped by test.sh end"
  wait_state stopped 300 || die "$CLUSTER: did not reach stopped"
  say "$CLUSTER: stopped, with its own settings${id:+; $id ended}"
}

[ "${1:-}" = -h ] || [ "${1:-}" = --help ] && { usage; exit 0; }
[ $# -ge 2 ] || { usage >&2; exit 2; }
NAME="$1" ACTION="$2"; shift 2
WHAT="" LEARN="" SERIES="" T_RANGE="" RUN_ID="" KIND="" BY="" WATCH_UNIT="" WATCH_LOG="" WORKERS="" SUB_TIMEOUT="" SHARED=0
SURVIVORS="" CERTS="" PER_CELL="" CELLS="" RECHECK="" KEEP=20 BUDGET=2 SETS=()
while [ $# -gt 0 ]; do
  case "$1" in
    --what|--learn|--series|--t|--run-id|--kind|--by|--workers|--sub-timeout|--survivors|--certs|--per-cell|--cells|--recheck|--set|--keep|--budget|--watch-unit|--watch-log)
      [ $# -ge 2 ] || die "$1 needs a value" ;;
  esac
  case "$1" in
    --t) T_RANGE="$2"; shift ;;       --run-id) RUN_ID="$2"; shift ;;
    --what) WHAT="$2"; shift ;;       --learn) LEARN="$2"; shift ;;
    --series) SERIES="$2"; shift ;;
    --kind) KIND="$2"; shift ;;       --by) BY="$2"; shift ;;
    --workers) WORKERS="$2"; shift ;; --sub-timeout) SUB_TIMEOUT="$2"; shift ;;
    --recheck) RECHECK="$2"; shift ;; --survivors) SURVIVORS="$2"; shift ;; --per-cell) PER_CELL="$2"; shift ;;
    --certs) CERTS="$2"; shift ;;
    --watch-unit) WATCH_UNIT="$2"; shift ;;    --watch-log) WATCH_LOG="$2"; shift ;;
    --set) SETS+=("$2"); shift ;;     --keep) KEEP="$2"; shift ;;
    --budget) BUDGET="$2"; shift ;;
    --cells) CELLS="${CELLS:+$CELLS,}$2"; shift ;;
    --shared) SHARED=1 ;;             --dry-run) DRY_RUN=1 ;;
    --skip-grace) SKIP_GRACE=1 ;;
    *) usage >&2; die "unknown option $1" ;;
  esac
  shift
done
load_cluster "$NAME"
CLUSTER_HOLD="${PISOT_HOLD:-1}"   # before prepare() sets the run's own
case "$ACTION" in
  start) prepare
         if [ "$PROVIDER" = local ]; then do_start; else c_start; fi ;;
  wait) if [ "$PROVIDER" = local ]; then do_wait; else c_wait; fi ;;
  end) if [ "$PROVIDER" = local ]; then do_end; else c_end; fi ;;
  *) usage >&2; die "unknown action $ACTION" ;;
esac
