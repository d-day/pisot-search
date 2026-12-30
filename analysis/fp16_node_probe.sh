#!/usr/bin/env bash
# CPU probe for the native AVX512-FP16 check. Goes only onto the never-merged branch
# runs/fp16-native-1 as analysis/fp16_node_probe.sh. It visits no cells.
#   fp16_node_probe.sh <out folder> <top of the commit>
# Both arguments are made absolute first (the job system passes absolute ones).
# Writes cpu.txt, gcc_native.txt, fp16_eval_test.log and exit_status.txt under <out>, each
# under a temporary name and renamed when complete (docs/JOBS.md, "Program jobs", Output).
# Exit 0 only when every requirement holds. A failed requirement exits 3, never 1: the job
# loop retries exit 1 as a crash, and a failed requirement is an answer, not a crash.
# Requirements: gcc and objdump present; the CPU lists avx512_fp16 (the name Linux uses in
# /proc/cpuinfo, with an underscore); gcc -march=native reports __FLT_EVAL_METHOD__ 16; the
# test run passes and prints neither UNDECIDED nor a skipped count.
set -u
mkdir -p "$1" || exit 2
OUT="$(cd "$1" && pwd)"; CODE="$(cd "$2" && pwd)" || exit 2
FAIL=""
note() { FAIL="$FAIL$1; "; }
put() {  # put <name> <command...>: run the command, keep its output as <name>
  local name="$1"; shift
  "$@" > "$OUT/.$name.tmp" 2>&1
  mv -f "$OUT/.$name.tmp" "$OUT/$name"
}
cpu() {
  echo "model: $(grep -m1 'model name' /proc/cpuinfo | cut -d: -f2- | sed 's/^ //')"
  echo "cores: $(nproc)"
  echo "kernel: $(uname -r)"
  echo "avx512 flags:"; grep -m1 '^flags' /proc/cpuinfo | tr ' ' '\n' | grep -E '^avx512|^fma$|^avx2$' | sort | tr '\n' ' '; echo
  if grep -m1 '^flags' /proc/cpuinfo | tr ' ' '\n' | grep -qx 'avx512_fp16'; then
    echo "avx512_fp16: PRESENT"
  else
    echo "avx512_fp16: ABSENT"
  fi
}
gccnative() {
  gcc --version | head -1
  echo "gcc -march=native macros:"
  gcc -march=native -dM -E -x c /dev/null | grep -E '__FLT_EVAL_METHOD__ |__AVX512FP16__|__AVX512F__|__FMA__|__x86_64__' | sort
  echo "gcc -march=native resolved arch:"
  gcc -march=native -Q --help=target 2>/dev/null | grep -E '^\s+-march=' | head -1
}
command -v gcc >/dev/null 2>&1 || note "gcc missing"
command -v objdump >/dev/null 2>&1 || note "objdump missing"
put cpu.txt cpu
grep -q '^avx512_fp16: PRESENT' "$OUT/cpu.txt" || note "this CPU does not list avx512_fp16"
if command -v gcc >/dev/null 2>&1; then
  put gcc_native.txt gccnative
  grep -q '__FLT_EVAL_METHOD__ 16$' "$OUT/gcc_native.txt" || note "gcc -march=native does not report evaluation method 16"
fi
cd "$CODE" || exit 2
python3 -m unittest -v analysis.test_cube_pair_fp16_eval > "$OUT/.fp16_eval_test.log.tmp" 2>&1
rc=$?
mv -f "$OUT/.fp16_eval_test.log.tmp" "$OUT/fp16_eval_test.log"
[ "$rc" = 0 ] || note "the test run exited $rc"
grep -q -E 'UNDECIDED|skipped=' "$OUT/fp16_eval_test.log" && note "the test run skipped a case (see the log)"
if [ -z "$FAIL" ]; then STATUS="ok"; CODE_OUT=0; else STATUS="failed: $FAIL"; CODE_OUT=3; fi
echo "$STATUS" > "$OUT/.exit_status.tmp"; mv -f "$OUT/.exit_status.tmp" "$OUT/exit_status.txt"
echo "probe: $STATUS"
exit "$CODE_OUT"
