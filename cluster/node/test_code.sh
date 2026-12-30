#!/usr/bin/env bash
# Code for a test run with another searcher or verifier: a copy of this checkout in
# the run's own folder, with enum_q.c or pisot_solver.py taken from another commit.
# The node's own code, which proof work uses, is not touched.
#   test_code.sh <checkout> <destination> [searcher commit] [verifier commit]
# Commits: a full 40-character sha or a branch or tag (GitHub serves nothing shorter).
# Writes <destination>/swap.env with what was swapped, e.g. 2026-12-19.70ded57.
set -eu
SRC="$1"; DEST="$2"; SEARCHER="${3:-}"; VERIFIER="${4:-}"
P=muse-resume/pipeline
git() { command git -C "$SRC" "$@"; }
resolve() {  # commit -> full sha, fetched if this shallow checkout lacks it
  case "$1" in -*|*[!A-Za-z0-9._/-]*) echo "bad commit name: $1" >&2; return 1 ;; esac
  git rev-parse -q --verify "$1^{commit}" 2>/dev/null && return 0
  timeout 90 git fetch --quiet --depth=1 origin "$1" >&2 && git rev-parse FETCH_HEAD
}
label() { TZ=UTC git show -s --date=format-local:%Y-%m-%d --format='%ad.' "$1" | tr -d '\n'; echo "$1" | cut -c1-7; }
take() {  # sha destination path...: the first path that exists in that commit
  local sha="$1" to="$2" f; shift 2
  for f in "$@"; do
    if git cat-file -e "$sha:$f" 2>/dev/null; then git show "$sha:$f" > "$to"; return 0; fi
  done
  echo "commit $sha has none of: $*" >&2; return 1
}
rm -rf "$DEST"; mkdir -p "$DEST"
git archive HEAD "$P" cluster analysis | tar -x -C "$DEST"
: > "$DEST/swap.env"
if [ -n "$SEARCHER" ]; then
  sha=$(resolve "$SEARCHER")
  take "$sha" "$DEST/$P/enum_q.c" "$P/enum_q.c"
  echo "PISOT_TEST_SEARCHER_LABEL=$(label "$sha")" >> "$DEST/swap.env"
  # Searchers before December 21 know only the prefix ranges E1..E3.
  echo "PISOT_SPLIT_DEPTH=0" >> "$DEST/swap.env"
fi
if [ -n "$VERIFIER" ]; then
  sha=$(resolve "$VERIFIER")
  take "$sha" "$DEST/$P/pisot_solver.py" "$P/pisot_solver.py" "$P/stage1_lll.py"
  # Before the rename the verifier imported q_search under its old name.
  echo 'import sys, q_search; sys.modules["stage2"] = q_search' > "$DEST/$P/stage2.py"
  echo "PISOT_TEST_VERIFIER_LABEL=$(label "$sha")" >> "$DEST/swap.env"
fi
echo "PISOT_TEST_GIT_SHA=$(git rev-parse HEAD)" >> "$DEST/swap.env"
# A swapped searcher is built without the profiling step of build_linux.sh, whose
# training run would take an old searcher very long. This is a test build (run.sh calls this only
# for a run with PISOT_TEST_SEARCHER or PISOT_TEST_VERIFIER; proof builds go through build_linux.sh),
# but it compiles with the same clean environment (enum_q_clean_env: no CPATH, LPATH, ...).
. "$(dirname "$0")/../enum_q_flags.sh"
if [ -n "$SEARCHER" ] || [ ! -x "$SRC/$P/enum_q" ]; then
  enum_q_clean_env gcc -O3 -fno-math-errno -march=native -o "$DEST/$P/enum_q" "$DEST/$P/enum_q.c" -lm
else cp -p "$SRC/$P/enum_q" "$DEST/$P/enum_q"; fi
echo "test code ready: $(tr '\n' ' ' < "$DEST/swap.env")"
