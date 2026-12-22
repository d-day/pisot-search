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
  : > "$STUB_ARGS_LOG"; rm -f "$TMP/data/job_done"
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

# 3. Speculative is isolated even when a queue is configured.
run_node PISOT_MODE=speculative PISOT_SPECULATIVE_RUN_ID=bench-a | grep -q 'exit=0' || fail "speculative run did not exit 0"
grep -q -- '--s3-queue' "$STUB_ARGS_LOG" && fail "speculative run must not claim queue work"
grep -q -- "--ckpt-dir" "$STUB_ARGS_LOG" || fail "speculative run lost --ckpt-dir"
grep -q -- "$TMP/data/speculative/bench-a/ckpt" "$STUB_ARGS_LOG" || fail "speculative ckpt namespace wrong"
grep -q -- "$TMP/data/speculative/bench-a/results.jsonl" "$STUB_ARGS_LOG" || fail "speculative results namespace wrong"
[ -d "$TMP/data/speculative/bench-a/ckpt" ] || fail "speculative ckpt dir not created"

# 4. Unknown mode is refused.
run_node PISOT_MODE=bogus | grep -q 'exit=2' || fail "unknown mode must exit 2"

echo "test_run.sh: all passed"
