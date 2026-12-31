"""Freeze a listing into work items and check totals from the canonical winners."""
from collections import Counter, defaultdict
from hashlib import sha256
import json
from pathlib import Path
import re
import sys

from coverage_check import record, root_claims
from numbers_exact import require
from patterns import cell

LEVEL2_SHA256 = '3996f7f82fc8ab408461606f2b01e34ad46520414d9b18dbabf75087ee999142'
EXTRA = {(15,'A0',7,0),(15,'B0',7,0)}
HERE = Path(__file__).resolve().parent


def make_items(listing):
    """Input triples are source index, relative key and byte size in source order."""
    owners,groups = {},defaultdict(lambda:defaultdict(dict))
    results = 0
    for i,path,size in sorted(listing):
        folder,_,name = path.rpartition('/')
        m = re.fullmatch(r'(root|fb|l2)_t(14|15)_([AB][01])_L(\d+)_m([0-7])_'
                         r'([A-Za-z0-9_-]+)\.(res\.json|jsonl)',name)
        require(m,'unknown source file')
        kind,t,c,l,k,suffix,ext = m.groups()
        left = owners.setdefault(name.split('.')[0],i)!=i
        if ext=='res.json':
            results += not left
            continue
        entries = groups[int(t),c,int(l),int(k),left][i,folder,kind]
        require(suffix not in entries,'duplicate object')
        entries[suffix] = size
    require(results==12130,'result inventory')
    items = []
    for (t,c,l,k,left),dirs in sorted(groups.items()):
        key = (t,c,l,k)
        mode = 'overridden' if left else ('unclaimed' if key in EXTRA else 'claims')
        payload = dict(t=t,case=c,L=l,mask=k,mode=mode,
                       sources=[[i,d,g,entries] for (i,d,g),entries in sorted(dirs.items())])
        require(len(json.dumps(payload).encode())<=4096,'payload too large')
        label = f't{t}-{c}-L{l}-m{k}'+('-overridden' if left else '')
        items.append(dict(id=label,payload=payload))
    return items


def manifest_objects(payload,sources):
    t,c,l,k = cell(payload)
    selected = {}
    for i,d,kind,entries in payload['sources']:
        require(type(i) is int and 0<=i<len(sources) and kind in ('fb','root','l2'),'source')
        require(not d or re.fullmatch(r'[A-Za-z0-9_-]+(?:/[A-Za-z0-9_-]+)*',d),'folder')
        for suffix,size in entries.items():
            require(re.fullmatch(r'[A-Za-z0-9_-]+',suffix) and type(size) is int
                    and size>=0,'invalid object metadata')
            stem = f'{kind}_t{t}_{c}_L{l}_m{k}_{suffix}'
            require(stem not in selected,'duplicate certificate')
            selected[stem] = (sources[i]+(d+'/' if d else ''),stem+'.jsonl',size)
    require(selected,'empty manifest item')
    return selected


def full_claim_counts(payloads):
    # Each published (cell,A1) can have multiple accepted A2 ranges.
    # Count the exact claim2 input pinned by the runner.
    roots = root_claims()
    raw = (HERE/'claims_l2_t14.jsonl').read_bytes()
    require(sha256(raw).hexdigest()==LEVEL2_SHA256,'changed level-two claims')
    second = Counter(cell(record(line)) for line in raw.splitlines())
    primary = [cell(p) for p in payloads.values() if p['mode']=='claims']
    require(Counter(primary)==Counter(roots.keys()) and second.keys()<=roots.keys(),
            'published claim groups differ from full list')
    require(sum(map(len,roots.values()))==580 and sum(second.values())==716,
            'published claim inventory')
    counts = {}
    for name,p in payloads.items():
        key = cell(p)
        if p['mode']=='claims':
            counts[name] = (len(roots[key]),second[key])
        else:
            # Later copies share a cell with a primary item. Its claims
            # belong to that primary item alone.
            require((p['mode']=='overridden' and key in roots) or
                    (p['mode']=='unclaimed' and key in EXTRA and key not in roots),
                    'unexpected certificate-only group')
            counts[name] = (0,0)
    return counts


