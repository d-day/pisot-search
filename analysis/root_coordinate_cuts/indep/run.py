"""Queue entry point. No cloud writes or network calls by the independent checker."""
import argparse
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor, as_completed
from copy import deepcopy
import gzip
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import subprocess
import tarfile
import tempfile
import time

from coverage_check import Proof, missing_pairs, record, root_claims
from numbers_exact import require
from patterns import cell
from witness import span

HERE = Path(__file__).resolve().parent
SAMPLE = HERE.parent/'certs'/'sample_t14_L8.tgz'
NAME = re.compile(r'root_t14_([AB][01])_L8_m([0-7])_c[01]{2}_\d+_\d+\.jsonl')


def save(path,data):
    temp = path.with_suffix('.part')
    temp.write_text(json.dumps(data,sort_keys=True)+'\n',encoding='utf-8')
    temp.replace(path)


def sample():
    groups,claims = defaultdict(dict),defaultdict(list)
    with tarfile.open(SAMPLE,'r:gz') as f:
        for entry in f:
            require(entry.isfile(), "unexpected archive member")
            raw = f.extractfile(entry).read()
            if entry.name=='claims_t14_L8.jsonl':
                for i,line in enumerate(raw.splitlines(),1):
                    r = record(line)
                    claims[cell(r)].append((r,f'{entry.name}:{i}'))
            else:
                m = NAME.fullmatch(entry.name)
                require(m, "unexpected sample file")
                key = (14,m[1],8,int(m[2]))
                require(entry.name not in groups[key], "duplicate sample file")
                groups[key][entry.name] = raw
    require(len(groups)==32 and groups.keys()==claims.keys()
            and sum(map(len,groups.values()))==148, "sample inventory")
    return groups,claims


def check_group(key,files,claims,out,pairs=(),expected=None,certificates_only=False):
    started = time.monotonic()
    proof = Proof(key)
    progress = out/('progress-%s-%s-%s-%s.json'%key)
    for name,raw in sorted(files.items()):
        # Sample bytes or a path to a staged, first-source-wins file.
        if isinstance(raw,bytes):
            lines = raw.splitlines()
        else:
            lines = gzip.open(raw,'rb') if name.endswith('.gz') else raw.open('rb')
        try:
            for i,line in enumerate(lines,1):
                r = record(line)
                require(r['type'] in ('split','leaf','leaf2'), "unexpected claim in data")
                proof.add(r,f'{name}:{i}')
                if i%5000==0:
                    save(progress,dict(file=name,line=i,checked=proof.checked,failed=proof.failed))
        finally:
            if not isinstance(raw,bytes):
                lines.close()
    for r,source in claims:
        require(r['type'] in ('claim','claim2'), "expected claim")
        proof.add(r,source)
    actual = sorted(ab for a,ab,_ in proof.claims if a is None)
    expected = sorted(root_claims()[key]) if expected is None else expected
    if certificates_only:
        require(not claims and not pairs and proof.checked>0, "bad certificate-only group")
    else:
        require(actual==expected and claims, "claim ranges differ from report")
    result = proof.report(pairs)
    result.update(files=len(files),seconds=round(time.monotonic()-started,3))
    return result


def edits(group):
    base = []
    for name,raw in sorted(group.items()):
        if name.endswith('_57_59.jsonl'):
            base.extend(map(record,raw.splitlines()))
    require(base[0]['cls']==[0,0] and base[0]['type']=='leaf', "mutation anchor")
    base.append(dict(type='claim',t=14,case='A0',L=8,mask=0,range=[57,59]))
    yield 'control',base
    for name in ('negative','coordinate','class','drop','positive'):
        rows = deepcopy(base)
        leaf = rows[0]
        if name=='negative':
            leaf['lam']['n'] *= -1
        if name=='positive':
            leaf['lam']['n'] *= 10000
        if name=='coordinate':
            leaf['x'][0] = leaf['x'][14]
        if name=='class':
            leaf['cls'] = [1,1]
        if name=='drop':
            rows.pop(0)
        yield name,rows


def reference(binary,path,mode):
    run = subprocess.run([str(binary),'--files',str(path)],capture_output=True,
                         text=True,timeout=90,env=dict(os.environ,CERTCHECK_MODE=mode))
    text = run.stdout+'\n'+run.stderr
    # Keep crashes or unexpected output undecided.
    rust = None
    if run.returncode==0 and 'passed' in text.lower():
        rust = True
    elif run.returncode>0 and re.search(r'\b[1-9]\d* (failed|uncovered)\b',text):
        rust = False
    return dict(reference=rust,code=run.returncode,detail=text[-1600:])


