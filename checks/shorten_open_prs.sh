#!/usr/bin/env bash
# Open the pull requests of one test-shortening batch (.github/workflows/shorten-tests.yml, job open-prs).
#   one pull request per accepted file: the shortened file plus its ledger line
#   one ledger pull request for every other file of the batch: why it failed and what it cost, plus the files
#   the free pre-check skipped (profile/profile.json), which cost nothing
#   one tune pull request when the run tuned the loop instead (tune/tune.json): new settings, cost, Fable's reasoning
# Never runs model output: it copies files and runs checks/shorten_tests.py from main.
# Usage: bash checks/shorten_open_prs.sh ARTIFACT_DIR   (selection/, profile/, proposals/, result-*/, tune/ inside)
set -euo pipefail
shopt -s nullglob     # a batch where no file reached the gate has no results/*.json
A=$1
SUMMARY=${GITHUB_STEP_SUMMARY:-/dev/stdout}
notice() {  # notice TEXT BODY ICON: one Bark notice in the shorten-tests stack (no-op without PISOT_BARK_KEY)
  python3 checks/shorten_tests.py notify --text "$1" --body "$2" --tags "$3" || true
}
halted_before=$(jq -r '.halted // ""' checks/shorten_ledger.json)
git config user.name "github-actions[bot]"
git config user.email "41898282+github-actions[bot]@users.noreply.github.com"

open_pr() {  # open_pr BRANCH TITLE BODY_FILE: open the pull request, then start `tests` on its branch.
  # A pull request opened with GITHUB_TOKEN starts no workflow; a workflow_dispatch from it does. The run's
  # checks (turnstile included) land on the branch's head commit, which the pull request shows.
  gh pr create --base main --head "$1" --title "$2" --body-file "$3"
  gh workflow run tests.yml --ref "$1"
}

if [ -f "$A/tune/tune.json" ]; then
  base=$(git rev-parse HEAD); run=${GITHUB_RUN_ID:-local}; br="shorten/tune-$run"; tmp=$(mktemp -d)
  git checkout -q -B "$br" "$base"
  python3 checks/shorten_tests.py apply-tune --tune "$A/tune/tune.json" --body "$tmp/body.md"
  printf '\nOpened by `.github/workflows/shorten-tests.yml`.\n' >> "$tmp/body.md"
  changed=$(jq -r 'if .proposed then "settings proposed" else "no valid settings; cost recorded" end' "$A/tune/tune.json")
  git add checks/shorten_ledger.json
  git commit -q -m "tests: shortening loop tune ($changed)"
  git push -q -u origin "$br"
  open_pr "$br" "tests: shortening loop tune ($changed)" "$tmp/body.md"
  notice "tune proposed" "$changed; merge or close the pull request" arrows_counterclockwise
  git checkout -q "$base"
  { echo "## Test-shortening tune"; echo; cat "$tmp/body.md"; } >> "$SUMMARY"
fi

PROFILE="$A/profile/profile.json"
nskip=0
[ -f "$PROFILE" ] && nskip=$(jq '.skipped | length' "$PROFILE")
if [ ! -d "$A/proposals" ] && [ "$nskip" = 0 ]; then
  echo "no proposals in this run: no shortening pull requests" | tee -a "$SUMMARY"; exit 0
fi
mkdir -p "$A/proposals" "$A/results"
for d in "$A"/result-*/; do [ -d "$d" ] && cp "$d"*.json "$A/results/" 2>/dev/null || true; done
base=$(git rev-parse HEAD)

