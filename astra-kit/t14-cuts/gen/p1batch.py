import sys, subprocess, concurrent.futures as cf
pl = sys.argv[1]; jobs = [l.split() for l in open(sys.argv[2]) if l.strip()]
def run(j):
    r = subprocess.run([sys.executable, 'p1.py', pl, j[0], j[1], j[2], sys.argv[3]], capture_output=True, text=True)
    return [l[:118] for l in r.stdout.splitlines() if 'max over configurations' in l]
with cf.ThreadPoolExecutor(7) as ex:
    for lines in ex.map(run, jobs):
        for l in lines: print(l, flush=True)
