"""Tests for cluster/piece_store.py: pure helpers, walk(), and the S3 methods
against an in-memory bucket that can answer 412, 409, time out, and lose the
reply of a write that landed.

Run:  python3 -m unittest cluster.test_piece_store -v
"""
import base64, gzip, hashlib, io, json, os, stat, sys, tempfile, unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import piece_store as ps  # noqa: E402
from piece_store import PieceStore, S3Transient, pid_of, validate_out, walk  # noqa: E402
from s3_queue import S3WorkQueue  # noqa: E402
from test_s3_queue import Bucket  # noqa: E402


class FakeClientError(Exception):
    """Shaped like botocore's ClientError (works whether or not boto3 is
    installed)."""
    def __init__(self, code, status):
        super().__init__(f'An error occurred ({code})')
        self.response = {'Error': {'Code': code},
                         'ResponseMetadata': {'HTTPStatusCode': status}}


class PieceBucket(Bucket):
    """test_s3_queue.Bucket plus: real error codes (412 on IfNoneMatch, 404
    NoSuchKey on a missing key), scripted put outcomes, failing reads, and
    paginated listing."""
    def __init__(self, page=2):
        super().__init__()
        self.put_script = []      # per put: 'conflict' | 'lost' | 'timeout' | None
        self.get_fail = {}        # key -> number of reads that time out
        self.get_fail_all = False
        self.page = page
        self.puts = []

    def put_object(self, Bucket, Key, Body, IfNoneMatch=None, IfMatch=None, **kw):
        self.puts.append(Key)
        step = self.put_script.pop(0) if self.put_script else None
        if step == 'timeout':
            raise TimeoutError('write timed out')
        if step == 'conflict':
            raise FakeClientError('ConditionalRequestConflict', 409)
        if IfNoneMatch and Key in self.objs:
            raise FakeClientError('PreconditionFailed', 412)
        self.n += 1
        self.objs[Key] = (bytes(Body), f'"{self.n}"')
        if step == 'lost':
            raise TimeoutError('reply lost after the write landed')

    def get_object(self, Bucket, Key):
        if self.get_fail_all:
            raise TimeoutError('read timed out')
        if self.get_fail.get(Key, 0) > 0:
            self.get_fail[Key] -= 1
            raise TimeoutError('read timed out')
        if Key not in self.objs:
            raise FakeClientError('NoSuchKey', 404)
        return {'Body': io.BytesIO(self.objs[Key][0]), 'ETag': self.objs[Key][1]}

    def list_objects_v2(self, Bucket=None, Prefix='', ContinuationToken=None, **kw):
        self._chk()
        keys = [k for k in sorted(self.objs) if k.startswith(Prefix)]
        start = int(ContinuationToken or 0)
        chunk = keys[start:start + self.page]
        r = {'Contents': [{'Key': k} for k in chunk]}
        if start + self.page < len(keys):
            r.update(IsTruncated=True, NextContinuationToken=str(start + self.page))
        return r


CELL = 'A_13_d0_L7'


def ident(**over):
    kw = dict(enum_q_version=5, code_id='abc', mode='full', trace_k=2, split_depth=6,
              research=[], caps='none')
    kw.update(over)
    return ps.make_identity(**kw)


def gz(text):
    return gzip.compress(text.encode())


ROOT_A = [[1, 5], [1, None], [1, None]]
ROOT_B = [[6, 9], [1, None], [1, None]]
KID_A1 = [[1, 3], [1, None], [1, None]]
KID_A2 = [[4, 5], [1, None], [1, None]]


def store(bucket=None):
    b = bucket or PieceBucket()
    q = S3WorkQueue('s3://b/q', client=b, host='h1')
    return PieceStore(q, backoff=0), b


def done_rec(s, spec, q='Q1\nQ2\n', surv='', attempt=None, identity=None):
    attempt = attempt or ps.new_attempt()
    pid = pid_of(spec)
    data = [s.put_data(CELL, pid, attempt, 'q.txt.gz', gz(q)),
            s.put_data(CELL, pid, attempt, 'surv.jsonl.gz', gz(surv))]
    return ps.make_out('done', spec, CELL, attempt, identity or ident(), data=data,
                       split_depth=6, Q_count=q.count('\n'), survivors=surv.count('\n'), nodes=10, host='h1')


def split_rec(spec, children, identity=None, split_depth=6):
    return ps.make_out('split', spec, CELL, ps.new_attempt(), identity or ident(),
                       split_depth=split_depth, children=children, nodes=3, host='h1')


def partial_rec(s, spec, cursor, children, identity=None):
    attempt = ps.new_attempt()
    pid = pid_of(spec)
    data = [s.put_data(CELL, pid, attempt, 'q.txt.gz', gz('Q9\n')),
            s.put_data(CELL, pid, attempt, 'surv.jsonl.gz', gz(''))]
    return ps.make_out('partial', spec, CELL, attempt, identity or ident(),
                       split_depth=6, cursor=cursor, children=children, data=data,
                       Q_count=1, nodes=4, host='h1')


# ---------------------------------------------------------------------------
class PureHelpers(unittest.TestCase):
    def test_pid_matches_shadow_ledger_spec_hash(self):
        # worker.py: hashlib.sha256(json.dumps(sp, sort_keys=True).encode()).hexdigest()[:16]
        import hashlib
        spec = {'ranges': [[1, 2], [3, None]], 'resume': [1, 3, 7]}
        want = hashlib.sha256(json.dumps(spec, sort_keys=True).encode()).hexdigest()[:16]
        self.assertEqual(pid_of(spec), want)
        self.assertEqual(pid_of(((1, 2), (3, None))), pid_of([[1, 2], [3, None]]))

    def test_cell_key(self):
        self.assertEqual(ps.cell_key(('A', 13, 0, 7)), CELL)
        self.assertEqual(ps.cell_key(CELL), CELL)
        for bad in ('A/13', '', 'a b', None, ('A', 1, 2)):
            with self.assertRaises(ValueError):
                ps.cell_key(bad)

    def test_make_identity(self):
        i = ps.make_identity(enum_q_version=5, code_id='5|2|full|', mode='full', trace_k=2,
                             split_depth=6, research=('b=1', 'a=1'), caps=None, extra=3)
        self.assertEqual(i['research'], ['a=1', 'b=1'])
        self.assertEqual(i['code_id'], '5|2|full|')
        self.assertEqual(i['extra'], 3)
        with self.assertRaisesRegex(ValueError, 'missing caps'):
            ps.make_identity(enum_q_version=5, code_id='x', mode='m', trace_k=2,
                             split_depth=6, research=[])
        for bad in (('x', 1), '', None, 7):
            with self.assertRaisesRegex(ValueError, 'code_id must be a non-empty string'):
                ident(code_id=bad)
        with self.assertRaisesRegex(ValueError, 'code_id must be a non-empty string'):
            ps.validate_roots(dict(ps.make_roots(CELL, ident(), [ROOT_A]),
                                   identity=dict(ident(), code_id=['x'])))
        with self.assertRaisesRegex(ValueError, 'split_depth'):
            ident(split_depth='6')

    def test_attempt_ids_are_fresh(self):
        a = {ps.new_attempt() for _ in range(100)}
        self.assertEqual(len(a), 100)
        self.assertTrue(all(len(x) == 12 for x in a))

    def test_count_lines(self):
        self.assertEqual(ps.count_lines(gz(''), 'q.txt.gz'), 0)
        self.assertEqual(ps.count_lines(gz('a\nb\n'), 'q.txt.gz'), 2)
        self.assertEqual(ps.count_lines(gz('a\nb'), 'q.txt.gz'), 2)


