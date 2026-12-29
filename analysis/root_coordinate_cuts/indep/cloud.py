"""Read selected source objects into temporary node storage. Only reports go to out."""
import argparse
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import time
from urllib.parse import urlsplit

from coverage_check import REPORT, Proof, missing_pairs, record, root_claims
from corpus import EXTRA, manifest_objects
from numbers_exact import require
from patterns import CLASSES, cell
from run import item, save
from witness import verify

CLAIMS = 'claims-t14-8/out/'
SOURCES = ('certsearch-stage1a-1/out/sweep/cells/', 'certsearch-fin-1/out/fin/results/',
           *(f'certsearch-stage1b-{i}/out/sweep/cells/' for i in range(1,5)))
INPUT_HASHES = {
    'claims_root_t14.jsonl': 'ea7ba3957556c77be609f94a0209c958a3cbddd9f76dc34401056a3fb600c2e6',
    'claims_l2_t14.jsonl': '3996f7f82fc8ab408461606f2b01e34ad46520414d9b18dbabf75087ee999142',
    'claims_root_t15.jsonl': 'c4680aa54624a7aca0ac53aa5024fb6977aaec7b78d18df6765a41685adb46c7',
    'claims_report.json': '16ec558b0d972a3e86f81a4c71eb58b850cd705c0a3e5fe36e5b271fcb48d335',
}
WATCH = (14,'A0',7,0)
WATCH_NAMES = {f'root_t14_A0_L7_m0_c{i}{j}_46_46' for i,j in CLASSES}
MAX_BYTES = 600*1024**2


# Only fixed diagnostic phrases may pass through. The CLI can echo a private URI,
# signed URL, account, role, file path or credential even in an ordinary error.
DIAGNOSTICS = re.compile(
    r'\b(?:An error occurred|when calling the|operation|fatal error|download failed|'
    r'HeadObject|GetObject|ListObjectsV2|AccessDenied(?:Exception)?|Forbidden|Not Found|'
    r'NoSuch(?:Key|Bucket)|InvalidAccessKeyId|InvalidToken|ExpiredToken(?:Exception)?|'
    r'SignatureDoesNotMatch|RequestTimeTooSkewed|PermanentRedirect|SlowDown|'
    r'Unable to locate credentials|Partial credentials found|Invalid credentials|'
    r'Could not connect to the endpoint URL|Failed to connect to proxy URL|'
    r'Connect timeout on endpoint URL|Read timeout on endpoint URL|SSL validation failed|'
    r'Could not resolve host|Name or service not known|Connection refused|'
    r'Permission denied|No space left on device|No such file or directory|'
    r'You must specify a region|is not authorized to perform|explicit deny|'
    r'InternalError|ServiceUnavailable|400|401|403|404|429|500|503)\b', re.I | re.ASCII)


def stderr_excerpt(data):
    text = data.decode('utf-8','replace')[:300]
    if not text.strip():
        return '[empty stderr]'
    parts = []
    offset = 0
    for match in DIAGNOSTICS.finditer(text):
        if text[offset:match.start()].strip(' \t\n\r:().,'):
            parts.append('[redacted]')
        parts.append(match.group())
        offset = match.end()
    if text[offset:].strip(' \t\n\r:().,') or not parts:
        parts.append('[redacted]')
    return ' '.join(parts)[:300]


def aws(*args,timeout=300):
    try:
        run = subprocess.run(['aws',*args],capture_output=True,timeout=timeout)
    except subprocess.TimeoutExpired:
        raise RuntimeError(f'storage read timed out ({args[1]})') from None
    except FileNotFoundError:
        raise RuntimeError('AWS CLI unavailable') from None
    if run.returncode:
        detail = stderr_excerpt(run.stderr)
        raise RuntimeError(f'storage read failed ({args[1]}, status {run.returncode}) {detail}')
    return run.stdout


def location():
    uri = urlsplit(os.environ['PISOT_TEST_UPLOAD'].rstrip('/'))
    require(uri.scheme=='s3' and uri.netloc and uri.path.endswith('/out'), 'job upload missing')
    base = uri.path.strip('/').rsplit('/',2)[0]+'/'
    require(base.endswith('test-runs/'), 'wrong job prefix')
    return uri.netloc,base


def probe():
    bucket,base = location()
    source = CLAIMS+'claims_report.txt'
    try:
        aws('s3api','head-object','--bucket',bucket,'--key',base+source,timeout=20)
    except RuntimeError as exc:
        raise RuntimeError(f'this node cannot read {source} ({exc})') from None


