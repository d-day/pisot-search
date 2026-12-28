"""Tests for rust/certsearch/claims.py, the claims step after a sweep: pull, merge, clean, inspect, collect, check, report.

No real certificate is checked here.  A stand-in certcheck-fast prints the real one's lines (src/main.rs) and decides a claim
the simple way: every A_1 of it, in every admissible class (certify2.classes and rules), must lie in the range of a leaf record
of its cell.  The fake leaves are JSON lines {"type": "leaf", "cls": [i, j], "range": [a, b], ...}.  collect.py,
collect_l2.py and clean_partial.py are the real ones.  A stand-in `aws` copies from a local folder that plays the bucket.
Two tests read the real result files of stage 1a and part 1 of stage 1b in ~/s1a_small and ~/s1b_small (result files only;
the certificates are faked); they are skipped where those folders do not exist.

    python3 -m unittest analysis.test_certsearch_claims -v
"""
import io
import json
import os
import shutil
import sys
import tempfile
import textwrap
import unittest
from contextlib import redirect_stdout
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
CS = os.path.join(REPO, 'rust', 'certsearch')
CUTS = os.path.join(REPO, 'analysis', 'root_coordinate_cuts')
sys.path.insert(0, CS)
import claims  # noqa: E402
import fin  # noqa: E402

POSIX = os.name == 'posix'
S1A = os.path.expanduser('~/s1a_small')
S1B = os.path.expanduser('~/s1b_small/1')
STAGE1B_SHARD = os.path.join(CS, 'data', 'sweep_stage1b_1.json')
KNOBS = ('STUB_CC_FAIL', 'STUB_CC_FAIL_IN', 'STUB_CC_NOSUMMARY', 'STUB_CC_DROP', 'STUB_CC_SKIPCLAIM', 'STUB_CC_LOG', 'STUB_CC_EXIT')

CERTCHECK_STUB = textwrap.dedent('''\
    #!/usr/bin/env python3
    import json, os, re, sys
    env = os.environ
    sys.path.insert(0, env['STUB_CUTS'])
    import certify2 as C
    d, nproc = sys.argv[1], sys.argv[2]
    if env.get('STUB_CC_LOG'):
        with open(env['STUB_CC_LOG'], 'a') as f:
            f.write(json.dumps(dict(dir=d, mode=env.get('CERTCHECK_MODE'), links=all(os.path.islink(os.path.join(d, n))
                    for n in os.listdir(d) if not n.startswith(('claims', 'table'))))) + '\\n')
    groups, claims, orphan = {}, {}, []
    for n in sorted(os.listdir(d)):
        if not n.endswith('.jsonl'):
            continue
        p = os.path.join(d, n)
        m = re.match(r'(?:root|fb|l2)_t(\\d+)_(A0|A1|B0|B1)_L(\\d+)_m(\\d+)_', n)
        lines = [json.loads(l) for l in open(p) if l.strip()]
        if m:
            groups.setdefault('cell %d %s %d %d' % (int(m.group(1)), m.group(2), int(m.group(3)), int(m.group(4))), []).extend(lines)
        elif n.startswith('claims'):
            for r in lines:
                claims.setdefault('cell %d %s %d %d' % (r['t'], r['case'], r['L'], r['mask']), []).append(r)
        else:
            groups['file ' + n] = lines
    orphan = [k for k in claims if k not in groups]
    names = sorted(groups)
    sys.stderr.write('CERTCHECK_GROUPS ' + json.dumps({'groups': [{'name': n, 'files': 1, 'bytes': 1, 'claims': len(claims.get(n, []))}
                                                                   for n in names], 'threads': int(nproc)}) + '\\n')
    def adm(case, mask):
        return [list(c) for c in C.classes(case, mask) if C.rules(case, mask, {}, c) is not None]
    def has(recs, cls, a1, a2=None):
        for r in recs:
            if r.get('cls') != cls or not (r['range'][0] <= a1 <= r['range'][1]):
                continue
            if r.get('type') == 'leaf' or (a2 is not None and r.get('type') == 'leaf2' and r['a2'][0] <= a2 <= r['a2'][1]):
                return True
        return False
    tot = fail = ncl = unc = 0
    table, l2table = [], []
    for i, n in enumerate(names):
        recs = groups[n]
        c = len(recs) - (1 if env.get('STUB_CC_DROP') and i == 0 else 0)
        f = 1 if (env.get('STUB_CC_FAIL') or (env.get('STUB_CC_FAIL_IN') and env['STUB_CC_FAIL_IN'] in d)) and i == 0 else 0
        if f:
            print('GROUP FAILED ' + n)
            print('FAIL x.jsonl:1: the bound is not negative')
        cl = claims.get(n, [])
        u = 0
        for r in cl:
            if r['type'] == 'claim':
                ok = all(has(recs, k, a) for a in range(r['range'][0], r['range'][1] + 1) for k in adm(r['case'], r['mask']))
                if ok:
                    table.append('  t=%d %s L=%d excluded: mask %d A1 %d..%d' % (r['t'], r['case'], r['L'], r['mask'], r['range'][0], r['range'][1]))
            else:
                ok = all(has(recs, k, r['A1'], b) for b in range(r['range'][0], r['range'][1] + 1) for k in adm(r['case'], r['mask']))
                if ok:
                    lo, hi = C.a2_range(r['t'], r['L'], r['A1'])
                    l2table.append('  t=%d %s L=%d mask=%d A1=%d: admissible A_2 %d..%d (%d values), open A_2: none' % (
                        r['t'], r['case'], r['L'], r['mask'], r['A1'], lo, hi, hi - lo + 1))
            if not ok:
                u += 1
                print('UNCOVERED claim %s' % json.dumps(r))
        nc = len(cl) - (1 if env.get('STUB_CC_SKIPCLAIM') and cl and not ncl else 0)
        sys.stderr.write('CERTCHECK_GROUP ' + json.dumps({'name': n, 'failed': bool(f or u), 'certs': c, 'certs_failed': f, 'claims': nc,
                         'claims_uncovered': u, 'claims2': 0, 'leaf_claims': 0, 'leaf_claims_uncovered': 0, 'splits': 0,
                         'bad_records': 0, 'messages': f, 'sec': 0.0, 'worst_so_far': '-1e0'}) + '\\n')
        tot += c; fail += f; ncl += nc; unc += u
    for l in sorted(table + l2table):
        print(l)
    if not env.get('STUB_CC_NOSUMMARY'):
        print('groups %d; certificates: %d checked, %d failed; root claims: %d checked, %d uncovered; leaf claims: 0 checked, '
              '0 uncovered' % (len(names), tot, fail, ncl, unc))
    print('of the root claims, level-2 claims: 0 checked, 0 uncovered; split records: 0; unusable records: 0; '
          'patterns visited by the claims: 0')
    sys.stderr.write('fast path: %d accepted, 0 left to the exact function; disagreements (CERTCHECK_MODE=both): 0; '
                     'largest fast-exact gap (scaled by lden): 0e0\\n' % tot)
    if orphan:
        print('CLAIMS WITHOUT CERTIFICATE FILES: %s' % orphan[:5])
    bad = fail or unc or orphan
    print('RESULT: ' + ('FAILED' if bad else 'all certificates passed, all claims covered'))
    sys.exit(int(env.get('STUB_CC_EXIT') or (1 if bad else 0)))
    ''')

# `aws s3 ls --recursive --summarize URI`, `aws s3 sync URI DEST [--exclude/--include ...]`, `aws s3 cp URI DEST`, with
# s3://bucket/ mapped to STUB_BUCKET (a local folder).  Filters are ignored: everything under URI is copied.
AWS_STUB = textwrap.dedent('''\
    #!/usr/bin/env python3
    import os, shutil, sys
    root = os.environ['STUB_BUCKET']
    def local(uri):
        assert uri.startswith('s3://bucket/'), uri
        return os.path.join(root, uri[len('s3://bucket/'):])
    a = sys.argv[1:]
    with open(os.path.join(root, '..', 'aws.log'), 'a') as f:
        f.write(' '.join(a) + '\\n')
    if a[:2] == ['s3', 'ls']:
        src = local(a[-1].rstrip('/'))
        if not os.path.isdir(src):
            sys.exit(1)
        files = [os.path.join(r, n) for r, _d, fs in os.walk(src) for n in fs]
        print('Total Objects: %d' % len(files))
        print('   Total Size: %d' % sum(os.path.getsize(p) for p in files))
    elif a[:2] == ['s3', 'sync']:
        src, dst = local(a[2]), a[3]
        if not os.path.isdir(src):
            sys.exit(1)
        for r, _d, fs in os.walk(src):
            for n in fs:
                q = os.path.join(dst, os.path.relpath(os.path.join(r, n), src))
                os.makedirs(os.path.dirname(q), exist_ok=True)
                shutil.copyfile(os.path.join(r, n), q)
    elif a[:2] == ['s3', 'cp']:
        src = local(a[2])
        if not os.path.exists(src):
            print('An error occurred (404) when calling the HeadObject operation: Not Found', file=sys.stderr)
            sys.exit(1)
        shutil.copyfile(src, a[3])
    else:
        sys.exit(2)
    ''')