def zero_bomb(mib):
    """A small gzip file that unpacks to `mib` MiB of zero bytes, built
    without ever holding the unpacked bytes."""
    import zlib
    co = zlib.compressobj(9, zlib.DEFLATED, 31)
    chunk = b'\0' * (1 << 20)
    return b''.join(co.compress(chunk) for _ in range(mib)) + co.flush()


class BoundedUnpack(unittest.TestCase):
    """count_lines/gunzip stream with a cap (review: a 300 KB gzip of zeros
    unpacked to 357 MiB in full)."""

    @staticmethod
    def old_count(data, name):          # count_lines before the cap, for comparison
        raw = gzip.decompress(data) if name.endswith('.gz') else data
        n = raw.count(b'\n')
        if raw and not raw.endswith(b'\n'):
            n += 1
        return n

    def test_same_count_as_before_for_every_accepted_input(self):
        import random
        rnd = random.Random(7)
        big = ''.join(f'{rnd.getrandbits(256):064x}\n' for _ in range(5000))   # > 1 chunk
        cases = [gz(''), gz('a\nb\n'), gz('a\nb'), gz('\n'), gz('x'), b'',
                 gz('a\nb') + gz('\nc\n'),                 # two members
                 gz('a\nb') + b'\0\0\0',                   # NUL padding
                 gz('a\nb') + b'\0\0' + gz('c'),           # padding, then a member
                 gz(big), gz(big[:-1]), gz(big) + gz(big[:100]),
                 gzip.compress(big.encode(), compresslevel=1)]
        for data in cases:
            self.assertEqual(ps.count_lines(data, 'q.txt.gz'), self.old_count(data, 'q.txt.gz'))
            self.assertEqual(ps.gunzip(data), gzip.decompress(data))
        for raw in (b'', b'a', b'a\n', b'a\nb'):
            self.assertEqual(ps.count_lines(raw, 'plain.txt'), self.old_count(raw, 'plain.txt'))

    def test_what_gzip_refuses_is_refused(self):
        g = gz('a\nb')
        for bad in (g + b'xyz', g[:-3], b'\0\0', b'not gzip', g + b'\0\0x', g + b'\x1f'):
            with self.assertRaises(Exception):
                gzip.decompress(bad)
            with self.assertRaises(ValueError, msg=repr(bad[-6:])):
                ps.count_lines(bad, 'q.txt.gz')

    def test_cap_boundary(self):
        data = gz('ab\n' * 1000)                       # 3000 bytes unpacked
        self.assertEqual(ps.count_lines(data, 'q.txt.gz', cap=3000), 1000)
        with self.assertRaisesRegex(ValueError, 'more than 2999 bytes'):
            ps.count_lines(data, 'q.txt.gz', cap=2999)
        self.assertEqual(ps.count_lines(data, 'q.txt.gz', cap=None), 1000)
        # 8 MiB: over 4x the largest real data file (1,567,150 bytes unpacked;
        # see piece_store.MAX_UNPACKED).  Was 64 MiB.
        self.assertEqual(ps.MAX_UNPACKED, 8 * 1024 * 1024)

    def test_the_cap_counts_every_member_together(self):
        # Review: resetting the unpacked total per gzip member passed every
        # other test.  Two members of 3000 bytes each: each is under a cap of
        # 5000, together they are over it.
        one = gz('ab\n' * 1000)
        two = one + one
        self.assertEqual(ps.count_lines(two, 'q.txt.gz', cap=6000), 2000)
        self.assertEqual(len(ps.gunzip(two, cap=6000)), 6000)
        for fn in (lambda: ps.count_lines(two, 'q.txt.gz', cap=5000),
                   lambda: ps.gunzip(two, cap=5000),
                   lambda: list(ps.iter_lines(two, cap=5000)),
                   lambda: ps.count_lines(one + b'\0\0' + one, 'q.txt.gz', cap=5000)):
            with self.assertRaisesRegex(ValueError, 'more than 5000 bytes'):
                fn()
        self.assertEqual(ps.count_lines(one, 'q.txt.gz', cap=5000), 1000)

    def test_iter_lines_matches_split_of_the_whole(self):
        import random
        rnd = random.Random(11)
        big = ''.join(f'{rnd.getrandbits(256):064x}\n' for _ in range(5000))   # > 1 chunk
        long_line = 'x' * (3 * (1 << 16) + 5)                     # spans chunks, no newline
        for text in ('', 'a', 'a\n', 'a\nb', '\n\n', 'a\n\nb\n', big, big[:-1],
                     long_line, long_line + '\n' + long_line, 'é\nü'):
            data = gz(text)
            whole = gzip.decompress(data).split(b'\n')
            if whole and whole[-1] == b'':
                whole.pop()
            self.assertEqual(list(ps.iter_lines(data)), whole, repr(text[:20]))
        self.assertEqual(list(ps.iter_lines(b'')), [])
        self.assertEqual(list(ps.iter_lines(gz('a\nb') + gz('c\n'))), [b'a', b'bc'])

    def test_a_bomb_is_refused_quickly_in_bounded_memory(self):
        import time, tracemalloc
        bomb = zero_bomb(100)                          # about 100 KB packed, 100 MiB unpacked
        self.assertLess(len(bomb), 400 * 1024)
        # count_lines streams: a few chunks at a time.  iter_lines holds the
        # line being built (here zeros with no newline: one line, up to the
        # cap) and gunzip what it returns: about 8 MiB each, never 100 MiB.
        for fn, most in ((lambda: ps.count_lines(bomb, 'q.txt.gz'), 1 << 20),
                         (lambda: sum(1 for _ in ps.iter_lines(bomb)), 10 << 20),
                         (lambda: ps.gunzip(bomb), 24 << 20)):
            tracemalloc.start()
            try:
                t0 = time.perf_counter()
                with self.assertRaisesRegex(ValueError, 'unpacks to more than'):
                    fn()
                took = time.perf_counter() - t0
                peak = tracemalloc.get_traced_memory()[1]
            finally:
                tracemalloc.stop()
            self.assertLess(took, 5)
            self.assertLess(peak, most)
        # As a version 2 entry: invalid, so its record is invalid.
        e = {'name': 'q.txt.gz', 'sha256': hashlib.sha256(bomb).hexdigest(),
             'bytes': len(bomb), 'lines': 0, 'b64': base64.b64encode(bomb).decode()}
        with self.assertRaisesRegex(ValueError, 'do not unpack.*more than'):
            ps.inline_bytes(e)


