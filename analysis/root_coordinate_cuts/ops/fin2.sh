#!/bin/bash
# fin2.sh T NPROC L [L ...]: level 2 for the cells of these L that survive the root passes, then claims and the
# exact re-check of the whole directory (run on the node, after fin.sh; results in out/root_t<T>, logs/)
T=$1; NP=$2; shift 2
cd ~/t14run/t14cuts2/gen || exit 1
python3 engine.py check || exit 1      # the search engine: T14CUTS_ENGINE, rust unless python is asked for; stops if it cannot be used
LIB=$HOME/t14run/lib; OUT=../out/root_t$T; [ "$T" = 14 ] && OUT=../out/root
python3 engine.py run drive_l2.py $LIB $OUT $NP $T 200000 "$@" > ../logs/l2_t${T}.log 2>&1
python3 clean_partial.py $OUT > ../logs/clean_l2_t${T}.log 2>&1     # a level-2 job that was stopped leaves a cut-off file
python3 collect_l2.py $OUT $T $OUT/claims_l2_t$T.jsonl > ../logs/collect_l2_t$T.log 2>&1
cd .. && python3 recheck.py ${OUT#../} $NP > logs/recheck_t${T}_l2.log 2>&1
echo "fin2 t=$T L=$* done $(date +%H:%M:%S)" >> logs/fin.log
