#!/bin/bash
# finish_node.sh <cluster> <archive name> <local archive folder> <fetch folder> [result folder ...]
# The ending of a run on one node, from WSL: fetch the small bundle (tables, claims, logs), pack the result
# folders on the node, copy the archive with a checksum, and only if the checksum matches remove the stay-up
# marker.  It does not stop the node: use the project's stop.sh for that (see README, "Ending a run").
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
c=$1; name=$2; A=$3; F=$4; shift 4
mkdir -p "$A" "$F"
tmp="$(mktemp)"
{ echo "cd ~/t14run/t14cuts2 && echo '$name' > .archname && { [ -n '$*' ] && echo '$*' > .archdirs || rm -f .archdirs; }"; cat "$here/small.sh"; } > "$tmp"
timeout 180 bash "$here/q.sh" $c "$tmp" 2>/dev/null | python3 -c "
import sys, base64, zlib
s = sys.stdin.read(); a = s.find('B64BEGIN'); b = s.find('B64END')
if a < 0 or b < 0: print('no small bundle from', sys.argv[1]); sys.exit(1)
raw = zlib.decompress(base64.b64decode(s[a+8:b].strip())); open(sys.argv[2], 'wb').write(raw); print(sys.argv[1], 'small bundle bytes', len(raw))
" $c "$F/$c.json"
rm -f "$tmp"
timeout 1200 bash "$here/q.sh" $c "$here/archive.sh" 2>&1 | grep -v -i "ntfy\|token" | tail -1
out="$(bash "$here/getfile.sh" $c "~/t14run/archive/t14cuts2_$name.tar.zst" "$A/t14cuts2_$name.tar.zst" 2>&1)"; echo "$out"
if echo "$out" | grep -q "sha256 match"; then
  timeout 60 bash "$here/q.sh" $c "$here/unstay.sh" 2>&1 | grep -v -i "ntfy\|token" | tail -2
else
  echo "archive not confirmed: stay-up marker left in place on $c"
fi