class ValidateOut(unittest.TestCase):
    def setUp(self):
        self.s, _ = store()
        self.good = done_rec(self.s, ROOT_A)

    def bad(self, msg, **change):
        rec = json.loads(json.dumps(self.good))
        rec.update(change)
        with self.assertRaisesRegex(ValueError, msg):
            validate_out(rec)

    def test_good_records_pass(self):
        validate_out(self.good)
        validate_out(split_rec(ROOT_A, [KID_A1, KID_A2]))
        validate_out(partial_rec(self.s, ROOT_A, [3, 2], [KID_A1]))

    def test_failures(self):
        self.bad('pid', pid='0' * 16)
        self.bad('kind', kind='finished')
        self.bad('version', v=2)
        self.bad('done record must have no children',
                 children=[{'pid': pid_of(KID_A1), 'spec': KID_A1}])
        self.bad('cursor null', cursor=[1])
        self.bad('exactly the data files', data=self.good['data'][:1])
        self.bad('identity', identity=None)
        self.bad('identity is missing', identity={'mode': 'full'})
        self.bad('attempt', attempt='xyz')
        self.bad('Q_count', Q_count=-1)
        self.bad('split_depth', split_depth=None)
        other = [dict(d, key=d['key'].replace(self.good['attempt'], 'f' * 12))
                 for d in self.good['data']]
        self.bad('data key', data=other)
        self.bad('sha256', data=[dict(d, sha256='zz') for d in self.good['data']])

    def test_split_and_partial_rules(self):
        sp = split_rec(ROOT_A, [KID_A1, KID_A2])
        for change, msg in (({'children': []}, 'needs children'),
                            ({'data': self.good['data']}, 'no data'),
                            ({'Q_count': 2}, 'Q_count and survivors must be 0'),
                            ({'children': [{'pid': '0' * 16, 'spec': KID_A1}]},
                             'child pid'),
                            ({'children': [{'pid': pid_of(KID_A1), 'spec': KID_A1}] * 2},
                             'listed twice')):
            rec = dict(sp, **change)
            with self.assertRaisesRegex(ValueError, msg):
                validate_out(rec)
        pa = partial_rec(self.s, ROOT_A, [3, 2], [KID_A1])
        with self.assertRaisesRegex(ValueError, 'non-empty cursor'):
            validate_out(dict(pa, cursor=None))
        with self.assertRaisesRegex(ValueError, 'needs children'):
            validate_out(dict(pa, children=[]))
        with self.assertRaisesRegex(ValueError, 'exactly the data files'):
            validate_out(dict(pa, data=[]))

    def test_split_depth_is_explicit_and_kept(self):
        with self.assertRaises(TypeError):
            ps.make_out('split', ROOT_A, CELL, ps.new_attempt(), ident(),
                        children=[KID_A1, KID_A2])
        # PISOT_SPLIT_DEPTH=0: identity says 0, _split_spec really used 3.
        rec = split_rec(ROOT_A, [KID_A1, KID_A2], identity=ident(split_depth=0),
                        split_depth=3)
        self.assertEqual(rec['split_depth'], 3)
        self.assertEqual(rec['identity']['split_depth'], 0)
        roots = ps.make_roots(CELL, ident(split_depth=0), [ROOT_A])
        s, _ = store()
        outs = {rec['pid']: rec}
        for kid in (KID_A1, KID_A2):
            d = done_rec(s, kid, identity=ident(split_depth=0))
            outs[d['pid']] = d
        self.assertTrue(walk(roots, outs).complete)

    def test_malformed_data_entries_raise_valueerror(self):
        self.bad('exactly the data files', data=[{'key': 'x'}, {'name': 'q.txt.gz'}])
        pa = partial_rec(self.s, ROOT_A, [3, 2], [KID_A1])
        with self.assertRaisesRegex(ValueError, 'cursor of ints'):
            validate_out(dict(pa, cursor=['3']))

    def test_roots_accept_entries(self):
        a = ps.make_roots(CELL, ident(), [ROOT_A], created_ts=1)
        b = ps.make_roots(CELL, ident(), [{'pid': pid_of(ROOT_A), 'spec': ROOT_A}],
                          created_ts=1)
        self.assertEqual(a, b)
        with self.assertRaisesRegex(ValueError, 'pid does not match'):
            ps.make_roots(CELL, ident(), [{'pid': '0' * 16, 'spec': ROOT_A}])
        with self.assertRaisesRegex(ValueError, 'same pid'):
            ps.make_roots(CELL, ident(), [ROOT_A, ROOT_A])

    def test_no_progress_stop_is_rejected(self):
        """A resumed piece that stops at its own cursor gets back one child
        equal to itself.  That must not be committed: the piece is retried."""
        spec = {'ranges': [[3, 3], [2, 2], [1, None]], 'resume': [3, 2, 5]}
        with self.assertRaisesRegex(ValueError, 'no progress must not be committed'):
            partial_rec(self.s, spec, [3, 2, 5], [spec])
        # Also when the self-child sits among other children, and for split.
        pa = partial_rec(self.s, spec, [3, 2, 5], [KID_A1])
        pa['children'].append({'pid': pa['pid'], 'spec': spec})
        with self.assertRaisesRegex(ValueError, 'lists itself as a child'):
            validate_out(pa)
        sp = split_rec(ROOT_A, [KID_A1, KID_A2])
        sp['children'] = [{'pid': sp['pid'], 'spec': ROOT_A}]
        with self.assertRaisesRegex(ValueError, 'lists itself as a child'):
            validate_out(sp)
        # The store refuses to commit it and writes nothing.
        s, b = store()
        n = len(b.puts)
        with self.assertRaisesRegex(ValueError, 'lists itself as a child'):
            s.commit_out(CELL, sp)
        self.assertEqual(len(b.puts), n)


class Walk(unittest.TestCase):
    def setUp(self):
        self.s, _ = store()
        self.roots = ps.make_roots(CELL, ident(), [ROOT_A, ROOT_B])
        self.a, self.b = pid_of(ROOT_A), pid_of(ROOT_B)
        self.a1, self.a2 = pid_of(KID_A1), pid_of(KID_A2)
        self.outs = {self.a: split_rec(ROOT_A, [KID_A1, KID_A2]),
                     self.a1: done_rec(self.s, KID_A1),
                     self.a2: done_rec(self.s, KID_A2),
                     self.b: done_rec(self.s, ROOT_B)}

    def test_complete_tree(self):
        cov = walk(self.roots, self.outs)
        self.assertTrue(cov.complete, cov.problems())
        self.assertEqual(sorted(cov.leaves), sorted([self.a1, self.a2, self.b]))
        self.assertEqual(cov.splits, [self.a])
        self.assertEqual(len(cov.data_refs), 6)
        self.assertEqual({d['pid'] for d in cov.data_refs}, {self.a1, self.a2, self.b})
        self.assertEqual(cov.problems(), [])

    def test_missing_child(self):
        del self.outs[self.a2]
        cov = walk(self.roots, self.outs)
        self.assertFalse(cov.complete)
        self.assertEqual(cov.missing, [self.a2])

    def test_pid_reached_twice(self):
        # ROOT_B's record claims KID_A1 too: two parents.
        self.outs[self.b] = split_rec(ROOT_B, [KID_A1, [[6, 7], [1, None], [1, None]]])
        self.outs[pid_of([[6, 7], [1, None], [1, None]])] = done_rec(
            self.s, [[6, 7], [1, None], [1, None]])
        cov = walk(self.roots, self.outs)
        self.assertFalse(cov.complete)
        self.assertEqual(cov.duplicates, [self.a1])
        self.assertEqual(cov.leaves.count(self.a1), 1)   # not followed twice

    def test_root_listed_twice(self):
        roots = dict(self.roots)
        roots['roots'] = self.roots['roots'] + self.roots['roots'][:1]
        roots['roots_sha256'] = ps.roots_sha256([r['pid'] for r in roots['roots']])
        cov = walk(roots, self.outs)
        self.assertEqual(cov.duplicates, [self.a])
        self.assertFalse(cov.complete)

    def test_cycle_does_not_loop(self):
        self.outs[self.a1] = split_rec(KID_A1, [ROOT_A])
        cov = walk(self.roots, self.outs)
        self.assertIn(self.a, cov.duplicates)
        self.assertFalse(cov.complete)

    def test_orphan(self):
        stray = [[20, 21], [1, None], [1, None]]
        self.outs[pid_of(stray)] = done_rec(self.s, stray)
        cov = walk(self.roots, self.outs)
        self.assertEqual(cov.orphans, [pid_of(stray)])
        self.assertFalse(cov.complete)

    def test_invalid_records(self):
        self.outs[self.b] = dict(self.outs[self.b], kind='weird')
        cov = walk(self.roots, self.outs)
        self.assertEqual([p for p, _ in cov.invalid], [self.b])
        self.assertNotIn(self.b, cov.missing)
        self.assertFalse(cov.complete)

    def test_garbage_record_is_reported_not_raised(self):
        self.outs[self.b] = {'kind': 'done', 'data': [{'name': None}, {'name': 3}]}
        self.outs['junk'] = 'not a dict'
        cov = walk(self.roots, self.outs)
        self.assertEqual(sorted(p for p, _ in cov.invalid), sorted([self.b, 'junk']))
        self.assertIn('junk', cov.orphans)
        self.assertFalse(cov.complete)
        json.dumps(cov.as_dict())

    def test_record_under_wrong_key(self):
        self.outs[self.b], self.outs[self.a2] = self.outs[self.a2], self.outs[self.b]
        cov = walk(self.roots, self.outs)
        self.assertEqual(sorted(p for p, _ in cov.invalid), sorted([self.a2, self.b]))
        self.assertFalse(cov.complete)

    def test_identity_mismatch(self):
        self.outs[self.b] = done_rec(self.s, ROOT_B, identity=ident(split_depth=3))
        cov = walk(self.roots, self.outs)
        self.assertIn('identity differs', dict(cov.invalid)[self.b])
        self.assertFalse(cov.complete)

    def test_bad_roots(self):
        roots = dict(self.roots, roots_sha256='0' * 64)
        cov = walk(roots, self.outs)
        self.assertEqual(cov.invalid[0][0], 'roots')
        self.assertFalse(cov.complete)

    def test_no_leaf_is_not_complete(self):
        cov = walk(self.roots, {})
        self.assertEqual(cov.missing, [self.a, self.b])
        self.assertFalse(cov.complete)

    def test_child_equals_parent(self):
        """A no-progress stop that was committed anyway (a record listing
        itself as a child) is invalid: reported, not followed, no loop, not a
        duplicate, and the cell is not complete."""
        spec = {'ranges': [[6, 6], [1, None], [1, None]], 'resume': [6, 4]}
        roots = ps.make_roots(CELL, ident(), [spec])
        p = pid_of(spec)
        rec = partial_rec(self.s, spec, [6, 4], [KID_A1])
        rec['children'] = [{'pid': p, 'spec': spec}]     # bypasses make_out's check
        cov = walk(roots, {p: rec})
        self.assertEqual([q for q, _ in cov.invalid], [p])
        self.assertIn('no progress', dict(cov.invalid)[p])
        self.assertEqual(cov.duplicates, [])
        self.assertEqual(cov.missing, [])
        self.assertEqual(cov.splits, [])
        self.assertEqual(cov.data_refs, [])
        self.assertFalse(cov.complete)
        self.assertTrue(any(p in x for x in cov.problems()))


