# archive.sh (run on the node through q.sh): pack result folders and logs into ~/t14run/archive/t14cuts2_<name>.tar.zst
# The folders come from ~/t14run/t14cuts2/.archdirs (default: every out/root*), the name from .archname (default: host name).
cd ~/t14run/t14cuts2 || exit 1
mkdir -p ~/t14run/archive
DIRS="$(cat .archdirs 2>/dev/null || ls -d out/root* | tr '\n' ' ')"
F=~/t14run/archive/t14cuts2_$(cat .archname 2>/dev/null || hostname | cut -c1-12).tar.zst
t0=$(date +%s)
tar cf - $DIRS logs 2>/dev/null | zstd -T0 -12 -q -o $F -f
echo "archive $(basename $F): $(du -m $F | cut -f1) MB from $(du -smc $DIRS logs | tail -1 | cut -f1) MB in $(( $(date +%s) - t0 )) s; sha256 $(sha256sum $F | cut -c1-64)"
