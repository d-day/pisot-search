"""python invalidate_even.py OUTDIR t [apply]
Lists (and with "apply" removes) the retry results fb_t<T>_*.res.json / .jsonl that were won with a set of
auxiliary polynomials containing one that is even at an integer site (c8, c16, c12, c24), in a parity class
other than (1, 1).  Those trees were built before the generator searched the q-children under every possible
parity class (certify2.qlabels); the checker now rejects them where it matters.  Removing them lets
fallback.py / push.py redo the cell.  Only files written by these scripts are touched."""
import sys, json, os, glob
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import certify2 as C
EVEN = {g for g, q in C.GROUPS.items() if C.pev(q, 0) % 2 == 0 or C.pev(q, 1) % 2 == 0}
outdir, T = sys.argv[1], int(sys.argv[2]); apply = len(sys.argv) > 3 and sys.argv[3] == 'apply'
n = tot = keep = 0
for f in sorted(glob.glob(os.path.join(outdir, 'fb_t%d_*.res.json' % T))):
    r = json.load(open(f)); tot += 1
    if not r.get('won') or not (set(r['won']) & EVEN): continue
    if tuple(r['cls']) == (1, 1): keep += 1; continue
    n += 1
    print('%s L=%d mask=%d cls=%s A1=%d won with %s' % (r['case'], r['L'], r['mask'], r['cls'], r['A1'], r['won']))
    if apply:
        os.remove(f)
        j = f[:-len('.res.json')] + '.jsonl'
        if os.path.exists(j): os.remove(j)
print('even polynomials in the table: %s' % sorted(EVEN))
print('retry results %d; won with an even polynomial: %d in class (1,1) (kept), %d in other classes (%s)' % (tot, keep, n, 'removed' if apply else 'listed only'))