class ThreeOutcomePut(unittest.TestCase):
    def setUp(self):
        self.s, self.b = store()

    def test_outcomes(self):
        self.assertEqual(self.s.put_if_absent('x.json', b'1'), 'written')
        self.assertEqual(self.s.put_if_absent('x.json', b'2'), 'exists')
        self.b.put_script = ['conflict']
        self.assertEqual(self.s.put_if_absent('y.json', b'1'), 'conflict')
        self.b.put_script = ['timeout']
        self.assertEqual(self.s.put_if_absent('y.json', b'1'), 'unknown')
        self.b.put_script = ['lost']
        self.assertEqual(self.s.put_if_absent('y.json', b'1'), 'unknown')
        self.assertIn('q/y.json', self.b.objs)
        self.assertEqual(self.b.objs['q/x.json'][0], b'1')    # never overwritten

    def test_classify_client_error(self):
        self.assertEqual(ps.classify_client_error(FakeClientError('PreconditionFailed', 412)),
                         'exists')
        self.assertEqual(ps.classify_client_error(
            FakeClientError('ConditionalRequestConflict', 409)), 'conflict')
        self.assertEqual(ps.classify_client_error(FakeClientError('AccessDenied', 403)),
                         'unknown')
        self.assertEqual(ps.classify_client_error(TimeoutError()), 'unknown')

    def test_classify_cli_error(self):
        e412 = ('\nAn error occurred (PreconditionFailed) when calling the PutObject '
                'operation: At least one of the pre-conditions you specified did not hold\n')
        e409 = ('\nAn error occurred (ConditionalRequestConflict) when calling the '
                'PutObject operation: A conflicting conditional operation is currently in '
                'progress against this resource. Please try again.\n')
        self.assertEqual(ps.classify_cli_error(0, ''), 'written')
        self.assertEqual(ps.classify_cli_error(254, e412), 'exists')
        self.assertEqual(ps.classify_cli_error(254, e409), 'conflict')
        self.assertEqual(ps.classify_cli_error(255, 'Read timeout on endpoint URL'), 'unknown')
        self.assertEqual(ps.classify_cli_error(254, 'An error occurred (AccessDenied) when'),
                         'unknown')
        self.assertEqual(ps.classify_cli_error(1, ''), 'unknown')
        self.assertTrue(ps.cli_read_absent(
            'An error occurred (NoSuchKey) when calling the GetObject operation: x'))
        self.assertFalse(ps.cli_read_absent(
            'An error occurred (AccessDenied) when calling the GetObject operation: x'))
        self.assertFalse(ps.cli_read_absent('Could not connect to the endpoint URL'))


class Reads(unittest.TestCase):
    def setUp(self):
        self.s, self.b = store()

    def test_absent_is_none(self):
        self.assertIsNone(self.s.get_roots(CELL))
        self.assertFalse(self.s.cell_has_roots(CELL))
        self.assertIsNone(self.s.get_out(CELL, '0' * 16))

    def test_unreadable_raises_never_absent(self):
        self.b.get_fail_all = True
        with self.assertRaises(S3Transient):
            self.s.get_roots(CELL)
        with self.assertRaises(S3Transient):
            self.s.cell_has_roots(CELL)
        with self.assertRaises(S3Transient):
            self.s.get_out(CELL, '0' * 16)

    def test_access_denied_is_not_absent(self):
        class Denied(PieceBucket):
            def get_object(self, Bucket, Key):
                raise FakeClientError('AccessDenied', 403)
        s, _ = store(Denied())
        with self.assertRaises(S3Transient):
            s.get_roots(CELL)

    def test_transient_read_is_retried(self):
        self.s.put_roots(CELL, ident(), [ROOT_A])
        self.b.get_fail[f'q/{ps.roots_name(CELL)}'] = 2
        self.assertIsNotNone(self.s.get_roots(CELL))

    def test_truncated_page_without_token_raises(self):
        class NoToken(PieceBucket):
            def list_objects_v2(self, **kw):
                r = super().list_objects_v2(**kw)
                r.pop('NextContinuationToken', None)
                return r
        s, b = store(NoToken())
        for i in range(3):                             # page size 2: truncated
            b.objs[f'q/pieces/{CELL}/out/{i:016x}.json'] = (b'{}', '"1"')
        with self.assertRaisesRegex(S3Transient, 'continuation token'):
            s.list_out(CELL)

    def test_list_failure_raises(self):
        self.b.fail = True
        with self.assertRaises(S3Transient):
            self.s.list_out(CELL)

    def test_list_out_paginates_and_raises_on_unreadable(self):
        specs = [[[i, i], [1, None], [1, None]] for i in range(1, 6)]
        self.s.put_roots(CELL, ident(), specs)
        for sp in specs:
            self.assertEqual(self.s.commit_out(CELL, done_rec(self.s, sp))[0], 'committed')
        outs = self.s.list_out(CELL)                          # page size 2: 3 pages
        self.assertEqual(sorted(outs), sorted(pid_of(sp) for sp in specs))
        self.b.get_fail[f'q/{ps.out_name(CELL, pid_of(specs[3]))}'] = 99
        with self.assertRaises(S3Transient):
            self.s.list_out(CELL)


