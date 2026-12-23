#!/bin/bash
# make_bundle.sh [data files...] - pack the checker, the generators and the given data files as ops/bundle.tgz.
# The bundle unpacks to t14cuts2/{certify2.py,recheck.py,gen,data}.
set -e
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"; root="$(dirname "$here")"
tmp="$(mktemp -d)"; mkdir -p "$tmp/t14cuts2/gen" "$tmp/t14cuts2/data"
cp "$root/certify2.py" "$root/recheck.py" "$tmp/t14cuts2/"
cp "$root"/gen/*.py "$tmp/t14cuts2/gen/"
for f in "$@"; do cp "$f" "$tmp/t14cuts2/data/"; done
tar czf "$here/bundle.tgz" -C "$tmp" t14cuts2 && rm -rf "$tmp"
ls -la "$here/bundle.tgz"
