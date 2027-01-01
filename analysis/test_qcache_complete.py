"""The shared A1/B0 Q-cache is only published, and only trusted, when it is complete.

python3 -m unittest analysis.test_qcache_complete

Review item 17 (docs/reviews/A15_17_astra_review.md): B0 filters the A1B0 cache instead of enumerating its
own tree, so a cache that lacks lines (a lost part file, or a one-shot run that stopped early) can make B0
drop candidates. Checked here, without running enum_q:
  * _assemble_qcache publishes only if every completed piece has its part file with the recorded line
    count and digest and there is no unrecorded part; otherwise it removes the cache and logs qcache_refused;
  * a split state saved before the records existed is refused (no_manifest);
  * _get_Q_lines never returns or caches output of an enum_q that printed RESUME_CURSOR, and does not pass
    ENUM_Q_RESUME / ENUM_Q_MAX_SEC to it.
"""
import contextlib
import io
import os
import shutil
import sys
import tempfile
import unittest
from fractions import Fraction
from types import SimpleNamespace
from unittest import mock

PIPE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'muse-resume', 'pipeline')
sys.path.insert(0, PIPE)

import q_search  # noqa: E402

CELL = ('A', 14, 1, 4)
PARTS = {'aaaa': ['1 -6 11 -6', '1 -5 7 -3'], 'bbbb': [], 'cccc': ['2 -1 0 1']}


def read(path):
    with open(path) as f:
        return f.read()


def refusals(text):
    return [ln for ln in text.splitlines() if ln.startswith('qcache_refused')]


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix='qcache_complete_')
        self.addCleanup(shutil.rmtree, self.dir, True)
        p = mock.patch.object(q_search, 'CKPT_DIR', self.dir)
        p.start()
        self.addCleanup(p.stop)
        self.ceil = q_search.ceiling(*CELL)
        self.qp = q_search._qcache_path(14, 4, self.ceil, mode='A1B0')
        self.pdir = q_search._parts_dir(*CELL)

    def state(self, records=True):
        case, t, delta, L = CELL
        st = {'case': case, 't': t, 'delta': delta, 'L': L}
        if records:
            st.update(qparts={}, qcache_refused=0)
        return st

    def merge(self, st, parts):
        """What a completed piece does: write its part file, then record it in the state."""
        for tag, lines in parts.items():
            q_search._atomic_write(os.path.join(self.pdir, tag + '.txt'),
                                   '\n'.join(lines) + ('\n' if lines else ''))
            q_search._record_qpart(st, *CELL, tag, len(lines))

    def assemble(self, st):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            got = q_search._assemble_qcache(*CELL, state=st)
        return got, err.getvalue()

    def stale_cache(self):
        q_search._atomic_write(self.qp, 'stale\n')

    def assert_refused(self, st, reason):
        got, err = self.assemble(st)
        self.assertIsNone(got)
        self.assertFalse(os.path.exists(self.qp), 'the cache must be removed')
        self.assertEqual(len(err.strip().splitlines()), 1, err)
        self.assertTrue(err.startswith('qcache_refused '), err)
        self.assertIn(f'reason={reason}', err)
        return err


