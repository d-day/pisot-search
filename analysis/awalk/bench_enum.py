#!/usr/bin/env python3
"""End-to-end A/B of the opt-in ASTRA walk inside enum_q.

    python3 bench_enum.py --base BASE_BIN --new NEW_BIN --banks DIR [--depth 6] [--cap 48]
                          TASK [TASK ...]          TASK = A0:10:3 | A1:11:2 | B1:12:2 ...

A1 runs as the shared A1B0 enumeration, as the worker does.  For each task:
  base      unmodified enum_q                          (reference output)
  off       patched enum_q, ENUM_Q_AWALK unset          must be byte-identical to base
  on        patched enum_q, ENUM_Q_AWALK=depth          must be a subset of base
Q lines removed by the walk are re-run through q_search.filter_lines (Stage 1) for
every case that shares the enumeration; a removed line that Stage 1 keeps is reported
(it is not an error by itself: the walk claims no Pisot exists below that prefix, but
it changes the survivor stream, which matters for parity).  Prints one JSON line per task.
Exit 1 on any off/base mismatch, any extra line, or any enum_q failure.
"""
import argparse, hashlib, json, os, resource, subprocess, sys
HERE = os.path.dirname(os.path.abspath(__file__))
PIPE = os.path.join(HERE, '..', '..', 'muse-resume', 'pipeline')
sys.path.insert(0, PIPE)
import q_search

def run(binary, t, L, ceil, env_extra):
    env = dict(os.environ); env.update(env_extra)
    for k in list(env):
        if k.startswith('ENUM_Q_AWALK') and k not in env_extra: del env[k]
    r0 = resource.getrusage(resource.RUSAGE_CHILDREN)
    p = subprocess.run([binary, str(t), str(L), str(ceil.numerator), str(ceil.denominator)],
                       env=env, capture_output=True, text=True)
    r1 = resource.getrusage(resource.RUSAGE_CHILDREN)
    if p.returncode != 0:
        raise RuntimeError(f'{binary} exit {p.returncode}: {p.stderr[-500:]}')
    kv = dict(x.split('=', 1) for x in p.stderr.split() if '=' in x)
    return p.stdout, kv, (r1.ru_utime - r0.ru_utime)

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--base', required=True); ap.add_argument('--new', required=True)
    ap.add_argument('--banks', required=True); ap.add_argument('--depth', type=int, default=6)
    ap.add_argument('--cap', type=int, default=48); ap.add_argument('tasks', nargs='+')
    a = ap.parse_args()
    bad = 0
    for spec in a.tasks:
        m, t, L = spec.split(':'); t, L = int(t), int(L)
        case, delta = m[0], int(m[1])
        mode = q_search._enum_q_mode(case, delta)
        ceil = q_search.ceiling(case, t, delta, L)
        bank = os.path.join(a.banks, f't{t}_{mode}_L{L}.awk')
        if not os.path.exists(bank):
            subprocess.run([sys.executable, '-I', os.path.join(PIPE, 'awalk_tables.py'),
                            str(t), mode, str(L), bank], check=True, capture_output=True)
        res = {'task': spec, 'mode': mode, 'ceil': str(ceil), 'depth': a.depth, 'cap': a.cap}
        try:
            b_out, b_kv, b_cpu = run(a.base, t, L, ceil, {'ENUM_Q_MODE': mode})
            o_out, o_kv, o_cpu = run(a.new, t, L, ceil, {'ENUM_Q_MODE': mode})
            n_out, n_kv, n_cpu = run(a.new, t, L, ceil, {'ENUM_Q_MODE': mode, 'ENUM_Q_AWALK': str(a.depth),
                                                         'ENUM_Q_AWALK_BANK': bank, 'ENUM_Q_AWALK_CAP': str(a.cap)})
        except RuntimeError as e:
            res['error'] = str(e); print(json.dumps(res), flush=True); bad += 1; continue
        B, N = b_out.splitlines(), n_out.splitlines()
        removed = sorted(set(B) - set(N)); extra = sorted(set(N) - set(B))
        off_same = (o_out == b_out and o_kv.get('nodes_total') == b_kv.get('nodes_total'))
        kept = {}
        if removed:
            for c, dl in ((('A', 1), ('B', 0)) if mode == 'A1B0' else ((case, delta),)):
                surv, _ = q_search.filter_lines(c, t, dl, L, removed)
                kept[f'{c}{dl}'] = len(surv)
        bn, nn = int(b_kv['nodes_total']), int(n_kv['nodes_total'])
        res.update({'base_nodes': bn, 'on_nodes': nn, 'node_change_pct': round(100 * (nn - bn) / bn, 2) if bn else 0,
                    'base_cpu': round(b_cpu, 2), 'off_cpu': round(o_cpu, 2), 'on_cpu': round(n_cpu, 2),
                    'cpu_change_pct': round(100 * (n_cpu - b_cpu) / b_cpu, 1) if b_cpu > 0.05 else None,
                    'base_Q': len(B), 'on_Q': len(N), 'removed_Q': len(removed), 'extra_Q': len(extra),
                    'removed_kept_by_stage1': kept, 'off_identical': off_same,
                    'base_md5': hashlib.md5(b_out.encode()).hexdigest()[:8],
                    'awalk': {k: n_kv.get('awalk_' + k) for k in ('calls', 'cuts', 'nobank', 'big')}})
        if not off_same or extra: bad += 1
        print(json.dumps(res), flush=True)
    sys.exit(1 if bad else 0)

if __name__ == '__main__':
    main()
