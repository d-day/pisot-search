#!/bin/bash
# close.sh T NPROC MINUTES L [L ...]: time-boxed end of a root run for one t (run on the node).
# Stops the search for that t, turns its unfinished jobs of these L into per-A_1 retries, runs the retries for at
# most MINUTES, removes cut-off files, writes the claims and runs the exact re-check.  Results: out/root_t<T>, logs/.
T=$1; NP=$2; MIN=$3; shift 3
cd ~/t14run/t14cuts2/gen || exit 1
python3 engine.py check || exit 1      # the search engine: T14CUTS_ENGINE, rust unless python is asked for; stops if it cannot be used
LIB=$HOME/t14run/lib; OUT=../out/root_t$T; WIN=../data/full_t${T}_windows.json
[ "$T" = 14 ] && { OUT=../out/root; WIN=../data/root_t14_windows.json; }
pkill -f "drive2.py .*${OUT#../} "; sleep 3
python3 split_unfinished.py $LIB $WIN $OUT $T "$@" > ../logs/close_split_t$T.log 2>&1
LMIN=$(printf '%s\n' "$@" | sort -n | head -1)
END=$(( $(date +%s) + MIN * 60 ))
# quick sweep first (small node limit, two sets): clears the easy A_1 so that a few hard ones cannot hold every core
T14CUTS_LMIN=$LMIN T14CUTS_FBQUICK=1500 timeout $((MIN / 2))m python3 engine.py run fallback.py $LIB $OUT $NP $T > ../logs/close_quick_t$T.log 2>&1
pkill -f "fallback.py .*${OUT#../} "; sleep 3
LEFT=$(( END - $(date +%s) )); [ $LEFT -lt 60 ] && LEFT=60
T14CUTS_LMIN=$LMIN timeout ${LEFT}s python3 engine.py run fallback.py $LIB $OUT $NP $T > ../logs/close_fallback_t$T.log 2>&1
pkill -f "fallback.py .*${OUT#../} "; sleep 3
python3 clean_partial.py $OUT > ../logs/close_clean_t$T.log 2>&1
python3 collect.py $LIB $OUT $WIN $T $OUT/claims_t$T.jsonl > ../logs/collect_t$T.log 2>&1
cd .. && python3 recheck.py ${OUT#../} $NP > logs/recheck_t$T.log 2>&1
echo "close t=$T L=$* done $(date -u +%H:%M)" >> logs/fin.log
