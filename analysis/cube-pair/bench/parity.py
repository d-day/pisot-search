"""Run-to-completion parity + CPU timing: baseline vs ENUM_Q_CUBE_PAIR=2.

usage: python3 parity.py ../results/fixed60s.jsonl [WIDTH]     (paper run: WIDTH=40)
For each heavy subtask in the heavy60.py output, take the window
e1 fixed, e2 = baseline resume cursor, e3 in [cursor-WIDTH, cursor], run both
builds to completion one after another (nice 19) and compare:
  - the exact set of output lines (lost = in baseline only, extra = patch only)
  - nodes_total, endpoint-dual prunes, cube-pair cuts
  - per-process CPU from os.wait4 (sequential, so no cross-contamination)
Needs bench/setup.sh first; WORKDIR from $ABENCH (default ~/abench).
"""
import os, sys, subprocess, json, re, tempfile
B = os.environ.get('ABENCH', os.path.expanduser('~/abench'))
sys.path.insert(0, os.path.join(B, 'pipe_base'))
import q_search as q
rows = [json.loads(l) for l in open(sys.argv[1]) if '"base"' in l]
W = int(sys.argv[2]) if len(sys.argv) > 2 else 40

def run(binary, L, spec, extra):
    ceil = q.ceiling('B', 13, 1, L)
    args = [binary, '13', str(L), str(ceil.numerator), str(ceil.denominator)]
    for lo, hi in spec: args += [str(lo), str(hi)]
    env = dict(os.environ, ENUM_Q_MODE='B1', ENUM_Q_TRACE='2', ENUM_Q_MAX_SEC='1800', **extra)
    with tempfile.TemporaryFile('w+') as out, tempfile.TemporaryFile('w+') as err:
        p = subprocess.Popen(args, env=env, stdout=out, stderr=err, preexec_fn=lambda: os.nice(19))
        _, status, ru = os.wait4(p.pid, 0)
        out.seek(0); err.seek(0)
        lines = set(l for l in out.read().splitlines() if l.strip()); e = err.read()
    g = lambda k: (lambda m: int(m.group(1)) if m else None)(re.search(k + r'=(\d+)', e))
    return dict(cpu=ru.ru_utime + ru.ru_stime, rc=os.waitstatus_to_exitcode(status), out=lines,
                done='RESUME_CURSOR' not in e, nodes=g('nodes_total'), ed=g('ed_prunes'),
                cp=sum(int(x) for x in re.findall(r'cube_pair_\d+=(\d+)', e)))

tb = tm = nb = nm = 0; ok = True
for r in rows:
    L, e1 = r['L'], r['e1']; c = r['base']['cursor']
    spec = [[e1, e1], [c[1], c[1]], [max(1, c[2] - W), c[2]]]
    b = run(os.path.join(B, 'enum_base'), L, spec, {})
    m = run(os.path.join(B, 'enum_patched'), L, spec, {'ENUM_Q_CUBE_PAIR': '2'})
    lost, extra = len(b['out'] - m['out']), len(m['out'] - b['out'])
    ok &= b['done'] and m['done'] and lost == 0 and extra == 0 and b['rc'] == m['rc'] == 0
    tb += b['cpu']; tm += m['cpu']; nb += b['nodes']; nm += m['nodes']
    print(json.dumps(dict(L=L, spec=spec, complete=[b['done'], m['done']], rc=[b['rc'], m['rc']],
        outputs=[len(b['out']), len(m['out'])], lost=lost, extra=extra,
        nodes=[b['nodes'], m['nodes']], nodes_change_pct=round(100 * (m['nodes'] / b['nodes'] - 1), 1),
        cpu=[round(b['cpu'], 2), round(m['cpu'], 2)], cpu_change_pct=round(100 * (m['cpu'] / b['cpu'] - 1), 1),
        ed_prunes=[b['ed'], m['ed']], cube_pair_cuts=m['cp'])), flush=True)
print(json.dumps(dict(total_nodes_change_pct=round(100 * (nm / nb - 1), 1),
                      total_cpu=[round(tb, 1), round(tm, 1)], total_cpu_change_pct=round(100 * (tm / tb - 1), 1),
                      all_windows_identical=ok)))
sys.exit(0 if ok else 1)