class Roots(unittest.TestCase):
    def setUp(self):
        self.s, self.b = store()

    def test_created_then_same_then_different(self):
        self.assertEqual(self.s.put_roots(CELL, ident(), [ROOT_A, ROOT_B]), 'created')
        self.assertEqual(self.s.put_roots(CELL, ident(), [ROOT_A, ROOT_B]), 'exists_same')
        self.assertEqual(self.s.put_roots(CELL, ident(split_depth=3), [ROOT_A, ROOT_B]),
                         'exists_different')
        self.assertEqual(self.s.put_roots(CELL, ident(), [ROOT_B, ROOT_A]),
                         'exists_different')
        rec = self.s.get_roots(CELL)
        self.assertEqual([r['spec'] for r in rec['roots']], [ROOT_A, ROOT_B])
        self.assertTrue(self.s.cell_has_roots(CELL))

    def test_lost_reply_reads_back(self):
        self.b.put_script = ['lost']
        self.assertEqual(self.s.put_roots(CELL, ident(), [ROOT_A]), 'exists_same')
        self.b.put_script = ['timeout']           # did not land: retried, then created
        self.assertEqual(self.s.put_roots('B_13_d0_L7', ident(), [ROOT_A]), 'created')

    def test_unreadable_after_unknown_raises(self):
        self.b.put_script = ['timeout']
        self.b.get_fail_all = True
        with self.assertRaises(S3Transient):
            self.s.put_roots(CELL, ident(), [ROOT_A])


class Commit(unittest.TestCase):
    def setUp(self):
        self.s, self.b = store()
        self.s2 = PieceStore(S3WorkQueue('s3://b/q', client=self.b, host='h2'), backoff=0)
        self.assertEqual(self.s.put_roots(CELL, ident(), [ROOT_A, ROOT_B]), 'created')
        self.s.get_roots(CELL)                  # warm both caches, so failures
        self.s2.get_roots(CELL)                 # injected below hit the out record
        self.out_key = f'q/{ps.out_name(CELL, pid_of(ROOT_A))}'

    def test_identity_must_match_roots(self):
        self.assertEqual(self.s.commit_out(CELL, done_rec(self.s, ROOT_B))[0], 'committed')
        for other in (ident(code_id='other-build'), ident(split_depth=3),
                      ident(research=['CUT=1']), ident(caps='large')):
            r = done_rec(self.s, ROOT_A, identity=other)
            n = len(self.b.puts)
            with self.assertRaisesRegex(ValueError, 'identity differs from roots.json'):
                self.s.commit_out(CELL, r)
            self.assertEqual(len(self.b.puts), n)            # nothing written
            self.assertNotIn(self.out_key, self.b.objs)

    def test_absent_roots_refused(self):
        s, b = store()
        r = done_rec(s, ROOT_A)
        n = len(b.puts)
        with self.assertRaisesRegex(ValueError, 'roots must be created'):
            s.commit_out(CELL, r)
        self.assertEqual(len(b.puts), n)

    def test_unreadable_roots_raises(self):
        s = PieceStore(S3WorkQueue('s3://b/q', client=self.b, host='h3'), backoff=0)
        r = done_rec(s, ROOT_A)
        n = len(self.b.puts)
        self.b.get_fail[f'q/{ps.roots_name(CELL)}'] = 99
        with self.assertRaises(S3Transient):
            s.commit_out(CELL, r)
        self.assertEqual(len(self.b.puts), n)

    def test_412_but_absent_raises(self):
        """A 412 followed by a NoSuchKey read is an inconsistency: raise, do not
        retry, do not report 'exists' or 'committed'."""
        class Phantom(PieceBucket):
            def put_object(self, Bucket, Key, Body, IfNoneMatch=None, **kw):
                if '/out/' in Key:
                    self.puts.append(Key)
                    raise FakeClientError('PreconditionFailed', 412)
                return super().put_object(Bucket, Key, Body, IfNoneMatch=IfNoneMatch, **kw)
        b = Phantom()
        s, _ = store(b)
        s.put_roots(CELL, ident(), [ROOT_A])
        r = done_rec(s, ROOT_A)
        with self.assertRaisesRegex(S3Transient, 'reads as absent'):
            s.commit_out(CELL, r)
        self.assertEqual(b.puts.count(self.out_key), 1)      # no retry

    def test_conflicts_then_theirs_is_exists(self):
        theirs = done_rec(self.s2, ROOT_A, q='Q7\n')
        self.assertEqual(self.s2.commit_out(CELL, theirs)[0], 'committed')
        ours = done_rec(self.s, ROOT_A)
        self.b.put_script = ['conflict'] * self.s.retries
        self.assertEqual(self.s.commit_out(CELL, ours), ('exists', theirs))

    def test_invalid_existing_record_raises(self):
        ours = done_rec(self.s, ROOT_A)
        self.b.objs[self.out_key] = (b'{"kind": "done", "junk": true}', '"j"')
        with self.assertRaisesRegex(S3Transient, 'not a valid out record'):
            self.s.commit_out(CELL, ours)
        self.b.objs[self.out_key] = (b'not json', '"j"')
        with self.assertRaisesRegex(S3Transient, 'not a valid out record'):
            self.s.commit_out(CELL, ours)

    def test_race_one_wins(self):
        r1 = done_rec(self.s, ROOT_A, q='Q1\n')
        r2 = done_rec(self.s2, ROOT_A, q='Q1\nQ2\n')
        self.assertNotEqual(r1['attempt'], r2['attempt'])
        self.assertEqual(self.s.commit_out(CELL, r1), ('committed', r1))
        res, existing = self.s2.commit_out(CELL, r2)
        self.assertEqual(res, 'exists')
        self.assertEqual(existing, r1)
        # The loser's data stays in S3 but is never referenced.
        for d in r2['data']:
            self.assertIn('q/' + d['key'], self.b.objs)
        self.assertEqual(self.s.get_out(CELL, pid_of(ROOT_A)), r1)

    def test_lost_reply_ours(self):
        r = done_rec(self.s, ROOT_A)
        self.b.put_script = ['lost']
        self.assertEqual(self.s.commit_out(CELL, r), ('committed', r))
        self.assertGreaterEqual(self.s.counters['readback'], 1)

    def test_lost_reply_theirs(self):
        theirs = done_rec(self.s2, ROOT_A, q='Q7\n')
        self.s2.commit_out(CELL, theirs)
        ours = done_rec(self.s, ROOT_A)
        self.b.put_script = ['timeout']
        self.assertEqual(self.s.commit_out(CELL, ours), ('exists', theirs))

    def test_timeout_then_retry_commits(self):
        r = done_rec(self.s, ROOT_A)
        self.b.put_script = ['timeout']
        self.assertEqual(self.s.commit_out(CELL, r), ('committed', r))

    def test_conflict_retried(self):
        r = done_rec(self.s, ROOT_A)
        self.b.put_script = ['conflict', 'conflict']
        self.assertEqual(self.s.commit_out(CELL, r), ('committed', r))

    def test_unreadable_after_unknown_raises(self):
        r = done_rec(self.s, ROOT_A)
        self.b.put_script = ['timeout']
        self.b.get_fail_all = True
        with self.assertRaises(S3Transient):
            self.s.commit_out(CELL, r)
        self.assertIn(self.out_key, self.b.puts)    # it got as far as the put

    def test_never_settles_raises(self):
        r = done_rec(self.s, ROOT_A)
        self.b.put_script = ['timeout'] * 10
        with self.assertRaises(S3Transient):
            self.s.commit_out(CELL, r)
        self.assertNotIn(f'q/{ps.out_name(CELL, pid_of(ROOT_A))}', self.b.objs)

    def test_validates_first(self):
        r = dict(done_rec(self.s, ROOT_A), kind='nope')
        n = len(self.b.puts)
        with self.assertRaises(ValueError):
            self.s.commit_out(CELL, r)
        self.assertEqual(len(self.b.puts), n)          # nothing written
        with self.assertRaisesRegex(ValueError, 'cell'):
            self.s.commit_out('B_13_d0_L7', done_rec(self.s, ROOT_B))