class AssembleTest(Base):
    def test_complete_parts_publish_the_same_text_as_before(self):
        st = self.state()
        self.merge(st, PARTS)
        got, err = self.assemble(st)
        self.assertEqual(refusals(err), [])
        # The old assembler: every .txt part in name order, blank lines dropped.
        want = [ln for fn in sorted(os.listdir(self.pdir)) if fn.endswith('.txt')
                for ln in read(os.path.join(self.pdir, fn)).splitlines() if ln.strip()]
        self.assertEqual(read(self.qp), '\n'.join(want) + '\n')
        self.assertEqual(len(want), 3)
        self.assertEqual(st['qcache_refused'], 0)

    def test_publishing_returns_the_path(self):
        st = self.state()
        self.merge(st, PARTS)
        got, err = self.assemble(st)
        self.assertEqual((got, refusals(err)), (self.qp, []))

    def test_all_pieces_empty_publishes_an_empty_cache(self):
        st = self.state()
        self.merge(st, {'aaaa': [], 'bbbb': []})
        self.assemble(st)
        self.assertEqual(read(self.qp), '')

    def test_missing_part_refuses_and_removes_a_stale_cache(self):
        st = self.state()
        self.merge(st, PARTS)
        self.stale_cache()
        os.remove(os.path.join(self.pdir, 'aaaa.txt'))     # the part with the lines is lost, an empty one stays
        self.assert_refused(st, 'missing_part:aaaa.txt')
        self.assertEqual(st['qcache_refused'], 1)
        self.assertEqual(st['qcache_refused_reason'], 'missing_part:aaaa.txt')

    def test_missing_parts_directory_refuses(self):
        st = self.state()
        self.merge(st, PARTS)
        shutil.rmtree(self.pdir)
        self.stale_cache()
        self.assert_refused(st, 'missing_part:aaaa.txt')

    def test_altered_content_refuses(self):
        st = self.state()
        self.merge(st, PARTS)
        self.stale_cache()
        q_search._atomic_write(os.path.join(self.pdir, 'aaaa.txt'), '1 -6 11 -6\n1 -5 7 -4\n')   # same count
        self.assert_refused(st, 'digest_mismatch:aaaa.txt')

    def test_altered_line_count_refuses(self):
        st = self.state()
        self.merge(st, PARTS)
        self.stale_cache()
        q_search._atomic_write(os.path.join(self.pdir, 'aaaa.txt'), '1 -6 11 -6\n')
        self.assert_refused(st, 'count_mismatch:aaaa.txt')

    def test_a_duplicate_in_place_of_another_piece_refuses(self):
        st = self.state()
        self.merge(st, {'aaaa': ['1 2 3'], 'bbbb': ['4 5 6']})
        q_search._atomic_write(os.path.join(self.pdir, 'bbbb.txt'), '1 2 3\n')   # same total, wrong piece
        self.assert_refused(st, 'digest_mismatch:bbbb.txt')

    def test_unrecorded_extra_part_refuses(self):
        st = self.state()
        self.merge(st, PARTS)
        q_search._atomic_write(os.path.join(self.pdir, 'dddd.txt'), '9 9 9\n')
        self.stale_cache()
        self.assert_refused(st, 'extra_part:dddd.txt')

    def test_part_that_was_short_when_merged_refuses(self):
        st = self.state()
        os.makedirs(self.pdir)
        q_search._atomic_write(os.path.join(self.pdir, 'aaaa.txt'), '1 2 3\n')
        q_search._record_qpart(st, *CELL, 'aaaa', 2)        # the state counted 2 lines, the file has 1
        self.assert_refused(st, 'unrecorded_digest:aaaa.txt')

    def test_state_without_records_refuses_as_no_manifest(self):
        st = self.state(records=False)
        self.merge(st, PARTS)                               # as an old state: parts exist, nothing recorded
        self.assertNotIn('qparts', st)
        self.stale_cache()
        self.assert_refused(st, 'no_manifest')
        self.assertEqual(st['qcache_refused'], 1)

    def test_no_state_refuses_as_no_manifest(self):
        os.makedirs(self.pdir)
        q_search._atomic_write(os.path.join(self.pdir, 'aaaa.txt'), '1 2 3\n')
        self.stale_cache()
        got, err = self.assemble(None)
        self.assertIsNone(got)
        self.assertIn('reason=no_manifest', err)
        self.assertFalse(os.path.exists(self.qp))

    def test_nothing_merged_and_no_parts_directory_publishes_nothing_quietly(self):
        got, err = self.assemble(self.state())
        self.assertEqual((got, refusals(err)), (None, []))
        self.assertFalse(os.path.exists(self.qp))


