#!/bin/bash
# fin.sh T LMIN NPROC [PUSHSETS | -]: redo of crashed jobs, retry passes, claims and the exact re-check for one t (run on the node; results in out/root_t<T>, logs/)
T=$1; LMIN=$2; NP=$3; SETS="${4:-c5,c7,c11;c5,c7,c14,c18;c5,c7,c11,c14,c18}"
cd ~/t14run/t14cuts2/gen || exit 1
python3 engine.py check || exit 1      # the search engine: T14CUTS_ENGINE, rust unless python is asked for; stops if it cannot be used
LIB=$HOME/t14run/lib; OUT=../out/root_t$T; WIN=../data/full_t${T}_windows.json
[ "$T" = 14 ] && { OUT=../out/root; WIN=../data/root_t14_windows.json; }
[ -f $WIN ] || python3 full_windows.py $T $WIN 11
python3 redo_errors.py $LIB $OUT $NP $T > ../logs/fin_redo_t$T.log 2>&1
python3 engine.py run fallback.py $LIB $OUT $NP $T > ../logs/fin_fallback_t$T.log 2>&1
[ "$SETS" = "-" ] || T14CUTS_SUFFIX=y python3 engine.py run push.py $LIB $OUT $NP $T $LMIN 200000 "$SETS" > ../logs/fin_push_t$T.log 2>&1
python3 collect.py $LIB $OUT $WIN $T $OUT/claims_t$T.jsonl > ../logs/collect_t$T.log 2>&1
cd .. && python3 recheck.py ${OUT#../} $NP > logs/recheck_t$T.log 2>&1
echo "fin t=$T done $(date +%H:%M:%S)" >> logs/fin.log
