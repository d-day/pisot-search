"""Local metadata checks and a one-leaf staging rehearsal. No network."""
from collections import Counter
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