def differential(group,out):
    # The existing checker is an external black box, only for the comparison.
    results = {}
    with tempfile.TemporaryDirectory() as tmp:
        binary = Path(tmp)/'certcheck-fast'
        subprocess.run(['bash',str(HERE.parents[2]/'rust'/'build.sh'),binary.name,tmp],
                       check=True,timeout=600)
        for name,rows in edits(group):
            path = Path(tmp)/f'{name}.jsonl'
            path.write_text(''.join(json.dumps(r)+'\n' for r in rows),encoding='utf-8')
            p = Proof(cell(rows[0]))
            for i,r in enumerate(rows,1):
                p.add(r,f'{name}:{i}')
            own = p.report()
            results[name] = dict(independent=not own['errors'],errors=own['errors'],
                                 **reference(binary,path,'both'))
            save(out/'mutations.json',results)
        # Recheck the six original pilot disagreements separately in exact mode.
        from test_b0 import examples
        exact = {}
        for cls,line,r in examples():
            key = f'c{cls}-{line}'
            path = Path(tmp)/f'{key}.jsonl'
            path.write_text(json.dumps(r)+'\n',encoding='utf-8')
            p = Proof(cell(r))
            p.add(r,key)
            exact[key] = dict(independent=p.checked==1 and not p.errors,
                              **reference(binary,path,'exact'))
            save(out/'b0-exact.json',exact)
    return results,exact


def pilot(out,workers):
    groups,claims = sample()
    digest = sha256(SAMPLE.read_bytes()).hexdigest()
    done = []
    with ProcessPoolExecutor(max_workers=min(workers,32)) as pool:
        pending = {}
        for key,files in groups.items():
            path = out/('sample-%s-%s-%s-%s.json'%key)
            if os.getenv('PISOT_RESUME')=='1' and path.exists():
                last = record(path.read_bytes())
                if last['archive']==digest and last['key']==list(key):
                    done.append(last)
                    continue
            job = pool.submit(check_group,key,files,claims[key],out)
            pending[job] = path
        for job in as_completed(pending):
            r = job.result()
            r['archive'] = digest
            save(pending[job],r)
            done.append(r)
            print(len(done),r['key'],r['checked'],r['failed'],r['uncovered'],flush=True)
    counts = {k:sum(r[k] for r in done) for k in ('files','checked','failed','claims','uncovered')}
    save(out/'counts.json',counts)
    require(len(done)==32 and counts['claims']==32 and counts['checked']==10272,
            "sample counts differ")
    diffs,exact = differential(groups[14,'A0',8,0],out)
    agrees = all(d['reference']==d['independent']==(name=='control') for name,d in diffs.items())
    agrees &= len(exact)==6 and all(d['reference'] and d['independent'] for d in exact.values())
    return dict(**counts,b0_exact={n:d['reference'] for n,d in exact.items()},
                complete=agrees and not any(r['errors'] for r in done),
                mutations={n:[d['independent'],d['reference']] for n,d in diffs.items()})


def item(payload,out,corpus):
    """One pre-staged case/L/mask. Claims originate in the saved claims run."""
    key = cell(payload)
    t,c,l,m = key
    dest = out/'result.json'
    tag = sha256(json.dumps(payload,sort_keys=True).encode()).hexdigest()
    if os.getenv('PISOT_RESUME')=='1' and dest.exists():
        old = record(dest.read_bytes())
        if old.get('complete') and old.get('tag')==tag:
            return old
    folder = corpus/f't{t}'
    files = {p.name:p for p in folder.glob(f'*_t{t}_{c}_L{l}_m{m}_*')
             if p.name.endswith(('.jsonl','.jsonl.gz'))}
    claims = []
    for path in sorted(folder.glob('claims*.jsonl')):
        with path.open('rb') as f:
            for i,line in enumerate(f,1):
                r = record(line)
                if cell(r)==key:
                    claims.append((r,f'{path.name}:{i}'))
    pairs = missing_pairs(corpus/'claims_report.json')[key] if t==15 else ()
    expected = None
    if payload.get('watch'):
        require(key==(14,'A0',7,0) and any(r['type']=='claim' and span(r)[0]<=46<=span(r)[1]
                                          for r,_ in claims), "watch outside claims")
        names = {f'root_t14_A0_L7_m0_c{i}{j}_46_46.jsonl' for i in (0,1) for j in (0,1)}
        files = {n:files[n] for n in names}
        claims = [(dict(type='claim',t=t,case=c,L=l,mask=m,range=[46,46]),'watch')]
        expected = [(46,46)]
    certificates_only = payload.get('mode') in ('overridden','unclaimed')
    summary = check_group(key,files,claims,out,pairs,expected,certificates_only)
    save(out/'detail.json',summary)
    return dict(tag=tag,complete=not summary['errors'],
                **{k:v for k,v in summary.items() if k!='errors'})


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('out',type=Path)
    ap.add_argument('workers',type=int)
    ap.add_argument('--item',type=Path)
    ap.add_argument('--corpus',type=Path)
    a = ap.parse_args()
    a.out.mkdir(parents=True,exist_ok=True)
    started = time.monotonic()
    save(a.out/'started.json',dict(resume=os.getenv('PISOT_RESUME'),workers=a.workers))
    try:
        if a.item:
            require(a.corpus, "need staged corpus")
            result = item(record(a.item.read_bytes()),a.out,a.corpus)
        else:
            result = pilot(a.out,a.workers)
    except Exception as exc:
        save(a.out/'result.json',dict(complete=False,reason=str(exc)))
        raise
    result['elapsed'] = round(time.monotonic()-started,3)
    save(a.out/'result.json',result)
    print(json.dumps(result),flush=True)
    return 0 if result['complete'] else 3


if __name__=='__main__':
    raise SystemExit(main())