def fetch(path,dest):
    bucket,base = location()
    aws('s3','cp',f's3://{bucket}/{base}{path}',str(dest),'--only-show-errors')
    require(dest.is_file(),'missing input')


def inventory(source):
    bucket,base = location()
    prefix = base+source
    rows = json.loads(aws('s3api','list-objects-v2','--bucket',bucket,'--prefix',prefix,
                          '--query','Contents[].[Key,Size]','--output','json'))
    require(rows,'missing source '+source.split('/')[0])
    for name,size in rows:
        require(name.startswith(prefix),'wrong source prefix')
        yield name[len(prefix):],size


def select(key,watch,listing):
    """The earliest source owning either file owns the entire stem."""
    t,c,l,m = key
    fmt = re.compile(rf'((?:root|fb|l2)_t{t}_{c}_L{l}_m{m}_[A-Za-z0-9_-]+)'
                     r'\.(res\.json|jsonl(?:\.gz)?)')
    owners,selected = {},{}
    for src,rows in listing:
        for path,size in rows:
            name = path.split('/')[-1]
            match = fmt.fullmatch(name)
            if not match or (watch and match[1] not in WATCH_NAMES):
                continue
            require(re.fullmatch(r'[A-Za-z0-9_./-]+',path) and not path.startswith('/')
                    and '..' not in path.split('/'), 'unsafe source path')
            stem = match[1]
            if owners.setdefault(stem,src)!=src or match[2]=='res.json':
                continue
            require(stem not in selected,'ambiguous certificate name '+stem)
            selected[stem] = (src,path,size)
    if watch:
        require(set(selected)==WATCH_NAMES,'missing watch files')
    require(selected,'no certificates selected')
    return selected


def stage(key,watch,folder,out,payload=None):
    if payload and 'sources' in payload:
        selected = manifest_objects(payload,SOURCES)
    else:
        selected = select(key,watch,((src,inventory(src)) for src in SOURCES))
    total = sum(size for _,_,size in selected.values())
    save(out/'inventory.json',dict(files=len(selected),bytes=total))
    require(total<=(1024**2 if watch else MAX_BYTES),'input limit exceeded')
    grouped = defaultdict(list)
    for src,path,size in selected.values():
        grouped[src].append((path,size))
    bucket,base = location()
    manifest = {}
    for i,(src,objects) in enumerate(grouped.items()):
        scratch = folder.parent/f'objects-{i}'
        scratch.mkdir()
        if watch:
            for path,_ in objects:
                target = scratch/path
                target.parent.mkdir(parents=True,exist_ok=True)
                fetch(src+path,target)
        else:
            # Batch requests. Filters are exact relative keys, without globs.
            for offset in range(0,len(objects),400):
                flags = [v for path,_ in objects[offset:offset+400] for v in ('--include',path)]
                aws('s3','cp',f's3://{bucket}/{base}{src}',str(scratch),'--recursive',
                    '--only-show-errors','--exclude','*',*flags)
        for path,size in objects:
            p = scratch/path
            require(p.stat().st_size==size,'object size changed')
            digest = sha256()
            with p.open('rb') as f:
                for piece in iter(lambda:f.read(1024*1024),b''):
                    digest.update(piece)
            manifest[p.name] = [src.split('/')[0],size,digest.hexdigest()]
            p.replace(folder/p.name)
    save(out/'inputs.json',manifest)
    return total


def empty_group(args):
    key,pairs,ranges = args
    proof = Proof(key)
    gaps = []
    for cls in CLASSES:
        points = {a for a,k in pairs if k==cls}
        if not points:
            continue
        require(all(any(l<=a<=h for l,h in ranges) for a in points),'pair outside report')
        opened = proof.open_values(cls,None,(min(points),max(points)),empty_only=True)
        gaps.extend((a,cls) for a in sorted(points.intersection(opened)))
    return dict(key=key,pairs=len(pairs),gaps=gaps)


def empties(report,out,workers):
    pairs = missing_pairs(report)
    ranges = root_claims()
    jobs = [(k,v,ranges[k]) for k,v in sorted(pairs.items())]
    results = []
    with ProcessPoolExecutor(max_workers=min(workers,len(jobs))) as pool:
        for row in pool.map(empty_group,jobs):
            results.append(row)
            save(out/'empty-groups.json',results)
            if len(results)%10==0:
                print('empty groups checked',len(results),'of',len(jobs),flush=True)
    count = sum(r['pairs'] for r in results)
    require(count==5554,'wrong number of empty pairs')
    return dict(pairs=count,open_pairs=sum(len(r['gaps']) for r in results))