class SplitFlowTest(Base):
    """The real process_one_subtask, with enum_q and the survivor check replaced: it records each piece."""

    def run_flow(self, drop_part=False):
        st = q_search.load_or_init_split(*CELL)
        self.assertIn('qparts', st)
        specs = [[[3, 3], [1, None], [1, None]], [[4, 4], [1, None], [1, None]]]
        st['queue'] = list(specs)
        q_search._save_split(st)
        out = {specs[0][0][0]: ['1 -6 11 -6'], specs[1][0][0]: []}

        def enum(t, L, ceil, timeout, spec=None, **kw):
            return out[spec[0][0]], 'nodes_total=5', 5, None

        stat = {'prefilter_rejected': 0, 'mod2_rejected': 0, 'exact_checked': 0}
        err = io.StringIO()
        with mock.patch.object(q_search, '_run_enum_q', enum), \
                mock.patch.object(q_search, 'filter_lines', lambda *a, **kw: ([], dict(stat))), \
                contextlib.redirect_stderr(err):
            first, st = q_search.process_one_subtask(*CELL)
            if drop_part:
                os.remove(os.path.join(self.pdir, q_search._spec_tag(specs[0]) + '.txt'))
            last, st = q_search.process_one_subtask(*CELL)
        return first, last, st, err.getvalue()

    def test_a_split_that_completes_publishes_the_cache(self):
        first, last, st, err = self.run_flow()
        self.assertEqual((first, last), ('subtask_done', 'complete'))
        self.assertEqual(sorted(r['n'] for r in st['qparts'].values()), [0, 1])
        self.assertEqual(read(self.qp), '1 -6 11 -6\n')
        self.assertEqual(refusals(err), [])

    def test_a_part_lost_before_completion_is_not_published(self):
        first, last, st, err = self.run_flow(drop_part=True)
        self.assertEqual(last, 'complete')
        self.assertFalse(os.path.exists(self.qp))
        self.assertEqual(len(refusals(err)), 1, err)
        self.assertEqual(st['qcache_refused'], 1)
        saved = q_search.json.loads(read(q_search._split_state_path(*CELL)))
        self.assertEqual(saved['qcache_refused'], 1)        # the counter is in the saved state


class OneShotTest(Base):
    ARGS = (14, 4, Fraction(3, 2), 60, True)

    def child(self, stdout='1 2 3\n', stderr='', code=0):
        seen = {}

        def run(args, env, timeout, name=None):
            seen['env'] = dict(env)
            return SimpleNamespace(returncode=code, stdout=stdout, stderr=stderr)
        return run, seen

    def call(self, run, env=None):
        err = io.StringIO()
        with mock.patch.object(q_search, '_run_child', run), \
                mock.patch.dict(os.environ, env or {}), contextlib.redirect_stderr(err):
            try:
                return q_search._get_Q_lines(*self.ARGS, mode='A1B0', trace_k=1), err.getvalue()
            except q_search.EnumError as e:
                return e, err.getvalue()

    def cache_files(self):
        return [f for f in os.listdir(self.dir) if f.endswith('.txt')]

    def test_a_cursor_with_exit_zero_raises_and_writes_no_cache(self):
        run, _ = self.child(stdout='1 2 3\n', stderr='nodes_total=9\nRESUME_CURSOR 55 70\n')
        got, err = self.call(run)
        self.assertIsInstance(got, q_search.EnumError)
        self.assertIn('RESUME_CURSOR', str(got))
        self.assertEqual(self.cache_files(), [])
        self.assertTrue(err.startswith('qcache_refused '), err)
        # and nothing is served from a second call either
        got, _ = self.call(run)
        self.assertIsInstance(got, q_search.EnumError)

    def test_inherited_resume_and_stop_time_are_not_passed_on(self):
        run, seen = self.child()
        got, _ = self.call(run, {'ENUM_Q_RESUME': '55,70', 'ENUM_Q_MAX_SEC': '10', 'KEEP_ME': '1'})
        self.assertEqual(got, (['1 2 3'], '', False))
        self.assertNotIn('ENUM_Q_RESUME', seen['env'])
        self.assertNotIn('ENUM_Q_MAX_SEC', seen['env'])
        self.assertEqual(seen['env']['KEEP_ME'], '1')      # the rest of the environment is unchanged
        self.assertEqual(seen['env']['ENUM_Q_MODE'], 'A1B0')

    def test_a_complete_run_is_cached_as_before(self):
        run, _ = self.child(stdout='1 2 3\n4 5 6\n', stderr='nodes_total=9\n')
        got, _ = self.call(run)
        self.assertEqual(got, (['1 2 3', '4 5 6'], 'nodes_total=9', False))
        self.assertEqual(len(self.cache_files()), 1)
        got, _ = self.call(self.child()[0])
        self.assertEqual(got[2], True)


if __name__ == '__main__':
    unittest.main()
