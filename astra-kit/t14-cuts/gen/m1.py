import sys, time
sys.path.insert(0, sys.argv[1])
import pb, pbd
for case, L, mask, a in (('B1', 8, 0, 51), ('B0', 8, 0, 55), ('A0', 8, 0, 63), ('B1', 7, 0, 42), ('B1', 4, 0, 19)):
    cell = pb.Cell(case, L, mask)
    for variant in ('old', 'circ', 'disc'):
        row = []
        x = None
        for M in (24, 36, 48, 60, 72, 96, 120):
            t0 = time.time()
            val, x = pbd.optimise_fast(cell, variant, M, cell.moments([a]), a, x0=x, G=max(400, 8*M))
            row.append('%d:%.3f(%.0fs)' % (M, val, time.time()-t0))
        print(case, L, mask, a, variant, ' '.join(row), flush=True)