class Data(unittest.TestCase):
    def setUp(self):
        self.s, self.b = store()

    def test_roundtrip_and_entry(self):
        att = ps.new_attempt()
        e = self.s.put_data(CELL, pid_of(ROOT_A), att, 'q.txt.gz', gz('a\nb\nc\n'))
        self.assertEqual(e['lines'], 3)
        self.assertEqual(e['key'], f'pieces/{CELL}/data/{pid_of(ROOT_A)}/{att}/q.txt.gz')
        self.assertEqual(gzip.decompress(self.s.get_data(CELL, e)), b'a\nb\nc\n')

    def test_sha_mismatch(self):
        e = self.s.put_data(CELL, pid_of(ROOT_A), ps.new_attempt(), 'q.txt.gz', gz('a\n'))
        k = 'q/' + e['key']
        self.b.objs[k] = (gz('tampered\n'), '"x"')
        with self.assertRaisesRegex(ValueError, 'sha256'):
            self.s.get_data(CELL, e)

    def test_missing_data_raises(self):
        e = self.s.put_data(CELL, pid_of(ROOT_A), ps.new_attempt(), 'q.txt.gz', gz('a\n'))
        del self.b.objs['q/' + e['key']]
        with self.assertRaisesRegex(ValueError, 'missing'):
            self.s.get_data(CELL, e)

    def test_ref_outside_cell_refused(self):
        e = self.s.put_data(CELL, pid_of(ROOT_A), ps.new_attempt(), 'q.txt.gz', gz('a\n'))
        with self.assertRaisesRegex(ValueError, 'not a data file'):
            self.s.get_data('B_13_d0_L7', e)

    def test_never_overwritten(self):
        att = ps.new_attempt()
        self.s.put_data(CELL, pid_of(ROOT_A), att, 'q.txt.gz', gz('a\n'))
        # Same bytes again: idempotent.  Different bytes: refused.
        self.s.put_data(CELL, pid_of(ROOT_A), att, 'q.txt.gz', gz('a\n'))
        with self.assertRaisesRegex(ValueError, 'different bytes'):
            self.s.put_data(CELL, pid_of(ROOT_A), att, 'q.txt.gz', gz('b\n'))

    def test_lost_reply_reads_back(self):
        self.b.put_script = ['lost']
        e = self.s.put_data(CELL, pid_of(ROOT_A), ps.new_attempt(), 'q.txt.gz', gz('a\n'))
        self.assertEqual(self.s.get_data(CELL, e), gz('a\n'))

    def test_bad_names_refused(self):
        with self.assertRaises(ValueError):
            self.s.put_data(CELL, pid_of(ROOT_A), ps.new_attempt(), 'other.gz', gz(''))
        with self.assertRaises(ValueError):
            self.s.put_data(CELL, pid_of(ROOT_A), 'ABC', 'q.txt.gz', gz(''))


class OpenAndAssemble(unittest.TestCase):
    def setUp(self):
        self.s, self.b = store()

    def test_publish_open_idempotent(self):
        p = self.s.publish_open(CELL, ROOT_A)
        self.assertEqual(p, pid_of(ROOT_A))
        self.assertEqual(self.s.publish_open(CELL, ROOT_A, parent=None), p)
        self.s.publish_open(CELL, KID_A1, parent=p)
        opens = self.s.list_open(CELL)
        self.assertEqual(sorted(opens), sorted([p, pid_of(KID_A1)]))
        self.assertEqual(opens[pid_of(KID_A1)]['parent'], p)

    def test_assemble(self):
        with self.assertRaisesRegex(ValueError, 'no roots'):
            self.s.assemble(CELL)
        self.s.put_roots(CELL, ident(), [ROOT_A, ROOT_B])
        self.s.commit_out(CELL, split_rec(ROOT_A, [KID_A1, KID_A2]))
        self.s.commit_out(CELL, done_rec(self.s, KID_A1))
        self.s.commit_out(CELL, done_rec(self.s, ROOT_B))
        cov, roots, outs = self.s.assemble(CELL)
        self.assertEqual(cov.missing, [pid_of(KID_A2)])
        self.s.commit_out(CELL, done_rec(self.s, KID_A2))
        cov, roots, outs = self.s.assemble(CELL)
        self.assertTrue(cov.complete, cov.problems())
        for ref in cov.data_refs:
            self.s.get_data(CELL, ref)


def done_rec2(spec, q='Q1\nQ2\n', surv='', identity=None, kind='done', cursor=None,
              children=()):
    """A version 2 record: its data files inline (no data objects written)."""
    data = [ps.inline_entry('q.txt.gz', gz(q)), ps.inline_entry('surv.jsonl.gz', gz(surv))]
    return ps.make_out(kind, spec, CELL, ps.new_attempt(), identity or ident(), data=data,
                       split_depth=6, cursor=cursor, children=children,
                       Q_count=q.count('\n'), survivors=surv.count('\n'), nodes=10,
                       host='h1', version=2)


