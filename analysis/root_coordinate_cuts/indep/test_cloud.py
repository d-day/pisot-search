"""Local fixtures for input selection. No cloud access or grid jobs."""
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import cloud
from coverage_check import missing_pairs, root_claims
from patterns import cell


class Sources(unittest.TestCase):
    def test_watch(self):
        objects = [('one/'+s+'.jsonl',17) for s in cloud.WATCH_NAMES]
        other = ('one/root_t14_A0_L7_m0_c00_46_47.jsonl',24)
        selected = cloud.select(cloud.WATCH,True,[('first',objects+[other])])
        self.assertEqual(set(selected),cloud.WATCH_NAMES)
        with self.assertRaisesRegex(ValueError,'missing watch'):
            cloud.select(cloud.WATCH,True,[('first',objects[:-1])])

    def test_ownership(self):
        stem = 'l2_t14_A0_L4_m0_c00_19'
        name = stem+'.jsonl'
        a = [('d/'+stem+'.res.json',1)]
        b = [(name,12),('root_t14_A0_L4_m0_c01_19_20.jsonl.gz',34)]
        result = cloud.select((14,'A0',4,0),False,[('a',a),('b',b)])
        self.assertEqual(list(result.values()),[('b',b[1][0],34)])
        with self.assertRaisesRegex(ValueError,'ambiguous'):
            cloud.select((14,'A0',4,0),False,[('b',b+[(name+'.gz',7)])])

    def test_staging(self):
        key = (14,'A0',4,0)
        name = 'root_t14_A0_L4_m0_c01_19_20.jsonl'
        def fake(*args):
            self.assertEqual(args[:2],('s3','cp'))
            self.assertEqual(args[-2:],('--include','sub/'+name))
            dest = Path(args[3])/'sub'
            dest.mkdir()
            (dest/name).write_bytes(b'abc')
        with TemporaryDirectory() as tmp, patch.object(cloud,'aws',fake), \
                patch.object(cloud,'inventory',return_value=[('sub/'+name,3)]), \
                patch.dict(os.environ,PISOT_TEST_UPLOAD='s3://fixture/queue/test-runs/demo/out'):
            root = Path(tmp)
            folder = root/'t14'
            folder.mkdir()
            self.assertEqual(cloud.stage(key,False,folder,root),3)
            self.assertEqual((folder/name).read_bytes(),b'abc')
            self.assertIn(name,json.loads((root/'inputs.json').read_bytes()))

    def test_empty_only(self):
        row = cloud.empty_group(((4,'A0',2,0),{(16,(0,0)),(3,(0,0))},[(3,16)]))
        self.assertEqual(row['gaps'],[(3,(0,0))])
        with TemporaryDirectory() as tmp:
            path = Path(tmp)/'report.json'
            path.write_text(json.dumps({'per_t':{'15':{'cross_check':[]}}}))
            with self.assertRaisesRegex(ValueError,'list differs'):
                missing_pairs(path)

    def test_work_list(self):
        items = [json.loads(s) for s in Path(__file__).with_name('selected.jsonl').read_text().splitlines()]
        self.assertEqual(len({r['id'] for r in items}),8)
        keys = {cell(r['payload']) for r in items}
        self.assertEqual(len(keys),8)
        self.assertTrue(keys <= set(root_claims()))


if __name__=='__main__':
    unittest.main()
