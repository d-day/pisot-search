#!/usr/bin/env python3
"""Build the survivor dataset for the certified rows (t <= 13) of trace -2.

Inputs (all read-only):
  REPO   a checkout of pisot-search main (ledger, archive, recheck evidence,
         analysis/survivor_budgets/*)
  extra  Verifier C test-run results for the 110 hard survivors
         (bbd-110-c8x4 at 2G nodes, bbe-open7-20g at 20G nodes); test runs,
         not ledger evidence.

Outputs in OUT:
  survivors.csv.gz   one row per unique survivor in a certified universe cell
  cells.csv          one row per universe cell, t = 2..17 (incl. no-record cells)
  summary.json       aggregates used by the report
Usage (defaults: this checkout, ./data, ./inputs/*):
  python analysis/survivor_stats/build_dataset.py [REPO OUT BBD_SURVIVORS BBE_SURVIVORS]
"""
import csv, gzip, hashlib, json, math, os, sys
from collections import Counter, defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
REPO, OUT, BBD, BBE = (sys.argv[1:5] if len(sys.argv) >= 5 else
                       [os.path.dirname(os.path.dirname(HERE)), os.path.join(HERE, 'data'),
                        os.path.join(HERE, 'inputs', 'bbd-110-c8x4_survivors.jsonl'),
                        os.path.join(HERE, 'inputs', 'bbe-open7-20g_survivors.jsonl')])
sys.path.insert(0, os.path.join(REPO, 'cluster'))
sys.path.insert(0, os.path.join(REPO, 'muse-resume', 'pipeline'))
import certify_rows as cr  # noqa: E402
import ledger_archive  # noqa: E402
import watch_status as ws  # noqa: E402

os.makedirs(OUT, exist_ok=True)
jl = lambda p: [json.loads(l) for l in open(p, encoding='utf-8') if l.strip()]

# ---- ledger ---------------------------------------------------------------
ledger = jl(os.path.join(REPO, 'muse-resume/pipeline/q_search_results.jsonl'))
for p in ledger_archive.archive_files(ledger_archive.ARCHIVE):
    ledger.append(json.loads(ledger_archive.read_text(p)))
by_key = defaultdict(list)
for r in ledger:
    by_key[(r['case'], r['t'], r['delta'], r['L'])].append(r)

cert = json.load(open(os.path.join(REPO, 'docs/certified_rows.json')))
cert_t = {e['t'] for e in cert['certified']}

# ---- recheck evidence -----------------------------------------------------
recert = defaultdict(list)
for r in jl(os.path.join(REPO, 'certificates/recert_results.jsonl')):
    recert[cr.surv_key(r['case'], r['t'], r['delta'], r['L'], r['Q'])].append(r)

def k_of(d):
    return cr.surv_key(d['case'], d['t'], d['delta'], d['L'], d['Q'])

hard = {k_of(r): r for r in jl(os.path.join(REPO, 'analysis/survivor_budgets/hard_survivors_2026-12-22.jsonl'))}
probe = {k_of(r): r for r in jl(os.path.join(REPO, 'analysis/survivor_budgets/astra_probe_2026-12-22.jsonl'))}
cand = {k_of(r): r for r in jl(os.path.join(REPO, 'analysis/survivor_budgets/candidates_hard_2026-12-22.jsonl'))}
cloop = {}
for path, budget in ((BBD, 2_000_000_000), (BBE, 20_000_000_000)):
    for r in jl(path):
        if r.get('status') == 'EMPTY':
            cloop[k_of(r)] = (r['bb_nodes'], r['sec'], r.get('leaves'), budget)