def put(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w') as f:
        f.write(data if isinstance(data, str) else json.dumps(data))


def get(path):
    with open(path) as f:
        return json.load(f)


def leaf(t, case, L, mask, cls, lo, hi):
    return json.dumps(dict(type='leaf', t=t, case=case, L=L, mask=mask, cls=list(cls), range=[lo, hi])) + '\n'


def root_job(folder, t, case, L, mask, cls, lo, hi, excluded, leaves=None, err=None, lines=None, cut=False):
    """A result file of the root driver and its certificate file: one fake leaf per excluded A_1 unless `lines` is given."""
    name = 'root_t%d_%s_L%d_m%d_c%d%d_%d_%d' % (t, case, L, mask, cls[0], cls[1], lo, hi)
    text = ''.join(leaf(t, case, L, mask, cls, a, a) for a in excluded) if lines is None else lines
    if cut:
        text = text.rstrip('\n')
    if text or excluded:
        put(os.path.join(folder, name + '.jsonl'), text)
    n = len([l for l in text.splitlines() if l.strip()]) if leaves is None else leaves
    put(os.path.join(folder, name + '.res.json'), dict(
        case=case, L=L, mask=mask, cls=list(cls), lo=lo, hi=hi, groups=['c5', 'c7'], excluded=list(excluded),
        survivors={str(a): {'status': 'feasible'} for a in range(lo, hi + 1) if a not in excluded}, err=err, leaves=n, solves=n,
        sec=0.1, file=name + '.jsonl'))
    return name


def run_main(*argv):
    buf = io.StringIO()
    with redirect_stdout(buf):
        rc = claims.main(list(argv))
    return rc, buf.getvalue()


T, CASE, L, MASK = 15, 'A0', 2, 0
A1S = [9, 10, 11, 12]


@unittest.skipUnless(POSIX, 'the stand-in binaries are scripts')
class Fixture(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        d = self.tmp.name
        self.out = os.path.join(d, 'run', 'out')
        self.data = os.path.join(d, 'run', 'claims_data')
        self.cc = os.path.join(d, 'bin', 'certcheck-fast')
        put(self.cc, CERTCHECK_STUB)
        os.chmod(self.cc, 0o755)
        env = {k: v for k, v in os.environ.items() if k not in KNOBS and k != 'PISOT_TEST_UPLOAD'}
        env['STUB_CUTS'] = CUTS
        env['STUB_CC_LOG'] = os.path.join(d, 'cc.log')
        p = mock.patch.dict(os.environ, env, clear=True)
        p.start()
        self.addCleanup(p.stop)
        self.classes = claims.admissible(CASE, MASK)

    def source(self, name='src1', cells=None, shard=True):
        """A sweep's output: <name>/sweep/cells/<cell>/root/ and <name>/sweep/shard.json."""
        top = os.path.join(self.tmp.name, name)
        folder = os.path.join(top, 'sweep', 'cells', '001-t15-A0-L2-root-m0', 'root')
        for c in (self.classes if cells is None else cells):
            root_job(folder, T, CASE, L, MASK, c, A1S[0], A1S[-1], A1S)
        if shard:
            put(os.path.join(os.path.dirname(folder), 'cell.json'), dict(cell=os.path.basename(os.path.dirname(folder)), undecided=[], crashed=[]))     # the sweep writes it when a cell is done
            put(os.path.join(top, 'sweep', 'shard.json'), dict(v=1, cells=[dict(t=T, case=CASE, L=L, level='root', mask=MASK,
                                                                               A1=A1S, sets=['c5,c7'])]))
        return top, folder

    def go(self, *more, sources=None):
        args = [self.out, '--t', str(T), '--data', self.data, '--check', self.cc, '--workers', '2']
        for s in sources or [self.source()[0]]:
            args += ['--source', s]
        return run_main(*(args + list(more)))


class EndToEnd(Fixture):
    def test_every_claim_covered_passes(self):
        rc, text = self.go()
        self.assertEqual(rc, 0, text)
        rep = get(os.path.join(self.out, 'claims_report.json'))
        self.assertEqual(rep['verdict'], 'PASSED')
        self.assertEqual(rep['claims_written'], 1)
        self.assertEqual(rep['totals'], dict(certificates=4 * len(self.classes), failed=0, claims=1, uncovered=0))
        self.assertEqual(rep['check']['15']['accepted_root'], {'15 A0 L=2 mask=0': [[9, 12]]})
        self.assertIn('CLAIMS PASSED: claims built from %d result files: 1; 1 claims checked, 0 uncovered' % len(self.classes), text)
        self.assertNotIn('closed', text.split('CLAIMS PASSED')[1].split('not that any window is closed')[0])
        self.assertEqual(claims.read_claims(os.path.join(self.out, 'claims', 'claims_root_t15.jsonl')),
                         [dict(type='claim', t=15, case='A0', L=2, mask=0, range=[9, 12])])
        for k in ('certify2_sha256', 'collect_sha256', 'collect_l2_sha256', 'clean_partial_sha256', 'claims_sha256', 'windows_sha256'):
            self.assertRegex(rep['pins'][k], r'^[0-9a-f]{64}$', k)
        self.assertEqual(rep['pins']['check_binary']['sha256'], fin.sha256(self.cc))
        # the checker saw links, never copies, in mode both
        with open(os.environ['STUB_CC_LOG']) as f:
            log = [json.loads(l) for l in f]
        self.assertEqual([(x['mode'], x['links']) for x in log], [('both', True)])
        self.assertTrue(os.path.exists(os.path.join(self.out, 'claims_report.txt')))

    def test_data_folder_inside_out_is_refused(self):
        args = [self.out, '--t', '15', '--data', os.path.join(self.out, 'd'), '--check', self.cc, '--source', self.source()[0]]
        rc, text = run_main(*args)
        self.assertEqual(rc, 3)
        self.assertIn('inside OUT', text)

    def test_a_claim_the_certificates_do_not_cover_fails(self):
        top, folder = self.source()
        c = self.classes[0]
        # the result file says 9..12 are excluded and that it wrote 4 certificates; the certificate file covers only 9..11
        root_job(folder, T, CASE, L, MASK, c, 9, 12, A1S, lines=''.join(leaf(T, CASE, L, MASK, c, a, a) for a in (9, 10, 11, 11)))
        rc, text = self.go(sources=[top])
        self.assertEqual(rc, 3, text)
        self.assertIn('claims uncovered: 1 root', text)
        self.assertIn('CLAIMS FAILED', text)

    def test_a_failed_certificate_fails(self):
        os.environ['STUB_CC_FAIL'] = '1'
        rc, text = self.go()
        self.assertEqual(rc, 3, text)
        self.assertIn('1 certificates failed', text)

    def test_a_missing_summary_line_fails(self):
        os.environ['STUB_CC_NOSUMMARY'] = '1'
        rc, text = self.go()
        self.assertEqual(rc, 3, text)
        self.assertIn('0 summary lines', text)

    def test_fewer_claims_checked_than_written_fails(self):
        os.environ['STUB_CC_SKIPCLAIM'] = '1'
        rc, text = self.go()
        self.assertEqual(rc, 3, text)
        self.assertIn('0 claims checked, 1 written', text)

    def test_fewer_certificates_than_the_result_files_imply_fails(self):
        os.environ['STUB_CC_DROP'] = '1'
        rc, text = self.go()
        self.assertEqual(rc, 3, text)
        self.assertIn('but the result files imply at least', text)
        self.assertIn('certcheck counted %d certificates, the files hold %d certificate lines' % (4 * len(self.classes) - 1, 4 * len(self.classes)), text)

    def test_a_checker_with_another_sha256_is_refused(self):
        rc, text = self.go('--check-sha256', '0' * 64)
        self.assertEqual(rc, 3, text)
        self.assertIn('not the --check-sha256', text)
        self.assertFalse(os.path.exists(os.environ['STUB_CC_LOG']))

    def test_a_checker_replaced_after_the_pin_is_not_run(self):
        top, _ = self.source()
        d = os.path.join(self.tmp.name, 'flat')
        flats, _ = claims.merge([('a', top)], d, [T])
        put(os.path.join(flats[T], 'claims_root_t15.jsonl'), json.dumps(dict(type='claim', t=15, case='A0', L=2, mask=0, range=[9, 12])) + '\n')
        pin = claims.pin_check(self.cc)
        with open(self.cc, 'a') as f:
            f.write('# rebuilt\n')
        _facts, problems, _r, _l2 = claims.check_rust(flats[T], self.cc, pin, 1)
        self.assertEqual(len(problems), 1)
        self.assertIn('was replaced since this run pinned it', problems[0])
        self.assertFalse(os.path.exists(os.environ['STUB_CC_LOG']))

    def test_a_result_file_with_an_error_fails(self):
        top, folder = self.source()
        root_job(folder, T, CASE, L, MASK, self.classes[0], 9, 12, [9, 10], err='RuntimeError()')
        rc, text = self.go(sources=[top])
        self.assertEqual(rc, 3, text)
        self.assertIn('record an error (err)', text)
        self.assertFalse(os.path.exists(os.environ['STUB_CC_LOG']))

    def test_a_result_without_its_certificate_file_fails(self):
        top, folder = self.source()
        name = 'root_t15_A0_L2_m0_c%d%d_9_12' % self.classes[0]
        os.remove(os.path.join(folder, name + '.jsonl'))
        rc, text = self.go(sources=[top])
        self.assertEqual(rc, 3, text)
        # the per-file count of the source (inventory) stops it now, before the merge
        self.assertIn('says 4 leaves, but it has no certificate file', text)
        self.assertNotIn('CLAIMS step merge', text)
        # inspect still refuses such a folder on its own (a flat folder that did not come through the inventory)
        flats, _ = claims.merge([('a', top)], os.path.join(self.tmp.name, 'flat'), [T])
        problems, _inc, _notes, _extra = claims.inspect(flats[T], claims.load_results(flats[T]), {}, T)
        self.assertTrue([p for p in problems if 'their certificate file is missing' in p], problems)

    def test_a_mask_not_finished_is_incomplete(self):
        top, _ = self.source(cells=self.classes[1:])
        rc, text = self.go(sources=[top])
        self.assertEqual(rc, 4, text)
        self.assertIn('NOT FINISHED t=15 A0 L=2 mask=0: no root result for class(es) %d%d at A_1 9..12' % self.classes[0], text)
        rep = get(os.path.join(self.out, 'claims_report.json'))
        self.assertEqual(rep['verdict'], 'INCOMPLETE')
        self.assertEqual(rep['claims_written'], 0)
        self.assertFalse(os.path.exists(os.environ['STUB_CC_LOG']), 'no claim, so nothing to check')

    def test_a_cut_off_certificate_file_without_result_fails_the_source(self):
        """Was: left out with a note and PASSED.  The sweep's check now refuses a certificate file without a result file, and
        the claims step is at least as strict: the source fails its per-file count.  clean_partial.py still removes such a
        link from a flat folder (and never the source file)."""
        top, folder = self.source()
        put(os.path.join(folder, 'root_t15_A0_L2_m0_c00_13_13.jsonl'), '{"type": "leaf", "cut')
        rc, text = self.go(sources=[top])
        self.assertEqual(rc, 3, text)
        self.assertIn('root_t15_A0_L2_m0_c00_13_13.jsonl: a certificate file with no result file', text)
        self.assertTrue(os.path.exists(os.path.join(folder, 'root_t15_A0_L2_m0_c00_13_13.jsonl')), 'the source is never changed')
        flats, _ = claims.merge([('a', top)], os.path.join(self.tmp.name, 'flat'), [T])
        self.assertEqual(claims.clean(flats[T]), ['root_t15_A0_L2_m0_c00_13_13.jsonl'])
        self.assertTrue(os.path.exists(os.path.join(folder, 'root_t15_A0_L2_m0_c00_13_13.jsonl')), 'the source is never changed')

    def test_a_short_root_file_hidden_by_an_extra_fb_file_fails(self):
        """A root file with one certificate fewer than its leaves, and a retry that did not win but has a certificate file
        with that one line: the group still holds as many lines as certcheck counts, and the claim is covered, so only the
        per-file count of the source can see it."""
        top, folder = self.source()
        c = self.classes[0]
        name = root_job(folder, T, CASE, L, MASK, c, 9, 12, A1S, leaves=4, lines=''.join(leaf(T, CASE, L, MASK, c, a, a) for a in (9, 10, 11)))
        fb = 'fb_t15_A0_L2_m0_c%d%d_12_w' % c
        put(os.path.join(folder, fb + '.res.json'), dict(case=CASE, L=L, mask=MASK, cls=list(c), A1=12, won=None, log=[], sec=0.1))
        put(os.path.join(folder, fb + '.jsonl'), leaf(T, CASE, L, MASK, c, 12, 12))
        rc, text = self.go(sources=[top])
        self.assertEqual(rc, 3, text)
        self.assertIn('%s.res.json says 4 leaves, but its certificate file %s.jsonl holds 3 certificate lines' % (name, name), text)
        self.assertIn('%s.res.json did not win, but has the certificate file %s.jsonl' % (fb, fb), text)
        self.assertFalse(os.path.exists(os.environ['STUB_CC_LOG']), 'nothing is checked')

    def test_a_source_without_any_result_file_fails(self):
        a, _ = self.source('a')
        empty = os.path.join(self.tmp.name, 'empty', 'sweep', 'cells')
        os.makedirs(empty)
        rc, text = self.go(sources=[a, os.path.dirname(os.path.dirname(empty))])
        self.assertEqual(rc, 3, text)
        self.assertIn('no result or certificate file at all', text)

    def test_a_folder_with_no_certificate_file_fails(self):
        """Every result file promises certificates and the folder has no certificate file at all."""
        top, folder = self.source()
        for n in os.listdir(folder):
            if n.endswith('.jsonl'):
                os.remove(os.path.join(folder, n))
        rc, text = self.go(sources=[top])
        self.assertEqual(rc, 3, text)
        self.assertIn('%d problems in the per-file count of the sources (sweep.certificate_inventory)' % len(self.classes), text)
        for c in self.classes:
            self.assertIn('root_t15_A0_L2_m0_c%d%d_9_12.res.json says 4 leaves, but it has no certificate file' % c, text)
        self.assertNotIn('CLAIMS step merge', text)
        self.assertFalse(os.path.exists(os.path.join(self.data, 'flat')))

    def test_a_certificate_file_cut_in_the_middle_of_a_line_fails(self):
        top, folder = self.source()
        root_job(folder, T, CASE, L, MASK, self.classes[0], 9, 12, A1S, cut=True)
        rc, text = self.go(sources=[top])
        self.assertEqual(rc, 3, text)
        self.assertIn('end in the middle of a line', text)


class Merge(Fixture):
    def test_two_files_of_one_name_with_different_content_stop_the_run(self):
        a, _ = self.source('a')
        b, fb = self.source('b')
        name = 'root_t15_A0_L2_m0_c%d%d_9_12.res.json' % self.classes[0]
        r = get(os.path.join(fb, name))
        r['sec'] = 9.9
        put(os.path.join(fb, name), r)
        rc, text = self.go(sources=[a, b])
        self.assertEqual(rc, 3, text)
        self.assertIn('two different files named %s' % name, text)
        self.assertFalse(os.path.exists(os.environ['STUB_CC_LOG']))

    def changed_second_source(self):
        a, _ = self.source('a')
        b, fb = self.source('b')
        name = 'root_t15_A0_L2_m0_c%d%d_9_12.res.json' % self.classes[0]
        r = get(os.path.join(fb, name))
        r['sec'] = 9.9
        put(os.path.join(fb, name), r)
        return a, b, name

    def linked_from(self, name):
        return os.path.realpath(os.path.join(self.data, 'flat', 't%d' % T, name))

    def test_first_wins_uses_the_first_sources_copy_and_says_so(self):
        a, b, name = self.changed_second_source()
        rc, text = self.go('--first-wins', sources=[a, b])
        self.assertEqual(rc, 0, text)
        self.assertTrue(self.linked_from(name).startswith(os.path.realpath(a)), self.linked_from(name))
        rep = get(os.path.join(self.out, 'claims_report.json'))
        self.assertEqual([o['file'] for o in rep['merge']['overridden']], [name])
        self.assertNotEqual(rep['merge']['overridden'][0]['kept'], rep['merge']['overridden'][0]['left_out'])
        self.assertEqual(rep['merge']['files'], 2 * len(self.classes))
        self.assertIn('NOTE: FIRST SOURCE WINS: 1 files of a later source were left out', text)
        self.assertIn('merge.overridden', text)
        self.assertIn(name, text)

    def test_first_wins_follows_the_order_of_the_sources(self):
        a, b, name = self.changed_second_source()
        rc, text = self.go('--first-wins', sources=[b, a])
        self.assertEqual(rc, 0, text)
        self.assertTrue(self.linked_from(name).startswith(os.path.realpath(b)), self.linked_from(name))

    def test_without_first_wins_the_conflict_still_stops_the_run(self):
        a, b, name = self.changed_second_source()
        rc, text = self.go(sources=[a, b])
        self.assertEqual(rc, 3, text)
        self.assertIn('two different files named %s' % name, text)

    def test_first_wins_with_nothing_in_conflict_says_nothing(self):
        a, _ = self.source('a')
        b, _ = self.source('b')
        rc, text = self.go('--first-wins', sources=[a, b])
        self.assertEqual(rc, 0, text)
        self.assertEqual(get(os.path.join(self.out, 'claims_report.json'))['merge']['overridden'], [])
        self.assertNotIn('FIRST SOURCE WINS', text)

    def test_first_wins_leaves_out_the_whole_stem_of_a_later_source(self):
        """A result file of the first source is never paired with the certificate file of the other run."""
        a = os.path.join(self.tmp.name, 'ma')
        b = os.path.join(self.tmp.name, 'mb')
        stem = 'root_t15_A0_L2_m0_c00_9_12'
        put(os.path.join(a, stem + '.res.json'), dict(n=1))
        put(os.path.join(b, stem + '.res.json'), dict(n=2))
        put(os.path.join(b, stem + '.jsonl'), '{"x": 1}\n')
        put(os.path.join(b, 'root_t15_A0_L2_m0_c01_9_12.res.json'), dict(n=3))
        flats, stats = claims.merge([('a', a), ('b', b)], os.path.join(self.tmp.name, 'flat'), [T], first_wins=True)
        self.assertEqual(sorted(os.listdir(flats[T])), [stem + '.res.json', 'root_t15_A0_L2_m0_c01_9_12.res.json'])
        self.assertEqual(sorted(o['file'] for o in stats['overridden']), [stem + '.jsonl', stem + '.res.json'])
        self.assertTrue(all(o['kept'] == 'a' and o['left_out'] == 'b' for o in stats['overridden']))
        self.assertEqual(json.load(open(os.path.join(flats[T], stem + '.res.json'))), dict(n=1))

    def test_first_wins_a_gz_certificate_file_of_the_first_source_owns_the_stem(self):
        a = os.path.join(self.tmp.name, 'ga')
        b = os.path.join(self.tmp.name, 'gb')
        stem = 'root_t15_A0_L2_m0_c00_9_12'
        put(os.path.join(a, stem + '.res.json'), dict(n=1))
        put(os.path.join(a, stem + '.jsonl.gz'), 'gz-a')
        put(os.path.join(b, stem + '.res.json'), dict(n=1))
        put(os.path.join(b, stem + '.jsonl'), '{"x": 1}\n')
        flats, stats = claims.merge([('a', a), ('b', b)], os.path.join(self.tmp.name, 'flat'), [T], first_wins=True)
        self.assertEqual(sorted(os.listdir(flats[T])), [stem + '.jsonl.gz', stem + '.res.json'])
        self.assertEqual([o['file'] for o in stats['overridden']], [stem + '.jsonl'])

    def test_first_wins_files_of_other_names_of_a_later_source_are_still_merged(self):
        """Ownership is per name, not per cell: a retry file only a later source holds is taken (and the clash is only listed for the root file)."""
        a = os.path.join(self.tmp.name, 'ra')
        b = os.path.join(self.tmp.name, 'rb')
        root = 'root_t15_A0_L2_m0_c00_9_12.res.json'
        fb = 'fb_t15_A0_L2_m0_c00_10_w.res.json'
        put(os.path.join(a, root), dict(n=1))
        put(os.path.join(b, root), dict(n=2))
        put(os.path.join(b, fb), dict(n=3))
        flats, stats = claims.merge([('a', a), ('b', b)], os.path.join(self.tmp.name, 'flat'), [T], first_wins=True)
        self.assertEqual(sorted(os.listdir(flats[T])), sorted([root, fb]))
        self.assertEqual([o['file'] for o in stats['overridden']], [root])
        self.assertEqual(json.load(open(os.path.join(flats[T], root))), dict(n=1))

    def test_the_same_file_in_two_sources_is_taken_once(self):
        a, _ = self.source('a')
        b, _ = self.source('b')
        rc, text = self.go(sources=[a, b])
        self.assertEqual(rc, 0, text)
        rep = get(os.path.join(self.out, 'claims_report.json'))
        self.assertEqual(rep['merge']['duplicates'], 2 * len(self.classes))       # a result and a certificate file per class
        self.assertEqual(rep['merge']['files'], 2 * len(self.classes))

    def test_a_result_file_outside_cells_of_a_sweep_source_is_refused(self):
        """The merge takes every result file under the source's folder, but the per-file count looks at cells/ only:
        a file outside it would be merged without being counted."""
        top, _ = self.source()
        stray = 'root_t15_A0_L2_m0_c00_99_99.res.json'
        put(os.path.join(top, 'extra', stray), dict(t=T, case=CASE, L=L, mask=MASK, cls=list(self.classes[0]), A1=99, err=None))
        rc, text = self.go(sources=[top])
        self.assertEqual(rc, 3, text)
        self.assertIn('lie outside', text)
        self.assertIn(stray, text)
        self.assertFalse(os.path.exists(os.environ['STUB_CC_LOG']))

    def test_a_certificate_file_outside_cells_is_refused_too(self):
        top, _ = self.source()
        put(os.path.join(top, 'sweep', 'extra', 'root_t15_A0_L2_m0_c00_99_99.jsonl'), '{"x": 1}\n')
        rc, text = self.go(sources=[top])
        self.assertEqual(rc, 3, text)
        self.assertIn('lie outside', text)

    def test_files_in_cells_and_other_files_beside_it_still_pass(self):
        top, _ = self.source()
        put(os.path.join(top, 'sweep', 'notes.txt'), 'x')
        rc, text = self.go(sources=[top])
        self.assertEqual(rc, 0, text)

    def test_a_later_level2_set_is_refused(self):
        top, _ = self.source()
        put(os.path.join(top, 'sweep', 'cells', '002-x', 'l2_set2', 'l2_t15_A0_L2_m0_c00_9.res.json'), {})
        with self.assertRaises(claims.ClaimsError) as ex:
            claims.merge([('a', top)], os.path.join(self.tmp.name, 'flat'), [T])
        self.assertIn('later polynomial set', str(ex.exception))

    def test_claims_and_other_files_of_a_source_are_not_taken(self):
        top, folder = self.source()
        put(os.path.join(folder, 'claims_t15.jsonl'), json.dumps(dict(type='claim', t=15, case='A0', L=2, mask=0, range=[1, 99])) + '\n')
        put(os.path.join(folder, 'table_t15.json'), {})
        flats, stats = claims.merge([('a', top)], os.path.join(self.tmp.name, 'flat'), [T])
        self.assertEqual(sorted(os.listdir(flats[T])), sorted(n for n in os.listdir(folder) if n.startswith('root_')))
        self.assertEqual(stats['skipped'], 4)          # claims_t15, table_t15, the sweep's shard.json and the cell's cell.json


class S3Sources(Fixture):
    def setUp(self):
        super().setUp()
        self.bucket = os.path.join(self.tmp.name, 'bucket')
        self.aws = os.path.join(self.tmp.name, 'bin', 'aws')
        put(self.aws, AWS_STUB)
        os.chmod(self.aws, 0o755)
        os.environ['STUB_BUCKET'] = self.bucket
        top, _ = self.source('src1')
        shutil.copytree(top, os.path.join(self.bucket, 'queue', 'test-runs', 'stage-1', 'out'))
        os.environ['PISOT_TEST_UPLOAD'] = 's3://bucket/queue/test-runs/claims-1/out'

    def test_a_job_source_is_fetched_from_s3_into_the_data_folder(self):
        rc, text = run_main(self.out, '--t', '15', '--data', self.data, '--check', self.cc, '--aws', self.aws, '--source', 'stage-1')
        self.assertEqual(rc, 0, text)
        self.assertTrue(os.path.isdir(os.path.join(self.data, 'src', 'stage-1', 'sweep', 'cells', '001-t15-A0-L2-root-m0', 'root')))
        with open(os.path.join(self.tmp.name, 'aws.log')) as f:
            log = f.read()
        self.assertIn('--include */cell.json', log)          # the cell markers come with the files (the stand-in ignores filters)
        self.assertIn('s3 sync s3://bucket/queue/test-runs/stage-1/out/sweep/cells', log)
        self.assertIn('s3 cp s3://bucket/queue/test-runs/stage-1/out/sweep/shard.json', log)
        # nothing of the certificates in OUT, whose files go back to S3
        self.assertFalse([f for r, _d, fs in os.walk(self.out) for f in fs if f.endswith('.jsonl') and not f.startswith('claims')])

    def aws_calls(self):
        with open(os.path.join(self.tmp.name, 'aws.log')) as f:
            return f.read().splitlines()

    def test_the_disk_is_checked_for_all_sources_before_any_is_copied(self):
        shutil.copytree(os.path.join(self.bucket, 'queue', 'test-runs', 'stage-1'), os.path.join(self.bucket, 'queue', 'test-runs', 'stage-2'))
        with mock.patch.object(claims, 'free_bytes', lambda p: 1):
            rc, text = run_main(self.out, '--t', '15', '--data', self.data, '--check', self.cc, '--aws', self.aws,
                                '--source', 'stage-1', '--source', 'stage-2')
        self.assertEqual(rc, 3, text)
        self.assertIn('not enough disk for the 2 S3 sources together', text)
        self.assertIn('nothing was copied', text)
        self.assertIn('--disk-gb', text)
        calls = self.aws_calls()
        self.assertEqual([c.split()[1] for c in calls], ['ls', 'ls'])           # both sources listed, nothing synced or fetched
        self.assertFalse(os.path.exists(os.path.join(self.data, 'src', 'stage-1')))

    def test_each_source_is_listed_once_and_the_preflight_line_says_the_totals(self):
        rc, text = run_main(self.out, '--t', '15', '--data', self.data, '--check', self.cc, '--aws', self.aws, '--source', 'stage-1')
        self.assertEqual(rc, 0, text)
        self.assertRegex(text, r'CLAIMS preflight: 1 S3 sources hold [0-9.]+ GB; [0-9.]+ GB needed with a 20% margin; [0-9.]+ GB free')
        self.assertEqual(len([c for c in self.aws_calls() if c.startswith('s3 ls')]), 1)

    def test_an_earlier_copy_that_is_replaced_does_not_count_against_the_disk(self):
        rc, text = run_main(self.out, '--t', '15', '--data', self.data, '--check', self.cc, '--aws', self.aws, '--source', 'stage-1')
        self.assertEqual(rc, 0, text)
        have = claims.folder_bytes(os.path.join(self.data, 'src', 'stage-1'))
        self.assertGreater(have, 0)
        tight = lambda p: int(0.3 * have)               # less than the copy needs by itself, but the old copy is freed first
        with mock.patch.object(claims, 'free_bytes', tight):
            rc, text = run_main(self.out + '2', '--t', '15', '--data', self.data, '--check', self.cc, '--aws', self.aws, '--source', 'stage-1')
        self.assertEqual(rc, 0, text)
        with mock.patch.object(claims, 'free_bytes', lambda p: 0):
            rc, text = run_main(self.out + '3', '--t', '15', '--data', self.data, '--check', self.cc, '--aws', self.aws, '--source', 'stage-1')
        self.assertEqual(rc, 3, text)                    # without enough room even with the old copy freed

    def test_a_job_that_is_not_in_s3_fails(self):
        rc, text = run_main(self.out, '--t', '15', '--data', self.data, '--check', self.cc, '--aws', self.aws, '--source', 'stage-9')
        self.assertEqual(rc, 3, text)
        self.assertIn('cannot list', text)

    def test_no_bucket_known_fails(self):
        os.environ.pop('PISOT_TEST_UPLOAD')
        rc, text = run_main(self.out, '--t', '15', '--data', self.data, '--check', self.cc, '--aws', self.aws, '--source', 'stage-1')
        self.assertEqual(rc, 3, text)
        self.assertIn('cannot tell where the sources are', text)

    def test_source_names(self):
        self.assertEqual(claims.parse_source('certsearch-stage1b-1')['sub'], 'sweep/cells')
        self.assertEqual(claims.parse_source('certsearch-fin-1:fin/results')['sub'], 'fin/results')
        for bad in ('a b', 'x:../y', '-x', 'x:a;b'):
            with self.assertRaises(claims.ClaimsError):
                claims.parse_source(bad)


class PythonEngine(Fixture):
    def test_the_python_engine_needs_a_subset(self):
        with self.assertRaises(SystemExit):
            run_main(self.out, '--t', '15', '--source', self.source()[0], '--engine', 'python')

    def test_a_subset_check_is_incomplete_never_passed(self):
        sha = fin.sha256(os.path.join(CUTS, 'certify2.py'))
        text = ('checker: certify2.py sha256 %s\ngroups 1; certificates: 8 checked, 0 failed; root claims: 1 checked, 0 uncovered; '
                'leaf claims: 0 checked, 0 uncovered\n  t=15 A0 L=2 excluded: mask 0 A1 9..12\nRESULT: all certificates passed, all claims covered\n' % sha)
        real = fin.run_logged

        def fake(cmd, env, *a, **k):
            if cmd[1].endswith('recheck.py'):
                self.assertTrue(os.path.exists(os.path.join(cmd[2], 'claims_subset.jsonl')))
                return 0, text, False
            return real(cmd, env, *a, **k)
        with mock.patch.object(fin, 'run_logged', fake):
            rc, out = self.go('--engine', 'python', '--sample', '1')
        self.assertEqual(rc, 4, out)
        self.assertIn('SUBSET t=15: certify2.py checked 1 of 1 claims', out)
        with mock.patch.object(fin, 'run_logged', lambda cmd, env, *a, **k: (0, text.replace(sha, '0' * 64), False)
                               if cmd[1].endswith('recheck.py') else real(cmd, env, *a, **k)):
            rc, out = self.go('--engine', 'python', '--only', 'A0:2')
        self.assertEqual(rc, 3, out)
        self.assertIn('is not the pinned certify2.py', out)

    def test_a_python_run_that_checks_nothing_is_incomplete_never_passed(self):
        for more in (('--sample', '0'), ('--only', 'B1')):
            rc, out = self.go('--engine', 'python', *more)
            rep = get(os.path.join(self.out, 'claims_report.json'))
            self.assertEqual((rc, rep['verdict']), (4, 'INCOMPLETE'), '%s: %s' % (more, out))
            self.assertIn('nothing was checked', out)
            self.assertEqual(rep['totals']['claims'], 0)

    def test_a_t_with_no_claim_checked_is_incomplete_never_passed(self):
        """--t 14 next to --t 15, with results and windows of t=15 only: t=14 has nothing and must not ride on t=15's check."""
        rc, out = self.go('--t', '14')
        rep = get(os.path.join(self.out, 'claims_report.json'))
        self.assertNotEqual(rep['verdict'], 'PASSED', out)
        self.assertNotEqual(rc, 0, out)
        self.assertNotIn('CLAIMS PASSED', out)

    def test_choose(self):
        cl = [dict(case=c, L=l, mask=m) for c in ('A0', 'B1') for l in (2, 3) for m in range(8)]
        self.assertEqual(len(claims.choose(cl, None, 1, 'A0:3')), 8)
        self.assertEqual(len(claims.choose(cl, None, 1, 'B1:2:5')), 1)
        self.assertEqual(claims.choose(cl, 5, 7, None), claims.choose(cl, 5, 7, None))
        self.assertEqual(len(claims.choose(cl, 5, 7, None)), 5)


class Level2(Fixture):
    def test_level2_claims_from_collect_l2(self):
        """A root job leaves A_1=12 alive in one class; the level-2 job of that class excludes every A_2 of it."""
        top, folder = self.source()
        c = self.classes[0]
        root_job(folder, T, CASE, L, MASK, c, 9, 12, [9, 10, 11])
        C = claims.certify2()
        lo, hi = C.a2_range(T, L, 12)
        l2 = os.path.join(top, 'sweep', 'cells', '002-l2', 'l2')
        name = 'l2_t15_A0_L2_m0_c%d%d_12' % c
        put(os.path.join(l2, name + '.jsonl'), json.dumps(dict(type='leaf2', t=T, case=CASE, L=L, mask=MASK, cls=list(c), range=[12, 12],
                                                               a2=[lo, hi])) + '\n')
        put(os.path.join(l2, name + '.res.json'), dict(t=T, case=CASE, L=L, mask=MASK, cls=list(c), A1=12, groups=['c5', 'c7'], bmin=lo,
                                                       bmax=hi, excluded=list(range(lo, hi + 1)), survivors=[], err=None, solves=1, records=1))
        rc, text = self.go('--level2', sources=[top])
        self.assertEqual(rc, 0, text)
        rep = get(os.path.join(self.out, 'claims_report.json'))
        self.assertEqual(rep['per_t']['15']['level2_claims'], 1)
        self.assertEqual(claims.read_claims(os.path.join(self.out, 'claims', 'claims_l2_t15.jsonl')),
                         [dict(type='claim2', t=15, case='A0', L=2, mask=0, A1=12, range=[lo, hi])])
        self.assertEqual(rep['totals']['claims'], 2)
        self.assertEqual(len(rep['check']['15']['accepted_level2']), 1)


class ReviewFindings(Fixture):
    """The gaps a fresh review of e05872b found: each of these said PASSED (or left an old PASSED behind) before the fix."""

    def other_l_source(self, name='b'):
        """A source without a shard whose result files are of a cell (L=3) that no window holds."""
        top = os.path.join(self.tmp.name, name)
        folder = os.path.join(top, 'sweep', 'cells', '001-other', 'root')
        for c in self.classes:
            root_job(folder, T, CASE, 3, MASK, c, 9, 12, A1S)
        return top

    # -- 1: results no claim covers
    def test_result_files_outside_every_window_are_incomplete_never_passed(self):
        a, _ = self.source('a')
        rc, text = self.go(sources=[a, self.other_l_source()])
        rep = get(os.path.join(self.out, 'claims_report.json'))
        self.assertEqual((rc, rep['verdict']), (4, 'INCOMPLETE'), text)
        self.assertIn('RESULTS WITHOUT A CLAIM t=15', text)
        self.assertEqual(len(rep['per_t']['15']['outside_windows']), len(self.classes))

    def test_allow_unclaimed_keeps_the_count_as_a_note(self):
        a, _ = self.source('a')
        rc, text = self.go('--allow-unclaimed', sources=[a, self.other_l_source()])
        self.assertEqual(rc, 0, text)
        self.assertIn('NOTE: RESULTS WITHOUT A CLAIM t=15', text)

    def test_a_result_that_survives_in_another_class_is_not_outside_the_windows(self):
        top, folder = self.source(cells=[])
        for i, c in enumerate(self.classes):
            root_job(folder, T, CASE, L, MASK, c, 9, 12, A1S if i == 0 else [9, 10])
        rc, text = self.go(sources=[top])
        self.assertEqual(rc, 0, text)
        self.assertNotIn('RESULTS WITHOUT A CLAIM', text)

    def level2_results_without_a_claim(self, l=3):
        """A level-2 result file of (A0, L=l, mask 0, A_1=12).  With l=3 no root result or window exists for it, so no claim can
        come of it; with l=2 level 1 already excludes A_1=12 in every class and the root claim covers it."""
        top, folder = self.source()
        c = self.classes[0]
        lo, hi = claims.certify2().a2_range(T, l, 12)
        l2 = os.path.join(top, 'sweep', 'cells', '002-l2', 'l2')
        name = 'l2_t15_A0_L%d_m0_c%d%d_12' % ((l,) + c)
        put(os.path.join(l2, name + '.jsonl'), json.dumps(dict(type='leaf2', t=T, case=CASE, L=l, mask=MASK, cls=list(c), range=[12, 12],
                                                               a2=[lo, hi])) + '\n')
        put(os.path.join(l2, name + '.res.json'), dict(t=T, case=CASE, L=l, mask=MASK, cls=list(c), A1=12, groups=['c5', 'c7'], bmin=lo,
                                                       bmax=hi, excluded=list(range(lo, hi + 1)), survivors=[], err=None, solves=1, records=1))
        return top

    def test_level2_asked_for_and_a_level2_result_no_claim_covers_is_incomplete(self):
        """One root claim exists (L=2), so a count of level-2 claims being zero would not show the lost L=3 result."""
        rc, text = self.go('--level2', sources=[self.level2_results_without_a_claim(3)])
        rep = get(os.path.join(self.out, 'claims_report.json'))
        self.assertEqual((rc, rep['verdict']), (4, 'INCOMPLETE'), text)
        self.assertIn('LEVEL-2 RESULTS WITHOUT A CLAIM t=15', text)
        self.assertEqual(rep['per_t']['15']['level2_without_claim'], ['A0 L=3 mask=0 A_1=12'])

    def test_a_level2_result_of_an_a1_the_root_claim_closes_is_not_lost(self):
        rc, text = self.go('--level2', sources=[self.level2_results_without_a_claim(2)])
        self.assertEqual(rc, 0, text)
        self.assertNotIn('LEVEL-2 RESULTS WITHOUT A CLAIM', text)

    def test_level2_result_files_without_the_flag_are_named(self):
        rc, text = self.go(sources=[self.level2_results_without_a_claim(2)])
        self.assertEqual(rc, 0, text)
        self.assertIn('NOTE: LEVEL 2 NOT REQUESTED t=15', text)

    # -- 2: old state
    def test_a_failed_rerun_leaves_no_old_passed_report_behind(self):
        a, _ = self.source('a')
        rc, _text = self.go(sources=[a])
        self.assertEqual(rc, 0)
        self.assertIn('Verdict: PASSED', open(os.path.join(self.out, 'claims_report.txt')).read())
        rc, text = run_main(self.out, '--t', '15', '--data', self.data, '--check', os.path.join(self.tmp.name, 'no-such-binary'),
                            '--source', a)
        self.assertEqual(rc, 3, text)
        self.assertEqual(get(os.path.join(self.out, 'claims_report.json'))['verdict'], 'FAILED')
        self.assertNotIn('PASSED', open(os.path.join(self.out, 'claims_report.txt')).read())
        self.assertFalse(os.path.exists(os.path.join(self.out, 'claims')), 'the claim files of the earlier run are gone')

    def test_the_old_reports_are_gone_before_the_run_starts(self):
        """A run that is stopped (SIGTERM ends the process at once) must not leave the last run's PASSED beside it."""
        a, _ = self.source('a')
        self.assertEqual(self.go(sources=[a])[0], 0)
        seen = []

        def spy(args, out):
            seen.append(sorted(os.listdir(out)))
            return 75
        with mock.patch.object(claims, 'run', spy):
            self.go(sources=[a])
        self.assertEqual(len(seen), 1)
        self.assertFalse([n for n in seen[0] if n.startswith('claims')], seen)

    def test_a_file_removed_from_s3_does_not_survive_in_the_local_copy(self):
        bucket = os.path.join(self.tmp.name, 'bucket')
        aws = os.path.join(self.tmp.name, 'bin', 'aws')
        put(aws, AWS_STUB)
        os.chmod(aws, 0o755)
        os.environ['STUB_BUCKET'] = bucket
        os.environ['PISOT_TEST_UPLOAD'] = 's3://bucket/queue/test-runs/claims-1/out'
        top, _ = self.source('src1')
        remote = os.path.join(bucket, 'queue', 'test-runs', 'stage-1', 'out')
        shutil.copytree(top, remote)
        args = [self.out, '--t', '15', '--data', self.data, '--check', self.cc, '--aws', aws, '--source', 'stage-1']
        self.assertEqual(run_main(*args)[0], 0)
        gone = [n for n in os.listdir(os.path.join(remote, 'sweep', 'cells', '001-t15-A0-L2-root-m0', 'root')) if '_c%d%d_' % self.classes[0] in n]
        for n in gone:
            os.remove(os.path.join(remote, 'sweep', 'cells', '001-t15-A0-L2-root-m0', 'root', n))
        rc, text = run_main(*args)
        self.assertEqual(rc, 4, text)
        self.assertIn('NOT FINISHED', text)

    # -- 3: what is counted is what is merged
    def test_a_file_in_a_cell_folder_but_not_in_root_is_refused(self):
        top, _ = self.source()
        root_job(os.path.join(top, 'sweep', 'cells', '001-t15-A0-L2-root-m0'), T, CASE, L, MASK, self.classes[0], 13, 13, [13])
        rc, text = self.go(sources=[top])
        self.assertEqual(rc, 3, text)
        self.assertIn('the per-file count does not look', text)

    def test_a_file_in_a_subfolder_of_root_is_refused(self):
        top, folder = self.source()
        root_job(os.path.join(folder, 'old'), T, CASE, L, MASK, self.classes[0], 13, 13, [13])
        rc, text = self.go(sources=[top])
        self.assertEqual(rc, 3, text)
        self.assertIn('the per-file count does not look', text)

    def test_a_counted_file_the_merge_would_not_take_is_refused(self):
        top, folder = self.source()
        put(os.path.join(folder, 'root_t15_A0_L2_mask0.res.json'), dict(leaves=0))
        rc, text = self.go(sources=[top])
        self.assertEqual(rc, 3, text)
        self.assertIn('the merge would not take', text)

    @unittest.skipUnless(hasattr(os, 'symlink'), 'needs symbolic links')
    def test_a_symlinked_cell_folder_is_refused(self):
        top, _ = self.source()
        real = os.path.join(self.tmp.name, 'elsewhere')
        for c in self.classes:
            root_job(os.path.join(real, 'root'), T, CASE, L, MASK, c, 20, 21, [20, 21])
        os.symlink(real, os.path.join(top, 'sweep', 'cells', '002-linked'))
        rc, text = self.go(sources=[top])
        self.assertEqual(rc, 3, text)
        self.assertIn('the merge would not take', text)

    # -- 4: cells the sweep did not finish
    def test_a_shard_cell_without_cell_json_is_incomplete(self):
        top, folder = self.source()
        os.remove(os.path.join(os.path.dirname(folder), 'cell.json'))
        rc, text = self.go(sources=[top])
        rep = get(os.path.join(self.out, 'claims_report.json'))
        self.assertEqual((rc, rep['verdict']), (4, 'INCOMPLETE'), text)
        self.assertIn('CELL NOT FINISHED', text)

    def test_a_cell_with_undecided_jobs_is_incomplete(self):
        top, folder = self.source()
        put(os.path.join(os.path.dirname(folder), 'cell.json'), dict(cell='001-t15-A0-L2-root-m0', undecided=[dict(job='x', why='retry error')], crashed=[]))
        rc, text = self.go(sources=[top])
        self.assertEqual(rc, 4, text)
        self.assertIn('CELL WITH UNDECIDED JOBS', text)

    def test_the_cells_folder_itself_as_a_source_is_checked_for_cell_json_too(self):
        top, folder = self.source()
        os.remove(os.path.join(os.path.dirname(folder), 'cell.json'))
        rc, text = self.go(sources=[os.path.join(top, 'sweep', 'cells')])
        self.assertEqual(rc, 4, text)
        self.assertIn('CELL NOT FINISHED', text)

    def test_a_cell_json_that_is_not_the_sweeps_record_of_the_cell_fails(self):
        for bad in ({}, dict(cell='another-cell', undecided=[], crashed=[]), dict(cell='001-t15-A0-L2-root-m0')):
            top, folder = self.source('s%d' % len(json.dumps(bad)))
            put(os.path.join(os.path.dirname(folder), 'cell.json'), bad)
            rc, text = self.go(sources=[top])
            self.assertEqual(rc, 3, '%s: %s' % (bad, text))
            self.assertIn('not the sweep', text)

    def test_a_shard_whose_cell_folders_are_nowhere_is_incomplete(self):
        """A flat source with a shard file beside its files: the shard names cells, and no folder of theirs can be found."""
        flat = os.path.join(self.tmp.name, 'flat_src')
        for c in self.classes:
            root_job(flat, T, CASE, L, MASK, c, A1S[0], A1S[-1], A1S)
        put(os.path.join(flat, 'shard.json'), dict(v=1, cells=[dict(t=T, case=CASE, L=L, level='root', mask=MASK, A1=A1S, sets=['c5,c7'])]))
        rc, text = self.go(sources=[flat])
        self.assertEqual(rc, 4, text)
        self.assertIn('SHARD CELLS NOT FOUND', text)

    def test_shard_files_without_a_source_are_named(self):
        a, _ = self.source('a')
        rc, text = self.go('--shard', self.shard_of(a), sources=[a])
        self.assertEqual(rc, 0, text)
        self.assertIn('NOTE: SHARD FILES WITHOUT A SOURCE: 1 --shard files', text)

    def test_a_cell_with_crashed_jobs_fails(self):
        top, folder = self.source()
        put(os.path.join(os.path.dirname(folder), 'cell.json'), dict(cell='001-t15-A0-L2-root-m0', undecided=[], crashed=['root_x']))
        rc, text = self.go(sources=[top])
        self.assertEqual(rc, 3, text)
        self.assertIn('CELL WITH CRASHED JOBS', text)

    def test_a_retry_file_with_an_error_attempt_is_incomplete_even_without_a_shard(self):
        top, folder = self.source(shard=False)
        c = self.classes[0]
        fb = 'fb_t15_A0_L2_m0_c%d%d_12_w' % c
        put(os.path.join(folder, fb + '.res.json'), dict(case=CASE, L=L, mask=MASK, cls=list(c), A1=12, won=None,
                                                         log=[[['c5'], 'error: node limit']], sec=0.1))
        rc, text = self.go('--shard', self.shard_of(top), sources=[top])
        self.assertEqual(rc, 4, text)
        self.assertIn('RETRY ERROR t=15', text)

    def shard_of(self, top):
        path = os.path.join(self.tmp.name, 'own.shard.json')
        put(path, dict(v=1, cells=[dict(t=T, case=CASE, L=L, level='root', mask=MASK, A1=A1S, sets=['c5,c7'])]))
        return path

    def test_two_sources_that_share_one_local_folder_are_refused(self):
        rc, text = run_main(self.out, '--t', '15', '--data', self.data, '--check', self.cc, '--source', 'j:fin/results', '--source', 'j:fin_results')
        self.assertEqual(rc, 3, text)
        self.assertIn('would share the local folder', text)

    def test_an_input_inside_the_folder_a_run_empties_is_refused_before_anything_is_deleted(self):
        a, _ = self.source('a')
        self.assertEqual(self.go(sources=[a])[0], 0)
        windows = os.path.join(self.out, 'claims', 'windows.json')
        with self.assertRaises(SystemExit):
            self.go('--windows', windows, sources=[a])
        self.assertTrue(os.path.exists(windows), 'refused before the deletion')

    # -- 5: first-wins and the copy that is left out
    def test_first_wins_refuses_a_left_out_result_file_with_an_error(self):
        a, _ = self.source('a')
        b, fb = self.source('b')
        name = 'root_t15_A0_L2_m0_c%d%d_9_12.res.json' % self.classes[0]
        r = get(os.path.join(fb, name))
        r['err'] = 'node limit exceeded'
        put(os.path.join(fb, name), r)
        rc, text = self.go('--first-wins', sources=[a, b])
        self.assertEqual(rc, 3, text)
        self.assertIn('left out', text)
        self.assertIn(name, text)

    def test_the_verdict_line_says_how_many_files_first_wins_left_out(self):
        a, _ = self.source('a')
        b, fb = self.source('b')
        name = 'root_t15_A0_L2_m0_c%d%d_9_12.res.json' % self.classes[0]
        r = get(os.path.join(fb, name))
        r['sec'] = 9.9
        put(os.path.join(fb, name), r)
        rc, text = self.go('--first-wins', sources=[a, b])
        self.assertEqual(rc, 0, text)
        self.assertIn('1 files left out by --first-wins (no certificate file among them)', get(os.path.join(self.out, 'claims_report.json'))['verdict_line'])

    def two_runs_of_one_cell(self, bad_error=False):
        """Source b holds another run of the same result files: other seconds, certificate lines in another order, and with
        bad_error a retry file that records an error attempt (a retry file a holds without one)."""
        a, fa = self.source('a')
        b, fb = self.source('b')
        for c in self.classes:
            name = 'root_t15_A0_L2_m0_c%d%d_9_12' % c
            r = get(os.path.join(fb, name + '.res.json'))
            r['sec'] = 7.7
            put(os.path.join(fb, name + '.res.json'), r)
            put(os.path.join(fb, name + '.jsonl'), ''.join(leaf(T, CASE, L, MASK, c, x, x) for x in reversed(A1S)))
        retry = 'fb_t15_A0_L2_m0_c%d%d_12_w' % self.classes[0]
        for folder, log in ((fa, []), (fb, [[['c5'], 'error: boom']] if bad_error else [])):
            put(os.path.join(folder, retry + '.res.json'), dict(case=CASE, L=L, mask=MASK, cls=list(self.classes[0]), A1=12, won=None, log=log, sec=0.1))
        return a, b

    def test_a_retry_error_in_a_left_out_copy_shows_in_either_order(self):
        a, b = self.two_runs_of_one_cell(bad_error=True)
        for order in ([a, b], [b, a]):
            rc, text = self.go('--first-wins', sources=order)
            self.assertEqual(rc, 4, text)
            self.assertIn('RETRY ERROR', text)

    def test_the_certificates_of_the_files_first_wins_left_out_are_checked_too(self):
        a, b = self.two_runs_of_one_cell()
        rc, text = self.go('--first-wins', sources=[a, b])
        self.assertEqual(rc, 0, text)
        rep = get(os.path.join(self.out, 'claims_report.json'))
        (only,) = rep['left_out_check'].values()            # one source left files out
        self.assertEqual((only['certificates'], only['failed']), (4 * len(self.classes), 0))
        self.assertIn('(their certificates: %d checked, 0 failed)' % (4 * len(self.classes)), rep['verdict_line'])
        self.assertEqual(rep['totals']['certificates'], 4 * len(self.classes), 'the totals stay those of the copies the claims rest on')

    def test_a_failed_certificate_in_a_left_out_copy_fails_the_run(self):
        a, b = self.two_runs_of_one_cell()
        os.environ['STUB_CC_FAIL_IN'] = 'flat_left'
        rc, text = self.go('--first-wins', sources=[a, b])
        self.assertEqual(rc, 3, text)
        self.assertIn('PROBLEM: left-out copies of source', text)

    # -- 6: .jsonl against .jsonl.gz
    def test_a_jsonl_and_a_jsonl_gz_of_one_result_in_two_sources_are_refused(self):
        a = os.path.join(self.tmp.name, 'za')
        b = os.path.join(self.tmp.name, 'zb')
        stem = 'root_t15_A0_L2_m0_c00_9_12'
        put(os.path.join(a, stem + '.jsonl'), '{"x": 1}\n')
        put(os.path.join(b, stem + '.jsonl.gz'), 'gz-b')
        with self.assertRaises(claims.ClaimsError) as ex:
            claims.merge([('a', a), ('b', b)], os.path.join(self.tmp.name, 'flat'), [T])
        self.assertIn('two certificate files for one result', str(ex.exception))


# ---------------------------------------------------------------- the real result files of stage 1a and stage 1b

def fake_certificates(src, dst, skip_l2=False):
    """A copy of a folder of real result files, with a fake certificate file per result: `leaves` leaf lines (one per
    excluded A_1 first, then repeats), so the stand-in checker can decide every claim the way the counts allow."""
    for root, _dirs, files in os.walk(src):
        for f in files:
            p = os.path.join(root, f)
            if skip_l2 and f.startswith('l2_'):
                continue
            q = os.path.join(dst, os.path.relpath(p, src))
            os.makedirs(os.path.dirname(q), exist_ok=True)
            shutil.copyfile(p, q)
            if not f.endswith('.res.json') or not f.startswith(('root_', 'fb_', 'l2_')):
                continue
            r = get(p)
            m = claims.FILE_RE.match(f)
            t = int(m.group(2))
            if f.startswith('l2_'):
                if r.get('excluded'):           # one level-2 leaf per run of excluded A_2
                    put(q[:-len('.res.json')] + '.jsonl', ''.join(json.dumps(dict(
                        type='leaf2', t=t, case=r['case'], L=r['L'], mask=r['mask'], cls=r['cls'], range=[r['A1'], r['A1']], a2=run)) + '\n'
                        for run in claims.ranges(r['excluded'])))
                continue
            if f.startswith('fb_'):
                if r.get('won') is not None:
                    put(q[:-len('.res.json')] + '.jsonl', leaf(t, r['case'], r['L'], r['mask'], r['cls'], r['A1'], r['A1']))
                continue
            exc = r.get('excluded') or []
            n = int(r.get('leaves') or 0)
            lines = [leaf(t, r['case'], r['L'], r['mask'], r['cls'], a, a) for a in exc]
            lines = (lines * (n // max(1, len(lines)) + 1))[:n] if lines else [leaf(t, r['case'], r['L'], r['mask'], r['cls'], -9, -9)] * n
            if n:
                put(q[:-len('.res.json')] + '.jsonl', ''.join(lines))


class RetrySources(Fixture):
    """--retry-source: retry results (fb_*.res.json) of another job settle an error attempt of the sources when they re-ran that
    polynomial set without an error.  They never exclude anything and build no claim."""

    def job_with_error(self, sets=('c5',)):
        """A source whose retry file for A_1 = 12 has an error attempt on each of `sets`; returns (top, retry file stem)."""
        top, folder = self.source(shard=False)
        c = self.classes[0]
        stem = 'fb_t15_A0_L2_m0_c%d%d_12_w' % c
        put(os.path.join(folder, stem + '.res.json'), dict(case=CASE, L=L, mask=MASK, cls=list(c), A1=12, won=None, sec=0.1,
                                                           log=[[[x], 'survives', 3] for x in ('c7',)] + [[list(x.split(',')), "error RuntimeError('node budget exhausted')", 9] for x in sets]))
        return top, stem

    def retry_folder(self, log, name='retry1', suffix='x', **fields):
        c = self.classes[0]
        folder = os.path.join(self.tmp.name, name)
        put(os.path.join(folder, 'fb_t15_A0_L2_m0_c%d%d_12_%s.res.json' % (c[0], c[1], suffix)),
            dict(dict(case=CASE, L=L, mask=MASK, cls=list(c), A1=12, won=None, log=log, sec=1.0), **fields))
        return folder

    def test_a_retry_error_that_a_retry_source_re_ran_without_error_is_settled(self):
        top, _stem = self.job_with_error()
        r = self.retry_folder([[['c5'], 'survives', 900]])
        rc, text = self.go('--retry-source', r, '--shard', self.shard_of(top), sources=[top])
        self.assertEqual(rc, 0, text)
        rep = get(os.path.join(self.out, 'claims_report.json'))
        self.assertEqual(rep['verdict'], 'PASSED')
        self.assertIn('RETRY SETTLED t=15', text)
        self.assertEqual(rep['retry']['settled_jobs'], 1)

    def shard_of(self, top):
        path = os.path.join(self.tmp.name, 'own.shard.json')
        put(path, dict(v=1, cells=[dict(t=T, case=CASE, L=L, level='root', mask=MASK, A1=A1S, sets=['c5,c7'])]))
        return path

    def test_without_the_retry_source_the_same_error_is_still_incomplete(self):
        top, _stem = self.job_with_error()
        rc, text = self.go('--shard', self.shard_of(top), sources=[top])
        self.assertEqual(rc, 4, text)
        self.assertIn('RETRY ERROR t=15', text)

    def test_a_retry_of_another_set_settles_nothing(self):
        top, _stem = self.job_with_error()
        r = self.retry_folder([[['c5', 'c11'], 'survives', 900]])
        rc, text = self.go('--retry-source', r, '--shard', self.shard_of(top), sources=[top])
        self.assertEqual(rc, 4, text)
        self.assertIn('RETRY ERROR t=15', text)

    def test_a_retry_that_ends_in_an_error_again_settles_nothing(self):
        top, _stem = self.job_with_error()
        r = self.retry_folder([[['c5'], "error RuntimeError('empty cell without a certificate: x A1=12')", 7]])
        rc, text = self.go('--retry-source', r, '--shard', self.shard_of(top), sources=[top])
        self.assertEqual(rc, 4, text)
        self.assertIn('RETRY ERROR t=15', text)

    def test_every_error_set_of_a_file_has_to_be_re_run(self):
        top, _stem = self.job_with_error(sets=('c5', 'c5,c11'))
        r = self.retry_folder([[['c5'], 'survives', 900]])
        rc, text = self.go('--retry-source', r, '--shard', self.shard_of(top), sources=[top])
        self.assertEqual(rc, 4, text)
        r2 = self.retry_folder([[['c5'], 'survives', 900], [['c11', 'c5'], 'survives', 800]], name='retry2')
        rc, text = self.go('--retry-source', r2, '--shard', self.shard_of(top), sources=[top])
        self.assertEqual(rc, 0, text)                  # the order of the names in a set does not matter

    def test_an_undecided_retry_error_of_cell_json_is_settled_the_same_way(self):
        top, folder = self.source()
        c = self.classes[0]
        job = 'fb_t15_A0_L2_m0_c%d%d_12_w' % c
        entry = dict(job=job, why='retry error', attempts=[['c5,c7,c11', "error RuntimeError('node budget exhausted')"]])
        put(os.path.join(os.path.dirname(folder), 'cell.json'), dict(cell='001-t15-A0-L2-root-m0', undecided=[entry], crashed=[]))
        rc, text = self.go(sources=[top])
        self.assertEqual(rc, 4, text)
        self.assertIn('CELL WITH UNDECIDED JOBS', text)
        r = self.retry_folder([[['c5', 'c7', 'c11'], 'survives', 5000]])
        rc, text = self.go('--retry-source', r, sources=[top])
        self.assertEqual(rc, 0, text)
        self.assertIn('RETRY SETTLED source', text)

    def test_another_kind_of_undecided_job_is_not_settled(self):
        top, folder = self.source()
        c = self.classes[0]
        entry = dict(job='fb_t15_A0_L2_m0_c%d%d_12_w' % c, why='node limit', attempts=[['c5', "error RuntimeError('node budget exhausted')"]])
        put(os.path.join(os.path.dirname(folder), 'cell.json'), dict(cell='001-t15-A0-L2-root-m0', undecided=[entry], crashed=[]))
        r = self.retry_folder([[['c5'], 'survives', 5000]])
        rc, text = self.go('--retry-source', r, sources=[top])
        self.assertEqual(rc, 4, text)

    def test_a_retry_source_with_an_exclusion_is_refused(self):
        top, _stem = self.job_with_error()
        r = self.retry_folder([[['c5'], 'excluded', 900]], won=['c5'])
        rc, text = self.go('--retry-source', r, '--shard', self.shard_of(top), sources=[top])
        self.assertEqual(rc, 3, text)
        self.assertIn('RETRY SOURCE WITH AN EXCLUSION', text)

    def test_a_retry_file_that_says_another_job_than_its_name_is_refused(self):
        top, _stem = self.job_with_error()
        r = self.retry_folder([[['c5'], 'survives', 900]], A1=13)
        rc, text = self.go('--retry-source', r, '--shard', self.shard_of(top), sources=[top])
        self.assertEqual(rc, 3, text)
        self.assertIn('says another job than its name', text)

    def test_a_retry_job_that_asks_about_no_error_is_listed(self):
        top, folder = self.source()
        r = self.retry_folder([[['c5'], 'survives', 900]])
        rc, text = self.go('--retry-source', r, sources=[top])
        self.assertEqual(rc, 0, text)
        self.assertIn('RETRY SOURCE FILES WITHOUT A MATCH', text)

    def test_a_retry_source_is_fetched_from_s3_with_its_own_filter(self):
        top, _stem = self.job_with_error()
        bucket = os.path.join(self.tmp.name, 'bucket')
        aws = os.path.join(self.tmp.name, 'bin', 'aws')
        put(aws, AWS_STUB)
        os.chmod(aws, 0o755)
        os.environ['STUB_BUCKET'] = bucket
        os.environ['PISOT_TEST_UPLOAD'] = 's3://bucket/queue/test-runs/claims-1/out'
        r = self.retry_folder([[['c5'], 'survives', 900]])
        shutil.copytree(r, os.path.join(bucket, 'queue', 'test-runs', 'retry-1', 'out', 'compare', 'rust'))
        rc, text = self.go('--retry-source', 'retry-1', '--aws', aws, '--shard', self.shard_of(top), sources=[top])
        self.assertEqual(rc, 0, text)
        with open(os.path.join(self.tmp.name, 'aws.log')) as f:
            log = f.read()
        self.assertIn('s3 sync s3://bucket/queue/test-runs/retry-1/out/compare/rust', log)
        self.assertIn('--include fb_*.res.json', log)

    def refused(self, log, text_in, **fields):
        top, _stem = self.job_with_error()
        r = self.retry_folder(log, **fields)
        rc, text = self.go('--retry-source', r, '--shard', self.shard_of(top), sources=[top])
        self.assertEqual(rc, 3, text)
        self.assertIn(text_in, text)

    def test_a_status_that_is_neither_survives_nor_an_error_is_refused(self):
        self.refused([[['c5'], 'feasible', 900]], 'neither survives nor an error')

    def test_a_set_that_says_both_survives_and_an_error_is_refused(self):
        self.refused([[['c5'], 'survives', 900], [['c5'], "error RuntimeError('x')", 3]], 'says both survives and an error')

    def test_a_retry_file_with_an_err_is_refused(self):
        self.refused([[['c5'], 'survives', 900]], 'RETRY SOURCE WITH AN EXCLUSION OR AN ERROR', err='RuntimeError')

    def test_a_retry_file_without_a_log_is_refused(self):
        self.refused(None, 'is not a retry result (no log)')

    def test_a_retry_file_of_another_t_than_its_name_is_refused(self):
        self.refused([[['c5'], 'survives', 900]], 'says another job than its name', t=14)

    def test_a_retry_source_without_retry_files_is_refused(self):
        top, _stem = self.job_with_error()
        empty = os.path.join(self.tmp.name, 'empty_retry')
        os.makedirs(empty)
        rc, text = self.go('--retry-source', empty, '--shard', self.shard_of(top), sources=[top])
        self.assertEqual(rc, 3, text)
        self.assertIn('RETRY SOURCE WITHOUT RETRY FILES', text)

    def test_two_retry_sources_that_would_share_one_folder_are_refused(self):
        rc, text = run_main(self.out, '--t', '15', '--data', self.data, '--check', self.cc, '--source', 'j',
                            '--retry-source', 'r:a/b', '--retry-source', 'r:a_b')
        self.assertEqual(rc, 3, text)
        self.assertIn('would share the folder', text)


class UndecidedRootValues(Fixture):
    """A root result with err null can still leave an A_1 undecided: an error survivor, or a value in neither list."""

    def patched(self, edit):
        top, folder = self.source()
        c = self.classes[0]
        path = os.path.join(folder, 'root_t15_A0_L2_m0_c%d%d_9_12.res.json' % c)
        r = get(path)
        edit(r)
        put(path, r)
        return top

    def test_an_error_survivor_is_undecided_not_passed(self):
        top = self.patched(lambda r: r['survivors'].update({'12': {'A1': [12, 12], 'status': "error RuntimeError('singular matrix')"}}) or r['excluded'].remove(12))
        rc, text = self.go(sources=[top])
        self.assertEqual(rc, 4, text)
        self.assertIn('UNDECIDED A_1 t=15', text)

    def test_a_value_in_neither_list_is_undecided_not_passed(self):
        def drop(r):
            r['excluded'].remove(12)
        top = self.patched(drop)
        rc, text = self.go(sources=[top])
        self.assertEqual(rc, 4, text)
        self.assertIn('UNDECIDED A_1 t=15', text)

    def test_an_error_survivor_that_a_retry_excluded_with_a_certificate_is_decided(self):
        top = self.patched(lambda r: r['survivors'].update({'12': {'A1': [12, 12], 'status': "error RuntimeError('singular matrix')"}}) or r['excluded'].remove(12))
        c = self.classes[0]
        stem = 'fb_t15_A0_L2_m0_c%d%d_12' % c
        folder = os.path.join(top, 'sweep', 'cells', '001-t15-A0-L2-root-m0', 'root')
        put(os.path.join(folder, stem + '.jsonl'), leaf(T, CASE, L, MASK, c, 12, 12))
        put(os.path.join(folder, stem + '.res.json'), dict(case=CASE, L=L, mask=MASK, cls=list(c), A1=12, won=['c5'], sec=0.1, log=[[['c5'], 'excluded', 5]]))
        rc, text = self.go(sources=[top])
        self.assertNotIn('UNDECIDED A_1', text)

    def test_an_ordinary_feasible_survivor_is_not_undecided(self):
        top = self.patched(lambda r: (r['excluded'].remove(12), r['survivors'].update({'12': {'status': 'feasible'}})))
        rc, text = self.go(sources=[top])
        self.assertNotIn('UNDECIDED A_1', text)


@unittest.skipUnless(POSIX and os.path.isdir(S1B), 'needs ~/s1b_small/1 (result files of stage 1b, part 1)')
class RealStage1b(Fixture):
    def test_part_1_of_stage_1b_with_fake_certificates(self):
        src = os.path.join(self.tmp.name, 's1b')
        fake_certificates(S1B, src)
        rc, text = self.go('--shard', STAGE1B_SHARD, sources=[src])
        rep = get(os.path.join(self.out, 'claims_report.json'))
        self.assertEqual(rep['merge']['files'] > 1900, True, rep['merge'])
        self.assertFalse([x for x in rep['incomplete'] if x.startswith('NOT FINISHED')], rep['incomplete'][:3])
        self.assertEqual(rep['per_t']['15']['errors'], [])
        self.assertGreater(rep['claims_written'], 50)
        # with one fake leaf per excluded A_1 the stand-in covers every claim unless a result excluded more A_1 than it
        # wrote certificates: then the claim is uncovered here, and must be reported as a failure, not hidden
        fewer = [x for x in rep['per_t']['15']['thin_exclusions'] if x['leaves'] < len(self._a1(x['excluded']))]
        if rc == 0:
            self.assertEqual(rep['verdict'], 'PASSED')
            self.assertEqual(rep['totals']['uncovered'], 0)
            self.assertEqual(rep['totals']['claims'], rep['claims_written'])
        else:
            self.assertEqual(rc, 3, text[-2000:])
            self.assertTrue(rep['totals']['uncovered'] and fewer, text[-2000:])
        windows = get(os.path.join(self.out, 'claims', 'windows.json'))
        self.assertTrue(all(k.startswith('t=15 ') for k in windows))
        self.assertIn('claims built from %d result files' % rep['result_files'], text)

    @staticmethod
    def _a1(text):
        out = []
        for part in text.split(','):
            lo, _, hi = part.partition('..')
            out += list(range(int(lo), int(hi or lo) + 1))
        return out


@unittest.skipUnless(POSIX and os.path.isdir(S1A), 'needs ~/s1a_small (result files of stage 1a)')
class RealStage1a(Fixture):
    def test_the_watch_branch_and_the_level2_cells_without_root_results_are_named(self):
        src = os.path.join(self.tmp.name, 's1a')
        # the level-2 result files are left out: their certificate files would need exactly `records` lines each (about 6.5
        # million in all), too many to fake here; the level-2 cells then still lack their root results, which is checked below
        fake_certificates(S1A, src, skip_l2=True)
        rc, text = run_main(self.out, '--t', '14', '--t', '15', '--level2', '--data', self.data, '--check', self.cc, '--source', src)
        rep = get(os.path.join(self.out, 'claims_report.json'))
        self.assertIn(rc, (0, 3, 4), text[-2000:])
        watch = rep['per_t']['14']['watch'][0]
        self.assertEqual((watch['case'], watch['L'], watch['A1']), ('A0', 7, 46))
        self.assertEqual(sorted(h['file'] for h in watch['result_files']),
                         ['root_t14_A0_L7_m0_c%s_46_46.res.json' % c for c in ('00', '01', '10', '11')])
        self.assertTrue(all(h['leaves'] == 1 and h['excluded'] for h in watch['result_files']))
        self.assertTrue([n for n in rep['notes'] if n.startswith('WATCH t=14 A0 L=7 A_1=46')])
        self.assertTrue([x for x in rep['incomplete'] if x.startswith('LEVEL-2 CELL WITHOUT ROOT RESULTS t=14')])
        self.assertEqual(rc, 4 if not rep['problems'] else 3)
        self.assertIn(dict(type='claim', t=14, case='A0', L=7, mask=0, range=[46, 46]),
                      claims.read_claims(os.path.join(self.out, 'claims', 'claims_root_t14.jsonl')))


if __name__ == '__main__':
    unittest.main()
