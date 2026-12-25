#!/bin/bash
# put.sh <cluster>: copy the current code (certify2.py, recheck.py, gen/*.py, ops/) to ~/t14run/t14cuts2 on the node.
# Needs the address cached by q.sh (run q.sh once first).
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"; SRC="$(dirname "$here")"
OPS="${PISOT_OPS:-$HOME/pisot-ops-main/cluster/ops}"
cd "$OPS" || exit 1
. ./lib.sh
load_cluster "$1"
addr="$(cat "$here/.addr_$1")" || exit 1
if [ "$PROVIDER" = aws ]; then S=(ssh "${SSH_OPTS[@]}" -i "$AWS_SSH_KEY" "$addr")
else S=(ssh -o BatchMode=yes -o StrictHostKeyChecking=no -o UserKnownHostsFile=$HOME/.ssh/google_compute_known_hosts -o ConnectTimeout=25 -i $HOME/.ssh/google_compute_engine "$addr"); fi
tar czf - -C "$SRC" --exclude='__pycache__' --exclude='.addr_*' --exclude='bundle.tgz' certify2.py recheck.py gen ops | "${S[@]}" 'mkdir -p ~/t14run/t14cuts2 && tar xzf - -C ~/t14run/t14cuts2 && cp ~/t14run/t14cuts2/ops/fin.sh ~/t14run/t14cuts2/fin.sh && echo "code updated"'