# ---- survivors ------------------------------------------------------------
TIERS = ['T0 inline', 'T1 recheck 2M', 'T2 recheck 20M', 'T3 astra_candidates']
rows, cells = [], []
for t in range(2, 18):
    expected = ws._expected_keys(t, cr.capped)
    for key in sorted(expected):
        case, _, delta, L = key
        recs = by_key.get(key, [])
        d = ws._degree_d(case, t, delta)
        cell = {'case': case, 't': t, 'delta': delta, 'L': L, 'd': d,
                'ceiling': float(ws._ceiling(case, t, delta, L)),
                'row_certified': t in cert_t, 'records': len(recs),
                'Q_count': recs[0]['Q_count'] if recs else None,
                'elapsed_s': round(max(r['elapsed'] for r in recs), 1) if recs else None,
                'nodes_total': (recs[0].get('split') or {}).get('nodes_total') if recs else None,
                'survivors': 0, **{t_: 0 for t_ in TIERS}, 'cloop_nodes_max': None}
        cells.append(cell)
        if not recs or t not in cert_t:
            continue
        surv = {}  # Q tuple -> merged inline info across duplicate records
        for r in recs:
            for s in r.get('survivors') or []:
                q = tuple(int(c) for c in s['Q'])
                m = surv.setdefault(q, {'F0': s['F0'], 'LB': s['LB'], 'st': set(),
                                        'meth': None, 'nodes': None, 'sec': None})
                m['st'].add(s.get('lll_status') or 'MISSING')
                if s.get('lll_method'):
                    m['meth'], m['nodes'], m['sec'] = s['lll_method'], s.get('lll_nodes'), s.get('lll_sec')
        for q, m in sorted(surv.items()):
            sk = cr.surv_key(case, t, delta, L, q)
            rc = recert.get(sk, [])
            empties = [x for x in rc if x['status'] == 'EMPTY']
            win = min(empties, key=lambda x: x['max_nodes']) if empties else None
            if 'EMPTY' in m['st']:
                tier = 0
            elif win is None:
                raise SystemExit(f'unsettled survivor in certified row: {sk}')
            elif win['method'] == 'astra_candidates':
                tier = 3
            elif win['max_nodes'] <= 2_000_000:
                tier = 1
            else:
                tier = 2
            cell['survivors'] += 1
            cell[TIERS[tier]] += 1
            h, pr, ca, cl = hard.get(sk), probe.get(sk), cand.get(sk), cloop.get(sk)
            if cl:
                cell['cloop_nodes_max'] = max(cell['cloop_nodes_max'] or 0, cl[0])
            F0, LB = m['F0'], m['LB']
            rows.append({
                'case': case, 't': t, 'delta': delta, 'L': L, 'd': d,
                'Q': ' '.join(map(str, q)), 'q1': q[1], 'q_last': q[-1],
                'F0': F0, 'LB': LB, 'amgm_ratio': (LB / F0) if F0 and LB is not None else None,
                'inline_status': '|'.join(sorted(m['st'])), 'inline_method': m['meth'],
                'inline_nodes': m['nodes'], 'inline_sec': m['sec'],
                'tier': tier, 'tier_name': TIERS[tier],
                'recheck_attempts': len(rc),
                'recheck_budgets_failed': ' '.join(str(x['max_nodes']) for x in rc if x['status'] != 'EMPTY'),
                'settle_method': (win or {}).get('method') if tier else (m['meth'] or 'inline'),
                'settle_budget': (win or {}).get('max_nodes'),
                'settle_bb_nodes': (win or {}).get('bb_nodes'),
                'settle_sec': (win or {}).get('elapsed'),
                'settle_astra_prefixes': (win or {}).get('astra_prefixes'),
                'hard_set_status': h['status'] if h else None,
                'hard_set_lll_nodes': h.get('lll_nodes') if h else None,
                'probe_unresolved_cap2k': pr['astra'][0]['unresolved'] if pr else None,
                'probe_prefixes_cap2k': pr['astra'][0]['prefixes'] if pr else None,
                'probe_unresolved_max_cap': pr['astra'][-1]['unresolved'] if pr else None,
                'probe_prefixes_max_cap': pr['astra'][-1]['prefixes'] if pr else None,
                'cand_prefixes': ca.get('prefixes') if ca else None,
                'cand_candidates': ca.get('candidates') if ca else None,
                'cloop_nodes': cl[0] if cl else None, 'cloop_sec': cl[1] if cl else None,
                'cloop_leaves': cl[2] if cl else None, 'cloop_budget': cl[3] if cl else None,
            })

# ---- cross-check against certified_rows.json --------------------------------
per_t = Counter(r['t'] for r in rows)
for e in cert['certified']:
    assert per_t.get(e['t'], 0) == e['survivors'], (e['t'], per_t.get(e['t']), e['survivors'])
    tier0 = sum(1 for r in rows if r['t'] == e['t'] and r['tier'] == 0)
    assert tier0 == e['empty_inline'], (e['t'], tier0, e['empty_inline'])

# ---- write ------------------------------------------------------------------
with gzip.open(os.path.join(OUT, 'survivors.csv.gz'), 'wt', newline='', encoding='utf-8') as f:
    w = csv.DictWriter(f, fieldnames=list(rows[0]))
    w.writeheader(); w.writerows(rows)
with open(os.path.join(OUT, 'cells.csv'), 'w', newline='', encoding='utf-8') as f:
    w = csv.DictWriter(f, fieldnames=list(cells[0]))
    w.writeheader(); w.writerows(cells)
# small file with just the non-trivial survivors (tier >= 1), full detail
with open(os.path.join(OUT, 'hard_survivors.jsonl'), 'w', encoding='utf-8') as f:
    for r in rows:
        if r['tier'] >= 1:
            f.write(json.dumps(r) + '\n')

summary = {
    'source': {'repo_head': os.environ.get('REPO_HEAD'), 'certified_rows': sorted(cert_t),
               'certified_rows_sha256': hashlib.sha256(open(os.path.join(REPO, 'docs/certified_rows.json'), 'rb').read()).hexdigest()},
    'total_survivors': len(rows),
    'by_t': {t: per_t[t] for t in sorted(per_t)},
    'by_tier': dict(Counter(r['tier_name'] for r in rows)),
    'by_t_tier': {t: dict(Counter(r['tier_name'] for r in rows if r['t'] == t)) for t in sorted(per_t)},
    'by_case_delta': {f'{c}{dl}': n for (c, dl), n in Counter((r['case'], r['delta']) for r in rows).items()},
    'inline_methods': dict(Counter(r['inline_method'] or 'unrecorded' for r in rows if r['tier'] == 0)),
}
json.dump(summary, open(os.path.join(OUT, 'summary.json'), 'w'), indent=1)
print(json.dumps(summary, indent=1))
