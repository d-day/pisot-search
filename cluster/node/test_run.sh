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
case " $* " in *worker.py*)
  env | grep '^PISOT_' | sort > "$STUB_ARGS_LOG.env"
  exit "${STUB_WORKER_RC:-0}" ;;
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
chmod +x "$TMP/bin/"*
export PATH="$TMP/bin:$PATH"
export PISOT_NODE_NAME=test PISOT_SRC="$TMP/src" PISOT_DATA="$TMP/data"
export PISOT_POWEROFF_WHEN_DONE=0 PISOT_T_MIN=12 PISOT_T_MAX=12
export PISOT_S3_QUEUE="s3://bucket/queue/t12-13" PISOT_SHARD=""

run_node() { # extra env assignments...
  : > "$STUB_ARGS_LOG"; rm -f "$TMP/data/job_done" "$TMP/data/speculative/"*/job_done
  env "$@" bash "$ROOT/cluster/node/run.sh" >"$TMP/run.log" 2>&1
  echo "exit=$?"
}

fail() { echo "FAIL: $*" >&2; cat "$TMP/run.log" >&2; cat "$STUB_ARGS_LOG" >&2; exit 1; }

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

# 4. Unknown mode is refused.
run_node PISOT_MODE=bogus | grep -q 'exit=2' || fail "unknown mode must exit 2"

echo "test_run.sh: all passed"
