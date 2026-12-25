#!/bin/bash
# getfile.sh <cluster> <remote path> <local path>: copy one file from a node over plain ssh and compare sha256.
# A copy that was cut off (dropped connection) is resumed from where it stopped, up to six passes.
# Prints "sha256 match" only when the local file equals the remote one; act on that word, not on the exit status.
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
OPS="${PISOT_OPS:-$HOME/pisot-ops-main/cluster/ops}"
cd "$OPS" || exit 1
. ./lib.sh
load_cluster "$1" > /dev/null 2>&1
addr="$(cat "$here/.addr_$1")" || exit 1
if [ "$PROVIDER" = aws ]; then S=(ssh "${SSH_OPTS[@]}" -o ServerAliveInterval=20 -i "$AWS_SSH_KEY" "$addr")
else S=(ssh -o BatchMode=yes -o StrictHostKeyChecking=no -o UserKnownHostsFile=$HOME/.ssh/google_compute_known_hosts -o ConnectTimeout=25 -o ServerAliveInterval=20 -i $HOME/.ssh/google_compute_engine "$addr"); fi
mkdir -p "$(dirname "$3")"
t0=$(date +%s)
size="$("${S[@]}" "stat -c %s $2" 2>/dev/null | tail -1)"
for try in 1 2 3 4 5 6; do
  have=$(stat -c %s "$3" 2>/dev/null || echo 0)
  [ -n "$size" ] && [ "$have" -ge "$size" ] && break
  nice -n 15 "${S[@]}" "tail -c +$((have + 1)) $2" 2>/dev/null >> "$3"
  sleep 3
done
r="$("${S[@]}" "sha256sum $2" 2>/dev/null | cut -c1-64)"; l="$(sha256sum "$3" | cut -c1-64)"
echo "$1: $(du -m "$3" | cut -f1) MB of $((size >> 20)) MB in $(( $(date +%s) - t0 )) s, $try pass(es); sha256 $([ -n "$r" ] && [ "$r" = "$l" ] && echo match || echo MISMATCH)"
