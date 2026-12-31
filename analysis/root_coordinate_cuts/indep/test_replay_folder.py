"""replay_folder.py must fail closed. Small fixtures cut from the t=14 sample; no grid work."""
from contextlib import redirect_stdout
import gzip
from hashlib import sha256
import io
import json
from pathlib import Path
import tarfile
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import replay_folder
from run import SAMPLE

KEY = [14, 'A0', 8, 0]
CLAIM = dict(type='claim', t=14, case='A0', L=8, mask=0, range=[57, 59])
ROW = dict(t=14, case='A0', L=8, mask=0, range=[57, 59])


def certificates():
    with tarfile.open(SAMPLE) as f:
        return {n: f.extractfile(n).read() for n in
                ('root_t14_A0_L8_m0_c%s_57_59.jsonl' % c for c in ('00', '01', '10', '11'))}


class Replay(unittest.TestCase):
    certs = certificates()

    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.data, self.out = self.tmp/'data', self.tmp/'out'
        self.data.mkdir()
        for name, raw in self.certs.items():
            (self.data/name).write_bytes(raw)
        self.claims([CLAIM])
        self.table([ROW])

    def claims(self, rows, name='claims_t14.jsonl'):
        path = self.data/name
        path.parent.mkdir(exist_ok=True)
        path.write_text(''.join(json.dumps(r) + '\n' for r in rows), encoding='utf-8')

    def table(self, rows):
        (self.tmp/'table.json').write_text(json.dumps(rows), encoding='utf-8')

    def main(self, t=14):
        argv = [str(self.out), '1', '--data', str(self.data),
                '--claims-table', str(self.tmp/'table.json')]
        if t is not None:
            argv += ['--t', str(t)]
        with redirect_stdout(io.StringIO()):
            code = replay_folder.main(argv)
        return code, json.loads((self.out/'result.json').read_bytes())

    def fails(self, text, t=14):
        code, result = self.main(t)
        self.assertEqual((code, result['complete']), (3, False))
        self.assertIn(text, json.dumps([result['refused'], result['group_errors']]))
        return result

    def test_control_passes(self):
        code, result = self.main()
        self.assertEqual((code, result['complete'], result['groups'], result['claims']),
                         (0, True, 1, 1))
        self.assertEqual((result['refused'], result['unmatched_files']), ([], []))

    # 1: claims
    def test_claimless_group(self):
        (self.data/'claims_t14.jsonl').unlink()
        self.fails('claim ranges differ')

    def test_gzipped_claims(self):
        (self.data/'claims_more.jsonl.gz').write_bytes(gzip.compress(b'{}\n'))
        self.fails('claim file cannot be read')

    def test_subfolder_claims(self):
        self.claims([CLAIM], 'claims/claims_t14.jsonl')
        self.fails('claim file cannot be read')

    def test_claim_t_not_int(self):
        for value in ('14', 14.0, 15, None):
            with self.subTest(t=value):
                self.claims([CLAIM, dict(CLAIM, t=value)])
                self.fails('bad claim row')

    # 2: empty runs and the wrong --t
    def test_zero_groups(self):
        for path in self.data.iterdir():
            path.unlink()
        self.table([])
        self.assertEqual(self.fails('no groups found')['groups'], 0)

    def test_default_t_on_other_folder(self):
        (self.data/'claims_t14.jsonl').unlink()
        self.table([])
        self.fails('is not t=15', t=None)

    def test_stray_other_t_file(self):
        (self.data/'root_t15_A0_L8_m0_c00_57_59.jsonl').write_bytes(b'')
        self.fails('is not t=14')

    # 3: the table, not the claims, says what must be covered
    def test_truncated_claim(self):
        self.claims([dict(CLAIM, range=[57, 58])])
        self.fails('claim ranges differ')

    def test_group_missing_from_table(self):
        self.table([])
        self.fails('group is not in the claims table')

    def test_table_entry_without_group(self):
        self.table([ROW, dict(ROW, mask=1)])
        self.fails('claims table entry has no group')

    def test_bad_table(self):
        for rows in ([ROW, ROW], [dict(ROW, range=[59, 57])], [dict(ROW, t='14')], {'t': 14}):
            with self.subTest(rows=rows):
                self.table(rows)
                self.fails('bad claims table')

    def test_table_required(self):
        with self.assertRaises(SystemExit), patch('sys.stderr', io.StringIO()):
            replay_folder.main([str(self.out), '1', '--data', str(self.data)])

    # 4: files that would be counted twice or skipped
    def test_duplicate_stem(self):
        name, raw = next(iter(self.certs.items()))
        (self.data/(name + '.gz')).write_bytes(gzip.compress(raw))
        self.fails('both .jsonl and .jsonl.gz')

    def test_skipped_certificate(self):
        for name in ('x_t14_A0_L8_m0_c00.res.JSON', 'x_t14_A0_L8_m0_c00.JSONL',
                     'sub/x_t14_A0_L8_m0_c00.jsonl', 'sub/x_t14_A0_L8_m0_c00.res.json'):
            with self.subTest(name=name):
                path = self.data/name
                path.parent.mkdir(exist_ok=True)
                path.write_bytes(b'')
                self.fails('certificate-like file')
                path.unlink()

    def test_result_summary_is_listed_not_refused(self):
        """A top-level .res.json is the search's result summary, in every real folder (root_t15 has 402)."""
        (self.data/'x_t14_A0_L8_m0_c00.res.json').write_bytes(b'{}')
        code, result = self.main()
        self.assertEqual((code, result['unmatched_files']), (0, ['x_t14_A0_L8_m0_c00.res.json']))

    def test_result_summary_for_another_t_is_refused(self):
        (self.data/'root_t15_A0_L8_m0_c00_57_59.res.json').write_bytes(b'{}')
        self.fails('not t=14')

    def test_unmatched_reported(self):
        (self.data/'notes.txt').write_bytes(b'x')
        code, result = self.main()
        self.assertEqual((code, result['unmatched_files']), (0, ['notes.txt']))

    # 5: provenance
    def test_provenance(self):
        _, result = self.main()
        self.assertEqual(set(result['inputs']), set(self.certs) | {'claims_t14.jsonl'})
        for name, info in result['inputs'].items():
            raw = (self.data/name).read_bytes()
            self.assertEqual(info, dict(sha256=sha256(raw).hexdigest(), size=len(raw)))
        raw = (self.tmp/'table.json').read_bytes()
        self.assertEqual(result['claims_table'],
                         dict(path=str(self.tmp/'table.json'), sha256=sha256(raw).hexdigest()))
        self.assertIn('git_commit', result)
        self.assertEqual(result['arguments'], dict(
            out=str(self.out), workers=1, data=str(self.data),
            claims_table=str(self.tmp/'table.json'), t=14))

    # 6: no old result survives a crash
    def test_stale_result_removed(self):
        self.out.mkdir()
        (self.out/'result.json').write_text('{"complete": true}')
        with patch.object(replay_folder, 'scan', side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.main()
        self.assertFalse((self.out/'result.json').exists())

    # 7: errors are visible and the log is closed
    def test_exception_text(self):
        (self.data/'bad_t14_A0_L8_m0_x.jsonl').write_text(
            json.dumps(dict(CLAIM, mask=1, type='leaf')) + '\n')
        result = self.fails('ValueError: wrong cell')
        self.assertEqual(result['group_errors'][0]['key'], KEY)
        self.assertIn('wrong cell', (self.out/'progress.log').read_text(encoding='utf-8'))

    def test_log_closed_on_crash(self):
        opened, real = [], Path.open

        def spy(path, *args, **kwargs):
            f = real(path, *args, **kwargs)
            if path.name == 'progress.log':
                opened.append(f)
            return f

        with patch.object(Path, 'open', spy), \
                patch.object(replay_folder, 'save', side_effect=OSError('disk full')):
            with self.assertRaises(OSError):
                self.main()
        self.assertEqual([f.closed for f in opened], [True])


if __name__ == '__main__':
    unittest.main()