def watch_bounds(folder):
    bounds = {}
    for name in sorted(WATCH_NAMES):
        path = folder/(name+'.jsonl')
        if not path.exists():
            import gzip
            with gzip.open(str(path)+'.gz','rb') as f:
                path.write_bytes(f.read())
        leaves = [r for r in map(record,path.read_bytes().splitlines()) if r['type']=='leaf']
        require(len(leaves)==1,'expected one watch leaf per class')
        r, = leaves
        require(name.endswith('_c%d%d_46_46'%tuple(r['cls'])) and r['range']==[46,46],
                'wrong watch class or range')
        _,bound = verify(r)
        # Display only. verify() has already decided the sign exactly.
        bounds[name] = float(bound/r['lden'])
    return bounds


def run(source,out,workers):
    small = source=='small'
    payload = (dict(t=14,case='A0',L=7,mask=0,watch=True) if small
               else record(Path(source).read_bytes()))
    key = cell(payload)
    mode = payload.get('mode','claims')
    require((small or not payload.get('watch')) and (
        (mode=='claims' and key in root_claims()) or
        (mode=='unclaimed' and key in EXTRA and key not in root_claims()) or
        (mode=='overridden' and key in ((14,'A0',4,0),(14,'A1',4,0)))),
        'unexpected item')
    t = key[0]
    tag = sha256(json.dumps(payload,sort_keys=True).encode()).hexdigest()
    dest = out/'result.json'
    if os.getenv('PISOT_RESUME')=='1' and dest.exists():
        old = record(dest.read_bytes())
        if old.get('complete') and old.get('cloud_tag')==tag:
            return old
    probe()
    with tempfile.TemporaryDirectory(prefix='indep-') as tmp:
        corpus = Path(tmp)
        folder = corpus/f't{t}'
        folder.mkdir()
        result = dict(cloud_tag=tag)
        text = corpus/'claims_report.txt'
        fetch(CLAIMS+text.name,text)
        require(text.read_text(encoding='utf-8').strip()==REPORT.read_text(encoding='utf-8').strip(),
                'remote claims report differs')
        report = corpus/'claims_report.json'
        if small or t==15:
            fetch(CLAIMS+'claims_report.json',report)
            result['report_sha256'] = sha256(report.read_bytes()).hexdigest()
            require(result['report_sha256']==INPUT_HASHES[report.name],'changed pairs report')
        if small:
            result.update(empties(report,out,workers))
            save(out/'empty-summary.json',result)
        kinds = ['root','l2'] if t==14 and not small else ['root']
        for kind in kinds if mode!='overridden' else ():
            name = f'claims_{kind}_t{t}.jsonl'
            fetch(CLAIMS+'claims/'+name,folder/name)
            raw = (folder/name).read_bytes()
            require(sha256(raw).hexdigest()==INPUT_HASHES[name],'changed claims '+name)
            rows = [record(line) for line in raw.splitlines()]
            if kind=='root':
                actual = defaultdict(list)
                for r in rows:
                    require(r['type']=='claim','unexpected root claim type')
                    actual[cell(r)].append(tuple(r['range']))
                expected = {k:sorted(v) for k,v in root_claims().items() if k[0]==t}
                require({k:sorted(v) for k,v in actual.items()}==expected,'changed claim ranges')
            else:
                require(len(rows)==716 and all(r['type']=='claim2' and cell(r)[0]==14
                                              for r in rows),'level-two claim inventory')
            result[kind+'_sha256'] = sha256(raw).hexdigest()
        print('staging group',key,flush=True)
        result['bytes'] = stage(key,small,folder,out,payload)
        if small:
            result['bounds'] = watch_bounds(folder)
        result.update(item(payload,out,corpus))
        result['complete'] &= not result.get('open_pairs')
        return result


def main():
    p = argparse.ArgumentParser()
    p.add_argument('out',type=Path)
    p.add_argument('workers',type=int)
    p.add_argument('source',help='small or a work-list payload file')
    a = p.parse_args()
    a.out.mkdir(parents=True,exist_ok=True)
    started = time.monotonic()
    try:
        result = run(a.source,a.out,a.workers)
    except (ValueError,RuntimeError,OSError,KeyError,IndexError,TypeError) as exc:
        result = dict(complete=False,reason=str(exc) if isinstance(exc,RuntimeError) or
                      type(exc) is ValueError else type(exc).__name__)
    result['seconds_total'] = round(time.monotonic()-started,3)
    save(a.out/'result.json',result)
    print(json.dumps(result),flush=True)
    return 0 if result['complete'] else 4


if __name__=='__main__':
    raise SystemExit(main())
