#!/bin/bash
# deploy.sh <cluster> [binary]: copy the static checker binary to ~/t14port/certcheck on a node (plain ssh).
# Needs the address cached by ops/q.sh (run q.sh once first).  Touches nothing under ~/t14run.
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"; OPSDIR="$(dirname "$(dirname "$here")")/ops"
BIN="${2:-$HOME/t14port/target-static/x86_64-unknown-linux-gnu/release/certcheck}"
OPS="${PISOT_OPS:-$HOME/pisot-ops-main/cluster/ops}"
cd "$OPS" || exit 1
. ./lib.sh
load_cluster "$1"
addr="$(cat "$OPSDIR/.addr_$1")" || exit 1
if [ "$PROVIDER" = aws ]; then S=(ssh "${SSH_OPTS[@]}" -i "$AWS_SSH_KEY" "$addr")
else S=(ssh -o BatchMode=yes -o StrictHostKeyChecking=no -o UserKnownHostsFile=$HOME/.ssh/google_compute_known_hosts -o ConnectTimeout=25 -i $HOME/.ssh/google_compute_engine "$addr"); fi
gzip -c "$BIN" | "${S[@]}" 'mkdir -p ~/t14port && gunzip -c > ~/t14port/certcheck.new && chmod +x ~/t14port/certcheck.new && mv ~/t14port/certcheck.new ~/t14port/certcheck && sha256sum ~/t14port/certcheck && ~/t14port/certcheck --selftest | tail -1'