def reconcile(lines,manifest="full.jsonl"):
    wanted = {r['id']:r['payload'] for r in map(record,(HERE/manifest).read_bytes().splitlines())}
    totals = Counter()
    pilot_run = None
    if manifest=='full.jsonl':
        counts = full_claim_counts(wanted)
    if manifest=='selected.jsonl':
        roots = root_claims()
        second = {'t14-A0-L4-m0':12,'t14-A1-L6-m0':8,'t14-B0-L5-m0':14}
    for row in lines:
        require(row['id'] in wanted,'duplicate or unexpected winner')
        p = wanted.pop(row['id'])
        r = row['result']
        tag = sha256(json.dumps(p,sort_keys=True).encode()).hexdigest()
        require(r['complete'] is True and r['cloud_tag']==tag and not r['failed']
                and not r['uncovered'],'failed or mismatched winner')
        group = 'overridden' if p['mode']=='overridden' else str(p['t'])
        sizes = [size for _,_,_,entries in p['sources'] for size in entries.values()]
        require(r['files']==len(sizes) and r['bytes']==sum(sizes) and
                tuple(r['key'])==cell(p),'wrong group or file inventory')
        require((r['claims']>0)==(p['mode']=='claims'),'wrong coverage mode')
        if manifest=='full.jsonl':
            root_count,level2_count = counts[row['id']]
            # Current winners report only the sum. check_group verifies the
            # root ranges before completion. Check explicit splits if supplied.
            for field,count in (('claims',root_count+level2_count),
                                ('root_claims',root_count),('level2_claims',level2_count)):
                actual = r.get(field,count)
                require(type(actual) is int and actual==count,
                        f"wrong claim count for {row['id']}: expected {count} {field}, got {actual}")
        if manifest=='selected.jsonl':
            # check_group verifies the exact root ranges before completing.
            n = len(roots[cell(p)])
            level2 = r['claims']-n
            require(n>0 and level2==second.get(row['id'],0) and
                    r['empty_pairs']==(12 if row['id']=='t15-A0-L2-m2' else 0),
                    'wrong claim or empty-pair counts for '+row['id'])
            totals['root_claims'] += n
            totals['level2_claims'] += level2
        if manifest=='test2.jsonl':
            # The runner stores the worker as "<node>/<slot>" on the outer record.
            node,_,slot = row.get('owner','').partition('/')
            run = (row.get('list'),node)
            require(row.get('complete') is True and run[0] and node and slot and
                    (pilot_run is None or run==pilot_run),'need one completed run on one node')
            pilot_run = run
            require(r['claims']==1 and r['empty_pairs']==(12 if p['t']==15 else 0)
                    and r['checked']>0,'wrong two-item inventory')
        totals[group] += r['checked']
        for k in ('empty_pairs','claims','files','bytes'):
            totals[k] += r[k]
    require(not wanted,'missing winners')
    expected = {'14':10050791,'15':2119233,'overridden':83875,'empty_pairs':5554,
                'claims':1296,'files':11260,'bytes':11206742735}
    if manifest=='full.jsonl':
        require(dict(totals)==expected,f'totals differ {dict(totals)}')
    elif manifest=='test2.jsonl':
        require(totals['files']==40 and totals['bytes']==1531349 and totals['claims']==2
                and totals['empty_pairs']==12,
                'wrong two-item inventory')
    else:
        require(manifest=='selected.jsonl' and totals['files']==214 and
                totals['bytes']==663239121 and totals['claims']==47 and
                totals['root_claims']==13 and totals['level2_claims']==34 and
                totals['empty_pairs']==12,'wrong pilot inventory')
    return dict(totals)


if __name__=='__main__':
    with open(sys.argv[1],'rb') as f:
        print(json.dumps(reconcile(map(record,f),*sys.argv[2:]),sort_keys=True))
