"""Local metadata checks and a one-leaf staging rehearsal. No network."""
from collections import Counter
import csv
from hashlib import sha256
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import cloud
from corpus import EXTRA, HERE, manifest_objects, reconcile
from coverage_check import record, root_claims
from patterns import cell
from run import check_group


def items(name):
    return list(map(record,(HERE/name).read_bytes().splitlines()))


class FullComparison(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # The real claim counts and file sizes, with stand-in certificate counts.
        roots = root_claims()
        second = Counter(cell(r) for r in items('claims_l2_t14.jsonl'))
        with (HERE/'empty121.csv').open() as f:
            pairs = {(15,r['case'],int(r['L']),int(r['mask'])):int(r['pairs'])
                     for r in csv.DictReader(f)}
        cls.expected = {'14':10050791,'15':2119233,'overridden':83875,'empty_pairs':5554,
                        'claims':1296,'files':11260,'bytes':11206742735}
        cls.rows = {}
        by_group = {}
        for entry in items('full.jsonl'):
            p = entry['payload']
            key = cell(p)
            files = manifest_objects(p,cloud.SOURCES)
            count = len(roots.get(key,()))+second[key] if p['mode']=='claims' else 0
            result = dict(complete=True,key=key,claims=count,empty_pairs=pairs.get(key,0),
                          cloud_tag=sha256(json.dumps(p,sort_keys=True).encode()).hexdigest(),
                          failed=0,uncovered=0,files=len(files),bytes=sum(f[2] for f in files.values()))
            cls.rows[entry['id']] = dict(id=entry['id'],result=result)
            group = 'overridden' if p['mode']=='overridden' else str(p['t'])
            by_group.setdefault(group,[]).append(result)
        for group,results in by_group.items():
            quotient,remainder = divmod(cls.expected[group],len(results))
            for i,r in enumerate(results):
                r['checked'] = quotient+int(i<remainder)

    def test_full_summary(self):
        data = (HERE/'claims_l2_t14.jsonl').read_bytes()
        self.assertEqual(sha256(data).hexdigest(),cloud.INPUT_HASHES['claims_l2_t14.jsonl'])
        self.assertEqual(len(self.rows),421)
        self.assertEqual(reconcile(self.rows.values()),self.expected)

    def test_explicit_split(self):
        rows = json.loads(json.dumps(self.rows))
        r = rows['t14-A0-L4-m0']['result']
        r.update(root_claims=2,level2_claims=12)
        self.assertEqual(reconcile(rows.values()),self.expected)
        r.update(root_claims=3,level2_claims=11)
        with self.assertRaisesRegex(ValueError,'claim count'):
            reconcile(rows.values())

    def test_changed_level_two_source(self):
        with patch('corpus.LEVEL2_SHA256','0'*64):
            with self.assertRaisesRegex(ValueError,'changed level-two claims'):
                reconcile(self.rows.values())

    def test_moved_claim(self):
        for donor,recipient in [('t14-A0-L4-m0','t14-A1-L6-m0'),
                                ('t15-A0-L2-m0','t15-A0-L2-m1')]:
            with self.subTest(donor=donor):
                rows = json.loads(json.dumps(self.rows))
                rows[donor]['result']['claims'] -= 1
                rows[recipient]['result']['claims'] += 1
                self.assertGreater(rows[donor]['result']['claims'],0)
                with self.assertRaisesRegex(ValueError,'claim count'):
                    reconcile(rows.values())

    def test_certificate_only(self):
        self.assertTrue(EXTRA.isdisjoint(root_claims()))
        zero = {name for name,row in self.rows.items() if not row['result']['claims']}
        self.assertEqual(zero,{'t14-A0-L4-m0-overridden','t14-A1-L4-m0-overridden',
                               't15-A0-L7-m0','t15-B0-L7-m0'})
        for name in zero:
            with self.subTest(item=name):
                rows = json.loads(json.dumps(self.rows))
                rows[name]['result']['claims'] = 1
                rows['t15-B1-L5-m0']['result']['claims'] -= 1
                with self.assertRaises(ValueError):
                    reconcile([rows.pop(name),*rows.values()])


class Inventory(unittest.TestCase):
    def test_manifest(self):
        full = items('full.jsonl')
        self.assertEqual(len(full),421)
        self.assertEqual(len({r['id'] for r in full}),421)
        modes = Counter()
        keys = set()
        ordinary,overridden = set(),set()
        total = 0
        for row in full:
            p = row['payload']
            self.assertLessEqual(len(json.dumps(p).encode()),4096)
            files = manifest_objects(p,cloud.SOURCES)
            size = sum(v[2] for v in files.values())
            self.assertLessEqual(size,cloud.MAX_BYTES)
            total += size
            modes[p['mode']] += len(files)
            if p['mode']=='overridden':
                overridden.update(files)
            else:
                keys.add(cell(p))
                ordinary.update(files)
        self.assertEqual(keys,set(root_claims())|EXTRA)
        self.assertEqual(modes,{'claims':11244,'unclaimed':6,'overridden':10})
        self.assertEqual(len(ordinary),11250)
        self.assertTrue(overridden<=ordinary)
        self.assertEqual(total,11206742735)
        for row in items('selected.jsonl'):
            self.assertIn(row,full)

    def test_download(self):
        data = (HERE/'watch.jsonl').read_bytes().splitlines()[0]+b'\n'
        name = 'root_t14_A0_L7_m0_c00_46_46.jsonl'
        p = dict(t=14,case='A0',L=7,mask=0,sources=[[0,'nested/root','root',{'c00_46_46':len(data)}]])
        def fake(*args):
            self.assertTrue(args[2].endswith('/nested/root/'))
            self.assertEqual(args[-2:],('--include',name))
            (Path(args[3])/name).write_bytes(data)
        with TemporaryDirectory() as tmp, patch.object(cloud,'aws',fake), \
                patch.dict(os.environ,PISOT_TEST_UPLOAD='s3://fixture/queue/test-runs/demo/out'):
            out = Path(tmp)
            folder = out/'t14'
            folder.mkdir()
            self.assertEqual(cloud.stage(cell(p),False,folder,out,p),len(data))
            files = {name:folder/name}
            r = check_group(cell(p),files,[],out,certificates_only=True)
            self.assertEqual((r['checked'],r['failed'],r['claims']),(1,0,0))
            with self.assertRaisesRegex(ValueError,'claim ranges'):
                check_group(cell(p),files,[],out)
            other = out/'next'/'t14'
            other.mkdir(parents=True)
            p['sources'][0][-1]['c00_46_46'] += 1
            with self.assertRaisesRegex(ValueError,'size changed'):
                cloud.stage(cell(p),False,other,out,p)

    def test_certificate_only_groups(self):
        # Use the four real payloads and file names, with one small witness per
        # object. Only object sizes and the simulated storage contents change.
        roots = root_claims()
        claims = b''.join((json.dumps(dict(type='claim',t=t,case=c,L=l,mask=m,range=ab))
                           +'\n').encode() for (t,c,l,m),ranges in roots.items() if t==15
                          for ab in ranges)
        # Unrelated pairs exercise the parser's required count. Neither extra
        # group should receive a pair or a claim.
        pairs = [f'CLAIM WITHOUT CERTIFICATE FILE t=15 A0 L=2 mask=2 A_1={a} class 11:'
                 for a in range(57,57+5554)]
        report = json.dumps({'per_t':{'15':{'cross_check':pairs}}}).encode()
        pinned = {'claims_report.json':report,'claims_root_t15.jsonl':claims}
        hashes = {n:sha256(data).hexdigest() for n,data in pinned.items()}
        expected = {'t15-A0-L7-m0':4,'t15-B0-L7-m0':2,
                    't14-A0-L4-m0-overridden':1,'t14-A1-L4-m0-overridden':9}

        for row in items('full.jsonl'):
            p = row['payload']
            if p['mode']=='claims':
                continue
            later = p['mode']=='overridden'
            source = 'certsearch-fin-1' if later else 'certsearch-stage1a-1'
            files = {}
            for i,d,kind,entries in p['sources']:
                for suffix in entries:
                    cls,a,*end = suffix.split('_')
                    # All t free roots lie below 1. Their required sum
                    # 2t-A1/L exceeds t for every range in these 16 names.
                    r = dict(t=p['t'],case=p['case'],L=p['L'],mask=0,cls=list(map(int,cls[1:])),
                             gst={},cuts=['s1'],counts=[p['t'],0],wpos={},type='leaf',
                             range=[int(a),int(end[0] if end else a)],den=1,lden=1,
                             lam={},nu=[1,0],x=[])
                    if later:
                        r.update(type='leaf2',a2=[0,1])
                    name = f"{kind}_t{p['t']}_{p['case']}_L{p['L']}_m0_{suffix}.jsonl"
                    files[name] = (json.dumps(r)+'\n').encode()
                    entries[suffix] = len(files[name])

            def fake(*args,**kwargs):
                if args[:2]==('s3api','head-object'):
                    return b''
                self.assertEqual(args[:2],('s3','cp'))
                if '--recursive' in args:
                    self.assertIn('/'+source+'/',args[2])
                    self.assertEqual({args[k+1] for k,v in enumerate(args) if v=='--include'},
                                     set(files))
                    for name,data in files.items():
                        (Path(args[3])/name).write_bytes(data)
                else:
                    dest = Path(args[3])
                    if dest.name=='claims_report.txt':
                        dest.write_bytes(cloud.REPORT.read_bytes())
                    else:
                        self.assertFalse(later,'later copies must not load claims')
                        dest.write_bytes(pinned[dest.name])

            with self.subTest(item=row['id']), TemporaryDirectory() as tmp, \
                    patch.object(cloud,'aws',fake), patch.dict(cloud.INPUT_HASHES,hashes), \
                    patch.dict(os.environ,PISOT_TEST_UPLOAD='s3://fixture/queue/test-runs/demo/out'):
                out = Path(tmp)
                payload = out/'payload.json'
                payload.write_text(json.dumps(p))
                count = expected.pop(row['id'])
                for bad in (False,True):
                    if bad:
                        first = next(iter(files))
                        # Same length, but zero multipliers cannot prove a strict bound.
                        files[first] = files[first].replace(b'"nu": [1, 0]',b'"nu": [0, 0]')
                    result = cloud.run(payload,out,1)
                    self.assertEqual(result['complete'],not bad)
                    self.assertEqual((result['files'],result['checked'],result['failed']),
                                     (count,count,int(bad)))
                    self.assertEqual((result['claims'],result['empty_pairs'],result['uncovered']),
                                     (0,0,0))
        self.assertFalse(expected)

    def test_two_item_list(self):
        lines = (HERE/'selected.jsonl').read_bytes().splitlines(keepends=True)
        def size(line):
            files = manifest_objects(record(line)['payload'],cloud.SOURCES)
            return sum(v[2] for v in files.values())
        smallest = sorted(lines,key=size)[:2]
        self.assertEqual((HERE/'test2.jsonl').read_bytes(),b''.join(smallest))
        self.assertEqual([size(line) for line in smallest],[656952,874397])
        self.assertEqual([record(line)['id'] for line in smallest],
                         ['t14-B1-L4-m3','t15-A0-L2-m2'])

    def test_two_item_winners(self):
        rows = []
        for entry,n,size,pairs in zip(items('test2.jsonl'),(12,28),(656952,874397),(0,12)):
            p = entry['payload']
            tag = sha256(json.dumps(p,sort_keys=True).encode()).hexdigest()
            result = dict(complete=True,cloud_tag=tag,key=cell(p),checked=1,failed=0,uncovered=0,
                          claims=1,files=n,bytes=size,empty_pairs=pairs)
            rows.append(dict(id=entry['id'],result=result,owner='first/1',list='pilot',complete=True))
        self.assertEqual(reconcile(reversed(rows),'test2.jsonl'),
                         {'14':1,'15':1,'files':40,'bytes':1531349,'claims':2,'empty_pairs':12})
        with self.assertRaisesRegex(ValueError,'missing winners'):
            reconcile(rows[:1],'test2.jsonl')
        with self.assertRaisesRegex(ValueError,'duplicate'):
            reconcile(rows+rows,'test2.jsonl')
        with self.assertRaisesRegex(ValueError,'missing winners'):
            reconcile(rows,'selected.jsonl')
        for change in (dict(owner='second/1'),dict(list='other'),dict(complete=False)):
            with self.assertRaisesRegex(ValueError,'one completed run'):
                reconcile([rows[0],dict(rows[1],**change)],'test2.jsonl')
        rows[1]['result']['empty_pairs'] -= 1
        with self.assertRaisesRegex(ValueError,'wrong two-item inventory'):
            reconcile(rows,'test2.jsonl')

    def test_missing_winner(self):
        rows = []
        for entry in items('selected.jsonl'):
            p = entry['payload']
            files = manifest_objects(p,cloud.SOURCES)
            tag = sha256(json.dumps(p,sort_keys=True).encode()).hexdigest()
            result = dict(complete=True,cloud_tag=tag,key=cell(p),checked=1,failed=0,uncovered=0,
                          claims=[14,10,16,1,1,1,2,2][len(rows)],files=len(files),
                          bytes=sum(v[2] for v in files.values()),
                          empty_pairs=12 if entry['id']=='t15-A0-L2-m2' else 0)
            rows.append(dict(id=entry['id'],result=result))
        self.assertEqual(reconcile(rows,'selected.jsonl')['files'],214)
        counts = reconcile(rows,'selected.jsonl')
        self.assertEqual((counts['root_claims'],counts['level2_claims']),(13,34))
        # Preserve the grand totals but move one claim or the empty pairs.
        for field,i,j in [('claims',0,1),('empty_pairs',4,5)]:
            changed = json.loads(json.dumps(rows))
            changed[i]['result'][field] -= 1
            changed[j]['result'][field] += 1
            with self.assertRaisesRegex(ValueError,'wrong claim or empty-pair counts'):
                reconcile(changed,'selected.jsonl')
        with self.assertRaisesRegex(ValueError,'missing winners'):
            reconcile(rows[1:],'selected.jsonl')
        with self.assertRaisesRegex(ValueError,'duplicate'):
            reconcile(rows+rows,'selected.jsonl')
        rows[0]['result']['complete'] = False
        with self.assertRaisesRegex(ValueError,'failed'):
            reconcile(rows,'selected.jsonl')


if __name__=='__main__':
    unittest.main()
