#!/bin/bash
# deploy.sh <cluster> [binary]: copy the static search binary and the rs_*.py drivers to ~/t14port/ on a node
# (plain ssh).  Needs the address cached by ops/q.sh (run q.sh once first).  Touches nothing under ~/t14run.
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"; OPSDIR="$(dirname "$(dirname "$here")")/analysis/root_coordinate_cuts/ops"   # where q.sh caches the address
BIN="${2:-$HOME/t14port/target-search-static/x86_64-unknown-linux-gnu/release/certsearch}"
OPS="${PISOT_OPS:-$HOME/pisot-ops-main/cluster/ops}"
cd "$OPS" || exit 1
. ./lib.sh
load_cluster "$1"
addr="$(cat "$OPSDIR/.addr_$1")" || exit 1
if [ "$PROVIDER" = aws ]; then S=(ssh "${SSH_OPTS[@]}" -i "$AWS_SSH_KEY" "$addr")
else S=(ssh -o BatchMode=yes -o StrictHostKeyChecking=no -o UserKnownHostsFile=$HOME/.ssh/google_compute_known_hosts -o ConnectTimeout=25 -i $HOME/.ssh/google_compute_engine "$addr"); fi
LOCAL_SHA="$(sha256sum "$BIN" | cut -d' ' -f1)"      # the pin: certsearch.sha256 next to the binary; engine.py refuses a binary that does not match it
gzip -c "$BIN" | "${S[@]}" 'mkdir -p ~/t14port/drivers && gunzip -c > ~/t14port/drivers/certsearch.new && chmod +x ~/t14port/drivers/certsearch.new && { [ "$(sha256sum ~/t14port/drivers/certsearch.new | cut -d" " -f1)" = '"$LOCAL_SHA"' ] || { echo "SHA256 MISMATCH after copy: the old binary is kept"; rm -f ~/t14port/drivers/certsearch.new; exit 1; }; } && mv ~/t14port/drivers/certsearch.new ~/t14port/drivers/certsearch && echo '"$LOCAL_SHA"' > ~/t14port/drivers/certsearch.sha256 && sha256sum ~/t14port/drivers/certsearch && ~/t14port/drivers/certsearch selftest | tee /dev/stderr | grep -q "linear program: ok" || { echo "SELFTEST FAILED"; exit 1; }' || exit 1
tar -C "$here/drivers" -czf - rsbin.py rs_drive2.py rs_fallback.py rs_push.py rs_drive_l2.py rs_leafdrive.py | "${S[@]}" 'tar -C ~/t14port/drivers -xzf - && ls ~/t14port/drivers'