class InlineRecords(unittest.TestCase):
    """Version 2 out records: the data files inside the record."""

    def setUp(self):
        self.s, self.b = store()
        self.good = done_rec2(ROOT_A, q='Q1\nQ2\nQ3\n', surv='{"Q": "Q1"}\n')

    def bad(self, msg, change_entry=None, **change):
        rec = json.loads(json.dumps(self.good))
        rec.update(change)
        if change_entry:
            change_entry(next(d for d in rec['data'] if d['name'] == 'q.txt.gz'))
        with self.assertRaisesRegex(ValueError, msg):
            validate_out(rec)
        return rec

    def test_entry_and_roundtrip(self):
        e = ps.inline_entry('q.txt.gz', gz('a\nb\n'))
        self.assertEqual(sorted(e), ['b64', 'bytes', 'lines', 'name', 'sha256'])
        self.assertEqual(e['lines'], 2)
        self.assertEqual(ps.inline_bytes(e), gz('a\nb\n'))
        validate_out(self.good)
        self.s.put_roots(CELL, ident(), [ROOT_A])
        n = len(self.b.puts)
        self.assertEqual(self.s.commit_out(CELL, self.good), ('committed', self.good))
        self.assertEqual(len(self.b.puts), n + 1)                  # one write, no data object
        self.assertFalse([k for k in self.b.objs if '/data/' in k])
        got = self.s.get_out(CELL, self.good['pid'])
        self.assertEqual(got, self.good)
        q = next(d for d in got['data'] if d['name'] == 'q.txt.gz')
        self.assertEqual(gzip.decompress(self.s.get_data(CELL, q)), b'Q1\nQ2\nQ3\n')
        # the same record again is ours; another attempt finds it committed
        self.assertEqual(self.s.commit_out(CELL, self.good)[0], 'committed')
        self.assertEqual(self.s.commit_out(CELL, done_rec2(ROOT_A))[0], 'exists')
        with self.assertRaises(ValueError):
            ps.inline_entry('other.gz', gz(''))

    def test_get_data_reads_inline_bytes_never_the_store(self):
        q = next(d for d in self.good['data'] if d['name'] == 'q.txt.gz')
        self.b.get_fail_all = True                  # any store read would raise
        self.assertEqual(self.s.get_data(CELL, q), gz('Q1\nQ2\nQ3\n'))
        bad = dict(q, sha256='0' * 64)
        with self.assertRaisesRegex(ValueError, 'sha256'):
            self.s.get_data(CELL, bad)
        with self.assertRaisesRegex(ValueError, 'both inline bytes and a key'):
            self.s.get_data(CELL, dict(q, key=ps.data_name(CELL, pid_of(ROOT_A),
                                                         'a' * 12, 'q.txt.gz')))

    def test_tampered_inline_bytes_are_invalid(self):
        raw = gz('Q1\nQ2\nQ3\n')
        b64 = lambda b: base64.b64encode(b).decode()
        flipped = raw[:-1] + bytes([raw[-1] ^ 1])
        self.bad('sha256', lambda d: d.__setitem__('b64', b64(flipped)))
        self.bad('inline bytes have sha256', lambda d: d.__setitem__('sha256', 'a' * 64))
        self.bad('hold 3 lines, its entry says 4', lambda d: d.__setitem__('lines', 4))
        self.bad('are 0 bytes', lambda d: d.__setitem__('b64', ''))
        self.bad('not valid base64', lambda d: d.__setitem__('b64', d['b64'][:-3]))
        self.bad('not valid base64', lambda d: d.__setitem__('b64', d['b64'][:-1] + '*'))
        self.bad('not valid base64', lambda d: d.__setitem__('b64', d['b64'] + '\n'))
        self.bad('not valid base64', lambda d: d.__setitem__('b64', '\u00e9' + d['b64'][1:]))
        self.bad('no inline bytes', lambda d: d.pop('b64'))
        self.bad('no inline bytes', lambda d: d.__setitem__('b64', None))
        self.bad("no 'key'", lambda d: d.__setitem__(
            'key', ps.data_name(CELL, self.good['pid'], self.good['attempt'], 'q.txt.gz')))
        self.bad("no 'skipped'", lambda d: d.__setitem__('skipped', 'too big'))
        self.bad('no data_skipped', data_skipped=['q.txt.gz'])
        self.bad('sha256 is not 64', lambda d: d.__setitem__('sha256', None))
        # Right size, right sha256 of what is there, wrong content for a
        # .gz name: bytes that do not unpack are invalid too.
        junk = b'not gzip at all'
        self.bad('do not unpack', lambda d: d.update(
            b64=b64(junk), bytes=len(junk), sha256=hashlib.sha256(junk).hexdigest()))

    def test_non_canonical_base64_is_invalid(self):
        # 'QQ==' and 'QR==' both decode to b'A'; only the first is canonical.
        e = ps.inline_entry('q.txt.gz', gz('A\n'))
        self.assertEqual(ps.inline_bytes(e), gz('A\n'))
        last = e['b64'].rstrip('=')[-1]
        alphabet = 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/'
        pad = len(e['b64']) - len(e['b64'].rstrip('='))
        self.assertGreater(pad, 0, 'pick bytes whose length is not a multiple of 3')
        other = alphabet[alphabet.index(last) ^ 1]
        twin = e['b64'].rstrip('=')[:-1] + other + '=' * pad
        self.assertEqual(base64.b64decode(twin), base64.b64decode(e['b64']))
        with self.assertRaisesRegex(ValueError, 'not canonical'):
            ps.inline_bytes(dict(e, b64=twin))

    def test_version_1_entries_carry_no_inline_bytes(self):
        v1 = done_rec(self.s, ROOT_A)
        validate_out(v1)
        q = next(d for d in v1['data'] if d['name'] == 'q.txt.gz')
        q['b64'] = ps.inline_entry('q.txt.gz', gz('Q1\nQ2\n'))['b64']
        with self.assertRaisesRegex(ValueError, 'version 1 entry'):
            validate_out(v1)
        # a version 2 record with version 1 entries (keys, no bytes)
        v1 = done_rec(self.s, ROOT_A)
        with self.assertRaisesRegex(ValueError, 'version 2 entry'):
            validate_out(dict(v1, v=2))

    def test_unknown_versions_are_refused(self):
        # Version 3 (data spilled to S3 behind a pointer) is now known; 4 is the first unknown.
        for v in (4, 0, -1, '2', '1', 2.0, 1.0, True, False, None, [2]):
            self.bad('unknown record version', v=v)
        rec = json.loads(json.dumps(self.good))
        del rec['v']
        with self.assertRaisesRegex(ValueError, 'unknown record version'):
            validate_out(rec)
        with self.assertRaisesRegex(ValueError, 'unknown record version'):
            ps.make_out('done', ROOT_A, CELL, ps.new_attempt(), ident(),
                        data=self.good['data'], split_depth=6, Q_count=3, survivors=1,
                        version=4)

    def test_split_and_partial_records(self):
        # A split keeps no data: the writer makes it version 1, and a
        # version 2 split is refused (review: there is no such record).
        with self.assertRaisesRegex(ValueError, 'split record keeps no data, so it is '
                                                'version 1'):
            ps.make_out('split', ROOT_A, CELL, ps.new_attempt(), ident(), split_depth=6,
                        children=[KID_A1, KID_A2], version=2)
        sp = split_rec(ROOT_A, [KID_A1, KID_A2])
        validate_out(sp)
        with self.assertRaisesRegex(ValueError, 'split record keeps no data'):
            validate_out(dict(sp, v=2))
        pa = done_rec2(ROOT_B, kind='partial', cursor=[7, 1], children=[KID_A1])
        validate_out(pa)
        with self.assertRaisesRegex(ValueError, 'exactly the data files'):
            validate_out(dict(pa, data=pa['data'][:1]))

    def test_mixed_cell_walks_complete(self):
        self.s.put_roots(CELL, ident(), [ROOT_A, ROOT_B])
        self.s.commit_out(CELL, split_rec(ROOT_A, [KID_A1, KID_A2]))      # v1, no data
        self.s.commit_out(CELL, done_rec(self.s, KID_A1))                 # v1, data objects
        self.s.commit_out(CELL, done_rec2(KID_A2))                        # v2, inline
        self.s.commit_out(CELL, done_rec2(ROOT_B, q='Q7\n'))              # v2, inline
        cov, roots, outs = self.s.assemble(CELL)
        self.assertTrue(cov.complete, cov.problems())
        self.assertEqual(sorted({r['v'] for r in outs.values()}), [1, 2])
        self.assertEqual(len(cov.data_refs), 6)
        for ref in cov.data_refs:
            self.s.get_data(CELL, ref)
        # A tampered v2 record is invalid in the walk, never followed.
        bad = json.loads(json.dumps(outs[pid_of(KID_A2)]))
        bad['data'][0]['lines'] += 1
        outs[pid_of(KID_A2)] = bad
        cov = walk(roots, outs)
        self.assertFalse(cov.complete)
        self.assertEqual([p for p, _ in cov.invalid], [pid_of(KID_A2)])

    def test_commit_refuses_a_bad_version_2_record_and_writes_nothing(self):
        self.s.put_roots(CELL, ident(), [ROOT_A])
        rec = json.loads(json.dumps(self.good))
        rec['data'][0]['sha256'] = 'f' * 64
        n = len(self.b.puts)
        with self.assertRaisesRegex(ValueError, 'sha256'):
            self.s.commit_out(CELL, rec)
        self.assertEqual(len(self.b.puts), n)

    def test_identity_still_checked_before_the_put(self):
        self.s.put_roots(CELL, ident(), [ROOT_A])
        n = len(self.b.puts)
        with self.assertRaisesRegex(ValueError, 'identity differs'):
            self.s.commit_out(CELL, done_rec2(ROOT_A, identity=ident(split_depth=5)))
        self.assertEqual(len(self.b.puts), n)