# Best saving of the whole batch: the halt rule needs it even when one call records only part of the batch.
results=("$A"/results/*.json)
best_flag=()
if [ ${#results[@]} -gt 0 ]; then
  best_flag=(--batch-max-saving "$(jq -s '[.[].saving // 0] | max // 0' "${results[@]}")")
fi

accepted=(); rest=()
for meta in "$A"/proposals/*.json; do
  file=$(jq -r .file "$meta"); slug=${file//\//__}
  if [ -f "$A/results/$slug.json" ] && [ "$(jq -r .ok "$A/results/$slug.json")" = true ]; then
    accepted+=("$file")
  else
    rest+=("$file")
  fi
done

subset() {  # subset DIR FILE...: results and proposals of just these files, for record/report
  local out=$1; shift; mkdir -p "$out/r" "$out/p"
  for f in "$@"; do
    local s=${f//\//__}
    cp "$A/proposals/$s.json" "$out/p/"
    [ -f "$A/results/$s.json" ] && cp "$A/results/$s.json" "$out/r/" || true
  done
}

{
  echo "## Test-shortening batch"
  echo
  echo '### Selection'
  echo
  grep '^PICK' "$A/selection/selection.txt" | sed 's/^PICK /- /' || true
  echo
  echo '### Files'
  echo
} >> "$SUMMARY"
saved=0
for file in "${accepted[@]}"; do
  slug=${file//\//__}; br="shorten/${slug%.py}"; tmp=$(mktemp -d)
  subset "$tmp" "$file"
  git checkout -q -B "$br" "$base"
  cp "$A/proposals/$slug.py" "$file"
  python3 checks/shorten_tests.py report --file "$file" --results "$tmp/r" --proposals "$tmp/p" \
    --selection "$A/selection/selection.json" > "$tmp/body.md"
  printf '\nOpened by `.github/workflows/shorten-tests.yml`. Merge only after the `tests` checks pass.\n' >> "$tmp/body.md"
  python3 checks/shorten_tests.py record --results "$tmp/r" --proposals "$tmp/p" "${best_flag[@]}"
  b=$(jq -r .before_s "$tmp/r/$slug.json"); a=$(jq -r .after_s "$tmp/r/$slug.json")
  git add "$file" checks/shorten_ledger.json
  git commit -q -m "tests: shorten $file (${b} s -> ${a} s)"
  git push -q -u origin "$br"
  open_pr "$br" "tests: shorten $file (${b} s -> ${a} s)" "$tmp/body.md"
  saved=$(python3 -c "print(round($saved + $b - $a, 2))")
  echo "- \`$file\`: accepted, \`$b s\` -> \`$a s\`" >> "$SUMMARY"
  git checkout -q "$base"
done

if [ ${#rest[@]} -gt 0 ] || [ "$nskip" != 0 ]; then
  run=${GITHUB_RUN_ID:-local}; br="shorten/ledger-$run"; tmp=$(mktemp -d)
  subset "$tmp" "${rest[@]}"
  prof_flag=()
  [ "$nskip" = 0 ] || prof_flag=(--profile "$PROFILE")
  git checkout -q -B "$br" "$base"
  python3 checks/shorten_tests.py record --results "$tmp/r" --proposals "$tmp/p" "${best_flag[@]}" "${prof_flag[@]}"
  {
    echo "Test-shortening batch: files that did not pass the gate, and files the free pre-check skipped. Ledger only; no test changes."
    echo
    [ "$nskip" = 0 ] || jq -r '.skipped | to_entries[] | "- `\(.key)`: skipped at no cost, \(.value)"' "$PROFILE"
    for f in "${rest[@]}"; do
      echo "- \`$f\`: $(jq -r --arg f "$f" '(.entries[$f] // ([.void_calls[] | select(.file == $f)] | last)) | "\(.status), \(.tokens_in) tokens in, \(.tokens_out) out, \(.usd) USD: \(.reason)"' checks/shorten_ledger.json)"
    done
    echo
    echo "Halted: $(jq -r '.halted // ""' checks/shorten_ledger.json)"
    echo
    echo 'Opened by `.github/workflows/shorten-tests.yml`.'
  } > "$tmp/body.md"
  cat "$tmp/body.md" | sed -n '3,$p' | grep '^- ' >> "$SUMMARY" || true
  git add checks/shorten_ledger.json
  git commit -q -m "tests: record ${#rest[@]} rejected and $nskip skipped shortening candidate(s)"
  git push -q -u origin "$br"
  open_pr "$br" "tests: shortening ledger (${#rest[@]} rejected, $nskip skipped)" "$tmp/body.md"
  halted_now=$(jq -r '.halted // ""' checks/shorten_ledger.json)
  first_rest=""
  [ ${#rest[@]} -eq 0 ] || first_rest="${rest[0]}: $(jq -r --arg f "${rest[0]}" '(.entries[$f] // ([.void_calls[] | select(.file == $f)] | last)) | .reason' checks/shorten_ledger.json)"
  git checkout -q "$base"
fi

spent=$(python3 -c 'import sys; sys.path.insert(0, "checks"); import shorten_tests as S; print(S.total_spend(S.load_ledger()))')  # entries, tunes and cut-off calls
props=("$A"/proposals/*.json)
batch=0
[ ${#props[@]} -eq 0 ] || batch=$(jq -s 'map(.usd) | add // 0' "${props[@]}")
fails=0
[ ${#results[@]} -eq 0 ] || fails=$(jq -s '[.[] | select(.ok != true)] | length' "${results[@]}")
{
  echo
  echo '### Totals'
  echo
  echo "- seconds saved per run (measured, accepted files): \`$saved s\`"
  echo "- spent this batch: \`$batch USD\`"
  echo "- spent before this batch (main's ledger): \`$spent USD\` of \`30 USD\`"
  echo "- gate failures: \`$fails\`"
} >> "$SUMMARY"

# One result notice per run, in the shorten-tests stack.
if [ ${#accepted[@]} -gt 0 ]; then
  notice "shortened ${#accepted[@]} file(s)" "${saved} s saved per run, \$${batch} spent; merge after tests pass" tada
elif [ ${#rest[@]} -gt 0 ]; then
  notice "no shortening" "$first_rest" clipboard
elif [ "$nskip" != 0 ]; then
  notice "skipped by pre-check" "$nskip file(s), no spend" clipboard
fi
if [ -n "${halted_now:-}" ] && [ -z "$halted_before" ]; then
  notice "loop halted" "$halted_now" stop_button
fi
