cd ~/t14run/t14cuts2
python3 - <<'EOP'
import json, glob, os, sys, base64, zlib
out = {'host': os.uname()[1][:3], 'tables': {}, 'l2': {}, 'logs': {}, 'claims': {}}
for d in sorted(glob.glob('out/root*')):
    for f in sorted(glob.glob(d + '/table_t*.json')):
        t = json.load(open(f))
        out['tables'][f] = {k: dict(old=len(v['old']), new=v['new'], pairs_old=v.get('pairs_old'), pairs_new=v.get('pairs_new'), not_finished=v.get('not_finished', []),
                                    per_mask={m: a for m, a in v.get('per_mask', {}).items() if a}) for k, v in t.items()}
    for f in sorted(glob.glob(d + '/table_l2_t*.json')):
        out['l2'][f] = [dict(L=r['L'], case=r['case'], mask=r['mask'], A1=r['A1'], admissible=r['admissible'], left=len(r['surviving']), note=r['note']) for r in json.load(open(f))]
    for f in sorted(glob.glob(d + '/claims*.jsonl')):
        out['claims'][f] = open(f).read()
for f in sorted(glob.glob('logs/table_t14_*.json')):
    t = json.load(open(f))
    out['tables'][f] = {k: dict(old=len(v['old']), new=v['new'], pairs_old=v.get('pairs_old'), pairs_new=v.get('pairs_new'), not_finished=v.get('not_finished', []),
                                per_mask={m: a for m, a in v.get('per_mask', {}).items() if a}) for k, v in t.items()}
for f in sorted(glob.glob('logs/*.log')):
    if os.path.getsize(f) < 400000: out['logs'][f] = open(f, errors='replace').read()
    else: out['logs'][f] = open(f, errors='replace').read()[-60000:]
try: out['budget'] = os.popen('sudo cat /var/lib/pisot/data/budget_est.json 2>/dev/null').read()[:300]
except Exception: pass
out['du'] = os.popen('du -sh out/* 2>/dev/null').read()
print('B64BEGIN'); print(base64.b64encode(zlib.compress(json.dumps(out).encode(), 9)).decode()); print('B64END')
EOP