@unittest.skipIf(os.name == 'nt', 'needs a POSIX shell script as the fake aws')
class CliFallback(unittest.TestCase):
    """The aws CLI path, with a shell script standing in for `aws`."""

    def _store(self, script):
        d = tempfile.mkdtemp()
        aws = os.path.join(d, 'aws')
        with open(aws, 'w') as f:
            f.write('#!/bin/sh\n' + script + '\n')
        os.chmod(aws, os.stat(aws).st_mode | stat.S_IEXEC)
        q = S3WorkQueue('s3://b/q', client=PieceBucket())
        q.s3, q.aws = None, aws
        return PieceStore(q, backoff=0)

    def test_put_outcomes(self):
        self.assertEqual(self._store('exit 0').put_if_absent('x', b'1'), 'written')
        self.assertEqual(self._store(
            'echo "An error occurred (PreconditionFailed) when calling the PutObject '
            'operation: no" >&2; exit 254').put_if_absent('x', b'1'), 'exists')
        self.assertEqual(self._store(
            'echo "An error occurred (ConditionalRequestConflict) when calling the '
            'PutObject operation: retry" >&2; exit 254').put_if_absent('x', b'1'), 'conflict')
        self.assertEqual(self._store(
            'echo "Read timeout on endpoint URL" >&2; exit 255').put_if_absent('x', b'1'),
            'unknown')

    def test_reads(self):
        s = self._store('eval out=\\${$#}; printf \'{"a": 1}\' > "$out"')
        self.assertEqual(s.get_json('x.json'), {'a': 1})
        s = self._store('echo "An error occurred (NoSuchKey) when calling the GetObject '
                        'operation: gone" >&2; exit 254')
        self.assertIsNone(s.get_json('x.json'))
        s = self._store('echo "An error occurred (AccessDenied) when calling the GetObject '
                        'operation: no" >&2; exit 254')
        with self.assertRaises(S3Transient):
            s.get_json('x.json')

    def test_list_failure_raises(self):
        s = self._store('echo "Could not connect" >&2; exit 255')
        with self.assertRaises(S3Transient):
            s.list_out(CELL)
        s = self._store('exit 0')                     # empty prefix: no output
        self.assertEqual(s.list_out(CELL), {})


def spill_ptr(cell, pid, name, raw, attempt=1, bucket='bkt', prefix='pfx', **over):
    """The pointer work_list_s3.S3Results.upload returns for one data file of one piece."""
    sha = hashlib.sha256(raw).hexdigest()
    ptr = {'s3_uri': f's3://{bucket}/{prefix}/wl.cell.{cell}/{pid}.{name}/a{attempt}-{sha[:16]}',
           'sha256': sha, 'size': len(raw), 'attempt': attempt, 'owner': 'h1',
           'content_type': 'application/gzip'}
    ptr.update(over)
    return ptr


class FakeBlobStore:
    """Stands in for S3Results: fetch(ptr) returns the bytes it was given for that uri."""

    def __init__(self):
        self.bodies = {}

    def put(self, ptr, raw):
        self.bodies[ptr['s3_uri']] = raw

    def fetch(self, ptr):
        return self.bodies[ptr['s3_uri']]


class SpillRecords(unittest.TestCase):
    """Version 3 out records: a data file spilled to S3 behind a pointer.  The pointer must
    name this piece's own data file, with exact sizes, and the record cannot be all inline."""

    def setUp(self):
        self.q = gz('Q1\nQ2\nQ3\n')
        self.surv = gz('{"Q": "Q1"}\n')
        self.pid = pid_of(ROOT_A)
        self.ptr = spill_ptr(CELL, self.pid, 'q.txt.gz', self.q)
        self.good = self.make(self.ptr)

    def make(self, ptr, surv_inline=True, cell=CELL, version=3):
        q_entry = ps.pointer_entry('q.txt.gz', self.q, ptr)
        s_entry = (ps.inline_entry('surv.jsonl.gz', self.surv) if surv_inline else
                   ps.pointer_entry('surv.jsonl.gz', self.surv,
                                    spill_ptr(cell, self.pid, 'surv.jsonl.gz', self.surv)))
        return ps.make_out('done', ROOT_A, cell, ps.new_attempt(), ident(),
                           data=[q_entry, s_entry], split_depth=6, Q_count=3, survivors=1,
                           nodes=10, host='h1', version=version)

    def refused(self, msg, **over):
        with self.assertRaisesRegex(ValueError, msg):
            self.make(spill_ptr(CELL, self.pid, 'q.txt.gz', self.q, **over))

    def test_a_good_spill_record_validates_and_reads_back(self):
        validate_out(self.good)
        bs = FakeBlobStore()
        bs.put(self.ptr, self.q)
        s, _ = store()
        s.blob_store = bs
        q = next(d for d in self.good['data'] if d['name'] == 'q.txt.gz')
        self.assertEqual(s.get_data(CELL, q), self.q)

    def test_a_record_with_no_pointer_is_version_2_not_3(self):
        data = [ps.inline_entry('q.txt.gz', self.q), ps.inline_entry('surv.jsonl.gz', self.surv)]
        with self.assertRaisesRegex(ValueError, 'spills at least one data file'):
            ps.make_out('done', ROOT_A, CELL, ps.new_attempt(), ident(), data=data,
                        split_depth=6, Q_count=3, survivors=1, version=3)

    def test_version_4_is_unknown(self):
        self.bad_rec = dict(self.good, v=4)
        with self.assertRaisesRegex(ValueError, 'unknown record version'):
            validate_out(self.bad_rec)

    def test_pointer_to_another_cell_is_refused_at_commit(self):
        other = spill_ptr('A_13_d0_L8', self.pid, 'q.txt.gz', self.q)
        with self.assertRaisesRegex(ValueError, 'not this piece'):
            self.make(other)

    def test_pointer_to_another_piece_or_file_is_refused(self):
        with self.assertRaisesRegex(ValueError, 'not this piece'):
            self.make(spill_ptr(CELL, pid_of(KID_A1), 'q.txt.gz', self.q))
        with self.assertRaisesRegex(ValueError, 'not this piece'):
            self.make(spill_ptr(CELL, self.pid, 'surv.jsonl.gz', self.q))

    def test_pointer_whose_key_hash_or_attempt_disagrees_is_refused(self):
        bad_hash = dict(self.ptr, s3_uri=self.ptr['s3_uri'][:-16] + '0' * 16)
        with self.assertRaisesRegex(ValueError, 'not this piece'):
            self.make(bad_hash)
        with self.assertRaisesRegex(ValueError, 'not this piece'):
            self.make(dict(self.ptr, attempt=2))

    def test_malformed_pointer_addresses_and_sizes_are_refused_at_commit(self):
        for uri in ('s3://', 's3:///k', 'http://bkt/k', 's3://bkt/', 's3://bkt//x', 's3://bkt/a/../b'):
            self.refused('s3_uri', s3_uri=uri)
        self.refused('exact int', size=float(len(self.q)))
        self.refused('exact int', size=True)
        self.refused('exact int', size=-1)

    def test_data_that_could_never_be_read_back_is_refused_before_commit(self):
        big = gzip.compress(b'x' * (ps.MAX_UNPACKED + 1))
        with self.assertRaises(ValueError):
            ps.pointer_entry('q.txt.gz', big, spill_ptr(CELL, self.pid, 'q.txt.gz', big))

    def test_get_data_refuses_a_pointer_into_another_cell(self):
        bs = FakeBlobStore()
        foreign = spill_ptr('A_13_d0_L8', self.pid, 'q.txt.gz', self.q)
        bs.put(foreign, self.q)
        s, _ = store()
        s.blob_store = bs
        entry = ps.pointer_entry('q.txt.gz', self.q, foreign)
        with self.assertRaisesRegex(ValueError, 'not this piece'):
            s.get_data(CELL, entry)


if __name__ == '__main__':
    unittest.main()
